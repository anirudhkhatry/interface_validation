"""C→Rust wording of reports and prompts: Rust signatures and rustc stubs, the propose prompt and
the relation grammar shown to the LLM, the Null conflict and C char byte notes, and the families of
Rust representations (text, bytes, sequences) used to group a value's slots."""
from __future__ import annotations

import json
import os
import re
import subprocess
import tempfile

from ...types import CVoid
from ..constraints import SK, Slot
from ..core import register
from ..ir import LFunction
from ..report import _tags, _ty, describe
from .rtypes import TK, parse_rtype
from ..constraints import Proposal


def _byte_reinterpretation(ta, tb, wit) -> str | None:
    """C char data held as a Rust byte of the other signedness (`u8` for a C `char` byte -1 is 255),
    then passed on as a wider integer: the value changes; the type does not fail to hold it."""
    try:
        a, b = ta.tgt[0][1].text, tb.tgt[0][1].text
        csrc = ta.src[0][1]
    except (AttributeError, IndexError):
        return None
    if a not in ("u8", "i8") or b in ("u8", "i8") or getattr(csrc, "bits", 0) != 8 or len(wit) != 1:
        return None
    v = next(iter(wit.values()))
    if not isinstance(v, int) or not ((a == "u8" and -128 <= v < 0) or (a == "i8" and 128 <= v < 256)):
        return None
    byte = v + 256 if a == "u8" else v - 256
    return (f"the C char {v} is the byte {byte} as {a}, so {b} receives {byte} where C passes {v}: "
            f"the value changes (keep C's value with `x as {'i8' if a == 'u8' else 'u8'} as {b}`, or make "
            f"{b} hold the byte).")


def rust_signature(f: str, lf: LFunction, pr: Proposal) -> str:
    if pr.positional[f]:
        ps = []
        shown = set()
        for n in pr.param_order[f]:
            if n in pr.absorbed.get(f, {}) or n in pr.size_of.get(f, {}):
                continue                 # the length of a slice parameter, or size_of::<T>(): no Rust parameter
            if n in pr.groups.get(f, {}):
                gname, gtype = pr.groups[f][n]
                if gname not in shown:
                    shown.add(gname)
                    ps.append(f"{_ident(gname)}: {gtype}")
                continue
            t = pr.types[Slot(f, SK.PARAM, n)]
            ps.append(f"{_ident(n)}: {_rust_type(t)}")
        params = ", ".join(ps)
    else:
        t = pr.types[Slot(f, SK.SIG)]
        params = ", ".join(f"{_ident(n)}: {c.text}" for n, c in t.tgt)
    ret = ""
    out = pr.types.get(Slot(f, SK.RET))
    if out is not None and not isinstance(lf.ret, CVoid) and out.tgt_text != "()":
        ret = f" -> {_rust_type(out)}"
    # the named lifetimes the types use are parameters of the fn (`fn f<'a>(x: &'a T) -> &'a U`)
    lts = sorted(set(re.findall(r"'([A-Za-z_]\w*)\b(?!')", params + ret)) - {"static", "_"})
    # and so are its type parameters ("generics": ["T"]: `fn f<'a, T>(..)`)
    tps = list(pr.generics.get(f, ()))
    gen = f"<{', '.join([chr(39) + l for l in lts] + tps)}>" if lts or tps else ""
    return f"fn {_ident(f)}{gen}({params}){ret}"


_KEYWORDS = {"as", "break", "const", "continue", "crate", "else", "enum", "extern", "false", "fn", "for",
             "if", "impl", "in", "let", "loop", "match", "mod", "move", "mut", "pub", "ref", "return",
             "self", "Self", "static", "struct", "super", "trait", "true", "type", "unsafe", "use", "where",
             "while", "async", "await", "dyn", "abstract", "become", "box", "do", "final", "macro",
             "override", "priv", "typeof", "unsized", "virtual", "yield", "try"}


def _ident(n: str) -> str:
    """A C name as a Rust identifier (`in` -> `r#in`; `self`, `Self`, `super`, `crate` cannot be raw
    identifiers: `self_`)."""
    if n in ("self", "Self", "super", "crate"):
        return n + "_"
    return f"r#{n}" if n in _KEYWORDS else n


def _rust_type(t) -> str:
    if len(t.tgt) == 1:
        return t.tgt[0][1].text
    return "(" + ", ".join(c.text for _, c in t.tgt) + ")"


def rustc_stubs(sigs: list, extra: str = "") -> list:
    """Compile `sig { unimplemented!() }` stubs with rustc; [error message] (empty: they compile)."""
    src = "#![allow(unused, non_snake_case)]\n" + extra + "\n" + \
          "\n".join(f"pub {s} {{ unimplemented!() }}" for s in sigs) + "\n"
    with tempfile.TemporaryDirectory() as d:
        path = os.path.join(d, "lib.rs")
        open(path, "w").write(src)
        r = subprocess.run(["rustc", "--edition", "2021", "--crate-type", "lib", "--emit=metadata",
                            "-o", os.path.join(d, "lib.rmeta"), "--error-format=json", path],
                           capture_output=True, text=True)
    errs = []
    for line in r.stderr.splitlines():
        try:
            m = json.loads(line)
        except json.JSONDecodeError:
            continue
        if m.get("level") == "error":
            errs.append(m.get("message", ""))
    return errs


PROPOSE_RULES = """Propose a migration type for every slot below: each function's parameters and
result, each listed local, and the fields of the C structs the functions use. A type is a Rust type
related to the C value by identity: integers ("i32", "usize", ...), "bool", "char", references and
owning pointers to the C value's pointee ("&T", "&mut T", "Box<T>", "Rc<RefCell<T>>"), slices / vectors / arrays of
its elements ("&[u8]", "&mut [i32]", "Vec<T>", "[u8; 16]"), strings ("&str", "String"), "Option<...>"
for a pointer that may be NULL, and Rust structs you map C structs to. The target is safe Rust: raw
pointers ("*const T", "*mut T", "NonNull<T>"), "c_void" and libc types ("libc::FILE") make a proposal
invalid; a struct that borrows declares its lifetime ("Reader<'a>" with "data": "&'a [u8]"), and a
borrowed result names the parameter it borrows from when there are several ("fn f<'a>(a: &'a [u8],
b: &[u8]) -> &'a [u8]"). Any other relation:
{"type": ..., "relation": ...} (C-like predicate; an unnamed target is written with a prime:
"flag' == (flag != 0)"; named components: "(x: i32, y: i32)" with "p.x == x && p.y == y").
A C length parameter that becomes the length of a slice parameter has no Rust parameter of its
own: {"len_of": "<that parameter>"}. Several C parameters that form one Rust sequence are a group
whose relation says where the elements are: "(data, length, capacity)": {"type": "&mut Vec<u8>",
"name": "v", "relation": "v' == (*data)[0..*length] && cap(v') == *capacity"}. A function whose
Rust parameters cannot be matched one per C parameter in any of these ways uses "signature" instead
of "params" (one type over the whole parameter tuple, scalars only: never a (pointer, length) pair)
and types its relevant C parameters under "locals". Map each C struct once:
  "structs": {"node": {"rust": "Node", "fields": {"key": "i32", "next": "Option<Box<Node>>"}}}
C code that is generic through `void *` (a sort, a queue, an allocator) can be generic in Rust: a
function lists its type parameters, "generics": ["T"], and uses T in its types ("&mut [T]",
"fn(&T, &T) -> i32"); a struct declares them in its name ("rust": "Queue<'a, T>", "data": "&'a mut [T]").
Each call instantiates T from the arguments' types. A C element size beside a `void *` (`size_t width`,
used as `base + i * width`) has no Rust parameter: {"size_of": "T"} (as a struct field too).
Answer with one JSON object:
  {"structs": {...}, "functions": {"f": {"params": {"p": "T", "n": {"len_of": "p"}}, "ret": "T",
                                          "locals": {"x": "T"}}}}"""


def propose_prompt(funcs: dict, source: str, skipped: dict | None = None) -> str:
    out = ["# C source", source.strip(), "", "# Slots to type"]
    for f, lf in funcs.items():
        params = ", ".join(f"{n}: {t}" for n, t in lf.params)
        out.append(f"{f}({params}) -> {lf.ret}{_tags(lf)}")
        if lf.relevant:
            out.append("  locals: " + ", ".join(f"{n}: {lf.ctypes[n]}" for n in sorted(lf.relevant)))
    from ..ir import Load, Store
    used = {}
    for lf in funcs.values():
        for st in lf.walk():
            if isinstance(st, (Load, Store)) and st.step in ("->", "."):
                used.setdefault(st.ctag, set()).add(st.field)
    structs = getattr(funcs, "structs", {})
    if used:
        out += ["", "# C structs whose fields the functions use (fields to type marked *)"]
        for tag in sorted(used):
            st = structs.get(tag)
            if st is None:
                continue
            fields = ", ".join(f"{'*' if n in used[tag] else ''}{n}: {t}" for n, t in st.fields)
            out.append(f"struct {tag} {{ {fields} }}")
    if any(lf.public or not lf.has_body for lf in funcs.values()):
        out += ["", "[public]: declared in a project header, called from outside the project; "
                "[declared only]: no body here, but calls to it are checked against its signature."]
    out += ["", PROPOSE_RULES]
    if skipped:
        out = [f"// header left out ({why}): {h}" for h, why in skipped.items()] + out
    return "\n".join(out)


RELATION_GRAMMAR = """Relation syntax (a relation is only needed where the Rust value is NOT the C value itself;
for identity, give just the type, e.g. "&mut Blake2bParam" for a `blake2b_param *`):

  relation ::= atom | relation && relation | relation || relation | !relation
             | relation => relation | relation <=> relation | (relation) | true | false
  atom     ::= term op term                    op: == != < <= > >=
             | none(x') | is_some(x') | is_ok(x') | is_err(x')
             | x' == a[lo..hi]                 the Rust sequence x' is the C memory a[lo], ..., a[hi-1]
  term     ::= C value | Rust value | term (+ - * / %) term | -term | (cond ? term : term)
             | (C integer type) term           C's conversion: "(unsigned char) ch", "(uint32_t) x"
             | p - q                           pointers into one array: the elements between them
  C value  ::= a C variable of this function | p->f | s.f | a[k] | NULL | integer | enum constant / macro
             | &a[k] | p + k                   a pointer to element k
  Rust value ::= x' (the Rust value of slot x; ret' or result' for the result)
             | some(x') | ok(x') | err(x') | len(x') | cap(x') | x'.f | Enum::Variant
  sugar:   x' == None,  x' == Some(e),  x' == Ok(e),  x' == Err(e),
           x' == (c ? None : Some(e))  (constructors only on the right of x' ==)

A pointer into an array represented in Rust by an index: "top' == top - pool" (top' is a usize: the
offset of top in pool; `*(top - 1)` is then the element top' - 1 of pool's Rust sequence). `top - pool`
is defined only while top points into pool, so the struct also states that as an invariant, with the
bounds the C keeps: "invariant": "top - pool >= 0 && top - pool <= cap".

Not in the syntax: function calls (sizeof, bytes(..)), `*p` on the Rust side, casts to non-integer
types other than pointers. Examples:
  "flag' == (flag != 0)"
  "ret' == (ret == -1 ? None : Some(ret))"
  "(none(p') <=> p == NULL)"
  "(a, n)": {"type": "&[i32]", "name": "v", "relation": "v' == a[0..n]"}"""


def _relation_syntax_error(errors: list) -> bool:
    return any(k in e for e in errors for k in ("cannot parse relation", "not in the relation syntax",
                                                  "unsupported construct in relation", "unsupported term"))


def _family(t) -> str | None:
    """What a value of Rust type t holds, references / Box / Rc / RefCell / Option stripped: "text"
    (str, String), "bytes" ([u8], Vec<u8>, [u8; N]), "sequence of E", or the type itself."""
    if t is None:
        return None
    tr = parse_rtype(_ty(t))
    while tr.kind in (TK.REF, TK.BOX, TK.OPT, TK.RC, TK.CELL) and tr.inner is not None:
        tr = tr.inner
    if tr.kind in (TK.STR, TK.STRING):
        return "text"
    if tr.kind in (TK.SLICE, TK.VEC, TK.ARRAY):
        return "bytes" if str(tr.inner) in ("u8", "i8") else f"sequence of {tr.inner}"
    return str(tr) if tr.kind not in (TK.OTHER, TK.UNIT) else None


def _explain(c, pr, gen):
    """The explanation of a Null conflict (the other rules are explained by mtypes.report)."""
    if c.rule == "Null":
        return (f"In {c.func}, `{c.text}` is inconsistent: it stores or passes NULL, but "
                f"{describe(c.rhs, pr, gen)}, which cannot be NULL (use an Option).")
    return None


def _relation_help(errors: list):
    return RELATION_GRAMMAR if _relation_syntax_error(errors) else None


def _representation_hint(families: set):
    if {"text", "bytes"} <= families:
        return ("    (a C char* the code writes into, indexes or advances is bytes: &mut [u8] / Vec<u8>;"
                " one that is only read up to its NUL can be text: &str / String)")
    return None


register(src_name="C", const_rules=("Use", "Mut", "Own", "Lifetime", "Op"), explain=_explain, value_note=_byte_reinterpretation,
         relation_help=_relation_help, family=_family, representation_hint=_representation_hint,
         unsafe_title="Not safe Rust (raw pointers / c_void):", signature=rust_signature, compile_stubs=rustc_stubs,
         conversions_title="Conversions the Rust code needs (the types agree up to these):",
         stubs_label="rustc stubs", stubs_key="rustc")
