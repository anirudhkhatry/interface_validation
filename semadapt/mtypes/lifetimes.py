"""Lifetimes in proposed signatures (docs/mtypes_notes/12-lifetimes.md).

A Rust type that borrows carries lifetimes: `&'a T`, `&T` (elided), `Foo<'a>`, `Foo` when the struct
Foo is declared with lifetime parameters (an elided path lifetime). Two of the target's own typing
rules decide whether a proposed signature is a Rust signature at all, and which parameter a returned
reference borrows from:

  elision (Σ(f) well-formed): an elided lifetime in the result takes the lifetime of the only
  lifetime among the parameters; with none or several the signature is rejected (rustc E0106);
  a struct field may not elide a lifetime, and may only use lifetimes its struct declares.

These functions read lifetimes off the type text (the type tree drops them).
"""
from __future__ import annotations

import re
from dataclasses import dataclass

_TOK = re.compile(r"'\w+|::|->|[A-Za-z_]\w*|\d+|[&*\[\];(),<>]|\S")


@dataclass(frozen=True)
class Pos:
    """One lifetime position in a type: `name` is the lifetime ('a, 'static) or None (elided)."""
    name: str | None
    kind: str            # "ref" (&T) | "path" (Foo<'a> or an elided Foo<'_>)

    @property
    def elided(self) -> bool:
        return self.name is None

    def __str__(self):
        return self.name or "elided"


def positions(text: str, struct_lifetimes: dict | None = None) -> list:
    """The lifetime positions of a Rust type, outermost first. `struct_lifetimes`: Rust struct name ->
    number of lifetime parameters it declares (a bare `Foo` then has that many elided positions).
    Function pointer types, closures and trait objects are their own elision scope: skipped."""
    toks = _TOK.findall(text or "")
    sl = struct_lifetimes or {}
    out, i = [], 0

    def skip_scope(j):
        """Skip a `fn(..) -> T` / `dyn ..` / `impl ..` up to the delimiter that ends it."""
        depth = 0
        while j < len(toks):
            t = toks[j]
            if depth == 0 and t in (",", ">", ")", ";", "]"):
                return j
            depth += t in "(<[" and 1 or 0
            depth -= t in ")>]" and 1 or 0
            j += 1
        return j

    while i < len(toks):
        t = toks[i]
        if t in ("fn", "dyn", "impl", "Fn", "FnMut", "FnOnce"):
            i = skip_scope(i)
            continue
        if t == "&":
            if i + 1 < len(toks) and toks[i + 1].startswith("'"):
                lt = toks[i + 1]
                out.append(Pos(None if lt == "'_" else lt, "ref"))
                i += 2
                continue
            out.append(Pos(None, "ref"))
            i += 1
            continue
        if re.fullmatch(r"[A-Za-z_]\w*", t):
            name = t
            j = i + 1
            while j + 1 < len(toks) and toks[j] == "::":
                name, j = toks[j + 1], j + 2
            if j < len(toks) and toks[j] == "<":
                # generic arguments: their lifetimes are positions; the rest is scanned normally
                lts = []
                depth, k = 0, j
                while k < len(toks):
                    depth += toks[k] == "<"
                    depth -= toks[k] == ">"
                    if depth == 1 and toks[k].startswith("'") and toks[k - 1] in ("<", ","):
                        lts.append(toks[k])
                    if depth == 0:
                        break
                    k += 1
                out += [Pos(None if lt == "'_" else lt, "path") for lt in lts]
                n = sl.get(name, 0)
                if n and not lts:
                    out += [Pos(None, "path")] * n
                i = j + 1
                continue
            out += [Pos(None, "path")] * sl.get(name, 0)
            i = j
            continue
        i += 1
    return out


def declared(rust_name: str) -> list:
    """The lifetime parameters a struct mapping declares: `Reader<'a, T>` -> ["'a"]."""
    m = re.match(r"^\s*[A-Za-z_]\w*\s*<(.*)>\s*$", rust_name or "")
    return [p.strip() for p in m.group(1).split(",") if p.strip().startswith("'")] if m else []


def elision_error(params: list, ret: str, struct_lifetimes: dict, fname: str = "f") -> tuple | None:
    """Rust's lifetime elision for a fn signature: (message, [parameter names it concerns]) if the
    result elides a lifetime that the parameters do not determine, else None. `params`: [(name, type
    text)]."""
    outs = positions(ret, struct_lifetimes)
    if not any(p.elided for p in outs):
        return None
    inputs = []                                  # (param name, lifetime or None) for each input lifetime
    for n, t in params:
        for p in positions(t, struct_lifetimes):
            if p.name != "'static":
                inputs.append((n, p.name))
    distinct = {lt for _, lt in inputs if lt is not None} | {(n, i) for i, (n, lt) in enumerate(inputs) if lt is None}
    if len(distinct) == 1:
        return None
    if not inputs:
        return (f"the result {ret} borrows, but no parameter is borrowed: there is nothing for it to borrow "
                f"from (return an owned value, e.g. String / Vec / Box, or a 'static reference)", [])
    names = sorted({n for n, _ in inputs})
    if len(names) == 1:
        return (f"the result {ret} borrows, but {names[0]} carries {len(distinct)} lifetimes and Rust cannot tell "
                f"which one: name it, e.g. fn {fname}<'a>({names[0]}: &mut S<'a>) -> R<'a>", names)
    return (f"the result {ret} borrows, but {', '.join(names)} are all borrowed and Rust cannot tell which "
            f"one it borrows from: name the lifetime, e.g. fn {fname}<'a>({names[0]}: &'a .., ..) -> &'a ..", names)


def elided_source(params: list, ret: str, struct_lifetimes: dict) -> str | None:
    """The parameter whose lifetime an elided result takes (the only borrowed parameter), if any."""
    if elision_error(params, ret, struct_lifetimes) is not None:
        return None
    for n, t in params:
        if any(p.name != "'static" for p in positions(t, struct_lifetimes)):
            return n
    return None


def field_error(field_type: str, declared_lts: list, struct_lifetimes: dict) -> str | None:
    """A struct field type that borrows must name a lifetime its struct declares."""
    for p in positions(field_type, struct_lifetimes):
        if p.elided:
            return (f"{field_type} borrows without naming a lifetime; a struct field must name one the struct "
                    f"declares (struct S<'a> {{ f: &'a .. }}), or own its value (String, Vec, Box)")
        if p.name != "'static" and p.name not in declared_lts:
            return (f"{field_type} uses the lifetime {p.name}, which the struct does not declare "
                    f"(declare it: struct S<{p.name}>)")
    return None
