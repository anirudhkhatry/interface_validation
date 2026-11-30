"""Migration types for C→Rust (docs/migration_types (1).pdf, stage 1): a type-only check of proposed
C→Rust interfaces. See docs/migration_types_plan.md. The general machinery is in semadapt/mtypes; the
modules here supply C, Rust and their pairing through the hooks of mtypes.core."""
from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from pathlib import Path

from ...cfront import parse_c
from . import pairing, soft, report as _wording   # noqa: F401  (register the C→Rust hooks of mtypes.core)
from ..core import group_members
from .lower import lower_program
from ..constraints import Generated
from .rules import generate, parse_proposal
from ..smt import check
from ..report import report


_INCLUDE = re.compile(r'^\s*#\s*include\s*"([^"]+)"')


@dataclass
class Source:
    """The project's C as one text: its .c files, then its other headers, each project-local
    `#include "x.h"` replaced by that header (once per header; `parse_c` drops include lines, so
    without this a type from the project's own header, `cJSON *`, is unknown). `origins[i]` is the
    file that line i + 1 comes from."""
    text: str = ""
    origins: list = field(default_factory=list)
    files: list = field(default_factory=list)       # every file read, in order
    skipped: dict = field(default_factory=dict)     # header -> why it was left out (parse error)
    dropped: dict = field(default_factory=dict)     # function -> header whose second definition was
                                                    # blanked (the sources' definition is kept)

    def from_header(self, line: int) -> bool:
        return 0 < line <= len(self.origins) and self.origins[line - 1].suffix == ".h"


def _append(src: Source, path: Path, seen: set):
    path = path.resolve()
    if path in seen:
        return
    seen.add(path)              # before expanding: a single-header library includes itself
    src.files.append(path)
    lines = []
    for line in path.read_text(errors="replace").splitlines():
        m = _INCLUDE.match(line)
        if m and (path.parent / m.group(1)).exists():
            _flush(src, lines, path)
            lines = []
            _append(src, path.parent / m.group(1), seen)
            lines.append("")    # the include line itself, blanked (keeps the line count)
        else:
            lines.append(line)
    _flush(src, lines, path)


def _flush(src: Source, lines: list, path: Path):
    if not lines:
        return
    src.text += "\n".join(lines) + "\n"
    src.origins += [path] * len(lines)


def project_files(path: Path) -> tuple[list, list]:
    """(headers, sources) of a project directory: the sources are `migration.json`'s "sources" if
    present, else every *.c in the directory, else every *.c under `c/` (CRUST-bench layout); the
    headers are every *.h next to a source or under `c/`."""
    files = None
    spec = path / "migration.json"
    if spec.exists():
        files = [path / f for f in json.loads(spec.read_text()).get("sources", [])]
    files = files or sorted(path.glob("*.c")) or sorted((path / "c").glob("**/*.c"))
    dirs = {f.parent for f in files if f.suffix == ".c"}
    headers = set()
    for d in dirs:
        headers |= set(d.glob("*.h"))
    if (path / "c").is_dir():
        headers |= set((path / "c").glob("**/*.h"))
    headers -= set(files)
    return sorted(headers), files


def load(path: str | Path, headers: bool = True) -> Source:
    """A .c file (with the headers it includes), or a project directory: its sources (each with
    the headers it includes, in include order), then every other project header, which declares
    globally visible functions. A header is kept only if the whole text still parses; one that
    does not (C++, compiler-specific types, a clash with a hand-made slice) goes to `skipped`."""
    path = Path(path)
    src, seen = Source(), set()
    if path.is_file():
        _append(src, path, seen)
        return src
    hs, files = project_files(path)
    for f in files:
        _append(src, f, seen)
    todo = [h for h in (hs if headers else []) if h.resolve() not in seen]
    try:
        defined = set(parse_c(src.text, lenient=True).functions)
    except Exception:
        defined = set()
    while todo:                     # repeat: a header may need a type from one added after it
        left = []
        for h in todo:
            if h.resolve() in seen:
                continue
            trial, trial_seen = Source(src.text, list(src.origins), list(src.files)), set(seen)
            first_new = len(trial.origins) + 1
            _append(trial, h, trial_seen)
            try:
                prog = parse_c(trial.text, lenient=True)
                # a header added here may repeat functions the sources already define (a slice is
                # a copy of the original header): keep the sources' definition, blank the header's
                again = [f for f in prog.functions.values() if f.name in defined and f.line >= first_new]
                if again:
                    trial.text = _blank_definitions(trial.text, [f.line for f in again])
                    prog = parse_c(trial.text, lenient=True)
            except Exception as e:  # CUnsupported, or a constant-folding error in parse_c
                src.skipped[h] = str(e).splitlines()[0][:200]
                left.append(h)
                continue
            for f in again:
                src.dropped[f.name] = h
            defined |= set(prog.functions)
            src.text, src.origins, src.files, seen = trial.text, trial.origins, trial.files, trial_seen
            src.skipped.pop(h, None)
        if len(left) == len(todo):
            break
        todo = left
    return src


def _blank_definitions(text: str, lines: list) -> str:
    """Blank the function definitions that start on the given (1-based) lines, keeping the line
    count: from the definition's line to its closing brace (strings, characters and comments are
    skipped while matching braces)."""
    out = text.split("\n")
    for start in lines:
        i, depth, opened = start - 1, 0, False
        end = None
        in_block = False
        while i < len(out) and end is None:
            line, j = out[i], 0
            while j < len(line):
                c = line[j]
                if in_block:
                    if line.startswith("*/", j):
                        in_block, j = False, j + 1
                elif line.startswith("//", j):
                    break
                elif line.startswith("/*", j):
                    in_block, j = True, j + 1
                elif c in "\"'":
                    k = j + 1
                    while k < len(line) and line[k] != c:
                        k += 2 if line[k] == "\\" else 1
                    j = k
                elif c == "{":
                    depth, opened = depth + 1, True
                elif c == "}":
                    depth -= 1
                    if opened and depth == 0:
                        end = i
                        break
                j += 1
            i += 1
        for k in range(start - 1, (end if end is not None else start - 1) + 1):
            out[k] = ""
    return "\n".join(out)


def load_source(path: str | Path) -> str:
    return load(path).text


def lower_source(source: str | Source, names: list | None = None) -> dict:
    """Lower every function defined or declared in `source`; with a `Source`, functions declared
    (non-static) in a header are marked public."""
    text = source.text if isinstance(source, Source) else source
    prog = parse_c(text, lenient=True)
    funcs = lower_program(prog, names)
    if isinstance(source, Source):
        for n, lf in funcs.items():
            decls = [d for d in (prog.functions.get(n), prog.prototypes.get(n)) if d is not None]
            lf.public = any(source.from_header(d.line) and not d.static for d in decls)
    return funcs


def _uses_refinements(doc: dict) -> bool:
    """Whether a proposal has representation relations in the relation syntax (relations.py): parameter
    groups, struct relations / invariants, function requires, or slot relations in its syntax."""
    if doc.get("enums"):
        return True
    for st in (doc.get("structs") or {}).values():
        if isinstance(st, dict) and (st.get("relations") or st.get("invariant") or st.get("elements")):
            return True
        for v in ((st.get("fields") or {}).values() if isinstance(st, dict) else ()):
            if isinstance(v, dict) and ("elements" in v or "relation" in v):
                return True
    for e in (doc.get("functions") or {}).values():
        if e.get("requires") or any(group_members(k) is not None for k in (e.get("params") or {})):
            return True
        entries = list((e.get("params") or {}).values()) + list((e.get("locals") or {}).values()) + [e.get("ret")]
        for v in entries:
            if isinstance(v, dict) and ("elements" in v or "relation" in v and
                                        re.search(r"<=>|=>|\b(none|some|is_some|is_ok|is_err|ok|err|len|cap|variant)\(|\?|None|Some|\[", v["relation"])):
                return True
    return False


def _refined_slots(doc: dict, funcs: dict) -> set:
    """Slots whose Option-on-an-integer type is explained by a relation (the type layer must not
    reject them, and their flows are not checked: rules._Rules.add counts them as opaque)."""
    from ..constraints import SK, Slot
    out = set()
    for f, e in (doc.get("functions") or {}).items():
        for n, v in (e.get("params") or {}).items():
            if isinstance(v, dict) and "relation" in v:
                out.add(Slot(f, SK.PARAM, n))
        if isinstance(e.get("ret"), dict) and "relation" in e["ret"]:
            out.add(Slot(f, SK.RET))
        for n, v in (e.get("locals") or {}).items():
            if isinstance(v, dict) and "relation" in v:
                out.add(Slot(f, SK.LOCAL, n))
    structs = getattr(funcs, "structs", {})
    for key, st in (doc.get("structs") or {}).items():
        tag = structs[key].name if key in structs else key
        for fname in (st.get("relations") or {}):
            out.add(Slot(tag, SK.FIELD, fname))
        for fname, v in (st.get("fields") or {}).items():
            if isinstance(v, dict) and "relation" in v:
                out.add(Slot(tag, SK.FIELD, fname))
    return out


def _groups(doc: dict) -> dict:
    """{function: {C param: (Rust name, Rust type)}} for parameter groups `"(a, b)": {...}`, except
    (pointer, length) groups with a slice view: the type layer sees those as `len_of` parameters
    (`relations.view_len_of`) and checks them positionally."""
    from .relations import view_len_of
    out = {}
    for f, e in (doc.get("functions") or {}).items():
        for k, v in (e.get("params") or {}).items():
            members = group_members(k)
            if members is not None and isinstance(v, dict) and view_len_of(k, v) is None:
                for m in members:
                    out.setdefault(f, {})[m] = (v.get("name", members[0]), v.get("type", "?"))
    return out


_FIELDWISE = re.compile(r"^\(?\s*([A-Za-z_]\w*)'((?:\s*\.\s*[A-Za-z_]\w*)*)\s*==\s*([A-Za-z_]\w*)"
                        r"((?:\s*(?:\.|->)\s*[A-Za-z_]\w*)*)\s*\)?$")


def _field_path(ct, path: list) -> bool:
    """Whether `path` is a chain of fields of the C struct ct (through pointers)."""
    from ...types import CPtr, CStruct
    for name in path:
        while isinstance(ct, CPtr):
            ct = ct.elem
        if not isinstance(ct, CStruct):
            return False
        ft = dict(getattr(ct, "fields", ())).get(name)
        if ft is None:
            return False
        ct = ft
    return True


def _fieldwise_identity(doc: dict, funcs: dict) -> tuple:
    """A slot relation that only says, field by field, that the Rust value's fields correspond to the
    C struct's (`node'.code == node.code && node'.next == node.next`) states what the struct mapping
    already says: it is read as the default relation (the plain type). `x' == x` means "corresponds
    under the type's mapping", so `x'.f == x.f` can only mean "field f corresponds under the struct
    mapping"; when fields are left out the default is stronger, so checking it is conservative.
    Only a relation every conjunct of which has this form (`x' == x` itself, or the same chain of
    fields on both sides: `x'.key.size == x->key.size`), over the slot itself and fields of its C
    struct, is read so; anything else is left to the relation (not checked). -> (doc, notes)."""
    from ...types import CPtr, CStruct
    out, notes = None, []
    for f, e in (doc.get("functions") or {}).items():
        lf = funcs.get(f)
        if lf is None:
            continue
        for sec in ("params", "locals"):
            for n, v in list((e.get(sec) or {}).items()):
                if not (isinstance(v, dict) and isinstance(v.get("relation"), str) and isinstance(v.get("type"), str)
                        and not n.strip().startswith("(")):
                    continue
                ct = lf.ctypes.get(n)
                while isinstance(ct, CPtr):
                    ct = ct.elem
                if not isinstance(ct, CStruct):
                    continue
                parts = [_FIELDWISE.match(c.strip()) for c in v["relation"].split("&&")]
                paths = [(re.findall(r"\w+", m.group(2)), re.findall(r"\w+", m.group(4))) if m else None for m in parts]
                if not parts or not all(m and m.group(1) == n and m.group(3) == n and pa[0] == pa[1]
                                        and _field_path(ct, pa[0]) for m, pa in zip(parts, paths)) \
                        or not any(pa[0] for pa in paths):
                    continue
                if out is None:
                    import copy
                    out = copy.deepcopy(doc)
                out["functions"][f][sec][n] = v["type"]
                notes.append(f"{f}: {n}: the relation `{v['relation']}` only says that the fields correspond "
                             f"(the struct mapping says that): read as the plain type {v['type']}")
    return (out if out is not None else doc), notes


def check_proposal(funcs: dict, doc: dict, rustc: bool = False, safe: bool = True, source=None):
    """(text report, JSON report, CheckResult, Proposal, Generated) of one proposal. `safe` (default):
    types that are not safe Rust (raw pointers, c_void, libc types) make the proposal invalid;
    `safe=False` only lists them. Relations in the relation syntax (relations.py) are stripped to their
    types for the type layer (`type_layer_doc`); the flows of the slots they explain are not checked."""
    doc, fieldwise = _fieldwise_identity(doc, funcs)
    tdoc = doc
    if _uses_refinements(doc):
        from .relations import type_layer_doc
        tdoc, _ = type_layer_doc(doc)
    pr = parse_proposal(tdoc, funcs, _refined_slots(doc, funcs), _groups(doc))
    pr.warnings += fieldwise
    if safe:
        # raw pointers, c_void and libc types make a proposal invalid (safe Rust is the target); a
        # pinned signature is a given, so its unsafe types are only listed
        pr.errors += [f"not safe Rust (raw pointer / c_void / libc type; use a reference, Box, Option, "
                      f"Vec or an owned type): {u}" for u in pr.unsafe_free]
    gen = generate(funcs, pr) if not pr.errors else Generated([], [], {}, [], [])
    res = check(pr, gen)
    text, js = report(funcs, pr, gen, res, rustc, source)
    return text, js, res, pr, gen
