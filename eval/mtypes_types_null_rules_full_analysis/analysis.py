#!/usr/bin/env python3
"""Taxonomy and resolution analysis of the LLM repair loop in eval/mtypes_types_null_rules_full.

Read-only: parses state.json and the per-round artifacts of the run folder; writes only into this
folder (tables.md, classifier_check.txt, examples.md, data.json, *.png).

Sources per round: <project>/round<k>.check.json is the report as data (the same cores, witnesses,
explanations and errors as round<k>.report.txt, but complete: the text report elides cores whose
message repeats an earlier one, "(N more conflicts repeat a message above)"). The script checks that
every core explanation and error printed in round<k>.report.txt is in the check.json, and that the
core / error counts agree with state.json. Proposals: round<k>.json (raw, with relations) and the
check.json "proposal" list (slot label -> type).

Usage: python3 analysis.py [RUN_DIR]
"""
import collections
import json
import os
import re
import statistics
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
RUN = sys.argv[1] if len(sys.argv) > 1 else os.path.join(os.path.dirname(HERE), "mtypes_types_null_rules_full")

# ----------------------------------------------------------------------------------------------
# Classifiers
# ----------------------------------------------------------------------------------------------

CORE_CATS = [
    "NULL / Option",
    "integer range / signedness",
    "integer width",
    "operator Rust lacks",
    "mutability",
    "owned vs borrowed",
    "reference depth (T vs &T)",
    "Rc<RefCell<>> vs plain / &mut",
    "slice vs single element",
    "Vec vs slice",
    "string vs bytes",
    "array layout (length, scalar vs bytes)",
    "generics",
    "enum / named type vs integer",
    "sum type (enum wrapper) vs reference",
    "void* as bytes (type-erased callback)",
]
ERR_CATS = [
    "relation: unparseable syntax",
    "relation: unknown name",
    "unknown struct (not a C struct)",
    "tuple / varargs needs a relation",
    "generics declaration",
    "signature shape (len_of, void result)",
]
UNCL = "UNCLASSIFIED"


def norm(t):
    t = t.replace("std::rc::", "").replace("std::cell::", "")
    t = re.sub(r"'\w+\s*", "", t)
    return t.strip()


def strip_ref(t):
    return re.sub(r"^&(mut\s+)?", "", t).strip()


def erase(t):
    while True:
        u = re.sub(r"<[^<>]*>", "{}", t)
        if u == t:
            return u
        t = u


def unopt(t):
    m = re.fullmatch(r"Option<(.*)>", t)
    return m.group(1) if m else None


PAIR_RE = re.compile(r"is (?:an? )?(.+?), but (?:.+?) (?:is|are) (?:an? )?(.+?)\. \(")
TYPARAM = re.compile(r"^&?(mut )?[A-Z]$")
STRUCTISH = re.compile(r"[A-Z][A-Za-z]+")


def classify_core(rule, witness, expl):
    """-> (category, subcategory)."""
    w = witness if isinstance(witness, str) else ""
    x = expl
    if rule == "Op" or "which Rust does not have" in x:
        return "operator Rust lacks", "mixed-type arithmetic"
    if "may be None (NULL)" in w:
        return "NULL / Option", "Option value into a non-Option slot"
    if "NULL does not fit" in w:
        return "NULL / Option", "NULL stored into a non-Option slot"
    if "cannot be indexed or dereferenced" in w or ("not a struct (it has no field" in w and "Option<" in w):
        return "NULL / Option", "Option used without unwrapping"
    if isinstance(witness, dict):
        if "C char" in x:
            return "integer range / signedness", "char signedness (u8 vs i32)"
        if "bool does not" in x:
            return "integer range / signedness", "int into bool"
        return "integer range / signedness", "signed value into unsigned slot" if re.search(
            r"but u(size|8|16|32|64) does not", x) else "range (narrower / other)"
    if "has only" in w and "bits" in w:
        return "integer width", "shift wider than the type"
    if rule == "Own" or "does not own its value" in w:
        return "owned vs borrowed", "free of a borrowed value"
    if "needs a mutable one" in w:
        return "mutability", "shared reference where &mut needed"
    if "cannot be written through" in w:
        return "mutability", "write through Rc / non-mutable"
    if "writes are lost" in w or "writes through it are lost" in w:
        return "mutability", "write through a by-value slot (lost to caller)"
    if "mutable reference all the way" in w:
        return "mutability", "write through & / &[..]"
    if "a single value, but" in w and "indexes it" in w:
        return "slice vs single element", "indexing a single value"
    m = re.match(r"(?:target types )?(.+) and (.+) (are incompatible|are different types|have different lengths)$", w)
    if not m:
        return UNCL, ""
    a, b, how = norm(m.group(1)), norm(m.group(2)), m.group(3)
    pm = PAIR_RE.search(x.split("inconsistent: ", 1)[-1])
    A, B = (norm(pm.group(1)), norm(pm.group(2))) if pm else (a, b)
    # top-level pair: Option wrapper / reference depth
    EA, EB = erase(A), erase(B)
    if EA != EB and strip_ref(EA) == strip_ref(EB):
        if EA.startswith("&") and EB.startswith("&"):
            return "mutability", "& vs &mut"
        if EA.startswith("&"):
            return "owned vs borrowed", "borrowed value into an owned slot"
        return "reference depth (T vs &T)", "value where a reference is expected"
    if strip_ref(A) != strip_ref(B):
        ua, ub = unopt(strip_ref(A)), unopt(strip_ref(B))
        if (ub and strip_ref(ub) == strip_ref(A)) or (ua and strip_ref(ua) == strip_ref(B)):
            return "NULL / Option", "Option wrapper on one side only"
        if strip_ref(A) == strip_ref(strip_ref(B)) or strip_ref(B) == strip_ref(strip_ref(A)) or \
                strip_ref(A) == B.lstrip("&").replace("mut ", "", 1) or strip_ref(B) == A.lstrip("&").replace("mut ", "", 1):
            return "reference depth (T vs &T)", "value vs reference"
    if re.fullmatch(r"&?(mut )?(\w+)", b) and a == "&" + b or re.fullmatch(r"&(mut )?" + re.escape(a), b):
        return "reference depth (T vs &T)", "value vs reference"
    if a == "&" + b or b == "&" + a:
        return "reference depth (T vs &T)", "value vs reference"
    if how == "have different lengths":
        return "array layout (length, scalar vs bytes)", "array length"
    if a.startswith("[") and a.endswith("]") and ";" not in a and strip_ref(a)[1:-1] == b or \
            (a == "[T]" and b == "T") or (b == "[T]" and a == "T"):
        return "slice vs single element", "slice vs element pointer"
    if how == "are different types":
        return "generics", "type parameter vs instantiation"
    if TYPARAM.match(a) or TYPARAM.match(b) or re.fullmatch(r"&?(mut )?[A-Z]", a.split()[-1]) or \
            re.fullmatch(r"&?(mut )?[A-Z]", b.split()[-1]):
        return "generics", "type parameter vs concrete type"
    if "ShapeRef" in a or "ShapeRef" in b:
        return "sum type (enum wrapper) vs reference", "enum of references vs &Struct"
    bytes_side = {"u8", "Vec<u8>"}
    if (a in bytes_side) != (b in bytes_side) and ("Vec<u8>" in (a, b) or "u8" in (a, b)):
        other = b if a in bytes_side else a
        if STRUCTISH.search(other) and "str" not in other.lower() and "u8" not in other:
            return "void* as bytes (type-erased callback)", "struct passed to a void* (bytes) callback"
    if ("Rc<" in a) != ("Rc<" in b):
        return "Rc<RefCell<>> vs plain / &mut", "Rc on one side only"
    strs = lambda t: "str" in t or "String" in t
    if strs(a) != strs(b):
        return "string vs bytes", "str/String vs [u8]"
    if ("Vec<" in a and "[" in b) or ("Vec<" in b and "[" in a):
        return "Vec vs slice", "Vec vs [T] / &mut [T]"
    if re.fullmatch(r"&(mut )?.+", a) and re.match(r"(Box|Vec|String)<?", b) or \
            re.fullmatch(r"&(mut )?.+", b) and re.match(r"(Box|Vec|String)<?", a):
        return "owned vs borrowed", "&/&mut vs Box/Vec"
    if re.fullmatch(r"Box<(.*)>", b) and re.fullmatch(r"Box<(.*)>", b).group(1) == a or \
            re.fullmatch(r"Box<(.*)>", a) and re.fullmatch(r"Box<(.*)>", a).group(1) == b:
        return "owned vs borrowed", "Box vs unboxed"
    ints = {"i8", "i16", "i32", "i64", "u8", "u16", "u32", "u64", "usize", "isize"}
    if (a in ints) != (b in ints):
        if a.startswith("[u8") or b.startswith("[u8"):
            return "array layout (length, scalar vs bytes)", "integer vs byte array"
        return "enum / named type vs integer", "enum / named type vs integer"
    if a.startswith("[") or b.startswith("["):
        return "array layout (length, scalar vs bytes)", "array vs Option<slice>"
    return UNCL, ""


REL_RE = re.compile(r"relation `(.*?)`(?:: invalid syntax| mentions unknown|$)", re.S)


def relation_text(e):
    m = REL_RE.search(e)
    return m.group(1) if m else ""


LIBC = {"tm", "FILE", "timeval", "stat", "dirent", "sockaddr"}


def rel_features(r):
    f = []
    if re.search(r"\b[a-z]{2,}(?:_[a-z]+)* [a-z]{2,} [a-z]{2,} [a-z]{2,}\b", r) or ";" in r:
        f.append("prose")
    if re.search(r"\b(forall|exists)\b", r):
        f.append("quantifier")
    if re.search(r"[\w')\]]\.\w+\(", r):
        f.append("method call")
    if re.search(r"\(\s*(unsigned\s+)?\w+\s*\*\s*\)", r):
        f.append("cast to pointer type")
    r2 = re.sub(r"\(\s*(unsigned\s+)?\w+\s*\*\s*\)", "", r)
    for m in re.finditer(r"(?<!\w)(\w+)\(", r2):
        i = m.start()
        if i >= 2 and r2[i - 1] == "." and re.match(r"[\w')\]]", r2[i - 2]):
            continue
        if m.group(1) in ("len", "sizeof"):
            continue
        f.append("function call")
        break
    if re.search(r"\w'\[", r) or re.search(r"\w'\.\w+\[", r):
        f.append("Rust-side indexing")
    if re.search(r"\*\w+'", r) or re.search(r"==\s*\*\w+\s*$", r):
        f.append("deref (`*p'` / `p' == *p`)")
    if "?" in r:
        f.append("C ternary")
    if "->" in r and not f:
        f.append("C field access of the slot")
    return f


REL_ORDER = ["prose", "quantifier", "method call", "function call", "cast to pointer type",
             "Rust-side indexing", "deref (`*p'` / `p' == *p`)", "C ternary", "C field access of the slot"]


def classify_err(e):
    if "is not a C struct of the program" in e:
        name = re.search(r"structs: (\w+) is not", e).group(1)
        return "unknown struct (not a C struct)", "libc struct" if name in LIBC else "name not a struct of the program"
    if "needs a relation" in e:
        return "tuple / varargs needs a relation", "varargs tuple" if "Arguments" in e or "fmt" in e else "tuple for a union / multi-slot"
    if "not a type parameter" in e or 'declare it in "generics"' in e:
        return "generics declaration", "struct name used as type parameter"
    if "is the length of" in e:
        return "signature shape (len_of, void result)", "len_of on a non-slice"
    if "returns void, but a result type" in e:
        return "signature shape (len_of, void result)", "result type on a void function"
    m = re.search(r"mentions unknown `([^`]*)`", e)
    if m:
        n = m.group(1)
        if n in ("None", "NULL", "Some"):
            return "relation: unknown name", "None / NULL literal"
        if n.endswith("'") and n.startswith("return"):
            return "relation: unknown name", "wrong result name (`return'`)"
        return "relation: unknown name", "another slot / variable / field"
    if "cannot parse relation" in e or "unsupported construct in relation" in e:
        f = rel_features(relation_text(e))
        return "relation: unparseable syntax", (f[0] if f else "other")
    return UNCL, ""


# ----------------------------------------------------------------------------------------------
# Load
# ----------------------------------------------------------------------------------------------

def load():
    st = json.load(open(os.path.join(RUN, "state.json")))["projects"]
    projects = {}
    problems = []
    for p, v in sorted(st.items()):
        rounds = []
        for h in v["history"]:
            k = h["round"]
            d = json.load(open(os.path.join(RUN, p, f"round{k}.check.json")))
            raw = json.load(open(os.path.join(RUN, p, f"round{k}.json")))
            rep = open(os.path.join(RUN, p, f"round{k}.report.txt")).read()
            if d["status"] != h["status"] or len(d["cores"]) != h["cores"] or len(d["errors"]) != h["errors"]:
                problems.append(f"{p} r{k}: state/check.json mismatch")
            C = {c["label"]: c for c in d["constraints"]}
            cores = []
            for c in d["cores"]:
                assert len(c["constraints"]) == 1, (p, k, c)
                lab = c["constraints"][0]
                con = C[lab]
                w = c["witnesses"].get(lab)
                ex = c["explanations"][0] if c["explanations"] else ""
                cat, sub = classify_core(con["rule"], w, ex)
                cores.append(dict(rule=con["rule"], witness=w, expl=ex, cat=cat, sub=sub, c=con["c"],
                                  func=con["function"], loc=con["loc"], facts=c["facts"]))
            errors = []
            for e in d["errors"]:
                cat, sub = classify_err(e)
                errors.append(dict(text=e, cat=cat, sub=sub, feats=rel_features(relation_text(e))))
            # consistency with the text report
            for c in cores:
                pass
            printed = re.findall(r"^  (In .*)$", rep, re.M)
            exps = {c["expl"] for c in cores}
            for pe in printed:
                if pe not in exps:
                    problems.append(f"{p} r{k}: report explanation not in check.json: {pe[:80]}")
            for pe in re.findall(r"^  - (.*)$", rep, re.M):
                if pe not in d["errors"]:
                    problems.append(f"{p} r{k}: report error not in check.json: {pe[:80]}")
            types = {s["label"]: s["type"] for s in d["proposal"]}
            rounds.append(dict(k=k, status=h["status"], cores=cores, errors=errors, types=types, raw=raw,
                               changed=h.get("changed_slots"), state=h))
        projects[p] = rounds
    return projects, problems


def catset(r):
    if r["status"] == "rejected":
        return {c["cat"] for c in r["cores"]}
    if r["status"] == "invalid":
        return {e["cat"] for e in r["errors"]}
    return set()


def kind_of(cat):
    return "core" if cat in CORE_CATS or cat == UNCL else "error"


# ----------------------------------------------------------------------------------------------
# Analyses
# ----------------------------------------------------------------------------------------------

def md_table(head, rows):
    out = ["| " + " | ".join(head) + " |", "|" + "---|" * len(head)]
    for r in rows:
        out.append("| " + " | ".join(str(x) for x in r) + " |")
    return "\n".join(out)


def pct(a, b):
    return f"{100 * a / b:.0f}%" if b else "-"


def main():
    projects, problems = load()
    out = []
    data = {}
    out.append(f"# Tables (generated by analysis.py from {os.path.relpath(RUN, os.path.dirname(os.path.dirname(HERE)))})\n")
    out.append(f"Consistency problems (state.json vs check.json vs report.txt): {len(problems)}")
    for pr in problems:
        out.append(f"- {pr}")
    allcores = [(p, r["k"], c) for p, rs in projects.items() for r in rs for c in r["cores"]]
    allerrs = [(p, r["k"], e) for p, rs in projects.items() for r in rs for e in r["errors"]]
    repaired = [p for p, rs in projects.items() if len(rs) > 1]
    out.append(f"\nProjects with at least one rejected/invalid round: {len(repaired)}; cores: {len(allcores)}; "
               f"invalid errors: {len(allerrs)}.\n")

    # ---------------- 1. taxonomy ----------------
    uc = [x for x in allcores if x[2]["cat"] == UNCL]
    ue = [x for x in allerrs if x[2]["cat"] == UNCL]
    out.append(f"Unclassified: {len(uc)} of {len(allcores)} cores, {len(ue)} of {len(allerrs)} errors.\n")

    out.append("## 1a. Cores by mismatch kind\n")
    rows = []
    cc = collections.Counter(c["cat"] for _, _, c in allcores)
    for cat in CORE_CATS + [UNCL]:
        xs = [(p, k, c) for p, k, c in allcores if c["cat"] == cat]
        if not xs:
            continue
        rules = collections.Counter(c["rule"] for _, _, c in xs)
        subs = collections.Counter(c["sub"] for _, _, c in xs)
        rows.append([cat, len(xs), pct(len(xs), len(allcores)), len({p for p, _, _ in xs}),
                     len({(p, k) for p, k, _ in xs}),
                     ", ".join(f"{r} {n}" for r, n in rules.most_common()),
                     "; ".join(f"{s} {n}" for s, n in subs.most_common())])
    rows.sort(key=lambda r: -r[1])
    out.append(md_table(["kind", "cores", "share", "projects", "(project, round)s", "rules", "subkinds"], rows))

    out.append("\n## 1b. Cores by typing rule x kind\n")
    rules = collections.Counter(c["rule"] for _, _, c in allcores)
    cats_sorted = [r[0] for r in rows]
    tab = []
    for rule, n in rules.most_common():
        cnt = collections.Counter(c["cat"] for _, _, c in allcores if c["rule"] == rule)
        tab.append([rule, n, len({p for p, _, c in allcores if c["rule"] == rule})] +
                   ["; ".join(f"{k} {v}" for k, v in cnt.most_common())])
    out.append(md_table(["rule", "cores", "projects", "kinds"], tab))

    out.append("\n## 1c. Invalid errors by kind\n")
    rows_e = []
    for cat in ERR_CATS + [UNCL]:
        xs = [(p, k, e) for p, k, e in allerrs if e["cat"] == cat]
        if not xs:
            continue
        subs = collections.Counter(e["sub"] for _, _, e in xs)
        rows_e.append([cat, len(xs), pct(len(xs), len(allerrs)), len({p for p, _, _ in xs}),
                       len({(p, k) for p, k, _ in xs}),
                       "; ".join(f"{s} {n}" for s, n in subs.most_common())])
    rows_e.sort(key=lambda r: -r[1])
    out.append(md_table(["kind", "errors", "share", "projects", "(project, round)s", "subkinds (primary feature)"], rows_e))
    feats = collections.Counter(f for _, _, e in allerrs if e["cat"] == "relation: unparseable syntax" for f in e["feats"])
    nsyn = sum(1 for _, _, e in allerrs if e["cat"] == "relation: unparseable syntax")
    out.append(f"\nAll constructs present in the {nsyn} unparseable relations (one relation can have several): " +
               ", ".join(f"{f} {n}" for f, n in feats.most_common()))
    # how relation errors were repaired: the erroring slot in the next round
    how = collections.Counter()
    howp = collections.defaultdict(set)
    for p, rs in projects.items():
        for i, r in enumerate(rs[:-1]):
            for e in r["errors"]:
                if not e["cat"].startswith("relation"):
                    continue
                nxt = slot_in_raw(rs[i + 1]["raw"], e["text"])
                cur = slot_in_raw(r["raw"], e["text"])
                if isinstance(nxt, dict) and "relation" in nxt:
                    k = "relation kept unchanged" if nxt == cur else (
                        "relation replaced by `true`" if nxt["relation"].strip() == "true" else "relation rewritten")
                elif nxt in ("(gone)", "?"):
                    k = "slot removed"
                else:
                    k = "relation dropped (plain type)"
                how[k] += 1
                howp[k].add(p)
    out.append("\nHow the slot of a relation error looked in the next round: " +
               ", ".join(f"{k} {n} ({len(howp[k])} projects)" for k, n in how.most_common()))
    errs_with_rel = sum(1 for _, _, e in allerrs if e["cat"].startswith("relation"))
    out.append(f"\nErrors about a relation (syntax or unknown name): {errs_with_rel} of {len(allerrs)}. "
               "The run's checker has relations off (no VCs), yet relations are still parsed; "
               "an unparseable or ill-scoped relation makes the proposal invalid.\n")

    # ---------------- 2. resolution ----------------
    out.append("## 2. Resolution per category\n")
    out.append("Instance = (project, round k, category present in round k). Outcome at round k+1: "
               "*resolved* = k+1 accepted, or k+1 checked with the same kind of result (cores for a core category, "
               "errors for an error category) and the category absent; for an error category, k+1 rejected also counts as "
               "resolved (the proposal parsed). *masked* = core category and k+1 invalid (cores are not computed for an "
               "invalid proposal). *persisted* = still present. *censored* = no round k+1 (bostree round 11).\n")
    inst = collections.defaultdict(collections.Counter)
    inst_cores = collections.Counter()
    for p, rs in projects.items():
        for i, r in enumerate(rs):
            S = catset(r)
            ncores = collections.Counter(c["cat"] for c in r["cores"]) + collections.Counter(e["cat"] for e in r["errors"])
            for cat in S:
                inst_cores[cat] += ncores[cat]
                if i + 1 >= len(rs):
                    inst[cat]["censored"] += 1
                    continue
                n = rs[i + 1]
                if n["status"] == "accepted":
                    inst[cat]["resolved"] += 1
                elif kind_of(cat) == "core" and n["status"] == "invalid":
                    inst[cat]["masked"] += 1
                elif cat in catset(n):
                    inst[cat]["persisted"] += 1
                else:
                    inst[cat]["resolved"] += 1

    # episodes
    episodes = []
    for p, rs in projects.items():
        active = {}
        for i, r in enumerate(rs):
            S = catset(r)
            checked = r["status"] == "accepted" or r["status"] == "rejected"
            # close episodes
            for cat in list(active):
                st = active[cat]
                if kind_of(cat) == "core":
                    if r["status"] == "invalid":
                        st["masked"] += 1
                        continue
                    done = cat not in S
                else:
                    done = cat not in S
                if done:
                    prevS = set().union(*[catset(x) for x in rs[st["start"]:i]])
                    if r["status"] == "accepted":
                        into = ["(accepted)"]
                    else:
                        into = sorted(S - prevS) or ["(no new category; others remain)"]
                    episodes.append(dict(p=p, cat=cat, start=rs[st["start"]]["k"], end=r["k"],
                                         rounds=r["k"] - rs[st["start"]]["k"], resolved=True, into=into,
                                         masked=st["masked"], next_status=r["status"]))
                    del active[cat]
            for cat in S:
                if cat not in active:
                    active[cat] = dict(start=i, masked=0)
        for cat, st in active.items():
            episodes.append(dict(p=p, cat=cat, start=rs[st["start"]]["k"], end=None,
                                 rounds=rs[-1]["k"] - rs[st["start"]]["k"] + 1, resolved=False, into=[],
                                 masked=st["masked"], next_status=None))
    # recurrence: same (p, cat) with >1 episode
    pc = collections.Counter((e["p"], e["cat"]) for e in episodes)

    res_rows = []
    for cat in CORE_CATS + ERR_CATS:
        eps = [e for e in episodes if e["cat"] == cat]
        if not eps:
            continue
        I = inst[cat]
        tried = I["resolved"] + I["persisted"] + I["masked"]
        rr = [e["rounds"] for e in eps if e["resolved"]]
        never = [e for e in eps if not e["resolved"]]
        into = collections.Counter(t for e in eps if e["resolved"] for t in e["into"])
        rec = sum(1 for (p, c), n in pc.items() if c == cat and n > 1)
        res_rows.append(dict(cat=cat, kind=kind_of(cat), items=inst_cores[cat], projects=len({e["p"] for e in eps}),
                             instances=sum(I.values()), resolved1=I["resolved"], persisted=I["persisted"],
                             masked=I["masked"], censored=I["censored"],
                             share1=I["resolved"] / tried if tried else None,
                             episodes=len(eps), mean=statistics.mean(rr) if rr else None,
                             median=statistics.median(rr) if rr else None, maxr=max(rr) if rr else None,
                             never=len(never), never_p=sorted({e["p"] for e in never}), recurred=rec,
                             into=into.most_common(4)))
    res_rows.sort(key=lambda r: (-(r["share1"] or 0), r["mean"] or 99))
    out.append(md_table(
        ["category", "kind", "cores/errors", "projects", "instances", "resolved next round", "persisted", "masked",
         "share resolved after 1 repair", "episodes", "rounds to resolve mean / median / max", "never resolved",
         "recurred (projects)", "resolving round showed (new categories)"],
        [[r["cat"], r["kind"], r["items"], r["projects"], r["instances"], r["resolved1"], r["persisted"], r["masked"],
          pct(r["resolved1"], r["resolved1"] + r["persisted"] + r["masked"]), r["episodes"],
          f"{r['mean']:.2f} / {r['median']:g} / {r['maxr']}" if r["mean"] is not None else "-",
          f"{r['never']} ({', '.join(r['never_p'])})" if r["never"] else "0", r["recurred"],
          "; ".join(f"{t} {n}" for t, n in r["into"])] for r in res_rows]))
    out.append("\n'episodes' = maximal runs of rounds of one project with the category present (a core category "
               "runs through an invalid round, which counts as a round spent). Rounds to resolve = round where it "
               "is gone minus its first round. 'recurred' = projects where the category came back after being resolved. "
               "New categories after an invalid round may have been there all along (masked): an invalid proposal "
               "is not type-checked.\n")
    data["resolution"] = res_rows

    # by rule as well
    out.append("### 2b. Resolution by typing rule (core instances)\n")
    rinst = collections.defaultdict(collections.Counter)
    for p, rs in projects.items():
        for i, r in enumerate(rs):
            for rule in {c["rule"] for c in r["cores"]}:
                if i + 1 >= len(rs):
                    rinst[rule]["censored"] += 1
                    continue
                n = rs[i + 1]
                if n["status"] == "accepted":
                    rinst[rule]["resolved"] += 1
                elif n["status"] == "invalid":
                    rinst[rule]["masked"] += 1
                elif rule in {c["rule"] for c in n["cores"]}:
                    rinst[rule]["persisted"] += 1
                else:
                    rinst[rule]["resolved"] += 1
    out.append(md_table(["rule", "instances", "resolved next round", "persisted", "masked", "censored", "share resolved"],
                        [[k, sum(v.values()), v["resolved"], v["persisted"], v["masked"], v["censored"],
                          pct(v["resolved"], v["resolved"] + v["persisted"] + v["masked"])]
                         for k, v in sorted(rinst.items(), key=lambda kv: -sum(kv[1].values()))]))

    # ---------------- per-core persistence (statement level) ----------------
    out.append("\n### 2c. Statement-level persistence\n")
    out.append("Same core (project, function, C statement, category) seen again in the next checked round:\n")
    stmt_rows = collections.Counter()
    for p, rs in projects.items():
        for i, r in enumerate(rs[:-1]):
            if r["status"] != "rejected":
                continue
            j = i + 1
            while j < len(rs) and rs[j]["status"] == "invalid":
                j += 1
            if j >= len(rs):
                continue
            nxt = {(c["func"], c["c"], c["cat"]) for c in rs[j]["cores"]}
            for c in r["cores"]:
                stmt_rows[(c["cat"], (c["func"], c["c"], c["cat"]) in nxt)] += 1
    out.append(md_table(["category", "cores", "same statement still in a core next checked round", "share fixed"],
                        [[cat, stmt_rows[(cat, False)] + stmt_rows[(cat, True)], stmt_rows[(cat, True)],
                          pct(stmt_rows[(cat, False)], stmt_rows[(cat, False)] + stmt_rows[(cat, True)])]
                         for cat in CORE_CATS if stmt_rows[(cat, False)] + stmt_rows[(cat, True)]]))

    # ---------------- 4. patterns ----------------
    out.append("\n## 4. Patterns\n")
    out.append("### Status sequence per repaired project\n")
    seq_rows = []
    for p in repaired:
        rs = projects[p]
        seq = " ".join({"accepted": "A", "rejected": "R", "invalid": "I"}[r["status"]] + str(len(r["cores"]) or len(r["errors"]) or "")
                       for r in rs)
        seq_rows.append([p, len(rs), seq, rs[-1]["state"].get("status_all_on", "-"), " → ".join("{" + ", ".join(sorted(short(c) for c in catset(r))) + "}" for r in rs[:-1])])
    seq_rows.sort(key=lambda r: -r[1])
    out.append(md_table(["project", "rounds", "status (count of cores / errors)", "full checker on the final proposal", "categories per round (non-final)"], seq_rows))

    # invalid <-> rejected
    trans = collections.Counter()
    for p in repaired:
        rs = projects[p]
        for a, b in zip(rs, rs[1:]):
            trans[(a["status"], b["status"])] += 1
    out.append("\n### Transitions between consecutive rounds\n")
    out.append(md_table(["from", "to", "count"], [[a, b, n] for (a, b), n in sorted(trans.items())]))
    cyc = [p for p in repaired if any(a["status"] == "rejected" and b["status"] == "invalid"
                                       for a, b in zip(projects[p], projects[p][1:]))]
    out.append(f"\nProjects going rejected → invalid at least once (the invalid ↔ rejected cycle): {', '.join(cyc)}\n")

    # category-set oscillation (A B A)
    osc = []
    for p in repaired:
        rs = projects[p]
        S = [frozenset(catset(r)) for r in rs]
        for i in range(2, len(S)):
            if S[i] and S[i] == S[i - 2] and S[i] != S[i - 1]:
                osc.append((p, rs[i - 2]["k"], rs[i]["k"], sorted(S[i - 2]), sorted(S[i - 1])))
    out.append("### Category-set oscillation (state A, B, A in three consecutive rounds)\n")
    out.append(md_table(["project", "rounds", "A", "B"],
                        [[p, f"{a}-{b}", ", ".join(map(short, A)), ", ".join(map(short, B))] for p, a, b, A, B in osc]))

    # slot-type oscillation: a slot that was in some core whose type returns to an earlier value after changing
    out.append("\n### Slot-type oscillation (a slot type changes and later returns to an earlier type; relation attachments ignored)\n")
    srows = []
    for p in repaired:
        rs = projects[p]
        coreslots = {lab for r in rs for lab in r["types"]}
        for lab in sorted(coreslots):
            ts = [re.sub(r" with relation .*$", "", slot_type(r, lab)) for r in rs]
            comp = [t for i, t in enumerate(ts) if i == 0 or t != ts[i - 1]]
            if len(comp) != len(set(map(str, comp))):
                srows.append([p, lab, " → ".join(f"r{r['k']}:{t}" for r, t, prev in zip(rs, ts, [None] + ts)
                                                 if t != prev)])
    out.append(md_table(["project", "slot", "type over rounds (changes only)"], srows))
    data["slot_oscillation"] = srows

    # late acceptances
    out.append("\n### What the late acceptances (rounds 7-11) fixed\n")
    late = []
    for p in repaired:
        rs = projects[p]
        if rs[-1]["status"] == "accepted" and rs[-1]["k"] >= 7:
            prev = rs[-2]
            ch = diff_types(prev, rs[-1])
            late.append([p, rs[-1]["k"], prev["status"], "; ".join(c["expl"][:200] for c in prev["cores"]) or
                         "; ".join(e["text"][:200] for e in prev["errors"]), "<br>".join(ch[:8])])
    out.append(md_table(["project", "accepted in round", "previous round", "previous cores / errors", "changed slots"], late))

    # NULL / Option repairs: does the LLM add Option (push nullability outward) or remove it?
    wrap = collections.Counter()
    wrapp = collections.defaultdict(set)
    for p in repaired:
        rs = projects[p]
        for a, b in zip(rs, rs[1:]):
            if "NULL / Option" not in {c["cat"] for c in a["cores"]} or b["status"] == "invalid":
                continue
            for lab in a["types"]:
                ta = re.sub(r" with relation .*$", "", slot_type(a, lab))
                tb = re.sub(r" with relation .*$", "", slot_type(b, lab))
                if ta == tb or tb == "(slot gone)":
                    continue
                if tb == f"Option<{ta}>":
                    k = "X → Option<X> (Option added)"
                elif ta == f"Option<{tb}>":
                    k = "Option<X> → X (Option removed)"
                else:
                    k = "other change"
                wrap[k] += 1
                wrapp[k].add(p)
    out.append("\n### Slot changes after a round with NULL / Option cores\n")
    out.append(md_table(["change", "slots", "projects"], [[k, n, len(wrapp[k])] for k, n in wrap.most_common()]))

    # relations added during repair (relations are not checked in this configuration)
    out.append("\n### Relations added by repairs (relations are parsed but not checked here: a slot with a relation is opaque, its flows generate no type constraint)\n")
    rrows = []
    relfix = collections.Counter()
    for p in repaired:
        rs = projects[p]
        for a, b in zip(rs, rs[1:]):
            ra, rb = rels(a["raw"]), rels(b["raw"])
            new = {k: v for k, v in rb.items() if ra.get(k) != v}
            if not new:
                continue
            fixed = sorted(catset(a) - catset(b)) if b["status"] != "invalid" else []
            rrows.append([p, f"{a['k']}→{b['k']}", f"{a['status']}→{b['status']}", len(new),
                          "; ".join(f"{k}: `{v[:70]}` ({rel_kind(v)})" for k, v in list(new.items())[:3]),
                          ", ".join(short(c) for c in fixed)])
            if b["status"] != "invalid":
                for k, v in new.items():
                    relfix[rel_kind(v)] += 1
    out.append(md_table(["project", "rounds", "status", "new/changed relations", "examples (kind)", "categories gone in the later round"], rrows))
    out.append("\nKinds of the relations added in repairs that parsed: " + ", ".join(f"{k} {n}" for k, n in relfix.most_common()))

    # ---------------- 5. per round composition ----------------
    out.append("\n## 5. Per round: categories among the projects still being repaired\n")
    maxk = max(r["k"] for rs in projects.values() for r in rs)
    comp = {}
    prow = []
    for k in range(1, maxk + 1):
        rr = [(p, r) for p, rs in projects.items() for r in rs if r["k"] == k]
        cnt = collections.Counter()
        pcnt = collections.Counter()
        for p, r in rr:
            for c in r["cores"]:
                cnt[c["cat"]] += 1
            for e in r["errors"]:
                cnt[e["cat"]] += 1
            for cat in catset(r):
                pcnt[cat] += 1
        comp[k] = dict(cnt=cnt, pcnt=pcnt, n=len(rr), acc=sum(1 for _, r in rr if r["status"] == "accepted"),
                       rej=sum(1 for _, r in rr if r["status"] == "rejected"),
                       inv=sum(1 for _, r in rr if r["status"] == "invalid"))
        prow.append([k, len(rr), comp[k]["acc"], comp[k]["rej"], comp[k]["inv"],
                     "; ".join(f"{short(c)} {n}" for c, n in pcnt.most_common())])
    out.append(md_table(["round", "projects checked", "accepted", "rejected", "invalid",
                         "projects with each category (rejected / invalid ones)"], prow))
    out.append("\nCores / errors per category per round:\n")
    allc = [c for c in CORE_CATS + ERR_CATS if any(comp[k]["cnt"][c] for k in comp)]
    out.append(md_table(["category"] + [f"r{k}" for k in comp],
                        [[short(c)] + [comp[k]["cnt"][c] or "" for k in comp] for c in allc]))
    data["per_round"] = {k: dict(v["cnt"]) for k, v in comp.items()}
    data["per_round_projects"] = {k: dict(v["pcnt"]) for k, v in comp.items()}

    open(os.path.join(HERE, "tables.md"), "w").write("\n".join(out) + "\n")
    json.dump(data, open(os.path.join(HERE, "data.json"), "w"), indent=1, default=str)

    # ---------------- classifier check ----------------
    chk = [f"Unclassified cores: {len(uc)} / {len(allcores)}; unclassified errors: {len(ue)} / {len(allerrs)}\n"]
    for cat in CORE_CATS + [UNCL]:
        xs = [(p, k, c) for p, k, c in allcores if c["cat"] == cat]
        if not xs:
            continue
        chk.append(f"\n=== CORE {cat}: {len(xs)}")
        seen = set()
        for p, k, c in xs:
            key = (c["sub"], re.sub(r"\w+", "w", str(c["witness"]))[:40])
            if key in seen and cat != UNCL:
                continue
            seen.add(key)
            chk.append(f"  [{c['sub']}] {p} r{k} [{c['rule']}] {c['witness']} || {c['expl'][:220]}")
    for cat in ERR_CATS + [UNCL]:
        xs = [(p, k, e) for p, k, e in allerrs if e["cat"] == cat]
        if not xs:
            continue
        chk.append(f"\n=== ERROR {cat}: {len(xs)}")
        for p, k, e in xs:
            chk.append(f"  [{e['sub']}] {p} r{k} {e['feats']} || {e['text'][:220]}")
    open(os.path.join(HERE, "classifier_check.txt"), "w").write("\n".join(chk) + "\n")

    # ---------------- 3. examples ----------------
    ex = ["# Examples: before / after of the slots in a core (or the erroring slot), generated by analysis.py\n"]
    for cat in CORE_CATS:
        eps = [e for e in episodes if e["cat"] == cat]
        if not eps:
            continue
        ex.append(f"\n## {cat}\n")
        shown = 0
        for e in sorted(eps, key=lambda e: (not e["resolved"], e["rounds"], e["p"])):
            rs = projects[e["p"]]
            i0 = next(i for i, r in enumerate(rs) if r["k"] == e["start"])
            r0 = rs[i0]
            cs = [c for c in r0["cores"] if c["cat"] == cat]
            later = rs[i0 + 1:]
            ex.append(f"- **{e['p']}**, round {e['start']} → " +
                      (f"gone in round {e['end']} ({e['rounds']} repair(s), next status {e['next_status']})" if e["resolved"]
                       else f"never resolved (last round {rs[-1]['k']})"))
            for c in cs[:2]:
                ex.append(f"  - [{c['rule']}] {c['func']} `{c['c'][:120]}`: {c['witness'] if isinstance(c['witness'], str) else c['expl'][:200]}")
                for f in c["facts"]:
                    if "(derived" in f["label"]:
                        continue
                    hist = [f"r{r0['k']}: `{f['type']}`"] + [f"r{r['k']}: `{slot_type(r, f['label'])}`" for r in later[:4]]
                    ex.append(f"    - {f['label']}: " + " → ".join(hist))
            if later:
                ch = [d for d in diff_types(r0, later[0]) if any(
                    c["func"] in d.split(":")[0] for c in cs[:2])]
                if ch:
                    ex.append(f"  - changed in r{later[0]['k']} (slots of {', '.join(sorted({c['func'] for c in cs[:2]}))}): " +
                              "; ".join(ch[:6]))
            shown += 1
            if shown >= 4:
                break
    for cat in ERR_CATS:
        xs = [(p, k, e) for p, k, e in allerrs if e["cat"] == cat]
        if not xs:
            continue
        ex.append(f"\n## {cat}\n")
        seen = set()
        for p, k, e in xs:
            if (p, e["sub"]) in seen:
                continue
            seen.add((p, e["sub"]))
            rs = projects[p]
            i0 = next(i for i, r in enumerate(rs) if r["k"] == k)
            after = slot_in_raw(rs[i0 + 1]["raw"], e["text"]) if i0 + 1 < len(rs) else "(no next round)"
            before = slot_in_raw(rs[i0]["raw"], e["text"])
            ex.append(f"- **{p}** r{k} [{e['sub']}]: {e['text'][:260]}\n  - before: `{before}`\n  - after (r{k + 1}, {rs[i0 + 1]['status'] if i0 + 1 < len(rs) else '-'}): `{after}`")
    open(os.path.join(HERE, "examples.md"), "w").write("\n".join(ex) + "\n")

    plots(comp, res_rows)
    print("\n".join(out))
    print(f"\nunclassified: cores {len(uc)}/{len(allcores)}, errors {len(ue)}/{len(allerrs)}")


SHORT = {
    "NULL / Option": "NULL/Option",
    "integer range / signedness": "int range/sign",
    "integer width": "int width",
    "operator Rust lacks": "Op",
    "mutability": "mutability",
    "owned vs borrowed": "owned/borrowed",
    "reference depth (T vs &T)": "ref depth",
    "Rc<RefCell<>> vs plain / &mut": "Rc<RefCell>",
    "slice vs single element": "slice/elem",
    "Vec vs slice": "Vec/slice",
    "string vs bytes": "str/bytes",
    "array layout (length, scalar vs bytes)": "array layout",
    "generics": "generics",
    "enum / named type vs integer": "enum/int",
    "sum type (enum wrapper) vs reference": "sum type",
    "void* as bytes (type-erased callback)": "void* bytes",
    "relation: unparseable syntax": "rel syntax",
    "relation: unknown name": "rel unknown name",
    "unknown struct (not a C struct)": "unknown struct",
    "tuple / varargs needs a relation": "needs relation",
    "generics declaration": "generics decl",
    "signature shape (len_of, void result)": "sig shape",
}


def short(c):
    return SHORT.get(c, c)


def diff_types(a, b):
    out = []
    for lab in list(dict.fromkeys(list(a["types"]) + list(b["types"]))):
        ta, tb = slot_type(a, lab), slot_type(b, lab)
        if ta != tb:
            out.append(f"{lab}: `{ta}` → `{tb}`")
    return out


def rels(raw):
    """slot key -> relation text, for every slot of a raw proposal that carries a relation."""
    out = {}
    for sn, sd in raw.get("structs", {}).items():
        for f, v in sd.get("fields", {}).items():
            if isinstance(v, dict) and "relation" in v:
                out[f"struct {sn}.{f}"] = v["relation"]
    for fn, fd in raw.get("functions", {}).items():
        for part in ("params", "locals"):
            for n, v in (fd.get(part) or {}).items():
                if isinstance(v, dict) and "relation" in v:
                    out[f"{fn}: {n}"] = v["relation"]
        for part in ("ret", "signature"):
            v = fd.get(part)
            if isinstance(v, dict) and "relation" in v:
                out[f"{fn}: {part}"] = v["relation"]
    return out


def rel_kind(r):
    r = r.strip()
    if r == "true":
        return "trivial (`true`)"
    if re.fullmatch(r"\*?(\w+)' == \*?\1(\[0\])?", r):
        return "identity-like (`x' == x`, `x' == x[0]`)"
    if re.fullmatch(r"(\w+)' == \1\[0\.\.[^\]]+\]", r):
        return "slice view (`x' == x[0..n]`)"
    return "other"


def raw_slot(raw, lab):
    m = re.fullmatch(r"Γ\((\w+)(?:<[^>]*>)?\.(\w+)\)", lab)
    if m:
        for cn, sd in raw.get("structs", {}).items():
            if sd.get("rust", cn).split("<")[0] == m.group(1) or cn == m.group(1):
                return sd.get("fields", {}).get(m.group(2))
        return None
    m = re.fullmatch(r"Γ\((\w+)\) in (\w+)", lab)
    if m:
        f = raw.get("functions", {}).get(m.group(2), {})
        return f.get("params", {}).get(m.group(1), f.get("locals", {}).get(m.group(1)))
    m = re.fullmatch(r"τout\((\w+)\)", lab)
    if m:
        return raw.get("functions", {}).get(m.group(1), {}).get("ret")
    return None


def slot_type(r, lab):
    t = r["types"].get(lab)
    if t is None:
        t = raw_slot(r["raw"], lab)
        if isinstance(t, dict):
            t = f"{t.get('type')} with relation {t.get('relation')!r}" if "relation" in t else json.dumps(t)
    return t if t is not None else "(slot gone)"


def slot_in_raw(raw, err):
    """Find the slot an error names in a raw proposal (round<k>.json)."""
    m = re.match(r"structs: (\w+)\.(\w+):", err)
    if m:
        s = raw.get("structs", {}).get(m.group(1), {})
        return s.get("fields", {}).get(m.group(2), "(gone)")
    m = re.match(r"structs: (\w+) is not", err)
    if m:
        return "struct " + m.group(1) + (" present" if m.group(1) in raw.get("structs", {}) else " removed")
    m = re.match(r"(\w+): (?:Γ\((\w+)\) in \w+|τout\((\w+)\)|τin\((\w+)\))", err)
    if m:
        f = raw.get("functions", {}).get(m.group(1), {})
        if m.group(2):
            n = m.group(2)
            return f.get("params", {}).get(n, f.get("locals", {}).get(n, "(gone)"))
        if m.group(3):
            return f.get("ret", "(gone)")
        return f.get("params", "(gone)")
    m = re.match(r"(\w+): ", err)
    if m:
        f = raw.get("functions", {}).get(m.group(1), {})
        return {k: v for k, v in f.items() if k in ("params", "ret", "generics")}
    return "?"


def plots(comp, res_rows):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    surface, ink, ink2, grid = "#fcfcfb", "#0b0b0b", "#52514e", "#e4e3df"
    series = ["#2a78d6", "#eb6834", "#1baf7a", "#eda100", "#e87ba4", "#008300", "#4a3aa7"]
    other = "#a8a7a1"
    plt.rcParams.update({"font.size": 10, "axes.edgecolor": grid, "axes.labelcolor": ink2,
                         "xtick.color": ink2, "ytick.color": ink2, "figure.facecolor": surface,
                         "axes.facecolor": surface})
    ks = sorted(comp)

    # Plot 1: projects with each category per round (small multiples: cores | invalid errors)
    fig, axes = plt.subplots(1, 2, figsize=(13, 4.8), sharey=False)
    for ax, cats, title in ((axes[0], CORE_CATS, "Rejected projects: cores per round, by mismatch kind"),
                            (axes[1], ERR_CATS, "Invalid projects: errors per round, by kind")):
        tot = collections.Counter()
        for k in ks:
            for c in cats:
                tot[c] += comp[k]["cnt"][c]
        top = [c for c, n in tot.most_common() if n][:6]
        rest = [c for c in cats if c not in top]
        bottoms = [0] * len(ks)
        for i, c in enumerate(top + ["Other"]):
            vals = [sum(comp[k]["cnt"][x] for x in rest) if c == "Other" else comp[k]["cnt"][c] for k in ks]
            if not any(vals):
                continue
            ax.bar(ks, vals, bottom=bottoms, color=other if c == "Other" else series[i], label=short(c),
                   width=0.7, edgecolor=surface, linewidth=1.5)
            bottoms = [b + v for b, v in zip(bottoms, vals)]
        for k, b in zip(ks, bottoms):
            if b:
                ax.text(k, b + max(bottoms) * 0.01, str(b), ha="center", va="bottom", fontsize=8, color=ink2)
        ax.set_xticks(ks)
        ax.set_xticklabels([f"{k}" for k in ks])
        ax.set_xlabel("round (1 = propose, 2-11 = repairs)")
        ax.set_title(title, color=ink, fontsize=10.5, loc="left")
        ax.spines[["top", "right"]].set_visible(False)
        ax.yaxis.grid(True, color=grid, linewidth=0.8)
        ax.set_axisbelow(True)
        ax.legend(frameon=False, fontsize=8.5, labelcolor=ink2)
    axes[0].set_ylabel("count")
    fig.tight_layout()
    fig.savefig(os.path.join(HERE, "categories_per_round.png"), dpi=150)
    plt.close(fig)

    # Plot 2: share resolved after one repair and mean rounds to resolve per category
    rows = [r for r in res_rows if r["episodes"] >= 1]
    rows.sort(key=lambda r: (r["share1"] if r["share1"] is not None else -1))
    fig, axes = plt.subplots(1, 2, figsize=(12, 0.38 * len(rows) + 1.4), sharey=True)
    y = range(len(rows))
    labels = [f"{r['cat']}  (n={r['instances']}, {r['projects']}p)" for r in rows]
    col = ["#2a78d6" if r["kind"] == "core" else "#eb6834" for r in rows]
    s1 = [100 * (r["share1"] or 0) for r in rows]
    axes[0].barh(list(y), s1, color=col, height=0.6)
    for yi, v, r in zip(y, s1, rows):
        axes[0].text(v + 1, yi, f"{v:.0f}%", va="center", fontsize=8, color=ink2)
    axes[0].set_yticks(list(y))
    axes[0].set_yticklabels(labels, fontsize=8.5)
    axes[0].set_xlim(0, 112)
    axes[0].set_xlabel("instances resolved by the next round (%)")
    axes[0].set_title("Resolved after one repair", loc="left", fontsize=10.5, color=ink)
    mr = [r["mean"] or 0 for r in rows]
    axes[1].barh(list(y), mr, color=col, height=0.6)
    for yi, v, r in zip(y, mr, rows):
        lab = f"{v:.1f}" + (f"  ({r['never']} never)" if r["never"] else "")
        axes[1].text(v + 0.05, yi, lab, va="center", fontsize=8, color=ink2)
    axes[1].set_xlabel("mean repairs until gone (resolved episodes)")
    axes[1].set_title("Rounds to resolve", loc="left", fontsize=10.5, color=ink)
    axes[1].set_xlim(0, max(mr) * 1.45 + 0.5)
    for ax in axes:
        ax.spines[["top", "right"]].set_visible(False)
        ax.xaxis.grid(True, color=grid, linewidth=0.8)
        ax.set_axisbelow(True)
    from matplotlib.patches import Patch
    axes[1].legend(handles=[Patch(color="#2a78d6", label="core (rejected)"), Patch(color="#eb6834", label="invalid error")],
                   frameon=False, fontsize=8.5, loc="lower right", labelcolor=ink2)
    fig.tight_layout()
    fig.savefig(os.path.join(HERE, "resolution_per_category.png"), dpi=150)
    plt.close(fig)


if __name__ == "__main__":
    main()
