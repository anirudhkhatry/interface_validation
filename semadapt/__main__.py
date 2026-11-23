"""Interface-first migration driver.

    python3 -m semadapt migrate PROJECT_DIR [--reset] [--max-rounds K]
    python3 -m semadapt status  PROJECT_DIR
    python3 -m semadapt check   PROJECT_DIR          # re-run checks A–D on the current contracts
            [--backend z3|cbmc]                      # C semantics: cfront + z3 (default) or CBMC

State lives in PROJECT_DIR/.migration/state.json, LLM prompts/responses in
PROJECT_DIR/.migration/llm/ (see docs/llm.md for providers; without llm.toml the offline
`recorded` provider is used: missing responses are requested by writing the prompt to
`.migration/llm/prompts/<id>.txt` and are read back from `.migration/llm/manual/<id>.txt`).
The run stops whenever it has to wait for an LLM and resumes from the saved state.
"""
from __future__ import annotations

import argparse
import shutil
from pathlib import Path

from .checks import run_checks
from .implement import assemble, implementation_loop
from .interface import init_state, interface_loop
from .llm import load_config, make_client
from .project import load_project
from .state import MigrationState


def _paths(root: Path):
    mig = root / ".migration"
    return mig, mig / "state.json", mig / "llm"


def _client(cache_dir: Path, config: str | None):
    cfg = load_config(config)
    cfg.cache_dir = str(cache_dir)
    return make_client(cfg), cfg


def migrate(root: Path, reset=False, max_rounds=5, config=None, log=print, backend=None) -> str:
    project = load_project(root)
    if backend:
        project.backend = backend
    mig, state_path, cache = _paths(root)
    if reset and mig.exists():
        state_path.unlink(missing_ok=True)
    mig.mkdir(exist_ok=True)
    state = MigrationState.load(state_path) if state_path.exists() else init_state(project)
    client, cfg = _client(cache, config)
    log(f"LLM provider: {cfg.provider} ({cfg.model}), batch={cfg.batch}")
    log(project.summary())
    try:
        status = interface_loop(project, state, client, cache, max_rounds=max_rounds, log=log)
        log(f"interface loop: {status}")
        if status == "frozen":
            status = implementation_loop(project, state, client, cache, log=log)
            log(f"implementation loop: {status}")
            if status == "escalate":
                status = interface_loop(project, state, client, cache, max_rounds=max_rounds, log=log)
        if status == "passing":
            out = root / ".migration" / "lib.rs"
            out.write_text(assemble(project, state).source)
            log(f"migrated crate written to {out}")
    finally:
        state.save(state_path)
    log(state.table())
    if state.pending_batches:
        log("waiting for LLM responses:")
        for b in state.pending_batches:
            log(f"  {b['request']}: prompt {cache / 'prompts' / (b['request'] + '.txt')}")
    return status


def main():
    ap = argparse.ArgumentParser(prog="semadapt", description="interface-first C->Rust migration")
    ap.add_argument("command", choices=["migrate", "status", "check"])
    ap.add_argument("project")
    ap.add_argument("--reset", action="store_true", help="discard the saved migration state")
    ap.add_argument("--max-rounds", type=int, default=5)
    ap.add_argument("--config", help="LLM config file (default: llm.toml / SEMADAPT_LLM_CONFIG)")
    ap.add_argument("--check-timeout", type=float, default=None,
                    help="seconds per check obligation: each ends as counterexample, valid, or timeout (default 30)")
    ap.add_argument("--assumptions", action="store_true",
                    help="check: also report which requires clauses each function needs (re-runs its checks)")
    ap.add_argument("--backend", choices=["z3", "cbmc"], default=None,
                    help="C semantics for the checks (default: migration.json `backend`, else z3)")
    a = ap.parse_args()
    if a.check_timeout is not None:
        from . import checks
        checks.CHECK_TIMEOUT_S = a.check_timeout
    root = Path(a.project)
    if a.command == "migrate":
        migrate(root, a.reset, a.max_rounds, a.config, backend=a.backend)
    else:
        _, state_path, _ = _paths(root)
        state = MigrationState.load(state_path)
        if a.command == "check":
            project = load_project(root)
            if a.backend:
                project.backend = a.backend
            for f in run_checks(project, state):
                print(f)
            if a.assumptions:
                from .checks import assumption_report
                for name in state.functions:
                    assumption_report(project, state, name)
            state.save(state_path)
        print(state.table())
        from .checks import format_assumptions
        for fs in state.functions.values():
            if fs.assumptions:
                print(f"assumptions of {fs.name}:\n" + format_assumptions(fs.assumptions))
        for line in state.log[-15:]:
            print(line)


if __name__ == "__main__":
    main()
