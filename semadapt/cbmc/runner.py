"""Running CBMC on a harness (docs/cbmc_backend_plan.md, `runner.py`).

    run(harness_c, sources, unwind, timeout, ...) -> Result(status, ...)

status: "pass" (no goal covered / no property failed), "fail" (some goal covered / property
failed), "timeout", "error" (CBMC could not build or run the harness: a gap, never a verdict).

Two kinds of runs (see harness.py):

* cover   `cbmc --cover cover --show-test-suite`: undefined-behaviour checks become assumptions;
          `goals` maps each goal's line to "satisfied" / "failed", `tests` lists the inputs
          (`__CPROVER_input`) of an execution reaching each satisfied goal;
* assert  `cbmc --trace` with the undefined-behaviour checks (`ub=True`) and/or
          `--unwinding-assertions`: `properties` lists (id, status, description, file, trace).

Allocation: `--no-malloc-may-fail` unless the project states otherwise (`malloc_may_fail`);
the harness's own allocations never fail (`sa_rt_alloc`). Every run records the CBMC command line.
"""
from __future__ import annotations

import json
import os
import resource
import shutil
import subprocess
import tempfile
import time
from dataclasses import dataclass, field
from pathlib import Path

UB_FLAGS = ["--bounds-check", "--pointer-check", "--div-by-zero-check", "--signed-overflow-check",
            "--undefined-shift-check"]
# the harness itself applies __CPROVER_r_ok / same_object to possibly dangling pointers (that is the
# validity question it asks): pointer-primitive checks would turn those questions into assumptions
BASE_FLAGS = ["--no-pointer-primitive-check", "--sat-solver", "cadical"]   # cadical: much faster on spec sums (W1-spec)


def _mem_limit():
    """`SEMADAPT_CBMC_MEM_MB`: address-space limit of each CBMC process (unset: none). A run that
    exceeds it is a resource limit (status "timeout", inconclusive), like a timeout."""
    mb = os.environ.get("SEMADAPT_CBMC_MEM_MB")
    if not mb:
        return None
    lim = int(mb) * 1024 * 1024
    return lambda: resource.setrlimit(resource.RLIMIT_AS, (lim, lim))


def _out_of_memory(p) -> bool:
    err = (p.stderr or "") + (p.stdout or "")[-3000:]
    if "bad_alloc" in err or "out of memory" in err.lower() or p.returncode in (-9, 137):
        return True
    # an abort under the address-space limit is an allocation failure (std::bad_alloc unwinding)
    return p.returncode in (-6, 134, 6) and bool(os.environ.get("SEMADAPT_CBMC_MEM_MB"))


def available() -> bool:
    return shutil.which("cbmc") is not None


@dataclass
class Result:
    status: str                         # pass | fail | timeout | error
    seconds: float = 0.0
    goals: dict = field(default_factory=dict)        # cover: line -> "satisfied" | "failed"
    tests: list = field(default_factory=list)        # cover: [{"goals": [lines], "inputs": [(id, json)]}]
    properties: list = field(default_factory=list)   # assert: [dict(id, status, description, file, line, trace)]
    message: str = ""
    command: str = ""
    keep: str | None = None             # path of the harness file (SEMADAPT_CBMC_KEEP)


MEM_LOOPS = ("memcpy.0", "memmove.0")    # the byte loops of sa_builtins.h


def run(harness_c: str, sources=(), unwind: int = 5, timeout: float = 120.0, mode: str = "cover",
        ub: bool = True, unwinding_assertions: bool = False, malloc_may_fail: bool = False,
        include_dirs=(), mem_unwind: int | None = None) -> Result:
    if not available():
        return Result("error", message="cbmc is not installed")
    keep_dir = os.environ.get("SEMADAPT_CBMC_KEEP")     # keep harness files there (debugging)
    if keep_dir:
        os.makedirs(keep_dir, exist_ok=True)
    d = tempfile.mkdtemp(prefix="sa_cbmc_", dir=keep_dir or None)
    path = Path(d) / "harness.c"
    path.write_text(harness_c)
    cmd = ["cbmc", str(path), "--json-ui", "--unwind", str(unwind)] + BASE_FLAGS
    if mem_unwind:
        cmd += ["--unwindset", ",".join(f"{l}:{mem_unwind}" for l in MEM_LOOPS)]
    cmd += ["--malloc-may-fail", "--malloc-fail-null"] if malloc_may_fail else ["--no-malloc-may-fail"]
    for inc in include_dirs:
        cmd += ["-I", str(inc)]
    if ub:
        cmd += UB_FLAGS
    elif mode == "cover":
        cmd += ["--no-standard-checks"]
    else:     # keep the no-body checks (calls to functions without a body), not the memory checks
        cmd += ["--no-pointer-check", "--no-bounds-check", "--no-div-by-zero-check", "--no-signed-overflow-check",
                "--no-undefined-shift-check"]
    if mode == "cover":
        cmd += ["--cover", "cover", "--show-test-suite"]
    else:
        cmd += ["--trace"]
        if unwinding_assertions:
            cmd += ["--unwinding-assertions"]
    t0 = time.monotonic()
    try:
        p = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout, cwd=d, preexec_fn=_mem_limit())
    except subprocess.TimeoutExpired:
        return Result("timeout", time.monotonic() - t0, message=f"cbmc timed out after {timeout:g}s",
                      command=" ".join(cmd), keep=str(path) if keep_dir else None)
    finally:
        if not keep_dir:
            shutil.rmtree(d, ignore_errors=True)
    secs = time.monotonic() - t0
    res = Result("error", secs, command=" ".join(cmd), keep=str(path) if keep_dir else None)
    try:
        msgs = json.loads(p.stdout)
    except json.JSONDecodeError:
        if _out_of_memory(p):
            res.status = "timeout"
            res.message = (f"cbmc ran out of memory after {secs:.0f}s (exit {p.returncode}"
                           + (f", limit {os.environ['SEMADAPT_CBMC_MEM_MB']} MB" if os.environ.get("SEMADAPT_CBMC_MEM_MB")
                              else "") + ")")
            return res
        res.message = (f"cbmc exited with {p.returncode} " +
                       ("(killed: out of memory?) " if p.returncode < 0 else "") + (p.stderr or p.stdout)[-1500:])
        return res
    errors = [m.get("messageText", "") for m in msgs if isinstance(m, dict) and m.get("messageType") == "ERROR"]
    status_seen = False
    for m in msgs:
        if not isinstance(m, dict):
            continue
        if "goals" in m:
            status_seen = True
            for g in m["goals"]:
                line = int(g.get("sourceLocation", {}).get("line", 0))
                res.goals[line] = g.get("status")
        if "tests" in m:
            for t in m["tests"]:
                covered = [int(_goal_line(m_, msgs)) for m_ in t.get("coveredGoals", [])]
                res.tests.append({"goals": covered, "goal_ids": t.get("coveredGoals", []),
                                  "inputs": [(i["id"], i.get("value")) for i in t.get("inputs", [])]})
        if "result" in m:
            status_seen = True
            for r in m["result"]:
                loc = r.get("sourceLocation", {}) or {}
                res.properties.append({"id": r.get("property"), "status": r.get("status"),
                                       "description": r.get("description", ""), "file": loc.get("file", ""),
                                       "function": loc.get("function", ""), "line": loc.get("line", ""),
                                       "trace": r.get("trace", [])})
    if (errors or not status_seen) and _out_of_memory(p):
        res.status = "timeout"
        res.message = f"cbmc ran out of memory after {secs:.0f}s (exit {p.returncode})"
        return res
    # a call without a prototype bound to a CBMC library model of a different type: CBMC passes no
    # arguments (the model's parameters are nondet), so every result through it is meaningless
    implicit = [m.get("messageText", "").split("'")[1] for m in msgs if isinstance(m, dict)
                and m.get("messageType") == "WARNING"
                and m.get("messageText", "").startswith("implicit function declaration '")
                and "<built-in-library>" in m.get("messageText", "")]
    if implicit:
        errors.append(f"the C calls {', '.join(sorted(set(implicit)))} without a prototype: CBMC binds the call to "
                      "its library model without passing the arguments (add the header)")
    if errors or not status_seen:
        res.message = "; ".join(errors)[-2000:] or (p.stderr or "no result from cbmc")[-2000:]
        return res
    if mode == "cover":
        res.status = "fail" if any(s == "satisfied" for s in res.goals.values()) else "pass"
    else:
        res.status = "fail" if any(r["status"] == "FAILURE" for r in res.properties) else "pass"
    return res


def _goal_line(goal_id: str, msgs) -> str:
    for m in msgs:
        if isinstance(m, dict) and "goals" in m:
            for g in m["goals"]:
                if g.get("goal") == goal_id:
                    return g.get("sourceLocation", {}).get("line", "0")
    return "0"
