"""Migration-type checking without an LLM in the loop: the proposals are written by hand (or by an
oracle outside this tool) and each round is checked here.

    python3 -m semadapt.mtypes lower  SRC [--functions f,g]      # the small-language bodies
    python3 -m semadapt.mtypes prompt SRC [--functions f,g]      # the propose prompt for the oracle
    python3 -m semadapt.mtypes check  SRC PROPOSAL.json [--rustc] [--functions f,g] [--out DIR]
    python3 -m semadapt.mtypes stubs  SRC PROPOSAL.json --out DIR  # the interface as a crate, cargo check

SRC is a .c file or a project directory. `check` prints the constraints, the verdict, the minimal
cores with counterexamples, the soft constraints, unchecked calls and (when accepted) the Rust
signatures; if rejected it also prints the repair prompt. `--out DIR` writes report.txt,
report.json and (if rejected) repair_prompt.txt there. Exit status: 0 accepted, 1 rejected,
2 invalid proposal or unknown.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from . import check_proposal, load, lower_source
from .report import lowered_text, propose_prompt, repair_prompt


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="semadapt.mtypes", description="check migration-type proposals")
    ap.add_argument("command", choices=["lower", "prompt", "check", "stubs"])
    ap.add_argument("source")
    ap.add_argument("proposal", nargs="?")
    ap.add_argument("--functions", help="comma-separated subset of functions")
    ap.add_argument("--rustc", action="store_true", help="compile signature stubs with rustc when accepted")
    ap.add_argument("--out", help="directory for report.txt / report.json / repair_prompt.txt")
    ap.add_argument("--target", choices=["lp64", "ilp32"], default="lp64",
                    help="data model: C long / size_t and Rust usize are 64-bit (lp64) or 32-bit (ilp32)")
    ap.add_argument("--allow-unsafe", action="store_true",
                    help="raw pointers / c_void / libc types are only listed (default: they make a proposal invalid)")
    ap.add_argument("--pin", action="store_true",
                    help="pin the signatures of the project's rust_interface/ (fixed facts; cores blame only free slots)")
    a = ap.parse_args(argv)
    from .core import set_target
    set_target(a.target)
    source = load(a.source)
    names = a.functions.split(",") if a.functions else None
    funcs = lower_source(source, names)
    for h, why in source.skipped.items():
        print(f"note: header {h} left out: {why}", file=sys.stderr)
    if a.command == "lower":
        print(lowered_text(funcs))
        return 0
    entries = {}
    if a.pin:
        from .pinned import pinned_entries
        entries, notes = pinned_entries(a.source, funcs)
        for n in notes:
            print(f"note: {n}", file=sys.stderr)
    if a.command == "prompt":
        print(propose_prompt(funcs, source.text, source.skipped))
        if entries:
            print("\n# Fixed Rust interface (these signatures are given; type everything else consistently)")
            for c, e in entries.items():
                print(f"{c}: {e['rust']}   = {json.dumps({k: v for k, v in e.items() if k != 'rust'})}")
        return 0
    if not a.proposal:
        ap.error("check needs a PROPOSAL.json")
    doc = json.loads(Path(a.proposal).read_text())
    doc.pop("expect", None), doc.pop("why", None)
    if entries:
        from .pinned import pin
        doc, msgs = pin(doc, entries)
        for m_ in msgs:
            print(f"pinned: {m_}")
    text, js, res, pr, gen = check_proposal(funcs, doc, rustc=a.rustc, safe=not a.allow_unsafe, source=source)
    if a.command == "stubs":
        from .stubs import build
        if not a.out:
            ap.error("stubs needs --out DIR (the crate is written there)")
        if res.status != "accepted":
            print(f"the proposal is {res.status}: building its signatures anyway", file=sys.stderr)
        b = build(doc, js.get("signatures", []), Path(a.out), Path(a.source).name)
        print(f"{a.out}: {'compiles' if b.ok else 'does not compile'}"
              + (f"; stubbed (not defined by the interface): {', '.join(b.external)}" if b.external else ""))
        for e in b.errors:
            print(f"  [{e['code']}] {e['message']}\n      {e['line']}")
        return 0 if b.ok else 1
    print(text)
    repair = repair_prompt(res, pr, gen, doc) if res.status == "rejected" else None
    if repair:
        print("\n# Repair prompt\n" + repair)
    if a.out:
        out = Path(a.out)
        out.mkdir(parents=True, exist_ok=True)
        (out / "report.txt").write_text(text + "\n")
        (out / "report.json").write_text(json.dumps(js, indent=2) + "\n")
        if repair:
            (out / "repair_prompt.txt").write_text(repair + "\n")
    return {"accepted": 0, "rejected": 1}.get(res.status, 2)


if __name__ == "__main__":
    sys.exit(main())
