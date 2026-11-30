"""The stage-2 funnel of a run directory (semadapt/counterfactual_tests/run.py output).

    PYTHONPATH=. python3 -m semadapt.counterfactual_tests.report <run dir>

mutants sampled -> killed by an LLM driver (executed on P vs P′) -> with a transported test of a
call that differs on the mutant -> with such a test that compiles against the interface; plus tests,
not-recordable interface functions and not-transportable calls by reason, and the funnel by fault
class. Writes REPORT.md next to the run.
"""
from __future__ import annotations

import collections
import json
import re
import sys
from pathlib import Path


def reason(text: str) -> str:
    t = re.sub(r"`[^`]*`|\b\d+\b", "_", text)
    t = re.sub(r"(for a C|with a length|struct) .*", r"\1 ...", t)
    return t[:90]


def main(run: str):
    root = Path(run)
    rows, totals = [], collections.Counter()
    by_class = collections.defaultdict(collections.Counter)
    untrans, unrec = collections.Counter(), collections.Counter()
    cost = 0.0
    for sp in sorted(root.glob("*/summary.json")):
        s = json.loads(sp.read_text())
        p = s.get("project", sp.parent.name)
        if "verdicts" not in s:
            totals["projects skipped"] += 1
            rows.append((p, s.get("skipped") or s.get("error", "")[:60]))
            continue
        totals["projects"] += 1
        for f, why in (s.get("not_recordable") or {}).items():
            unrec[reason(why)] += 1
        totals["interface functions"] += s.get("interface_functions", 0)
        totals["recorded functions"] += len(s.get("recordable") or [])
        totals["mutants (baseline)"] += s.get("mutants_total", 0)
        totals["mutants applicable"] += s.get("mutants_applicable", 0)
        compiled_killing = set()
        tdir = sp.parent
        ok_tests = s.get("tests_compile", 0)
        totals["tests"] += s.get("tests", 0)
        totals["tests compile"] += ok_tests
        for v in s["verdicts"]:
            if v.get("skipped"):
                totals["mutants skipped (budget)"] += 1
                continue
            fc = v.get("fault_class", "?")
            totals["mutants sampled"] += 1
            by_class[fc]["sampled"] += 1
            cost += v.get("cost", 0) or 0
            if v.get("error"):
                totals["mutants with errors"] += 1
                continue
            if v.get("killed"):
                totals["killed"] += 1
                totals[f"killed ({v.get('kind')})"] += 1
                by_class[fc]["killed"] += 1
                if v.get("killing_tests"):
                    totals["killed, with a transported distinguishing test"] += 1
                    by_class[fc]["with test"] += 1
            for u in v.get("untransportable", []):
                untrans[reason(u["why"])] += 1
        failing = {f["mutant"] for f in s.get("compile_failures", [])}
        for v in s["verdicts"]:
            if v.get("killing_tests") and v["id"] not in failing:
                compiled_killing.add(v["id"])
        n = s.get("mutants_with_compiling_killing_test", 0)
        totals["killed, with a compiling distinguishing test"] += n
        for v in s["verdicts"]:
            if v.get("id") in compiled_killing:
                by_class[v.get("fault_class", "?")]["compiling test"] += 1
        rows.append((p, f"sampled {len(s['verdicts'])}, killed {sum(1 for v in s['verdicts'] if v.get('killed'))}, "
                        f"compiling distinguishing test {n}, tests {s.get('tests', 0)} ({ok_tests} compile)"))
    rj = root / "run.json"
    interfaces = json.loads(rj.read_text()).get("interfaces") if rj.exists() else None
    out = ["# Stage 2 — counterfactual tests" + (f" for the interfaces of `{interfaces}`" if interfaces else ""), "",
           f"Run: `{root}`. LLM cost (as reported by the calls, cached replies included): ${cost:.2f}.", "",
           "| stage | count |", "|---|---|"]
    for k in ("projects", "projects skipped", "interface functions", "recorded functions", "mutants (baseline)",
              "mutants applicable", "mutants sampled", "mutants skipped (budget)", "mutants with errors", "killed",
              "killed (observation)", "killed (crash)", "killed, with a transported distinguishing test",
              "killed, with a compiling distinguishing test", "tests", "tests compile"):
        if totals[k]:
            out.append(f"| {k} | {totals[k]} |")
    out += ["", "## By fault class", "", "| fault class | sampled | killed | with transported test | with compiling test |",
            "|---|---|---|---|---|"]
    for fc, c in sorted(by_class.items(), key=lambda x: -x[1]["sampled"]):
        out.append(f"| {fc} | {c['sampled']} | {c['killed']} | {c['with test']} | {c['compiling test']} |")
    out += ["", "## Interface functions not recorded (by reason)", ""] + \
           [f"- {n} × {r}" for r, n in unrec.most_common(12)]
    out += ["", "## Recorded calls not transported (by reason)", ""] + \
           [f"- {n} × {r}" for r, n in untrans.most_common(12)]
    out += ["", "## Per project", ""] + [f"- {p}: {x}" for p, x in rows]
    (root / "REPORT.md").write_text("\n".join(out) + "\n")
    print("\n".join(out[:40]))


if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit("usage: python3 -m semadapt.counterfactual_tests.report <run dir>")
    main(sys.argv[1])
