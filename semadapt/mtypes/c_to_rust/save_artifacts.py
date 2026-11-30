"""Write the structured artefacts of a finished propose/check/repair run from its saved proposals,
without calling the LLM: for every `<project>/round<k>.json`, re-check it with today's checker and
write `round<k>.check.json`, and `<project>/lowered.txt` once per project.

    PYTHONPATH=. python3 -m semadapt.mtypes.c_to_rust.save_artifacts eval/mtypes_types_no_relations [--projects a,b] [--jobs 40]

Proposals are checked as the run checked them (pinned parts included).

The saved `round<k>.report.txt` is the checker of the run; the new `.check.json` records the checker
it was made with (`checker.hash`), which differs from the run's if the checker changed since.
"""
from __future__ import annotations

import argparse
import json
import re
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

from semadapt.mtypes.c_to_rust import check_proposal, load, lower_source
from semadapt.mtypes.artifacts import check_record
from semadapt.mtypes.report import lowered_text


def one_project(job) -> str:
    run, p = job
    src = load(f"datasets/CRUST_bench/{p}")
    funcs = lower_source(src)
    (run / p / "lowered.txt").write_text(lowered_text(funcs) + "\n")
    rounds = sorted((int(m.group(1)), f) for f in (run / p).glob("round*.json")
                    if (m := re.fullmatch(r"round(\d+)\.json", f.name)))
    line = []
    for k, f in rounds:
        doc = json.loads(f.read_text())
        _, _, res, pr, gen = check_proposal(funcs, doc, source=src)
        rec = check_record(funcs, doc, res, pr, gen, source=src)
        (run / p / f"round{k}.check.json").write_text(json.dumps(rec, indent=1, default=str, ensure_ascii=False))
        s = rec["summary"]
        line.append(f"r{k} {res.status} ({s['hard_violated']}/{s['hard']} hard violated, {s['cores']} cores, "
                    f"{s['errors']} errors)")
    return f"{p}: " + "; ".join(line)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("run")
    ap.add_argument("--projects", help="comma-separated (default: every project directory of the run)")
    ap.add_argument("--jobs", type=int, default=1, help="projects in parallel")
    a = ap.parse_args(argv)
    run = Path(a.run)
    projects = a.projects.split(",") if a.projects else sorted(
        d.name for d in run.iterdir() if d.is_dir() and any(d.glob("round*.json")))
    jobs = [(run, p) for p in projects]
    if a.jobs > 1:
        with ProcessPoolExecutor(max_workers=a.jobs) as ex:
            for out in ex.map(one_project, jobs):
                print(out, flush=True)
    else:
        for j in jobs:
            print(one_project(j), flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
