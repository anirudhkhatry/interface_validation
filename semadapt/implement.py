"""Implementation loop (README-2 phases 3–5) under frozen contracts.

    candidate target function -> rustc -> mechanically migrated tests -> repair body -> retest

* Every function still lacking a passing implementation gets one LLM request per round;
  all requests of a round go out as ONE batch.
* The crate is assembled (type declarations + functions in callee-first order) and
  compiled; compiler errors are attributed to functions by line span.
* Tests are derived from the SOURCE only (source mutants, adapter counterfactuals, and
  inputs where C's defined wrap-around happens — a C→Rust-specific gap),
  their expected values come from executing C, and they are migrated mechanically:
  `assert f_t(alpha(x)) == beta(x, f_s(x))` — no LLM touches a test.
* Contracts are never changed here. An LLM answer starting with `CONTRACT_INADEQUATE`
  escalates back to the interface loop (README-2 escalation rule).
"""
from __future__ import annotations

import os
import re
import subprocess
import tempfile
from dataclasses import dataclass, field
from pathlib import Path

from .checker import Problem
from .llm import Request
from .project import Project
from .rustfront import RFunction, RProgram
from .state import MigrationState
from .syntax import parse_struct_decls, print_signature, print_struct_decls
from .transport import render_rust_test, transport

SYSTEM = ("You are an expert Rust engineer implementing one function of a C-to-Rust migration "
          "under a fixed interface contract. Reply with a single ```rust code block.")


def impl_request(project: Project, state: MigrationState, fname: str, rnd: int, feedback: str = "") -> Request:
    from .interface import DSL_GUIDE, c_source_of
    fs = state.functions[fname]
    callees = [c for c in project.callees(fname) if state.functions[c].contract]
    calls = "\n".join(f"  {state.functions[c].contract.target}   // contract:\n" +
                      "\n".join("      " + l for l in state.functions[c].contract.text().splitlines())
                      for c in callees) or "  (none)"
    from .conversions import rust_helpers
    convs = [h for h in rust_helpers(project, state) if h["caller"] == fname]
    if convs:
        feedback = ("\nConversions on data flows (verified against the contracts; already defined in the crate, "
                    "apply them exactly):\n" + "\n".join(f"  {h['source'].replace(chr(10), chr(10) + '  ')}\n    -> {h['call']}"
                                                          for h in convs) + "\n" + feedback)
    prompt = f"""Implement the Rust function below. Its interface and the mapping from the C function
are FROZEN: implement exactly `{fs.contract.target}` so that for every valid C input x,
f_t(alpha(x)) == beta(x, f_s(x)).

{DSL_GUIDE}

Rust types (already defined in the crate, do not redefine them):
{state.types}

Contract for {fname}:
{fs.contract.text()}

Other crate functions you may call (already implemented under their own contracts):
{calls}

C source of {fname}:
{c_source_of(project, fname)}
{feedback}
Rules: write only the function (no struct definitions, no tests, no main). Use safe Rust.
If the contract cannot be implemented as stated, reply with a line starting with
CONTRACT_INADEQUATE: followed by the reason, instead of code."""
    return Request(f"impl-{project.name}-{fname}-r{rnd}", prompt, SYSTEM, max_tokens=4000)


def extract_code(text: str) -> str:
    m = re.search(r"```(?:rust)?\s*(.*?)```", text, re.S)
    return (m.group(1) if m else text).strip()


@dataclass
class Crate:
    source: str
    spans: dict = field(default_factory=dict)   # fname -> (first line, last line), 1-based


def assemble(project: Project, state: MigrationState) -> Crate:
    from .conversions import rust_helpers
    structs = parse_struct_decls(state.types)
    parts = [print_struct_decls(structs), ""]
    for h in rust_helpers(project, state):     # verified conversions on data flows (M4)
        parts += [h["source"], ""]
    spans = {}
    for f in project.topo_order():
        code = state.functions[f].implementation
        if not code:
            continue
        start = sum(p.count("\n") + 1 for p in parts) + 1
        parts.append(code)
        spans[f] = (start, start + code.count("\n"))
        parts.append("")
    return Crate("\n".join(parts), spans)


def compile_crate(crate: Crate) -> dict:
    """{fname: compiler error text} (empty if it compiles)."""
    with tempfile.TemporaryDirectory() as d:
        src = os.path.join(d, "lib.rs")
        Path(src).write_text(crate.source)
        r = subprocess.run(["rustc", "--edition", "2021", "--crate-type", "lib", "-A", "dead_code",
                            "-o", os.path.join(d, "lib.rlib"), src], capture_output=True, text=True)
    if r.returncode == 0:
        return {}
    errs: dict = {}
    for block in re.split(r"\n(?=error)", r.stderr):
        if not block.startswith("error"):
            continue
        m = re.search(r"lib\.rs:(\d+):", block)
        line = int(m.group(1)) if m else 0
        owner = next((f for f, (a, b) in crate.spans.items() if a <= line <= b), "<crate>")
        errs.setdefault(owner, []).append(block.strip())
    return {k: "\n\n".join(v) for k, v in errs.items()}


def contract_problem(project: Project, state: MigrationState, fname: str) -> Problem:
    """A Problem whose target side is only the frozen signature (no Rust parsing needed)."""
    fs = state.functions[fname]
    structs = parse_struct_decls(state.types)
    sig = fs.contract.signature(structs)
    rfn = RFunction(sig.name, [(n, t, False) for n, t in sig.params], sig.ret, None)
    rprog = RProgram({sig.name: rfn}, "")
    rprog.structs = structs
    return Problem(project.program, fname, rprog, sig.name, N=project.N)


@dataclass
class TestSuite:
    fname: str
    tests: list                      # RustTest
    sources: dict                    # test name -> origin description


def derive_tests(project: Project, state: MigrationState, fname: str, max_tests: int = 12) -> TestSuite:
    """Mutation-derived and counterfactual source tests, migrated through the contract."""
    from .counterfactual import generate_tests
    from .mutants import generate_mutation_tests
    from .wraps import wrap_tests
    p = contract_problem(project, state, fname)
    m = state.functions[fname].contract.adapter(parse_struct_decls(state.types))
    from .replay import witness_models
    # natively confirmed counterexamples that rejected earlier proposals come first: a body that
    # re-introduces a rejected representation fails them; then wrap-around witnesses (few, and
    # no other source aims at them)
    models = witness_models(state, p, fname)
    models += [(t.model, f"C defines this wrap-around: {t.desc}") for t in wrap_tests(p, m)]
    for t in generate_mutation_tests(p, observe=m):
        models.append((t.model, f"kills source mutant {t.mutant.operator}: {t.mutant.desc}"))
    for t in generate_tests(p, m):
        models.append((t.model, f"counterfactual: {t.mutation}"))
    tests, seen, sources = [], set(), {}
    for model, why in models:
        rt = transport(p, m, model, f"{fname}_{len(tests)}", why)
        if rt is None:
            continue
        key = repr((rt.inputs, rt.expected_ret, rt.expected_post))
        if key in seen:
            continue
        seen.add(key)
        tests.append(rt)
        sources[rt.name] = why
        if len(tests) >= max_tests:
            break
    return TestSuite(fname, tests, sources)


def run_suites(project: Project, state: MigrationState, crate: Crate, suites: list[TestSuite]) -> dict:
    """Compile crate + all migrated tests; {test name: (passed, failure output)}."""
    bodies = []
    for s in suites:
        p = contract_problem(project, state, s.fname)
        bodies += [render_rust_test(p, t) for t in s.tests]
    module = ("\n#[cfg(test)]\n#[allow(unused_mut, unused_parens)]\nmod transported {\n    use super::*;\n\n"
              + "\n\n".join(bodies) + "\n}\n")
    with tempfile.TemporaryDirectory() as d:
        src = os.path.join(d, "lib.rs")
        Path(src).write_text("#![allow(dead_code, unused_variables)]\n" + crate.source + module)
        exe = os.path.join(d, "tests")
        c = subprocess.run(["rustc", "--edition", "2021", "--test", "-C", "overflow-checks=on", "-o", exe, src],
                           capture_output=True, text=True)
        if c.returncode != 0:
            raise RuntimeError("migrated tests do not compile:\n" + c.stderr[-3000:])
        r = subprocess.run([exe, "--test-threads=1"], capture_output=True, text=True, timeout=300)
    results = {}
    for m in re.finditer(r"^test transported::(\w+) \.\.\. (ok|FAILED)", r.stdout, re.M):
        results[m.group(1)] = [m.group(2) == "ok", ""]
    for m in re.finditer(r"---- transported::(\w+) stdout ----\n(.*?)(?=\n---- |\nfailures:\n)", r.stdout, re.S):
        if m.group(1) in results:
            results[m.group(1)][1] = m.group(2).strip()
    return {k: tuple(v) for k, v in results.items()}


def implementation_loop(project: Project, state: MigrationState, client, cache_dir: Path,
                        max_rounds: int = 4, log=print) -> str:
    """Returns 'passing', 'waiting', 'escalate' or 'stuck'."""
    from .interface import _ask_many
    assert state.frozen(), "implementation requires frozen contracts"
    feedback: dict = {f: state.functions[f].feedback for f in state.functions}
    suites = None
    for _ in range(max_rounds):
        rnd = state.impl_round   # persisted: request ids stay unique across resumed runs
        todo = [f for f, fs in state.functions.items() if fs.implementation_status != "passing_tests"]
        if not todo and suites is not None:
            return "passing"
        reqs = {f: impl_request(project, state, f, rnd, feedback[f]) for f in todo
                if state.functions[f].implementation is None or feedback[f]}
        if reqs:
            answers = _ask_many(client, list(reqs.values()), cache_dir, state)
            if answers is None:
                for f in feedback:
                    state.functions[f].feedback = feedback[f]   # resume needs it
                return "waiting"
            for f, req in reqs.items():
                text = answers[req.id]
                if text.strip().startswith("CONTRACT_INADEQUATE"):
                    state.note(f"{f}: implementer reports the contract inadequate: {text.strip()[:200]}")
                    state.functions[f].frozen = False
                    state.functions[f].mapping_status = "proposed"
                    return "escalate"
                state.functions[f].implementation = extract_code(text)
                state.functions[f].implementation_status = "compiling"
            log(f"impl round {rnd}: received {len(reqs)} implementation(s) in one batch: {sorted(reqs)}")
        state.impl_round += 1
        crate = assemble(project, state)
        errors = compile_crate(crate)
        if errors:
            for f, e in errors.items():
                log(f"impl round {rnd}: {f} does not compile")
                if f in feedback:
                    feedback[f] = f"\nYour previous version did not compile:\n{state.functions[f].implementation}\n" \
                                  f"rustc said:\n{e[:2000]}\n"
            continue
        if suites is None:
            suites = [derive_tests(project, state, f) for f in project.topo_order()]
            for s in suites:
                log(f"impl round {rnd}: {len(s.tests)} migrated test(s) for {s.fname}")
        results = run_suites(project, state, crate, suites)
        all_ok = True
        for s in suites:
            failing = [t for t in s.tests if not results.get(t.name, (False, ""))[0]]
            fs = state.functions[s.fname]
            if failing:
                all_ok = False
                fs.implementation_status = "failing_tests"
                p = contract_problem(project, state, s.fname)
                shown = "\n\n".join(f"{render_rust_test(p, t)}\n// failure: {results.get(t.name, (0, 'not run'))[1][:400]}"
                                    for t in failing[:3])
                feedback[s.fname] = (f"\nYour previous version:\n{fs.implementation}\nfails these tests, which were "
                                     f"derived from the C function's behaviour through the frozen contract:\n{shown}\n")
                log(f"impl round {rnd}: {s.fname}: {len(failing)}/{len(s.tests)} migrated tests fail")
            else:
                fs.implementation_status = "passing_tests"
                feedback[s.fname] = ""
                log(f"impl round {rnd}: {s.fname}: all {len(s.tests)} migrated tests pass")
        if all_ok:
            state.note("all migrated tests pass")
            return "passing"
    return "stuck"
