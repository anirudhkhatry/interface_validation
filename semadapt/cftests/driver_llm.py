"""An LLM writes a C driver that kills a mutant; the kill is decided by running it, never predicted.

The driver runs on the original library P (twice: a run that differs from itself is
nondeterministic and does not count) and on the mutant P′, with every interface call recorded at
the boundary (record.py). It kills P′ when the recorded observations differ, or when P′ crashes or
times out where P completes. Otherwise the model gets the evidence (compile errors, P's crash, or the
two recordings) and tries again, up to `attempts` times.
"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from pathlib import Path

from ..llm import Request
from . import record
from .mutants import Mutant, patch_contents

PROMPT = (Path(__file__).parent / "prompts" / "killing_driver.md").read_text()
SYSTEM = "You write small, deterministic C programs that exercise a library's interface."
MAX_SOURCE = 60000                       # characters of library source in the prompt


@dataclass
class Attempt:
    driver: str
    outcome: str                         # killed | no_difference | compile | original_failed | nondeterministic | no_reply
    detail: str = ""
    usage: dict = field(default_factory=dict)


@dataclass
class KillResult:
    killed: bool
    kind: str = ""                       # observation | crash
    driver: str = ""
    calls_p: list = field(default_factory=list)
    calls_m: list = field(default_factory=list)
    attempts: list = field(default_factory=list)


def library_source(proj, mutant: Mutant) -> str:
    """Headers and library sources for the prompt; if too long, the headers and the mutated files."""
    files = proj.headers + proj.lib_sources
    text = "\n\n".join(f"// ---- {f}\n{proj.read(f)}" for f in files)
    if len(text) <= MAX_SOURCE:
        return text
    keep = proj.headers + [f for f in proj.lib_sources if f in mutant.files]
    text = "\n\n".join(f"// ---- {f}\n{proj.read(f)}" for f in keep)
    return text[:MAX_SOURCE] + "\n// (truncated)"


def _code(reply: str) -> str | None:
    m = re.findall(r"```(?:c|C)?\s*\n(.*?)```", reply or "", re.S)
    return max(m, key=len) if m else None


def _brief(calls: list, limit: int = 4000) -> str:
    return json.dumps(calls)[:limit]


def try_kill(client, proj, mutant: Mutant, inst, signatures: list, attempts: int = 3) -> KillResult:
    """The LLM loop for one mutant. `inst`: the project's source instrumentation (its `functions` are
    the recorded interface functions; `patch()` instruments the original, `patch(base=mutated)` the
    mutant); `proj`: an rmt.cbench.Project."""
    p_patch = inst.patch()
    m_patch = inst.patch(base=patch_contents(mutant))
    base = PROMPT.format(functions=", ".join(inst.functions), signatures="\n".join(signatures),
                         function=mutant.function, fault_class=mutant.fault_class,
                         semantic_change=mutant.semantic_change, observable_effect=mutant.observable_effect,
                         diff=mutant.diff, source=library_source(proj, mutant))
    prompt = base
    res = KillResult(False)
    for k in range(attempts):
        resp = client.run([Request(f"cft:{mutant.project}:{mutant.id}:{k}", prompt, system=SYSTEM,
                                   max_tokens=16384)])
        r = next(iter(resp.values()))
        driver = _code(r.text)
        if driver is None:
            res.attempts.append(Attempt("", "no_reply", r.error or "no ```c block", r.usage))
            prompt = base + "\n\nYour previous answer had no ```c block. Answer with the program in one ```c block."
            continue
        src = record.HEADER + driver + "\n"
        p1 = proj.run(src, patch=p_patch, stdout_limit=4_000_000, timeout=20)
        if not p1.ok:
            res.attempts.append(Attempt(driver, "compile", p1.detail[-1500:], r.usage))
            prompt = base + f"\n\nYour previous program did not build:\n```\n{p1.detail[-1500:]}\n```\nFix it."
            continue
        if p1.returncode != 0:
            res.attempts.append(Attempt(driver, "original_failed", f"exit {p1.returncode}: {p1.stderr[-800:]}", r.usage))
            prompt = base + (f"\n\nYour previous program did not complete on the ORIGINAL library (exit code "
                             f"{p1.returncode}; stderr: {p1.stderr[-800:]}). Its inputs must be valid for the original.")
            continue
        p2 = proj.run(src, patch=p_patch, stdout_limit=4_000_000, timeout=20)
        c1, c2 = record.calls(p1.stdout), record.calls(p2.stdout)
        if record.observations(c1) != record.observations(c2):
            res.attempts.append(Attempt(driver, "nondeterministic", "", r.usage))
            prompt = base + "\n\nYour previous program gave different recordings on two runs of the original: remove nondeterminism."
            continue
        if not c1:
            res.attempts.append(Attempt(driver, "no_difference", "no interface call was recorded", r.usage))
            prompt = base + f"\n\nYour previous program made no recorded call: it must reach the interface functions ({', '.join(inst.functions)})."
            continue
        pm = proj.run(src, patch=m_patch, stdout_limit=4_000_000, timeout=20)
        cm = record.calls(pm.stdout) if pm.ok else []
        if pm.ok and record.observations(cm) != record.observations(c1):
            res.attempts.append(Attempt(driver, "killed", "observation", r.usage))
            return KillResult(True, "observation", driver, c1, cm, res.attempts)
        if pm.ok and pm.returncode != 0:
            res.attempts.append(Attempt(driver, "killed", f"crash {pm.returncode}", r.usage))
            return KillResult(True, "crash", driver, c1, cm, res.attempts)
        res.attempts.append(Attempt(driver, "no_difference", "", r.usage))
        prompt = base + ("\n\nYour previous program recorded the same calls on both versions:\n"
                         f"original: {_brief(c1)}\nmutant:   {_brief(cm)}\n"
                         "Choose inputs that reach the changed code and make its effect visible in a result or written buffer.")
    res.driver = res.attempts[-1].driver if res.attempts else ""
    return res
