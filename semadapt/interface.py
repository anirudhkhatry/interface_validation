"""Interface loop (README-2 phases 1–2): propose contracts globally, check, repair, freeze.

    candidate mappings -> global checks (A–D) -> counterexamples -> repair -> revalidate

Proposals and LLM repairs are JSON documents whose terms use the textual DSL
(`semadapt.syntax`). A deterministic repair, *record widening*, handles the most common
inadequacy — a target struct that drops a source field some consumer or observation
needs: the counterexample shows which source fields distinguish the two collapsed values,
and every contract building that target struct is extended (a global representation
change, as README-2 requires).

LLM rounds are resumable: if a response is not available yet (pending batch, or the
offline `recorded` provider without a recorded answer) the prompt is written to
`<cache>/prompts/<id>.txt`, the state is saved and the loop returns "waiting".
"""
from __future__ import annotations

import json
import re
from pathlib import Path

from pycparser import c_generator

from . import dsl
from .checks import Finding, run_checks
from .llm import Request
from .project import Project
from .state import Contract, FunctionState, MigrationState
from .syntax import (SyntaxError_, parse_struct_decls, parse_term, print_struct_decls, print_term)
from .types import CInt, CStruct, RStruct, rust_of

SYSTEM = ("You are a migration architect planning an interface-first C-to-Rust migration. "
          "You design target interfaces and executable mappings before any Rust code exists. "
          "Answer with exactly one JSON object and nothing else.")

DSL_GUIDE = """Contract language (one contract per C function f):
  f_t(alpha(x)) == beta(x, f_s(x))   for every C input x satisfying `requires`
  target   : the Rust signature, e.g. "fn eligible(p: &Person) -> bool"
  alpha    : for every Rust parameter, a term over the C parameters (pre-state)
  beta_ret : the expected Rust return value, a term that may use Return (the C return value),
             Pre(e) / Post(e) (C memory before / after the call) and the C parameters
  beta_post: for every `&mut` Rust parameter, its expected final value (usually Post(...))
  requires : C preconditions (predicates); obligations: extra transition predicates
  invariants (optional): loop invariants that help prove the obligations for every input size,
             predicates over the C parameters and the loop's variables at the loop head, Pre(e) =
             memory at entry, Post(e) = memory at the loop head, e.g. "Post(Slice(dst, i)) == Pre(Slice(src, i))",
             "total as i128 == Sum(Pre(Slice(data, i)))". They are checked, never trusted.
Terms: variables, integer literals (3, -1, 0xff), *p, e.field, (e as T), (a, b),
  a + b, a - b, a * b, a / b, a % b, a << k, a >> k, a & b, a | b, a ^ b (Rust precedence; exact
  wrapping operations of the operands' type, no C undefined behaviour; / and % need a non-zero divisor),
  Name { field: term, ... } (Rust struct literal), Some(e), None, Ok(e), Err(e),
  If(pred, a, b), Slice(p, n), SliceMut(p, n), VecView(p, len, cap), OptionIf(pred, e),
  Pre(e), Post(e), Return.
Spec terms over a sequence s (e.g. Slice(p, n)): Sum(s) (exact, i128; e.g. Sum(Pre(Slice(d, n))) as u32),
  Strip(s) (leading zeros removed), Count(s, v), Len(s), Set(s) (HashSet<T> / BTreeSet<T>),
  Sorted(s) (Vec<T> in ascending order: equal iff permutations), Reverse(s), Push(s, x), Init(s).
Floats: f32 / f64, literals 1.5, 2e-3, 0.5f32; + - * / % and comparisons; (x as f64), (f as i32) (saturating).
Chars: Rust char; 'a', '\\n'; (b as char) for a C char / uint8_t byte; CharOf(e) for a code point.
Strings (&str / String): CStr(p) (NUL-terminated C string, without the NUL), StrN(p, n) (n bytes at p).
Enums: fieldless enums declared in "types" ("enum Color { Red = 0, Green = 1 }"); EnumOf(Color, e)
  (the variant with discriminant e), Color::Red, (c as i32).
Nullable pointers: NullOr(p, e) = None if p is NULL else Some(e) (Option<T> / Option<Box<T>>);
  EmptyVec = the empty Vec (e.g. If(NonNull(p), VecView(p, n), EmptyVec)).
Predicates: true, false, a == b, a != b, <, <=, >, >=, p && q, p || q, !(p), p => q, ValidRegion(p, n), NonNull(p);
  in obligations also Frame(e) (unchanged) and FrameOutside(p, n) (nothing outside p[0:n] written).
Example (C `int find_first(const int *a, size_t n, int target, size_t *pos)`):
  {"target": "fn find_first(a: &[i32], target: i32) -> Option<usize>",
   "requires": ["ValidRegion(a, n)", "ValidRegion(pos, 1)"],
   "alpha": {"a": "Slice(a, n)", "target": "target"},
   "beta_ret": "If(Return != 0, Some(Post(*pos)), None)", "beta_post": {},
   "obligations": ["Return == 0 => Frame(*pos)"]}
Rust struct types you introduce go in "types" as Rust source, e.g.
  "struct Person { age: i32 }"  (fields: integers, bool, f32/f64, char, String, Vec<T>, declared enums
  and structs)."""


# ------------------------------------------------------------- prompts


def c_source_of(project: Project, fname: str) -> str:
    fn = project.program[fname]
    body = c_generator.CGenerator().visit(fn.body)
    params = ", ".join(f"{t} {n}" for n, t in fn.params)
    req = "".join(f"//@ requires {print_term(r)}\n" for r in fn.requires)
    return f"{req}{fn.ret} {fname}({params})\n{body}"


def struct_source(project: Project) -> str:
    out = []
    for s in getattr(project.program, "structs", {}).values():
        fields = " ".join(f"{t} {n};" for n, t in s.fields)
        out.append(f"struct {s.name} {{ {fields} }};")
    return "\n".join(out)


def propose_request(project: Project, rnd: int) -> Request:
    fixed = "\n".join(f"  {k}: {v}" for k, v in project.fixed_interfaces.items()) or "  (none)"
    obs = "\n".join(f"  {k}: {v}" for k, v in project.observations.items())
    srcs = "\n\n".join(c_source_of(project, f) for f in project.topo_order())
    prompt = f"""Propose target Rust interfaces and contracts for EVERY function of this C project,
globally consistent across call sites, before any Rust code is written.

{DSL_GUIDE}

Externally prescribed interfaces (must be used verbatim):
{fixed}
Observable behaviour that must be preserved (entry point: observables):
{obs}

Project structure:
{project.summary()}

C source:
{struct_source(project)}

{srcs}

Reply with JSON: {{"types": "<Rust struct declarations>",
 "functions": {{"<c function>": {{"target": ..., "requires": [...], "alpha": {{...}},
   "beta_ret": ..., "beta_post": {{...}}, "obligations": [...], "invariants": [...], "rationale": "<one sentence>"}}}}}}"""
    return Request(f"propose-{project.name}-r{rnd}", prompt, SYSTEM, max_tokens=8000, json=True)


def repair_request(project: Project, state: MigrationState, findings: list[Finding], rnd: int) -> Request:
    contracts = "\n\n".join(f"{n}:\n{f.contract.text()}" for n, f in state.functions.items() if f.contract)
    fails = "\n\n".join(str(f) for f in findings if not f.ok)
    prompt = f"""The proposed interface contracts failed source-only validation. Repair the MAPPINGS
(you may change target types and signatures except prescribed ones). Do not write implementations.

{DSL_GUIDE}

Rust types:
{state.types}

Current contracts:
{contracts}

Failed obligations with counterexamples:
{fails}

C source:
{struct_source(project)}
{chr(10).join(c_source_of(project, f) for f in project.topo_order())}

Reply with JSON {{"types": "<all Rust struct declarations>", "functions": {{ only the functions you change }}}}."""
    return Request(f"repair-{project.name}-r{rnd}", prompt, SYSTEM, max_tokens=8000, json=True)


# ------------------------------------------------------------ applying


def _json(text: str) -> dict:
    t = text.strip()
    m = re.search(r"```(?:json)?\s*(.*?)```", t, re.S)
    if m:
        t = m.group(1)
    return json.loads(t)


def apply_proposal(state: MigrationState, text: str, source: str) -> list[str]:
    """Install contracts from a JSON proposal; returns problems found while parsing."""
    d = _json(text)
    problems = []
    if d.get("types"):
        state.types = d["types"]
    structs = parse_struct_decls(state.types)
    for name, c in d.get("functions", {}).items():
        if name not in state.functions:
            problems.append(f"unknown function {name}")
            continue
        contract = Contract(c["target"], dict(c.get("alpha", {})), c.get("beta_ret", "()"),
                            dict(c.get("beta_post", {})), list(c.get("requires", [])),
                            list(c.get("obligations", [])), c.get("rationale", ""), list(c.get("invariants", [])))
        try:
            contract.signature(structs)
            contract.adapter(structs)
            for i in contract.invariants:
                parse_term(i, structs)
        except (SyntaxError_, KeyError, ValueError) as e:
            problems.append(f"{name}: {e}")
        fs = state.functions[name]
        fs.contract = contract
        fs.mapping_status = "proposed"
        fs.history.append({"round": state.round, "source": source, "contract": contract.text()})
    state.note(f"installed {source} for {sorted(d.get('functions', {}))}" +
               (f"; problems: {problems}" if problems else ""))
    return problems


# ------------------------------------------------------ record widening


def _struct_pairs(obj):
    """Pairs of concretized C struct values of the same type inside a counterexample."""
    found = []

    def walk(o):
        if isinstance(o, dict):
            if "__struct__" in o:
                found.append(o)
            for v in o.values():
                walk(v)
        elif isinstance(o, (list, tuple)):
            for v in o:
                walk(v)
    walk(obj)
    pairs = []
    for i in range(len(found)):
        for j in range(i + 1, len(found)):
            if found[i]["__struct__"] == found[j]["__struct__"] and found[i] != found[j]:
                pairs.append((found[i], found[j]))
    return pairs


def widen_records(project: Project, state: MigrationState, findings: list[Finding]) -> list[str]:
    """Deterministic repair: add the source fields that distinguish collapsed values to every
    target struct built from that source struct. Returns a description of the changes."""
    cstructs = getattr(project.program, "structs", {})
    missing: dict = {}   # C struct name -> {field}
    for f in findings:
        if f.ok or f.check not in "BCD" or not f.counterexample:
            continue
        for a, b in _struct_pairs(f.counterexample):
            for k in a:
                if k != "__struct__" and a.get(k) != b.get(k):
                    missing.setdefault(a["__struct__"], set()).add(k)
    if not missing:
        return []
    structs = parse_struct_decls(state.types)
    changes = []
    new_fields: dict = {}   # Rust struct -> [(field, type)]
    for name, fs in state.functions.items():
        if fs.contract is None:
            continue
        c = fs.contract
        csig = project.program[name].sig
        tc = dsl.TypeChecker(csig, structs)

        def widen(text, mode):
            t = parse_term(text, structs)
            t2 = _widen_term(t, tc, mode, missing, cstructs, new_fields)
            return print_term(t2) if t2 != t else text
        c.alpha = {k: widen(v, "alpha") for k, v in c.alpha.items()}
        c.beta_ret = widen(c.beta_ret, "gamma")
        c.beta_post = {k: widen(v, "gamma") for k, v in c.beta_post.items()}
    for name, _ in new_fields.pop("__relinked__", []):
        changes.append(f"re-link `{name}` to the same-named source field")
    for sname, fields in new_fields.items():
        s = structs[sname]
        have = {n for n, _ in s.fields}
        add = []
        for n, t in fields:  # one entry per struct literal that needed the field: dedupe
            if n not in have:
                have.add(n)
                add.append((n, t))
        structs[sname] = RStruct(sname, tuple(s.fields) + tuple(add))
        changes += [f"struct {sname}: add field `{n}: {t}`" for n, t in add]
    state.types = print_struct_decls(structs)
    # re-print every contract against the widened types
    for fs in state.functions.values():
        if fs.contract is not None:
            fs.history.append({"round": state.round, "source": "record widening", "contract": fs.contract.text()})
    if changes:
        state.note("record widening: " + "; ".join(changes))
    return changes


def _base_struct(tc, base, mode):
    for m in (mode, "state", "gamma"):
        try:
            t = tc.check(base, m)
            return t if isinstance(t, CStruct) else None
        except dsl.AdapterTypeError:
            continue
    return None


def _widen_term(t, tc, mode, missing, cstructs, new_fields):
    if isinstance(t, dsl.StructLit):
        fields = list(t.fields)
        bases = {e.e for _, e in fields if isinstance(e, dsl.Field) and isinstance(e.index, str)}
        if len(bases) == 1:
            base = next(iter(bases))
            st = _base_struct(tc, base, mode)
            if st is not None and st.name in missing:
                have = {n for n, _ in fields}
                for fname in sorted(missing[st.name]):
                    if fname not in have:
                        fields.append((fname, dsl.Field(base, fname)))
                        new_fields.setdefault(t.name, []).append((fname, rust_of(st.field(fname))))
                    else:
                        # re-link: the field exists but does not carry the source field
                        i = next(i for i, (n, _) in enumerate(fields) if n == fname)
                        if fields[i][1] != dsl.Field(base, fname) and fname in dict(st.fields):
                            fields[i] = (fname, dsl.Field(base, fname))
                            new_fields.setdefault("__relinked__", []).append((f"{t.name}.{fname}", None))
        return dsl.StructLit(t.name, tuple((n, _widen_term(e, tc, mode, missing, cstructs, new_fields))
                                           for n, e in fields))
    if isinstance(t, (dsl.Pre, dsl.Post)):
        return type(t)(_widen_term(t.e, tc, "state", missing, cstructs, new_fields))
    kw = {}
    for k, v in t.__dict__.items():
        if isinstance(v, dsl.Term):
            kw[k] = _widen_term(v, tc, mode, missing, cstructs, new_fields)
        elif isinstance(v, tuple):
            kw[k] = tuple(_widen_term(x, tc, mode, missing, cstructs, new_fields) if isinstance(x, dsl.Term) else x
                          for x in v)
        else:
            kw[k] = v
    return type(t)(**kw) if kw else t


# ------------------------------------------------------------------ loop


def init_state(project: Project) -> MigrationState:
    st = MigrationState(project.name, observations=dict(project.observations))
    for f in project.topo_order():
        st.functions[f] = FunctionState(f, str(project.program[f].sig))
    return st


def _ask_many(client, reqs: list[Request], cache_dir: Path, state: MigrationState):
    """One LLM round: all requests go out as ONE batch. Returns {request id: text}, or None
    if some response is not available yet (prompts are written out; the round resumes later)."""
    res = client.run(reqs)
    missing = [r for r in reqs if res.get(r.id) is None or not res[r.id].text]
    if not missing:
        state.pending_batches = [b for b in state.pending_batches if b["request"] not in {r.id for r in reqs}]
        return {r.id: res[r.id].text for r in reqs}
    pdir = cache_dir / "prompts"
    pdir.mkdir(parents=True, exist_ok=True)
    for r in missing:
        (pdir / f"{r.id}.txt").write_text(f"SYSTEM:\n{r.system}\n\nPROMPT:\n{r.prompt}\n")
        if not any(b["request"] == r.id for b in state.pending_batches):
            err = res[r.id].error if res.get(r.id) is not None else "no response"
            state.pending_batches.append({"request": r.id, "status": "waiting", "error": err})
        state.note(f"waiting for LLM response {r.id} (prompt in {pdir / (r.id + '.txt')})")
    return None


def _ask(client, req: Request, cache_dir: Path, state: MigrationState):
    out = _ask_many(client, [req], cache_dir, state)
    return None if out is None else out[req.id]


def _conversions(project: Project, state: MigrationState, client, cache_dir: Path, log) -> str:
    """After freezing: conversions that deterministic construction (check E) did not find are
    asked from the LLM and verified (M4, `conversions.resolve`). 'frozen' or 'waiting'."""
    from .conversions import resolve
    return "frozen" if resolve(project, state, client, cache_dir, log) == "done" else "waiting"


def interface_loop(project: Project, state: MigrationState, client, cache_dir: Path,
                   max_rounds: int = 5, log=print) -> str:
    """Run until the contracts are frozen ('frozen'), the LLM must answer ('waiting'), or
    the round budget is exhausted ('stuck')."""
    if all(f.frozen for f in state.functions.values()) and state.functions:
        return _conversions(project, state, client, cache_dir, log)
    if any(f.contract is None for f in state.functions.values()):
        text = _ask(client, propose_request(project, state.round), cache_dir, state)
        if text is None:
            return "waiting"
        problems = apply_proposal(state, text, "LLM proposal")
        log(f"round {state.round}: installed LLM proposal" + (f" (problems: {problems})" if problems else ""))
    while state.round < max_rounds:
        findings = run_checks(project, state)
        # a refuted conversion or a fan-in failure (check E, no affected function) is repaired on
        # the edge (`conversions.resolve`), not in the contracts
        failed = [f for f in findings if not f.ok and not (f.check == "E" and not f.affected)]
        timeouts = [f for f in findings if f.verdict in ("timeout", "unchecked")]
        log(f"round {state.round}: {len(findings) - len(failed) - len(timeouts)} obligations valid, "
            f"{len(failed)} counterexample(s), {len(timeouts)} timeout(s)")
        for f in failed + timeouts:
            log("  " + str(f).replace("\n", "\n  "))
        if not failed:
            for fs in state.functions.values():
                fs.frozen = True
            for c in state.counterexamples:
                if c.repair_status == "open":
                    c.repair_status = "repaired"
            state.note("no counterexamples; contracts frozen" +
                       (f" ({len(timeouts)} obligation(s) undecided: timeout)" if timeouts else ""))
            return _conversions(project, state, client, cache_dir, log)
        state.round += 1
        changes = widen_records(project, state, findings)
        if changes:
            log(f"round {state.round}: deterministic repair (record widening / re-link): " + "; ".join(changes))
            continue
        text = _ask(client, repair_request(project, state, findings, state.round), cache_dir, state)
        if text is None:
            return "waiting"
        apply_proposal(state, text, "LLM repair")
        log(f"round {state.round}: installed LLM repair")
    return "stuck"
