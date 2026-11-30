"""Steps 2, 5, 6 as text: the propose prompt, the repair feedback built from the unsat cores, and
the hand-over (Rust signatures, soft obligations, unchecked calls, opaque statements)."""
from __future__ import annotations

import json
import os
import re
import subprocess
import tempfile

from ..types import CVoid
from .lower import LFunction, render
from .core import TK, parse_rtype
from .rules import SK, Addr, Constraint, Derived, LitRef, NullRef, Proj, Proposal, Slot
from .smt import CheckResult, type_of


def _ty(t) -> str:
    return t.tgt_text if t.identity else str(t)


def describe(r, pr: Proposal, gen) -> str:
    t = type_of(r, pr, gen)
    if isinstance(r, LitRef):
        return f"the literal {r.value}"
    if isinstance(r, NullRef):
        return "NULL"
    if isinstance(r, Proj):
        return f"the {r.what} are {_ty(t)}" if r.what.startswith("elements") else f"the {r.what} is {_a(_ty(t))}"
    if isinstance(r, Addr):
        return f"&({_short(r.inner)}) is {_ty(t)}"
    if isinstance(r, Slot) and r.kind == SK.FIELD:
        rust = pr.struct_rust.get(r.func, r.func)
        return f"field {rust}.{r.name} is {_a(_ty(t))}"
    if isinstance(r, Slot):
        if r.kind == SK.PARAM:
            return f"{r.name} is {_a(_ty(t))}"
        if r.kind == SK.RET:
            return f"{r.func}'s result is {_a(_ty(t))}"
        if r.kind == SK.SIG:
            return f"{r.func}'s parameters are {_ty(t)}"
        return f"{r.name} is {_a(_ty(t))}"
    if isinstance(r, Derived):
        return f"`{r.text}` is {_a(_ty(t))}"
    return str(r)


def _short(r) -> str:
    if isinstance(r, Slot):
        return r.name or r.func
    if isinstance(r, Derived):
        return r.text
    if isinstance(r, Proj):
        return r.what
    return "?"


def _a(s: str) -> str:
    if s.startswith(("⟨", "(", "&")):
        return s
    vowel = s[:1] in "aeio" or (s[:1] in "fhlmnrsx" and s[1:2].isdigit())
    return ("an " if vowel else "a ") + s     # "a usize", "an i32", "an f32"


def label(r, pr: Proposal, callee: bool = True) -> str:
    """The note's notation: π1(τin(next)) for a positional parameter seen from a call, Γ(i)
    inside its own function."""
    if isinstance(r, Slot) and r.kind == SK.PARAM and not callee:
        return f"Γ({r.name}) in {r.func}"
    if isinstance(r, Slot) and r.kind == SK.PARAM:
        return f"π{pr.param_order[r.func].index(r.name) + 1}(τin({r.func}))"
    if isinstance(r, Slot) and r.kind == SK.LOCAL:
        return f"Γ({r.name}) in {r.func}"
    if isinstance(r, Slot) and r.kind == SK.FIELD:
        return f"Γ({pr.struct_rust.get(r.func, r.func)}.{r.name})"
    return r.label


def _param_desc(r: Slot, pr: Proposal, gen) -> str:
    t = type_of(r, pr, gen)
    return f"{r.func}'s parameter {r.name} is {_a(_ty(t))}"


def explain(c: Constraint, pr: Proposal, gen, wit) -> str:
    if c.rule in ("Use", "Mut", "Own", "Lifetime", "Op"):
        return f"In {c.func}, `{c.text}` is inconsistent: {c.why}."
    if c.rule == "Null":
        return (f"In {c.func}, `{c.text}` is inconsistent: it stores or passes NULL, but "
                f"{describe(c.rhs, pr, gen)}, which cannot be NULL (use an Option).")
    lhs = describe(c.lhs, pr, gen)
    ta, tb = type_of(c.lhs, pr, gen), type_of(c.rhs, pr, gen)
    if c.rule == "Call" and isinstance(c.rhs, Slot) and c.rhs.kind == SK.PARAM:
        msg = f"In {c.func}, the call `{c.text}` is inconsistent: {lhs}, but {_param_desc(c.rhs, pr, gen)}."
    elif c.rule == "Return":
        msg = f"In {c.func}, `{c.text}` is inconsistent: {lhs}, but {describe(c.rhs, pr, gen)}."
    else:
        msg = f"In {c.func}, `{c.text}` is inconsistent: {lhs}, but {describe(c.rhs, pr, gen)}."
    if isinstance(wit, dict) and "value" in wit and isinstance(c.lhs, LitRef):
        msg += f" The literal {wit['value']} is outside it."
    elif isinstance(wit, dict) and wit:
        who = {k: (f"`{c.lhs.text}`" if isinstance(c.lhs, Derived) and k.startswith("_t") else
                   f"the result of {c.lhs.func}" if k == SK.RET and isinstance(c.lhs, Slot) else k)
               for k in wit}
        cx = ", ".join(f"{who[k]} = {v}" for k, v in wit.items())
        byte = _byte_reinterpretation(ta, tb, wit)
        if byte:
            msg += f" For instance {cx}: {byte}"
        else:
            msg += (f" For instance {cx}: the C type allows it and {_ty(ta)} holds it, "
                    f"but {_ty(tb)} does not.")
    elif isinstance(wit, str):
        msg += f" ({wit})"
    return msg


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


def _fact_labels(core, pr: Proposal) -> list:
    pinned = getattr(core, "pinned", [])
    return [label(r, pr, any(_root(c.rhs) == r and c.rule == "Call" for c in core.constraints))
            + (" (pinned)" if r in pinned else "") for r in core.facts]


def _root(r):
    from .rules import root_of
    return root_of(r)


def _place(func, line, source=None) -> str:
    """`func (file.c:12)` — the line in its own file (the checked text concatenates headers and
    sources, so its line numbers are not the file's); `func:line` without a source."""
    if source is not None and getattr(source, "origins", None) and 0 < line <= len(source.origins):
        from .refine import source_loc
        return f"{func} ({source_loc(source, line)})"
    return f"{func}:{line}"


def core_text(core, pr: Proposal, gen, source=None) -> str:
    lines = ["{ " + ", ".join([c.label for c in core.constraints] +
                              [f"{l} = {_ty(type_of(r, pr, gen))}"
                               for l, r in zip(_fact_labels(core, pr), core.facts)]) + " }"]
    for c in core.constraints:
        rel = (_const_rel(c, pr) if c.rule in ("Use", "Mut", "Own", "Lifetime", "Op")
               else f"{_side(c.lhs, pr)} <: {_side(c.rhs, pr)}")
        lines.append(f"  {c.label} [{c.rule}] {_place(c.func, c.line, source)}  {c.stmt}   ({rel})")
        lines.append("  " + explain(c, pr, gen, core.witnesses.get(c.label)))
    return "\n".join(lines)


def _const_rel(c: Constraint, pr: Proposal) -> str:
    """`mut(Γ(p))`; an Op names every operand type: `op(Γ(sum), Γ(steps))`."""
    refs = (c.lhs, c.rhs) + tuple(c.more) if c.rule == "Op" else (c.lhs,)
    return f"{c.rule.lower()}({', '.join(_side(r, pr) for r in refs if r is not None)})"


def _side(r, pr: Proposal | None = None) -> str:
    if isinstance(r, Proj):
        return f"{r.what.split(' of ')[0]}({_side(r.root, pr)})"
    if isinstance(r, Addr):
        return f"&{_side(r.inner, pr)}"
    if isinstance(r, NullRef):
        return "NULL"
    if isinstance(r, Slot) and r.kind == SK.FIELD:
        return f"Γ({pr.struct_rust.get(r.func, r.func) if pr else r.func}.{r.name})"
    if isinstance(r, Slot) and r.kind == SK.PARAM and pr is not None:
        return label(r, pr)
    if isinstance(r, Slot):
        return {SK.PARAM: f"Γ({r.name})", SK.RET: f"τout({r.func})", SK.SIG: f"τin({r.func})",
                SK.LOCAL: f"Γ({r.name})"}[r.kind]
    if isinstance(r, Derived):
        return f"Γ({r.name})"
    if isinstance(r, LitRef):
        return str(r.value)
    return "?"


# ------------------------------------------------------------------ signatures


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


# ------------------------------------------------------------------ prompts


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


def _tags(lf: LFunction) -> str:
    tags = (["public"] if lf.public else []) + ([] if lf.has_body else ["declared only"])
    return "  [" + ", ".join(tags) + "]" if tags else ""


def propose_prompt(funcs: dict, source: str, skipped: dict | None = None) -> str:
    out = ["# C source", source.strip(), "", "# Slots to type"]
    for f, lf in funcs.items():
        params = ", ".join(f"{n}: {t}" for n, t in lf.params)
        out.append(f"{f}({params}) -> {lf.ret}{_tags(lf)}")
        if lf.relevant:
            out.append("  locals: " + ", ".join(f"{n}: {lf.ctypes[n]}" for n in sorted(lf.relevant)))
    from .lower import Load, Store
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


def invalid_prompt(pr: Proposal, proposal_doc: dict) -> str:
    """The repair feedback for an invalid proposal: its errors (with the relation grammar when a
    relation does not parse) and the previous proposal."""
    out = ["Your proposal is invalid; fix each of these errors:"] + [f"  - {e}" for e in pr.errors]
    if _relation_syntax_error(pr.errors):
        out += ["", RELATION_GRAMMAR]
    out += ["", "Previous proposal:", json.dumps(proposal_doc, indent=2), "",
            "Answer with the full corrected proposal (same JSON format)."]
    return "\n".join(out)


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


def _flow_end(r):
    """The slot a flow connects: the value itself or its Some value (not its elements or referent,
    which are a different value)."""
    if isinstance(r, (Slot, Derived)):
        return r
    if isinstance(r, Proj) and isinstance(r.root, (Slot, Derived)) and all(s == "?" for s in r.path):
        return r.root
    return None


def flow_components(gen) -> dict:
    """Slot | Derived -> component id: the slots that hold one C value, connected by the hard
    copies, calls and returns of the program."""
    parent: dict = {}

    def find(x):
        parent.setdefault(x, x)
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x
    for c in gen.hard:
        if c.rule in ("Copy", "Call", "Call'", "Return"):
            a, b = _flow_end(c.lhs), _flow_end(c.rhs)
            if a is not None and b is not None:
                parent[find(a)] = find(b)
    return {x: find(x) for x in parent}


def slot_name(r: Slot, pr: Proposal) -> str:
    if r.kind == SK.FIELD:
        return f"field {pr.struct_rust.get(r.func, r.func)}.{r.name}"
    if r.kind == SK.RET:
        return f"{r.func}'s result"
    if r.kind == SK.SIG:
        return f"{r.func}'s parameters"
    return f"{r.name} in {r.func}"


def representation_groups(res: CheckResult, pr: Proposal, gen, comp: dict | None = None) -> list:
    """The values the conflicts reach whose slots give them different representations: [{family:
    [Slot]}]. Changing one slot of such a value moves the conflict to the next pinned one; the
    repair has to choose one representation for all of them."""
    comp = flow_components(gen) if comp is None else comp
    members: dict = {}
    for x, k in comp.items():
        if isinstance(x, Slot):
            members.setdefault(k, []).append(x)
    groups, seen = [], set()
    for core in res.cores:
        starts = [f for f in core.facts if isinstance(f, (Slot, Derived))] + \
                 [e for c in core.constraints for e in (_flow_end(c.lhs), _flow_end(c.rhs)) if e is not None]
        for s0 in starts:
            k = comp.get(s0)
            if k is None or k in seen:
                continue
            seen.add(k)
            fam: dict = {}
            for m in sorted(members.get(k, []), key=lambda s: (s.func, s.kind, s.name)):
                f = _family(type_of(m, pr, gen))
                if f is not None:
                    fam.setdefault(f, []).append(m)
            if len(fam) >= 2:
                groups.append(fam)
    return groups


def representation_text(groups: list, pr: Proposal, gen, limit: int = 6) -> list:
    if not groups:
        return []
    out = ["Representation choices: each value below flows between these slots (assignments, calls,",
           "returns), but the slots give it different representations. Choose one representation for",
           "all of its slots; changing one slot at a time only moves the conflict to the next one."]
    for i, fam in enumerate(groups, 1):
        out.append(f"  Value {i}:")
        for f, ms in sorted(fam.items(), key=lambda x: -len(x[1])):
            shown = ", ".join(f"{slot_name(m, pr)} ({_ty(type_of(m, pr, gen))})" for m in ms[:limit])
            more = f", and {len(ms) - limit} more" if len(ms) > limit else ""
            out.append(f"    {f}: {shown}{more}")
        if {"text", "bytes"} <= set(fam):
            out.append("    (a C char* the code writes into, indexes or advances is bytes: &mut [u8] / Vec<u8>;"
                       " one that is only read up to its NUL can be text: &str / String)")
    return out


def repair_prompt(res: CheckResult, pr: Proposal, gen, proposal_doc: dict) -> str:
    out = ["Your proposal is inconsistent. Each conflict names the constraints and the proposed",
           "types that cannot hold together; change at least one proposed type in each.", ""]
    seen = []
    for core in res.cores:
        msgs = [explain(c, pr, gen, core.witnesses.get(c.label)) for c in core.constraints]
        if msgs in seen:
            continue
        seen.append(msgs)
        out.append(f"Conflict {len(seen)}:")
        out += ["  " + m for m in msgs]
    rep = representation_text(representation_groups(res, pr, gen), pr, gen)
    if rep:
        out += [""] + rep
    rf = getattr(res, "refine", None)
    if rf is not None and rf.conflicts:
        out.append("")
        out.append("Representation relations that do not hold (each with a C state that shows it):")
        for c in rf.conflicts:
            cx = "; ".join(f"{k}: {v}" for k, v in c.counterexample.items())
            out.append(f"  {c.message}" + (f" ({cx})" if cx else ""))
    if rf is not None and _relation_syntax_error(rf.unsupported):
        out += ["", RELATION_GRAMMAR]
    out += ["", "Previous proposal:", json.dumps(proposal_doc, indent=2), "",
            "Answer with the full corrected proposal (same JSON format)."]
    return "\n".join(out)


def minimal_slots(res: CheckResult) -> tuple[list, list]:
    """The fewest proposed slots that meet every core (a minimum hitting set, z3 Optimize), and the
    cores with no slot that may change (every slot fact pinned): those must still be reported."""
    import z3
    sets, stuck = [], []
    for core in res.cores:
        free = {f for f in core.facts if isinstance(f, Slot) and f not in core.pinned}
        (sets.append(free) if free else stuck.append(core))
    universe = sorted(set().union(*sets), key=lambda r: (r.func, r.kind, r.name)) if sets else []
    if not universe:                    # every core is among pinned types only
        return [], stuck
    x = {r: z3.Bool(f"s{i}") for i, r in enumerate(universe)}
    opt = z3.Optimize()
    for st in sets:
        opt.add(z3.Or([x[r] for r in st]))
    opt.minimize(z3.Sum([z3.If(v, 1, 0) for v in x.values()]))
    chosen = []
    if universe and opt.check() == z3.sat:
        m = opt.model()
        chosen = [r for r in universe if z3.is_true(m.eval(x[r], model_completion=True))]
    return chosen, stuck


def minset_prompt(res: CheckResult, pr: Proposal, gen, proposal_doc: dict) -> str:
    """repair_prompt with the conflicts replaced by the smallest set of slots whose change can meet
    every core, each with one conflict it is part of (the smallest such core) as the reason."""
    chosen, stuck = minimal_slots(res)
    out = [f"Your proposal is inconsistent: the checker found {len(res.cores)} conflict(s). Changing the types of",
           f"the {len(chosen)} slot(s) below is the smallest change that can resolve all of them (each conflict",
           "involves at least one of these slots). Each comes with one conflict it is part of; choose its",
           "new type so that this and the other uses of the slot are consistent.", ""]

    def msgs(core):
        return [explain(c, pr, gen, core.witnesses.get(c.label)) for c in core.constraints]
    for i, r in enumerate(chosen, 1):
        mine = [c for c in res.cores if r in c.facts]
        core = min(mine, key=lambda c: (len(c.facts), len(c.constraints)))
        out.append(f"{i}. {slot_name(r, pr)}, now {_ty(type_of(r, pr, gen))}")
        out.append(f"   in {len(mine)} conflict(s); for example:")
        out += ["     " + m for m in msgs(core)]
    if stuck:
        out += ["", "Conflicts among fixed (pinned) types only, to resolve by changing the other side:"]
        out += ["  " + m for core in stuck for m in msgs(core)]
    rep = representation_text(representation_groups(res, pr, gen), pr, gen)
    if rep:
        out += [""] + rep
    out += ["", "Previous proposal:", json.dumps(proposal_doc, indent=2), "",
            "Answer with the full corrected proposal (same JSON format)."]
    return "\n".join(out)


# ------------------------------------------------------------------ full report


def report(funcs: dict, pr: Proposal, gen, res: CheckResult, rustc: bool = False, source=None) -> tuple[str, dict]:
    """The human-readable report and its JSON form."""
    out, js = [], {"status": res.status, "public": [f for f, lf in funcs.items() if lf.public],
                   "declared_only": [f for f, lf in funcs.items() if not lf.has_body]}
    if pr.errors:
        out.append("INVALID proposal:")
        out += [f"  - {e}" for e in pr.errors]
        js["errors"] = pr.errors
    for w in pr.warnings:
        out.append(f"warning: {w}")
    if pr.unsafe:
        out.append("Not safe Rust (raw pointers / c_void):")
        out += [f"  - {u}" for u in pr.unsafe]
    js["unsafe"] = pr.unsafe
    js["warnings"] = pr.warnings
    if res.status == "invalid":
        return "\n".join(["Result: INVALID"] + out), js
    violated = sum(not x.ok for x in res.soft)
    head = [f"Result: {res.status.upper()}" + (f" ({len(res.cores)} conflicts)" if res.cores else "")
            + (f", {violated} soft violations" if violated else "")]
    out = head + out
    js["cores"] = []
    seen_msgs: dict = {}
    for i, core in enumerate(res.cores, 1):
        key = tuple(explain(c, pr, gen, core.witnesses.get(c.label)) for c in core.constraints)
        if key in seen_msgs:                      # the same conflict at another statement
            seen_msgs[key] += 1
        else:
            seen_msgs[key] = 1
            out.append(f"Core {i}: " + core_text(core, pr, gen, source))
        js["cores"].append({"constraints": [c.label for c in core.constraints],
                            "facts": _fact_labels(core, pr),
                            "messages": [explain(c, pr, gen, core.witnesses.get(c.label)) for c in core.constraints]})
    rf = getattr(res, "refine", None)
    if rf is not None:
        out.append(f"Refinement relations ({len(rf.relations)}): {len(rf.conflicts)} conflicts"
                   + (f", {len(rf.unsupported)} unsupported" if rf.unsupported else ""))
        for c in rf.conflicts:
            out.append(f"  {c.label} [{c.vc}] {c.loc or c.function}: {c.message}")
            for k, v in c.counterexample.items():
                out.append(f"      {k}: {v}")
        for u in rf.unsupported:
            out.append(f"  unsupported: {u}")
        for n in rf.notes:
            out.append(f"  note: {n}")
        out.append("  Limitations of the relation check: " + "; ".join(rf.limitations))
        js["refinement"] = rf.to_json()
    repeats = sum(n - 1 for n in seen_msgs.values())
    if repeats:
        out.append(f"({repeats} more conflicts repeat a message above)")
    shown = [x for x in res.soft if not x.ok or x.why]
    out.append(f"Soft constraints ({len(res.soft)}; {sum(not x.ok for x in res.soft)} violated, "
               f"{sum(x.ok and bool(x.why) for x in res.soft)} notes, the rest hold):")
    js["soft"] = []
    for x in res.soft:
        c = x.constraint
        js["soft"].append({"label": c.label, "func": c.func, "stmt": c.stmt, "ok": x.ok, "why": x.why})
    for x in shown:
        c = x.constraint
        mark = "VIOLATED" if not x.ok else "note"
        out.append(f"  {c.label:4} {mark:8} {_place(c.func, c.line, source)} `{c.text}`  — {x.why}")
    if res.conversions:
        out.append("Conversions the Rust code needs (the types agree up to these):")
        seen_c = set()
        for c, n in res.conversions:
            if (c.func, c.line, n) not in seen_c:
                seen_c.add((c.func, c.line, n))
                out.append(f"  {_place(c.func, c.line, source)} `{c.text}`: {n}")
    if gen.unchecked:
        out.append("Unchecked calls:")
        out += [f"  {u.func}:{u.line} `{u.text}`: {u.why}" for u in gen.unchecked]
    js["unchecked"] = [vars(u) for u in gen.unchecked]
    if gen.opaque:
        out.append("Statements the types cannot see:")
        out += [f"  {f}:{s.line} {s.reason}: `{s.text}`" for f, s in gen.opaque]
    js["opaque"] = [{"func": f, "line": s.line, "reason": s.reason, "text": s.text} for f, s in gen.opaque]
    out.append(f"Hard constraints ({len(gen.hard)}):")
    for c in gen.hard:
        rel = (_const_rel(c, pr) if c.rule in ("Use", "Mut", "Own", "Lifetime", "Op")
               else f"{_side(c.lhs, pr)} <: {_side(c.rhs, pr)}")
        out.append(f"  {c.label:4} {c.rule:7} {c.func}: {c.stmt:24} {rel}")
    if res.status == "accepted":
        names = [f for f in funcs if f in pr.positional]
        sigs = [rust_signature(f, funcs[f], pr) for f in names]
        out.append("Signatures:")
        out += [("  pub " if funcs[f].public else "  ") + s for f, s in zip(names, sigs)]
        js["signatures"] = sigs
        js["obligations"] = [f"{s.constraint.func}:{s.constraint.line} `{s.constraint.text}`: {s.why}"
                             for s in res.soft if not s.ok or (s.constraint.rule in ("Conv", "Note") and s.why)]
        js["obligations"] += [f"{_place(c.func, c.line, source)} `{c.text}`: {n}" for c, n in res.conversions]
        if rustc:
            errs = rustc_stubs(sigs)
            out.append("rustc stubs: " + ("compile" if not errs else "FAIL\n    " + "\n    ".join(errs)))
            js["rustc"] = errs
    return "\n".join(out), js


def lowered_text(funcs: dict) -> str:
    out = []
    for f, lf in funcs.items():
        out.append(f"{f}({', '.join(n for n, _ in lf.params)}){_tags(lf)}   relevant locals: "
                   f"{', '.join(sorted(lf.relevant)) or '-'}")
        out.append(render(lf.body))
    return "\n".join(out)
