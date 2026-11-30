"""Stage 2: counterfactual tests for accepted migration-type interfaces from LLM-written mutant-killing
drivers.

    PYTHONPATH=. python3 -m semadapt.counterfactual_tests.run --projects leftpad,hydra [--mutants 5]
    PYTHONPATH=. python3 -m semadapt.counterfactual_tests.run --all [--mutants 10] [--out DIR]
        [--interfaces RUN_DIR] [--cache-dir DIR] [--cache-only [--replay-normalized]]

Interfaces (`--interfaces`): a run directory of eval/mtypes_llm/run.py, whose `state.json` names the
accepted round of each project and `<project>/round<k>.json` is that proposal; default the 99/100 run
eval/mtypes_types_null_rules_full. The older v4 run (eval/mtypes_llm_v4) has the same layout plus
`summary_check.json`; when that file exists `--all` takes only the projects whose interface compiles
there (as the original stage-2 run did), otherwise every accepted project.

Per project: the recordable interface functions are instrumented in the source (record.py); K
baseline mutants that an interface function reaches are sampled (mutants.py, datasets/CRUST_bench_mutants/<project>/); for
each, the LLM writes a C driver until one kills the mutant on execution (driver_llm.py, built and run
by cbuild.py); every call recorded on the original becomes a Rust test through the migration types
(transport.py); all tests of the project are compiled against the interface crate (crate.py).
Per-mutant artefacts in <out>/<project>/<mutant>/ (driver.c, calls_P.json, calls_Pm.json, tests.rs,
tests.json, verdict.json); <out>/<project>/summary.json; <out>/results.json; <out>/run.json (the
options). Resumable: a mutant with a verdict.json is not run again. Each driver run has its own
working directory (cbuild.py).

LLM: OpenAI MODEL; the key is read from /nas/secrets.env ("openai-key") unless OPENAI_API_KEY is set.
Replies are cached in `--cache-dir` (default llm_cache/ of the tree). `--cache-only` never calls the
LLM: a request not in the cache stops its mutant (no verdict.json is written; the miss is listed in
<out>/<project>/<mutant>/cache_miss.json and results.json) and the run exits 1. Nothing is written
to the cache in that mode. `--replay-normalized` (with --cache-only) also accepts a cached reply to
the same request whose prompt differs only in the scratch build directories gcc's diagnostics name
(`<tmp>/rmt_<name>_<random>/b<n>/`), which no two runs share: needed to replay a run whose drivers
had compile errors.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sys
import tempfile
import threading
import traceback
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from semadapt.llm import LLMConfig, Request, Response, make_client
from semadapt.llm.core import Backend, Cache, Client
from semadapt.mtypes.c_to_rust import check_proposal, load, lower_source
from semadapt.mtypes.c_to_rust.report import rust_signature

from . import mutants as M
from . import record
from .cbuild import Project
from .crate import build_with_tests
from .driver_llm import try_kill
from .transport import Untransportable, render_test

ROOT = Path(__file__).resolve().parents[2]
MODEL = "gpt-6.1-sol"
PRICE = (2.0, 10.0)
INTERFACES = ROOT / "eval" / "mtypes_types_null_rules_full"
OUT = ROOT / "eval" / "counterfactual_tests_runs" / "default"
lock = threading.Lock()
setup_lock = threading.Lock()        # z3 (used by check_proposal) is not thread-safe: one project set up at a time
spent = [0.0]
misses: list = []


def cost(usage: dict) -> float:
    return (usage.get("prompt_tokens", 0) * PRICE[0] + usage.get("completion_tokens", 0) * PRICE[1]) / 1e6


def accepted_doc(interfaces: Path, p: str):
    st = json.loads((interfaces / "state.json").read_text())["projects"].get(p)
    if not st:
        return None
    acc = [e["round"] for e in st["history"] if e["status"] == "accepted"]
    return json.loads((interfaces / p / f"round{acc[0]}.json").read_text()) if acc else None


def all_projects(interfaces: Path) -> list:
    """The projects with an accepted interface (v4: those whose interface compiles, summary_check.json)."""
    sc = interfaces / "summary_check.json"
    if sc.exists():
        return [p for p, ok, _ in json.loads(sc.read_text())["compile"] if ok]
    st = json.loads((interfaces / "state.json").read_text())["projects"]
    return [p for p in sorted(st) if any(e["status"] == "accepted" for e in st[p]["history"])]


# --------------------------------------------------------------------------- cache-only replay

class CacheMiss(Exception):
    pass


BUILD_DIR = re.compile(re.escape(tempfile.gettempdir()) + r"/rmt_[^/\s]+/b\d+/")
FEEDBACK = "\n\nYour previous "                 # driver_llm.try_kill: base prompt + feedback on the last attempt
# feedback quoting the tail of gcc's diagnostics or of the program's stderr ([-1500:] / [-800:] of a
# text that names build directories, so the cut falls elsewhere when their names differ in length)
TRUNCATED = (re.compile(r"(\n\nYour previous program did not build:\n```\n)(.*)(\n```\nFix it\.)", re.S),
             re.compile(r"(\n\nYour previous program did not complete on the ORIGINAL library \(exit code -?\d+; stderr: )(.*)(\)\. Its inputs must be valid for the original\.)", re.S))


def normalized(prompt: str) -> str:
    return BUILD_DIR.sub("<build>/", prompt)


def same_feedback(a: str, b: str) -> bool:
    """Two feedbacks equal up to build directories, or quoting the same text cut at a different start."""
    if normalized(a) == normalized(b):
        return True
    for pat in TRUNCATED:
        ma, mb = pat.fullmatch(a), pat.fullmatch(b)
        if ma and mb and ma.group(1) == mb.group(1) and ma.group(3) == mb.group(3):
            ia, ib = (normalized(m.group(2).split("\n", 1)[-1]) for m in (ma, mb))   # drop the cut line
            if ia and ib and (ia.endswith(ib) or ib.endswith(ia)):
                return True
    return False


class CacheOnlyBackend(Backend):
    """Called only on an exact cache miss (Client looks the cache up first): with `normalize`,
    replays a cached reply to the same request whose prompt differs only in build directories
    (`same_feedback`); else raises CacheMiss. Never calls the network."""
    name = "cache-only"

    def __init__(self, cfg: LLMConfig, normalize: bool):
        self.cfg, self.index, self.ambiguous, self.missed = cfg, {}, 0, {}
        if normalize:
            for f in sorted(Path(cfg.cache_dir).glob("*/*.json")):
                try:
                    rec = json.loads(f.read_text())
                except (OSError, ValueError):
                    continue
                q = rec.get("request") or {}
                if (rec.get("provider"), rec.get("model")) != (cfg.provider, cfg.model) or \
                        not str(q.get("id", "")).startswith("cft:") or rec["response"].get("text") is None:
                    continue
                key, fb = self._split(Request(**q))
                self.index.setdefault(key, []).append((f.stat().st_mtime, fb, rec))

    @staticmethod
    def _split(q: Request):
        i = q.prompt.rfind(FEEDBACK)
        base, fb = (q.prompt, "") if i < 0 else (q.prompt[:i], q.prompt[i:])
        return (q.id, q.system, normalized(base), q.max_tokens, q.temperature, q.json), fb

    def call(self, req: Request) -> Response:
        key, fb = self._split(req)
        hits = [(t, r) for t, f, r in self.index.get(key, []) if same_feedback(f, fb)]
        if not hits:
            self.missed[req.id] = req.prompt
            raise CacheMiss(f"no cached reply for {req.id}")
        if len({r["response"]["text"] for _, r in hits}) > 1:
            self.ambiguous += 1
        r = max(hits, key=lambda x: x[0])[1]["response"]                   # the most recent reply
        return Response(req.id, r["text"], None, dict(r.get("usage", {}), cached=True, replayed_normalized=True))


# --------------------------------------------------------------------------- instrumentation

class Instrumentation:
    """Source-level recording for one project: `patch(files)` instruments the given file contents
    (the original's, or a mutant's on top of them) for the recordable interface functions."""

    def __init__(self, proj, shapes, functions: list):
        self.proj, self.shapes = proj, shapes
        self.files = proj.lib_sources + proj.headers
        self.why: dict = {}
        cands = list(functions)
        self.functions = []
        if self._builds(cands):
            self.functions = cands
        else:                                    # find the functions whose instrumentation breaks the build
            for f in cands:
                if self._builds([f]):
                    self.functions.append(f)
                else:
                    self.why.setdefault(f, "its recording wrapper does not build")
            if self.functions and not self._builds(self.functions):
                self.functions = self.functions[:1] if self._builds(self.functions[:1]) else []
        found = set()
        for rel in self.files:
            found |= set(self._instrument(self.proj.read(rel), self.functions)[1])
        for f in set(functions) - found - set(self.why):
            self.why[f] = "no definition found in the project's sources"
        self.functions = [f for f in self.functions if f in found]

    def _instrument(self, text, functions):
        new, done, why = record.CGen(self.shapes).instrument(text, functions)
        for f, w in why.items():
            self.why.setdefault(f, w)
        return new, done

    def patch(self, functions=None, base: dict | None = None) -> dict:
        functions = self.functions if functions is None else functions
        out = dict(base or {})
        for rel in set(self.files) | set(out):
            text = out.get(rel, None)
            if text is None:
                try:
                    text = self.proj.read(rel)
                except FileNotFoundError:
                    continue
            new, done = self._instrument(text, functions)
            if done:
                out[rel] = new
        return out

    def _builds(self, functions) -> bool:
        if not functions:
            return False
        r = self.proj.run(record.HEADER + "int main(void){return 0;}\n", patch=self.patch(functions))
        return r.ok


# --------------------------------------------------------------------------- one mutant, one project

def run_mutant(client, proj, m, inst, sigs, shapes, out: Path, attempts: int, budget: float) -> dict:
    d = out / m.id
    vp = d / "verdict.json"
    if vp.exists():
        return json.loads(vp.read_text())
    with lock:
        if spent[0] > budget:
            return {"id": m.id, "skipped": "budget"}
    d.mkdir(parents=True, exist_ok=True)
    try:
        k = try_kill(client, proj, m, inst, sigs, attempts)
    except Exception as e:  # noqa: BLE001 — one mutant never stops the project
        v = {"id": m.id, "error": f"{type(e).__name__}: {e}", "trace": traceback.format_exc()[-1500:]}
        vp.write_text(json.dumps(v, indent=1))
        return v
    miss = [a.detail for a in k.attempts if a.outcome == "no_reply" and a.detail.startswith("CacheMiss")]
    if miss:                                     # --cache-only: no verdict, the mutant is not done
        with lock:
            misses.append({"project": m.project, "id": m.id, "miss": miss[0]})
        rid = miss[0].split()[-1]
        prompt = getattr(client.backend, "missed", {}).get(rid)
        (d / "cache_miss.json").write_text(json.dumps({"id": m.id, "attempt": len(k.attempts), "miss": miss[0],
                                                       "prompt": prompt}, indent=1))
        return {"id": m.id, "error": f"cache miss: {miss[0]}"}
    c = sum(cost(a.usage) for a in k.attempts)
    with lock:
        spent[0] += c
    tests, untrans, killing = [], [], 0
    if k.killed:
        (d / "driver.c").write_text(k.driver)
        (d / "calls_P.json").write_text(json.dumps(k.calls_p, indent=1))
        (d / "calls_Pm.json").write_text(json.dumps(k.calls_m, indent=1))
        obs_m = set(record.observations(k.calls_m))
        seen = set()
        for i, call in enumerate(k.calls_p):
            key = json.dumps(call, sort_keys=True)
            if key in seen or call.get("f") not in inst.functions or "ret" not in call:
                continue
            seen.add(key)
            differs = record.observations([call])[0] not in obs_m
            try:
                tests.append({"test": render_test(f"{m.id}_{i}", call["f"], shapes.params(call["f"]), shapes.ret(call["f"]),
                                                  call, f"{m.id} ({m.fault_class}) call {i}{' — differs on the mutant' if differs else ''}"),
                              "differs": differs})
                killing += differs
            except (Untransportable, KeyError, record.Unrecordable) as e:
                untrans.append({"call": i, "f": call.get("f"), "why": str(e), "differs": differs})
        (d / "tests.rs").write_text("\n\n".join(t["test"] for t in tests))
    v = {"id": m.id, "function": m.function, "fault_class": m.fault_class, "killed": k.killed, "kind": k.kind,
         "attempts": [{"outcome": a.outcome, "detail": a.detail[:500]} for a in k.attempts], "cost": round(c, 4),
         "calls": len(k.calls_p), "tests": len(tests), "killing_tests": killing, "untransportable": untrans}
    (d / "tests.json").write_text(json.dumps(tests, indent=1))
    vp.write_text(json.dumps(v, indent=1))
    return v


def run_project(client, interfaces: Path, p: str, out_root: Path, k: int, attempts: int, budget: float,
                workers: int, seed: int = 0) -> dict:
    out = out_root / p
    out.mkdir(parents=True, exist_ok=True)
    doc = accepted_doc(interfaces, p)
    if doc is None:
        return {"project": p, "skipped": "no accepted interface"}
    with setup_lock:
        src = load(ROOT / "datasets" / "CRUST_bench" / p)
        funcs = lower_source(src)
        _, js, res, pr, _ = check_proposal(funcs, doc, source=src)
        shapes = record.Shapes(doc, funcs)
    # the interface as the run that proposed it accepted it: if this checker no longer accepts it
    # (an older run's proposal), its signatures are rendered the same way regardless
    sigs = js["signatures"] if res.status == "accepted" else \
        [rust_signature(f, funcs[f], pr) for f in funcs if f in pr.positional]
    name = M.baseline_name(p)
    if name is None:
        return {"project": p, "skipped": "no baseline mutants"}
    proj = Project(p, label=name)
    cands = [f for f in (doc.get("functions") or {}) if f in funcs and funcs[f].has_body]
    inst = Instrumentation(proj, shapes, cands)
    functions, why = inst.functions, inst.why
    all_m = M.load(p)
    appl = M.applicable(all_m, set(functions))
    chosen = M.sample(appl, k, seed)
    summary = {"project": p, "mutants_total": len(all_m), "mutants_applicable": len(appl), "sampled": len(chosen),
               "interface_functions": len(cands), "recordable": functions, "not_recordable": why}
    if res.status != "accepted":
        summary["checker_now"] = res.status
    with ThreadPoolExecutor(max_workers=workers) as ex:
        verdicts = list(ex.map(lambda m: run_mutant(client, proj, m, inst, sigs, shapes,
                                                    out, attempts, budget), chosen))
    summary["verdicts"] = verdicts
    # all tests of the project, compiled together against the interface; a failing build is bisected
    # to the tests that do not compile
    tests = []
    for v in verdicts:
        tp = out / v["id"] / "tests.json"
        if tp.exists():
            tests += [(v["id"], t) for t in json.loads(tp.read_text())]
    compiled, failing = [], []
    if tests:
        b = build_with_tests(doc, sigs, [t["test"] for _, t in tests], out / "crate", p)
        if b.ok:
            compiled = tests
        else:
            for mid, t in tests:
                bb = build_with_tests(doc, sigs, [t["test"]], out / "crate_one", p)
                (compiled if bb.ok else failing).append((mid, t) if bb.ok else (mid, t, bb.errors[:1]))
            if compiled:
                build_with_tests(doc, sigs, [t["test"] for _, t in compiled], out / "crate", p)
    summary["tests"] = len(tests)
    summary["tests_compile"] = len(compiled)
    summary["killing_tests_compile"] = sum(1 for _, t in compiled if t["differs"])
    summary["mutants_with_compiling_killing_test"] = len({mid for mid, t in compiled if t["differs"]})
    summary["compile_failures"] = [{"mutant": f[0], "error": f[2]} for f in failing][:20]
    (out / "summary.json").write_text(json.dumps(summary, indent=1))
    proj.close()
    return summary


def key_from_secrets():
    if os.environ.get("OPENAI_API_KEY"):
        return
    d = json.loads(Path("/nas/secrets.env").read_text())
    os.environ["OPENAI_API_KEY"] = d["openai-key"]


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--projects", help="comma-separated projects")
    ap.add_argument("--all", action="store_true", help="every project with an accepted interface")
    ap.add_argument("--interfaces", default=str(INTERFACES),
                    help="run directory of eval/mtypes_llm/run.py (state.json + <project>/round<k>.json)")
    ap.add_argument("--mutants", type=int, default=10, help="mutants sampled per project")
    ap.add_argument("--attempts", type=int, default=3, help="LLM drivers per mutant")
    ap.add_argument("--seed", type=int, default=0, help="seed of the mutant sample")
    ap.add_argument("--workers", type=int, default=6, help="mutants in parallel per project")
    ap.add_argument("--project-workers", type=int, default=3)
    ap.add_argument("--budget", type=float, default=60.0, help="$; no new mutant starts once spent exceeds it")
    ap.add_argument("--out", default=str(OUT))
    ap.add_argument("--cache-dir", help="LLM response cache (default: llm_cache/ of the tree)")
    ap.add_argument("--cache-only", action="store_true", help="never call the LLM; a cache miss stops its mutant")
    ap.add_argument("--replay-normalized", action="store_true",
                    help="with --cache-only: also replay a cached reply whose prompt differs only in build directories")
    a = ap.parse_args(argv)
    if a.replay_normalized and not a.cache_only:
        ap.error("--replay-normalized needs --cache-only")
    if not a.all and not a.projects:
        ap.error("give --projects or --all")
    interfaces = Path(a.interfaces).resolve()
    projects = all_projects(interfaces) if a.all else a.projects.split(",")
    cache_dir = str(Path(a.cache_dir).resolve()) if a.cache_dir else str(ROOT / "llm_cache")
    cfg = LLMConfig("openai", MODEL, "OPENAI_API_KEY", batch=False, cache_dir=cache_dir, record=not a.cache_only)
    if a.cache_only:
        backend = CacheOnlyBackend(cfg, a.replay_normalized)
        client = Client(cfg, backend)
    else:
        key_from_secrets()
        client = make_client(cfg)
    out = Path(a.out).resolve()
    out.mkdir(parents=True, exist_ok=True)
    (out / "run.json").write_text(json.dumps({**vars(a), "interfaces": str(interfaces), "cache_dir": cache_dir,
                                              "projects": projects, "model": MODEL}, indent=1))

    def one(p):
        try:
            s = run_project(client, interfaces, p, out, a.mutants, a.attempts, a.budget, a.workers, a.seed)
        except Exception as e:  # noqa: BLE001
            s = {"project": p, "error": f"{type(e).__name__}: {e}", "trace": traceback.format_exc()[-2000:]}
            (out / p).mkdir(parents=True, exist_ok=True)
            (out / p / "summary.json").write_text(json.dumps(s, indent=1))
        v = s.get("verdicts", [])
        print(f"{p}: sampled {s.get('sampled', 0)} killed {sum(1 for x in v if x.get('killed'))} "
              f"tests {s.get('tests', 0)} compile {s.get('tests_compile', 0)} "
              f"mutants-with-killing-test {s.get('mutants_with_compiling_killing_test', 0)} "
              f"{s.get('skipped', '') or s.get('error', '')[:80]}  spent ${spent[0]:.2f}", flush=True)
        return s

    with ThreadPoolExecutor(max_workers=a.project_workers) as ex:
        results = list(ex.map(one, projects))
    res = {"spent": spent[0], "projects": results}
    if a.cache_only:
        res["cache_misses"] = misses
        res["replay_ambiguous"] = getattr(client.backend, "ambiguous", 0)
    (out / "results.json").write_text(json.dumps(res, indent=1, default=str))
    print(f"done; spent ${spent[0]:.2f}" + (f"; cache misses {len(misses)}" if a.cache_only else ""))
    return 1 if misses else 0


if __name__ == "__main__":
    sys.exit(main())
