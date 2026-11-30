"""Build the Rust interface of every accepted project of a run and check that it compiles, without
calling the LLM: the accepted proposal is re-checked (it must still be accepted) and written as a crate
`<project>/interface/{Cargo.toml,src/lib.rs}` (semadapt/mtypes/c_to_rust/stubs.py: the struct mappings,
the enums, every signature the checker prints, opaque stubs for what the interface uses but does not
define), then `cargo check`ed. `<run>/interfaces.json` summarises the projects.

    PYTHONPATH=. python3 -m semadapt.mtypes.c_to_rust.build_interfaces eval/mtypes_types_no_relations [--jobs 40]
"""
from __future__ import annotations

import argparse
import json
import shutil
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

from semadapt.mtypes.c_to_rust import check_proposal, load, lower_source
from semadapt.mtypes.c_to_rust.stubs import build


def one_project(job) -> dict:
    run, p, k = job
    src = load(f"datasets/CRUST_bench/{p}")
    funcs = lower_source(src)
    doc = json.loads((run / p / f"round{k}.json").read_text())
    _, js, res, _, _ = check_proposal(funcs, doc, source=src)
    out = {"project": p, "round": k, "status": res.status}
    if res.status != "accepted":
        return out
    crate = run / p / "interface"
    if crate.exists():
        shutil.rmtree(crate)
    b = build(doc, js.get("signatures", []), crate, p)
    shutil.rmtree(crate / "target", ignore_errors=True)
    (crate / "Cargo.lock").unlink(missing_ok=True)
    out.update(compiles=b.ok, functions=len(js.get("signatures", [])), external=b.external,
               duplicates=b.duplicates, errors=b.errors)
    return out


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("run")
    ap.add_argument("--projects", help="comma-separated (default: every accepted project of the run)")
    ap.add_argument("--jobs", type=int, default=8)
    a = ap.parse_args(argv)
    run = Path(a.run).resolve()      # absolute: cargo runs in the crate, its target dir is crate/target
    st = json.loads((run / "state.json").read_text())["projects"]
    want = a.projects.split(",") if a.projects else sorted(st)
    jobs = []
    for p in want:
        acc = [e["round"] for e in st[p]["history"] if e["status"] == "accepted"]
        if acc:
            jobs.append((run, p, acc[0]))
    with ProcessPoolExecutor(max_workers=a.jobs) as ex:
        rows = list(ex.map(one_project, jobs))
    for r in rows:
        print(f"{r['project']}: round {r['round']} {r['status']}"
              + (f", {r['functions']} functions, {'compiles' if r['compiles'] else 'DOES NOT COMPILE'}"
                 + (f"; stubbed: {', '.join(r['external'])}" if r["external"] else "") if "compiles" in r else ""))
    ok = sum(1 for r in rows if r.get("compiles"))
    summary = {"run": str(run), "accepted": len(rows),
               "still_accepted": sum(1 for r in rows if r["status"] == "accepted"), "compile": ok,
               "projects": rows}
    (run / "interfaces.json").write_text(json.dumps(summary, indent=1) + "\n")
    print(f"{len(rows)} accepted, {summary['still_accepted']} still accepted, {ok} interfaces compile")
    return 0


if __name__ == "__main__":
    main()
