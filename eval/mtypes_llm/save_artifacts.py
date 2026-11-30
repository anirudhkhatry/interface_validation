"""Write the structured artefacts of a finished propose/check/repair run from its saved proposals,
without calling the LLM: for every `<project>/round<k>.json`, re-check it with today's checker and
write `round<k>.check.json`, and `<project>/lowered.txt` once per project.

    PYTHONPATH=. python3 eval/mtypes_llm/save_artifacts.py eval/mtypes_llm_v4 [--projects a,b] [--jobs 40]

The checker configuration is the run's: the conditions its `state.json` lists as off (`config_off` of
the last start, as run.py --config records it); none listed, every condition on. `--all-on` overrides
that. Proposals are checked as the run checked them (pinned parts included).

The saved `round<k>.report.txt` is the checker of the run; the new `.check.json` records the checker
it was made with (`checker.hash`), which differs from the run's if the checker changed since.
"""
from __future__ import annotations

import argparse
import json
import re
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

from semadapt.mtypes import check_proposal, load, lower_source
from semadapt.mtypes.artifacts import check_record
from semadapt.mtypes.config import CheckerConfig, using
from semadapt.mtypes.report import lowered_text


def run_config(run: Path) -> CheckerConfig | None:
    sp = run / "state.json"
    if not sp.exists():
        return None
    starts = json.loads(sp.read_text()).get("checker") or []
    off = starts[-1].get("config_off", []) if starts else []
    return CheckerConfig().replace(**{n: False for n in off}) if off else None


def one_project(job) -> str:
    run, p, config = job
    src = load(f"datasets/{p}")
    funcs = lower_source(src, config=config)
    (run / p / "lowered.txt").write_text(lowered_text(funcs) + "\n")
    rounds = sorted((int(m.group(1)), f) for f in (run / p).glob("round*.json")
                    if (m := re.fullmatch(r"round(\d+)\.json", f.name)))
    line = []
    for k, f in rounds:
        doc = json.loads(f.read_text())
        _, _, res, pr, gen = check_proposal(funcs, doc, source=src, config=config)
        with using(config):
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
    ap.add_argument("--all-on", action="store_true", help="every condition on, whatever the run used")
    a = ap.parse_args(argv)
    run = Path(a.run)
    config = None if a.all_on else run_config(run)
    print("checker conditions off:", ", ".join(config.off()) if config else "none", flush=True)
    projects = a.projects.split(",") if a.projects else sorted(
        d.name for d in run.iterdir() if d.is_dir() and any(d.glob("round*.json")))
    jobs = [(run, p, config) for p in projects]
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
