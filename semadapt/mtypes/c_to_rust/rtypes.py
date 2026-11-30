"""Rust as the target language: scalar components (`RComp`), the Rust type grammar (`parse_rtype`,
`T`, `TK`) and its structural compatibility (`compat`: references, Box, Rc, RefCell, Option, slices,
Vec, strings, `dyn Any`), mutability and nullability."""
from __future__ import annotations

import functools
import re
from dataclasses import dataclass
from enum import StrEnum

import z3

from .csem import pointer_bits


_RINTS = {f"{s}{b}": (b, s == "i") for s in "iu" for b in (8, 16, 32, 64, 128)}
_RINTS.update({"usize": (64, False), "isize": (64, True)})   # width from TARGET (rint_bits)


def rint_bits(text: str) -> int:
    return pointer_bits() if text in ("usize", "isize") else _RINTS[text][0]


_FLOATS = {"f32": 24, "f64": 53}   # mantissa bits (with the implicit one)


def fp_sort_r(text: str):
    return {"f32": z3.Float32(), "f64": z3.Float64()}[text]


def _tgt_var(name: str, comp):
    return z3.FP(name, fp_sort_r(comp.text)) if comp.float else z3.Int(name)


@dataclass(frozen=True)
class RComp:
    """One target component: `text` is its Rust type; lo/hi its value range (None: opaque)."""
    text: str

    @property
    def float(self) -> bool:
        return self.text in _FLOATS

    @property
    def scalar(self) -> bool:
        return self.text in _RINTS or self.text in ("bool", "char")

    @property
    def bounds(self) -> tuple[int, int] | None:
        if self.text in _RINTS:
            bits, signed = rint_bits(self.text), _RINTS[self.text][1]
            return (-(1 << (bits - 1)), (1 << (bits - 1)) - 1) if signed else (0, (1 << bits) - 1)
        if self.text == "bool":
            return 0, 1
        if self.text == "char":
            return 0, 0x10FFFF
        return None


def opaque_coerces(have: str, want: str) -> bool:
    """Whether a value of opaque Rust type `have` can be passed where `want` is expected: the same
    type, or `&mut T` where `&T` is expected (Rust reborrows)."""
    norm = lambda t: re.sub(r"\s+", " ", re.sub(r"'\w+\s*", "", t).strip())   # lifetimes do not matter
    have, want = norm(have), norm(want)
    return have == want or (have.startswith("&mut ") and want == "&" + have[len("&mut "):])


class TK(StrEnum):
    """The kind of a Rust type tree (`T.kind`). A StrEnum, so it prints and serialises as its value."""
    SCALAR = "scalar"
    REF = "ref"
    BOX = "box"
    RAW = "raw"
    RC = "rc"
    CELL = "cell"
    SLICE = "slice"
    VEC = "vec"
    ARRAY = "array"
    OPT = "opt"
    STR = "str"
    STRING = "string"
    NAMED = "named"
    TUPLE = "tuple"
    UNIT = "unit"
    FN = "fn"
    OTHER = "other"


@dataclass(frozen=True)
class T:
    """A Rust type tree. kind: a `TK` (scalar | ref | box | raw | rc | cell | slice | vec | array | opt |
    str | string | named | tuple | unit | fn | other). `inner` for the one-argument constructors and a fn's result,
    `mut` for ref/raw, `name` for named/scalar/other (its spelling), `items` for tuples and a fn's
    parameters."""
    kind: str
    inner: "T | None" = None
    mut: bool = False
    name: str = ""
    items: tuple = ()

    def __post_init__(self):
        object.__setattr__(self, "kind", TK(self.kind))    # an unknown kind fails here, not silently later

    def __str__(self):
        k = self.kind
        if k in (TK.SCALAR, TK.NAMED, TK.OTHER):
            return self.name
        if k == TK.REF:
            return f"&{'mut ' if self.mut else ''}{self.inner}"
        if k == TK.RAW:
            if self.name == "NonNull":
                return f"NonNull<{self.inner}>"
            return f"*{'mut' if self.mut else 'const'} {self.inner}"
        if k == TK.BOX:
            return f"Box<{self.inner}>"
        if k == TK.RC:
            return f"{self.name or 'Rc'}<{self.inner}>"
        if k == TK.CELL:
            return f"{self.name or 'RefCell'}<{self.inner}>"
        if k == TK.VEC:
            return f"Vec<{self.inner}>"
        if k == TK.OPT:
            return f"Option<{self.inner}>"
        if k == TK.SLICE:
            return f"[{self.inner}]"
        if k == TK.ARRAY:
            return f"[{self.inner}; {self.name}]"
        if k == TK.STR:
            return "str"
        if k == TK.STRING:
            return "String"
        if k == TK.UNIT:
            return "()"
        if k == TK.FN:
            ret = "" if self.inner is None or self.inner.kind == TK.UNIT else f" -> {self.inner}"
            return f"{self.name + ' ' if self.name else ''}fn({', '.join(map(str, self.items))}){ret}"
        return "(" + ", ".join(map(str, self.items)) + ")"


@functools.lru_cache(maxsize=None)
def same_struct(mapped: str, named: str) -> bool:
    """Whether a Rust type name at a C struct position is the struct's mapping: the same name, or an
    instance of a generic mapping (`CbmtBuffer<CbmtNode>` of `CbmtBuffer<T>`)."""
    return mapped == named or mapped.split("<")[0].strip() == named.split("<")[0].strip()


def rust_struct_name(text: str) -> str:
    """The Rust name of a struct mapping as the types spell it: lifetime parameters dropped
    (`BitReader<'a>` -> `BitReader`, `Tree<'a, T>` -> `Tree<T>`), as `parse_rtype` drops them."""
    t = parse_rtype(text)
    return str(t) if t.kind == TK.NAMED else text.strip()


def parse_rtype(text: str) -> T:
    """Parse a Rust type (best effort: anything not understood is an opaque `other`)."""
    toks = re.findall(r"'\w+|::|->|[A-Za-z_]\w*|\d+|[&*\[\];(),<>]|\S", text)
    pos = [0]

    def peek():
        return toks[pos[0]] if pos[0] < len(toks) else None

    def take():
        t = peek()
        pos[0] += 1
        return t

    def ty() -> T:
        t = take()
        if t is None:
            return T(TK.OTHER, name=text.strip())
        if t == "&":
            if peek() and peek().startswith("'"):
                take()
            mut = peek() == "mut"
            if mut:
                take()
            return T(TK.REF, ty(), mut)
        if t == "*":
            q = take()
            return T(TK.RAW, ty(), q == "mut")
        if t == "[":
            inner = ty()
            if peek() == ";":
                take()
                n = take()
                take()  # ]
                return T(TK.ARRAY, inner, name=n)
            take()  # ]
            return T(TK.SLICE, inner)
        if t == "(":
            items = []
            while peek() not in (")", None):
                items.append(ty())
                if peek() == ",":
                    take()
            take()
            return T(TK.UNIT) if not items else T(TK.TUPLE, items=tuple(items))
        if t in ("unsafe", "extern") or (t == "fn" and peek() == "("):
            # a function pointer type: [unsafe] [extern "C"] fn(P1, P2, ...) [-> R]; the qualifiers
            # are part of the type (an `extern "C" fn` is not a `fn`)
            quals = []
            while t in ("unsafe", "extern"):
                quals.append(t)
                if t == "extern" and peek() == '"':
                    take()                                   # the ABI string `"C"`
                    abi = []
                    while peek() not in ('"', None):
                        abi.append(take())
                    take()
                    quals.append('"' + "".join(abi) + '"')
                t = take()
            if t != "fn" or take() != "(":
                return T(TK.OTHER, name=text.strip())
            params = []
            while peek() not in (")", None):
                if re.fullmatch(r"[A-Za-z_]\w*", peek() or "") and pos[0] + 1 < len(toks) and toks[pos[0] + 1] == ":" \
                        and (pos[0] + 2 >= len(toks) or toks[pos[0] + 2] != ":"):
                    take(), take()                           # a named parameter `x: T`
                params.append(ty())
                if peek() == ",":
                    take()
            take()
            ret = T(TK.UNIT)
            if peek() == "->":
                take()
                ret = ty()
            return T(TK.FN, ret, name=" ".join(quals), items=tuple(params))
        if t in ("impl", "dyn", "fn"):
            depth, start = 0, pos[0] - 1
            while peek() is not None and not (depth == 0 and peek() in (",", ">", ")")):
                c = take()
                depth += c in "(<[" and 1 or 0
                depth -= c in ")>]" and 1 or 0
            return T(TK.OTHER, name=" ".join(toks[start:pos[0]]))
        # a path with optional generic arguments
        name = t
        while peek() == "::":
            take()
            name = take() or name
        args = []
        if peek() == "<":
            take()
            while peek() not in (">", None):
                if peek().startswith("'"):
                    take()
                else:
                    args.append(ty())
                if peek() == ",":
                    take()
            take()
        if (name in _RINTS or name in ("bool", "char")) and not args:
            return T(TK.SCALAR, name=name)
        if name == "Box" and len(args) == 1:
            return T(TK.BOX, args[0])
        if name in ("Rc", "Arc") and len(args) == 1:
            return T(TK.RC, args[0], name=name)   # shared ownership of the pointee
        if name == "Weak" and len(args) == 1:
            return T(TK.RC, args[0], name="Weak")   # a non-owning Rc (upgrade() to use it)
        if name in ("RefCell", "Cell", "Mutex", "RwLock", "UnsafeCell") and len(args) == 1:
            return T(TK.CELL, args[0], name=name)  # interior mutability, transparent to the C value
        if name == "NonNull" and len(args) == 1:
            return T(TK.RAW, args[0], True, name="NonNull")
        if name == "Vec" and len(args) == 1:
            return T(TK.VEC, args[0])
        if name == "Option" and len(args) == 1:
            return T(TK.OPT, args[0])
        if name == "str":
            return T(TK.STR)
        if name == "String":
            return T(TK.STRING)
        spelled = name + ("<" + ", ".join(map(str, args)) + ">" if args else "")
        return T(TK.NAMED, name=spelled)

    try:
        out = ty()
    except Exception:
        return T(TK.OTHER, name=text.strip())
    return out if pos[0] >= len(toks) else T(TK.OTHER, name=text.strip())


def mutable(t: T) -> bool:
    """Whether a value of this type can be written through (`&mut`, owned values, raw `*mut`,
    `Rc<RefCell<T>>`)."""
    if t.kind == TK.OPT:
        return mutable(t.inner)
    if t.kind == TK.RC:
        return t.inner.kind == TK.CELL
    if t.kind == TK.REF:
        return t.mut
    if t.kind == TK.RAW:
        return t.mut
    return True


def nullable(t: T) -> bool:
    return t.kind == TK.OPT or (t.kind == TK.RAW and t.name != "NonNull")


@dataclass
class Compat:
    reason: str | None          # None: compatible
    pairs: list                 # [(leaf path in a, leaf path in b, invariant)]
    notes: list                 # local conversions the code needs ("Some(..)", "&*b", …)


def compat(a: T, b: T) -> Compat:
    """Memoised: see `_compat` (the result's lists are fresh copies, so callers may extend them)."""
    c = _compat_cached(a, b)
    return Compat(c.reason, list(c.pairs), list(c.notes))


@functools.lru_cache(maxsize=None)
def _compat_cached(a: T, b: T) -> Compat:
    return _compat(a, b)


def _is_dyn_any(t: T) -> bool:
    """`dyn Any` (`dyn std::any::Any`, with or without `+ Send` / `'static` bounds)."""
    if t.kind != TK.OTHER:
        return False
    words = re.findall(r"[A-Za-z_]\w*", t.name)
    return bool(words) and words[0] == "dyn" and "Any" in words and not ({"Fn", "FnMut", "FnOnce"} & set(words))


def _compat(a: T, b: T) -> Compat:
    """Structural subtyping of type trees (design-pointers.md): conflicts, paired scalar leaves
    and the local conversions used."""
    pairs, notes = [], []

    def go(x: T, y: T, px: tuple, py: tuple, inv: bool) -> str | None:
        kx, ky = x.kind, y.kind
        if ky == TK.OTHER and _is_dyn_any(y) and py and py[-1] in ("&", "box") and not _is_dyn_any(x) \
                and kx not in (TK.OTHER, TK.STR, TK.SLICE):
            # an unsized coercion: behind a pointer any sized 'static type is a `dyn Any`
            # (`Box<Dict>` as `Box<dyn Any>`, C's `void *` taking any object); other traits are not
            # checked, so only Any
            notes.append(f"unsized coercion: {x} → {y}")
            return None
        if kx == TK.SCALAR and ky == TK.SCALAR:
            if x.name != y.name and inv:
                # behind `&mut` the value is written back into the same memory: no conversion
                return f"{x} and {y} differ behind a mutable reference (it needs the same type)"
            if x.name != y.name and ("&" in px or "&" in py):
                # a borrowed slice / referent cannot be converted in place
                return f"{x} and {y} differ behind a reference (it needs the same type)"
            if x.name != y.name and (px or py):
                notes.append(f"convert the elements ({x} → {y}): a copy")
            pairs.append((px, py, inv))
            return None
        if kx == TK.OPT and ky == TK.OPT:
            return go(x.inner, y.inner, px + ("?",), py + ("?",), inv)
        if kx == TK.OPT and ky == TK.RAW and y.name != "NonNull":
            notes.append(f"into a raw pointer (None ↦ null): {x} → {y}")
            return go(x.inner, y, px + ("?",), py, inv)
        if kx == TK.OPT:
            return f"{x} may be None (NULL), but {y} cannot"
        if ky == TK.OPT:
            notes.append(f"Some(..): {x} → {y}")
            return go(x, y.inner, px, py + ("?",), inv)
        if kx == TK.REF and ky == TK.REF:
            if y.mut and not x.mut:
                return f"{x} is a shared reference, but {y} needs a mutable one"
            return deref(x.inner, y.inner, px + ("&",), py + ("&",), inv or y.mut)
        if kx == TK.RAW and ky == TK.RAW:
            if y.mut and not x.mut:
                return f"{x} is a const pointer, but {y} needs a mutable one"
            return go(x.inner, y.inner, px + ("ptr",), py + ("ptr",), inv or y.mut)
        if kx == TK.REF and ky == TK.RAW:
            if y.mut and not x.mut:
                return f"{x} is a shared reference, but {y} needs a mutable pointer"
            return go(x.inner, y.inner, px + ("&",), py + ("ptr",), inv or y.mut)
        if kx == TK.RAW and ky == TK.REF:
            if x.name != "NonNull":
                return f"{x} may be NULL, but {y} cannot"
            notes.append(f"unsafe dereference: {x} → {y}")
            return go(x.inner, y.inner, px + ("ptr",), py + ("&",), inv or y.mut)
        if kx == TK.CELL and ky == TK.CELL:
            if (x.name or "RefCell") != (y.name or "RefCell"):
                return f"{x} and {y} are different types"
            return go(x.inner, y.inner, px + ("cell",), py + ("cell",), True)
        if kx == TK.RC and ky == TK.RC:
            nx, ny = x.name or "Rc", y.name or "Rc"
            if nx != ny and {nx, ny} != {"Rc", "Weak"}:
                return f"{x} and {y} are different types"
            if x.name != y.name:
                notes.append(f"{'Rc::downgrade' if y.name == 'Weak' else 'upgrade()'}: {x} → {y}")
            return go(x.inner, y.inner, px + ("box",), py + ("box",), inv)
        if kx == TK.RC and ky == TK.REF:
            notes.append(f"borrow the shared value: {x} → {y}")
            inner = x.inner.inner if x.inner.kind == TK.CELL else x.inner
            return go(inner, y.inner, px + ("box",) + (("cell",) if x.inner.kind == TK.CELL else ()),
                      py + ("&",), inv or y.mut)
        if kx == TK.BOX and ky == TK.RC and y.name != "Weak":
            # an owned box moved into shared ownership (SlothLang `S->top = p`)
            notes.append(f"Rc::from(b) (moves the box): {x} → {y}")
            return go(x.inner, y.inner, px + ("box",), py + ("box",), inv)
        if kx == TK.REF and x.inner is not None and x.inner.kind == TK.RC and ky == TK.RC:
            # another owner of a shared value (worsp `obj = &memory_pool[i]` with Rc elements)
            notes.append(f"Rc::clone: {x} → {y}")
            return go(x.inner, y, px + ("&",), py, inv)
        if kx == TK.BOX and ky == TK.BOX:
            return go(x.inner, y.inner, px + ("box",), py + ("box",), inv)
        if kx == TK.BOX and ky == TK.REF:
            notes.append(f"borrow (&*b): {x} → {y}")
            return go(x.inner, y.inner, px + ("box",), py + ("&",), inv or y.mut)
        if kx == TK.VEC and ky == TK.VEC:
            return go(x.inner, y.inner, px + ("[]",), py + ("[]",), inv)
        if kx in (TK.VEC, TK.ARRAY) and ky == TK.REF and y.inner.kind == TK.SLICE:
            notes.append(f"borrow as a slice: {x} → {y}")
            return go(x.inner, y.inner.inner, px + ("[]",), py + ("&", "[]"), inv or y.mut)
        if kx == TK.SLICE and ky == TK.SLICE:
            return go(x.inner, y.inner, px + ("[]",), py + ("[]",), inv)
        if kx == TK.STR and ky == TK.STR:
            pairs.append((px + ("[]",), py + ("[]",), inv))
            return None
        if kx == TK.ARRAY and ky == TK.ARRAY:
            if x.name != y.name:
                return f"{x} and {y} have different lengths"
            return go(x.inner, y.inner, px + ("[]",), py + ("[]",), inv)
        if kx in (TK.STRING,) and ky == TK.STRING:
            pairs.append((px + ("[]",), py + ("[]",), inv))
            return None
        if kx == TK.REF and x.inner.kind == TK.STR and ky == TK.STRING:
            notes.append(f".to_string(): {x} → {y}")
            pairs.append((px + ("&", "[]"), py + ("[]",), inv))
            return None
        if kx == TK.STRING and ky == TK.REF and y.inner.kind == TK.STR:
            notes.append(f"borrow as &str: {x} → {y}")
            pairs.append((px + ("[]",), py + ("&", "[]"), inv))
            return None
        if kx == TK.ARRAY and ky == TK.REF and y.inner.kind not in (TK.ARRAY, TK.SLICE):
            # a C array where a pointer to one value is expected: it decays to its first element
            notes.append(f"its first element (&{'mut ' if y.mut else ''}x[0]): {x} → {y}")
            return go(x.inner, y.inner, px + ("[]",), py + ("&",), inv or y.mut)
        if ky == TK.REF and kx in (TK.NAMED, TK.VEC, TK.ARRAY, TK.STRING, TK.BOX, TK.RC, TK.TUPLE):
            # a value passed where a reference is expected: `&x` / `&mut x`
            notes.append(f"borrow (&{'mut ' if y.mut else ''}x): {x} → {y}")
            return go(x, y.inner, px, py + ("&",), inv or y.mut)
        if kx == TK.FN and ky == TK.FN:
            # Rust fn pointer types do not convert: the same parameters and result (lifetimes aside)
            return None if str(x) == str(y) else f"{x} and {y} are different function types"
        if kx == TK.NAMED and ky == TK.NAMED:
            return None if x.name == y.name else f"{x} and {y} are different types"
        if kx == TK.TUPLE and ky == TK.TUPLE and len(x.items) == len(y.items):
            return None if str(x) == str(y) else f"{x} and {y} are different types"
        if kx == ky and kx in (TK.UNIT,):
            return None
        if kx == TK.OTHER and ky == TK.OTHER and x.name.replace(" ", "") == y.name.replace(" ", ""):
            return None
        return f"{x} and {y} are incompatible"

    def deref(x: T, y: T, px: tuple, py: tuple, inv: bool) -> str | None:
        """Below a reference: the implicit deref coercions (`&Vec<T>` → `&[T]`, `&String` → `&str`,
        `&Box<T>` → `&T`, `&[T; N]` → `&[T]`) and `&str` → `&[u8]` (`.as_bytes()`)."""
        if x.kind in (TK.VEC, TK.ARRAY) and y.kind == TK.SLICE:
            return go(x.inner, y.inner, px + ("[]",), py + ("[]",), inv)
        if x.kind in (TK.SLICE, TK.VEC) and y.kind == TK.ARRAY:
            notes.append(f"try_into(): a slice as {y} (the length is checked at run time)")
            return go(x.inner, y.inner, px + ("[]",), py + ("[]",), inv)
        if x.kind == TK.STRING and y.kind == TK.STR:
            pairs.append((px + ("[]",), py + ("[]",), inv))
            return None
        if x.kind == TK.STR and y.kind == TK.SLICE and y.inner.kind == TK.SCALAR:
            notes.append(f".as_bytes(): &str → &{y}")
            pairs.append((px + ("[]",), py + ("[]",), inv))
            return None
        if x.kind == TK.BOX and y.kind != TK.BOX:
            return deref(x.inner, y, px + ("box",), py, inv)
        if x.kind == TK.STR and y.kind == TK.STR:
            pairs.append((px + ("[]",), py + ("[]",), inv))
            return None
        return go(x, y, px, py, inv)

    reason = go(a, b, (), (), False)
    return Compat(reason, pairs if reason is None else [], notes)


def leaf_label(path: tuple) -> str:
    """Words for a position in a type: () the value, ("&", "[]") its elements, ("&",) its
    referent, ("?", "box") its boxed value."""
    words = []
    for i, step in enumerate(path):
        if step == "[]":
            words.append("elements")
        elif step in ("&", "box", "ptr") and (i + 1 == len(path) or path[i + 1] not in ("[]",)):
            words.append({"&": "referent", "box": "boxed value", "ptr": "pointee"}[step])
    return " of the ".join(reversed(words)) if words else "value"
