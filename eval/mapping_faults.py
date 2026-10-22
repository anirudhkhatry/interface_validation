"""Mapping-fault operators: single, realistic interface-design mistakes in a contract set.

  drop_field   remove field f from target struct T and from every T literal (lossy
               representation, applied globally — what an LLM does when it decides a field
               is not needed)
  swap_site    swap two same-typed field terms in ONE struct literal (inconsistent site)
  const_site   replace one field term of ONE struct literal by 0 (local information loss)
  negate_site  flip one comparison in ONE contract component (== <-> !=, < <-> >=, <= <-> >)

A fault is not necessarily harmful: e.g. a swap at a producer can be undone by an adapter,
and a negated boolean is still information-preserving. Whether a faulty contract set is
*adequate* is decided by the oracle, not assumed.
"""
from __future__ import annotations

import copy
import json
import sys
from dataclasses import dataclass
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from semadapt import dsl  # noqa: E402
from semadapt.syntax import parse_struct_decls, parse_term, print_struct_decls, print_term  # noqa: E402
from semadapt.types import RStruct  # noqa: E402

FLIP = {"==": "!=", "!=": "==", "<": ">=", ">=": "<", "<=": ">", ">": "<="}


@dataclass
class Fault:
    id: str
    op: str
    desc: str
    contracts: dict


def _components(c: dict):
    for k, v in c.get("alpha", {}).items():
        yield ("alpha", k), v
    yield ("beta_ret", None), c["beta_ret"]
    for k, v in c.get("beta_post", {}).items():
        yield ("beta_post", k), v


def _set(c: dict, where, text):
    kind, k = where
    if kind == "beta_ret":
        c["beta_ret"] = text
    else:
        c[kind][k] = text


def _sites(t, pred):
    """Paths to subterms satisfying `pred` (path = list of (attr, index|None))."""
    out = []

    def walk(x, path):
        if pred(x):
            out.append(path)
        if isinstance(x, dsl.Term):
            for k, v in x.__dict__.items():
                if isinstance(v, dsl.Term):
                    walk(v, path + [(k, None)])
                elif isinstance(v, tuple):
                    for i, y in enumerate(v):
                        if isinstance(y, dsl.Term):
                            walk(y, path + [(k, i)])
                        elif isinstance(y, tuple):
                            for j, z in enumerate(y):
                                if isinstance(z, dsl.Term):
                                    walk(z, path + [(k, (i, j))])
    walk(t, [])
    return out


def _get(t, path):
    for k, i in path:
        v = getattr(t, k)
        if i is None:
            t = v
        elif isinstance(i, tuple):
            t = v[i[0]][i[1]]
        else:
            t = v[i]
    return t


def _replace(t, path, new):
    if not path:
        return new
    (k, i), rest = path[0], path[1:]
    kw = dict(t.__dict__)
    v = kw[k]
    if i is None:
        kw[k] = _replace(v, rest, new)
    elif isinstance(i, tuple):
        items = list(v)
        inner = list(items[i[0]])
        inner[i[1]] = _replace(inner[i[1]], rest, new)
        items[i[0]] = tuple(inner)
        kw[k] = tuple(items)
    else:
        items = list(v)
        items[i] = _replace(items[i], rest, new)
        kw[k] = tuple(items)
    return type(t)(**kw)


def faults(ref: dict) -> list[Fault]:
    structs = parse_struct_decls(ref["types"])
    out = []

    # drop_field (global)
    for sname, s in structs.items():
        if len(s.fields) < 2:
            continue
        for fname, _ in s.fields:
            d = copy.deepcopy(ref)
            new = dict(structs)
            new[sname] = RStruct(sname, tuple(x for x in s.fields if x[0] != fname))
            d["types"] = print_struct_decls(new)
            for c in d["functions"].values():
                for where, text in list(_components(c)):
                    t = parse_term(text, structs)
                    for path in _sites(t, lambda x: isinstance(x, dsl.StructLit) and x.name == sname):
                        lit = _get(t, path)
                        t = _replace(t, path, dsl.StructLit(sname, tuple(f for f in lit.fields if f[0] != fname)))
                    _set(c, where, print_term(t))
            out.append(Fault(f"drop_field:{sname}.{fname}", "drop_field",
                             f"target struct {sname} drops field `{fname}`", d))

    # per-site operators
    for fn, c in ref["functions"].items():
        for where, text in _components(c):
            t = parse_term(text, structs)
            label = f"{fn}.{where[0]}" + (f".{where[1]}" if where[1] else "")
            for path in _sites(t, lambda x: isinstance(x, dsl.StructLit)):
                lit = _get(t, path)
                st = structs.get(lit.name)
                types = dict(st.fields) if st else {}
                fields = list(lit.fields)
                done = False
                for i in range(len(fields)):
                    for j in range(i + 1, len(fields)):
                        if not done and types.get(fields[i][0]) == types.get(fields[j][0]):
                            sw = list(fields)
                            sw[i], sw[j] = (fields[i][0], fields[j][1]), (fields[j][0], fields[i][1])
                            out.append(_site(ref, fn, where, t, path, dsl.StructLit(lit.name, tuple(sw)), "swap_site",
                                             f"{label}: swap `{fields[i][0]}` and `{fields[j][0]}` in {lit.name}"))
                            done = True
                for i, (fname, _) in enumerate(fields):
                    if not str(types.get(fname, "")).startswith(("i", "u")):
                        continue  # only scalar fields can be "set to 0"
                    cs = list(fields)
                    cs[i] = (fname, dsl.Const(0, dsl.TAny()))
                    out.append(_site(ref, fn, where, t, path, dsl.StructLit(lit.name, tuple(cs)), "const_site",
                                     f"{label}: `{fname}` of {lit.name} set to 0"))
            for path in _sites(t, lambda x: isinstance(x, dsl.Cmp) and x.op in FLIP):
                cmp_ = _get(t, path)
                out.append(_site(ref, fn, where, t, path, dsl.Cmp(FLIP[cmp_.op], cmp_.a, cmp_.b), "negate_site",
                                 f"{label}: `{print_term(cmp_)}` -> `{FLIP[cmp_.op]}`"))
    return out


def _site(ref, fn, where, t, path, new, op, desc) -> Fault:
    d = copy.deepcopy(ref)
    _set(d["functions"][fn], where, print_term(_replace(t, path, new)))
    return Fault(f"{op}:{desc}", op, desc, d)


if __name__ == "__main__":
    ref = json.loads(Path(sys.argv[1]).read_text())
    for f in faults(ref):
        print(f.op, "|", f.desc)
