"""Generic functions and structs (C `void *` polymorphism, docs: CHANGES.md "generics").

A proposal declares a function's type parameters with `"generics": ["T"]`, and a struct's in its
Rust name (`"rust": "CbmtQueue<'a, T>"`). Inside the function (or a field of the struct) `T` is an
opaque named type, so the body can move T values but not treat them as anything else. At each call
the callee's parameter types are instantiated: every type variable is bound by unifying the
parameter type with the argument's type (`&mut [T]` with `&mut [u32]`: T = u32), and the call is
checked against the instantiated signature; a variable no argument binds stays opaque.
"""
from __future__ import annotations

import re

from .rtypes import TK, parse_rtype

_VAR = re.compile(r"^[A-Z][A-Za-z0-9_]*$")


def type_params(names) -> tuple:
    """The type parameter names of a `"generics"` list, written as in Rust: `T`, `T: Copy` (a trait
    bound is not modelled by the type check and is dropped), `'a` (a lifetime: lifetimes are read
    from the types, so it is skipped). Anything else is not a type parameter."""
    out = []
    for n in names or []:
        n = _param_name(n)
        if n and n not in out:
            out.append(n)
    return tuple(out)


def _param_name(n) -> str | None:
    if not isinstance(n, str):
        return None
    n = n.split(":", 1)[0].strip()
    return n if _VAR.match(n) else None


def malformed(names) -> list:
    """The entries of a `"generics"` list that are neither a type parameter nor a lifetime."""
    return [n for n in names or [] if not (isinstance(n, str) and (n.strip().startswith("'") or _param_name(n)))]


def declared(rust_name: str, known: set) -> tuple:
    """The type parameters a struct mapping declares in its name: the arguments that are bare
    upper-case identifiers and not a known type (`CbmtQueue<'a, T>` -> ("T",); in
    `Pair<CbmtNode>` CbmtNode is a migrated struct, not a parameter)."""
    _, args = _head_args(rust_name)
    return tuple(a for a in args if _VAR.match(a) and a not in known and parse_rtype(a).kind == TK.NAMED)


def instance_binding(mapping: str, instance: str, params: tuple) -> dict:
    """The binding of a generic struct's parameters for one instance: mapping `CbmtQueue<'a, T>`,
    instance `CbmtQueue<u32>` -> {"T": "u32"} (arguments matched in order, lifetimes dropped)."""
    if not params:
        return {}
    _, margs = _head_args(mapping)
    _, iargs = _head_args(instance)
    if len(margs) != len(iargs):
        return {}
    return {m: i for m, i in zip(margs, iargs) if m in params and m != i}


def _head_args(text: str) -> tuple:
    """`Head<a, B<c>>` -> ("Head", ["a", "B<c>"]) (top-level arguments, lifetimes dropped)."""
    text = text.strip()
    i = text.find("<")
    if i < 0 or not text.endswith(">"):
        return text, []
    head, inner = text[:i].strip(), text[i + 1:-1]
    args, depth, cur = [], 0, ""
    for ch in inner:
        if ch in "<([":
            depth += 1
        elif ch in ">)]":
            depth -= 1
        if ch == "," and depth == 0:
            args.append(cur.strip())
            cur = ""
        else:
            cur += ch
    if cur.strip():
        args.append(cur.strip())
    return head, [a for a in args if not a.startswith("'")]


def unify(pattern: str, actual: str, variables, binding: dict) -> None:
    """Bind the type variables of `pattern` by matching it against `actual` (first binding wins; a
    mismatch binds nothing, and the instantiated constraint then reports the conflict)."""
    if not variables:
        return
    _unify(parse_rtype(pattern), parse_rtype(actual), set(variables), binding)


def _unify(p, a, vs: set, b: dict) -> None:
    if p is None or a is None:
        return
    if p.kind == TK.NAMED and p.name in vs:
        b.setdefault(p.name, str(a))
        return
    if p.kind == TK.NAMED and a.kind == TK.NAMED:
        hp, ap = _head_args(p.name)
        ha, aa = _head_args(a.name)
        if hp == ha and len(ap) == len(aa):
            for x, y in zip(ap, aa):
                _unify(parse_rtype(x), parse_rtype(y), vs, b)
        return
    if p.kind != a.kind:
        # `&T` against a slice / Vec / array argument binds nothing; `&[T]` against `&Vec<u8>`
        # (a deref coercion) binds T to the elements
        if p.kind == TK.SLICE and a.kind in (TK.VEC, TK.ARRAY):
            _unify(p.inner, a.inner, vs, b)
        return
    if p.inner is not None and a.inner is not None:
        _unify(p.inner, a.inner, vs, b)
    if p.items and len(p.items) == len(a.items):
        for x, y in zip(p.items, a.items):
            _unify(x, y, vs, b)


def substitute(text: str, binding: dict) -> str:
    """The type text with every bound variable replaced (whole identifiers only, lifetimes untouched)."""
    if not binding:
        return text
    return re.sub(r"(?<!['\w])([A-Z][A-Za-z0-9_]*)\b", lambda m: binding.get(m.group(1), m.group(1)), text)


def mentions(text: str, variables) -> bool:
    return any(re.search(rf"(?<!['\w]){re.escape(v)}\b", text) for v in variables)
