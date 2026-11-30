"""Propose → check → repair with a real LLM, one round at a time (synchronous calls in parallel, or
one provider batch per round with --batch).

    PYTHONPATH=. python3 eval/mtypes_llm/run.py [--rounds 4] [--batch] [--fake]

Round 1 asks for a proposal for every project; each later round sends the checker's feedback (the
unsat cores and refinement conflicts of `report.repair_prompt`, or the list of errors of an invalid
proposal) to the projects not yet accepted. With --batch a round's handle is saved in `state.json`
before waiting, so a restarted run resumes the batch instead of paying twice (completed responses
are also in the llm cache). Results: `<project>/round<k>.{prompt.txt, reply.txt, json, report.txt,
check.json}`, `<project>/lowered.txt` and `summary.json`; `check.json` is the report as data (every
constraint with its verdict, the cores, the refinement VCs, the checker version: artifacts.py), and
`state.json` lists the checker version of every start of the run.

The key is read from /nas/secrets.env ("openai-key") into this process's environment only.
`--fake` replays a canned reply through a simulated batch (no network) to test the loop.

Pinning (default; `--no-pin` turns it off): after a rejected round only the functions and structs
the conflicts name (both ends of each conflicting flow) may change; the rest is restored from the
previous proposal and marked pinned, so the checker treats it as fixed facts.
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import time
from pathlib import Path

from semadapt.llm import LLMConfig, Request, make_client
from semadapt.mtypes import check_proposal, load, lower_source
import copy
import re

from semadapt.mtypes.artifacts import check_record, checker_version
from semadapt.mtypes.config import CheckerConfig, using
from semadapt.mtypes.report import invalid_prompt, lowered_text, minset_prompt, propose_prompt, repair_prompt

ROOT = Path(__file__).resolve().parent
PROJECTS = ["leftpad", "coroutine", "hydra", "LTRE", "fft", "libbase122", "ljmm", "libwecan",
            "kairoCompiler", "merkle-tree-c"]
MODEL = "gpt-6.1-sol"
PRICE = (2.0, 10.0)          # $ per 1M input / output tokens (standard API; prompts < 272K)
BUDGET = 45.0                # stop before a round could take the total past this (worst case: every
                             # call at MAX_TOKENS of output)
MAX_TOKENS = 32768
SYSTEM = "You migrate C code to safe, idiomatic Rust. You propose Rust types for C functions."


def key_from_secrets():
    if os.environ.get("OPENAI_API_KEY"):
        return
    d = json.loads(Path("/nas/secrets.env").read_text())
    os.environ["OPENAI_API_KEY"] = d["openai-key"]


def cost(usage: dict) -> float:
    return (usage.get("prompt_tokens", 0) * PRICE[0] + usage.get("completion_tokens", 0) * PRICE[1]) / 1e6


def feedback(res, pr, gen, doc) -> str | None:
    if res.status == "rejected":
        return repair_prompt(res, pr, gen, doc)
    if res.status == "invalid":
        return invalid_prompt(pr, doc)
    return None          # accepted, or unknown (the solver gave up: nothing to repair)


def blamed(res, pr, doc: dict, gen=None) -> tuple:
    """(functions, structs) of the proposal that the conflicts / errors name: only these may change
    in the next round. Core facts and the functions of the core constraints, refinement conflicts
    and the relations they cite, and any function / struct named in an error.

    With `gen`, also the other users of what may change, so that changing it does not break a
    pinned part (which a core never names): every function with a constraint on a blamed signature
    or field (a callee's other callers, a field's other writers and readers), and every slot of a
    value whose slots give it different representations (report.representation_groups)."""
    fs, ss = set(), set()
    names_f = set(doc.get("functions") or {})
    names_s = set(doc.get("structs") or {})
    tag_key = {pr.struct_rust.get(k, k): k for k in names_s}
    from semadapt.mtypes.rules import Slot, root_of
    hit = set()                          # blamed signatures (function names) and fields (Slots)

    def take(r):
        if not isinstance(r, Slot):
            return
        (ss if r.kind == "field" else fs).add(r.func)
        if r.kind == "field":
            hit.add(r)
        elif r.kind in ("param", "sig", "ret"):
            hit.add(r.func)
    for core in res.cores:
        for c in core.constraints:
            fs.add(c.func)
            # both ends of the flow, pinned or not (a call's callee parameter): the fix may be there
            for side in (c.lhs, c.rhs) + tuple(getattr(c, "more", ())):
                take(root_of(side) if side is not None else None)
        for r in core.facts:
            take(r)
            if not isinstance(r, Slot):
                fs.add(r.func)
    if gen is not None:
        from semadapt.mtypes.report import representation_groups
        for c in gen.hard:
            ends = [root_of(x) for x in (c.lhs, c.rhs) + tuple(getattr(c, "more", ())) if x is not None]
            if any(isinstance(e, Slot) and (e in hit or (e.kind in ("param", "sig", "ret") and e.func in hit))
                   for e in ends):
                fs.add(c.func)
        for fam in representation_groups(res, pr, gen):
            for ms in fam.values():
                for m in ms:
                    (ss if m.kind == "field" else fs).add(m.func)
    rf = getattr(res, "refine", None)
    for c in (rf.conflicts if rf is not None else []):
        fs.add(c.function)
        for _, owner, _ in c.relations:
            m = re.search(r"of struct (\w+)$", owner) or re.search(r"of (\w+)$", owner)
            if m:
                (ss if "struct" in owner else fs).add(m.group(1))
    for e in pr.errors:
        words = set(re.findall(r"\w+", e))
        fs |= words & names_f
        ss |= words & names_s
    # a field slot names the C tag; the proposal may key the struct by its typedef
    ss = {k for k in names_s if k in ss or any(f"struct {k}" in e for e in pr.errors)} | \
         {k for k in names_s if any(t == k or tag_key.get(t) == k for t in ss)}
    return fs & names_f, ss


def pin(new: dict, old: dict, free_f: set, free_s: set) -> tuple:
    """`new` with every function / struct outside the free sets restored from `old` and marked
    pinned (fixed facts: a core never blames them). Returns (doc to check, slots the reply changed
    in pinned parts and that were discarded)."""
    out = copy.deepcopy(new)
    out.setdefault("functions", {})
    out.setdefault("structs", {})
    discarded = 0
    for f, e in (old.get("functions") or {}).items():
        if f not in free_f:
            discarded += sum(1 for k in ("params", "locals", "ret", "signature", "requires")
                             if json.dumps((new.get("functions") or {}).get(f, {}).get(k), sort_keys=True)
                             != json.dumps(e.get(k), sort_keys=True))
            out["functions"][f] = dict(copy.deepcopy(e), pinned="all")
    for k, e in (old.get("structs") or {}).items():
        if k not in free_s:
            discarded += json.dumps((new.get("structs") or {}).get(k), sort_keys=True) != json.dumps(e, sort_keys=True)
            out["structs"][k] = dict(copy.deepcopy(e), pinned=True)
    return out, discarded


def unpinned(doc: dict) -> dict:
    d = copy.deepcopy(doc)
    for part in ("functions", "structs"):
        for e in (d.get(part) or {}).values():
            if isinstance(e, dict):
                e.pop("pinned", None)
    return d


def slots(doc: dict) -> dict:
    out = {}
    for f, e in (doc.get("functions") or {}).items():
        for part in ("params", "locals"):
            for n, v in ((e or {}).get(part) or {}).items():
                out[(f, part, n)] = json.dumps(v, sort_keys=True)
        for part in ("ret", "signature", "requires"):
            if part in (e or {}):
                out[(f, part)] = json.dumps(e[part], sort_keys=True)
    for s, e in (doc.get("structs") or {}).items():
        out[("struct", s)] = json.dumps(e, sort_keys=True)
    return out


def churn(old: dict, new: dict) -> tuple:
    a, b = slots(old), slots(new)
    keys = set(a) | set(b)
    return sum(1 for k in keys if a.get(k) != b.get(k)), len(keys)


def changes(old: dict, new: dict) -> list:
    """The slots a proposal changed from the previous one, per parameter / local / result / struct
    field: ["f.params.n: i32 -> usize", ...]."""
    def flat(doc):
        out = {}
        for f, e in (doc.get("functions") or {}).items():
            for part in ("params", "locals"):
                for n, v in ((e or {}).get(part) or {}).items():
                    out[f"{f}.{part}.{n}"] = json.dumps(v, sort_keys=True)
            for part in ("ret", "signature", "requires"):
                if part in (e or {}):
                    out[f"{f}.{part}"] = json.dumps(e[part], sort_keys=True)
        for t, e in (doc.get("structs") or {}).items():
            for k, v in (e or {}).items():
                if k == "fields":
                    for n, fv in (v or {}).items():
                        out[f"struct {t}.{n}"] = json.dumps(fv, sort_keys=True)
                else:
                    out[f"struct {t} {k}"] = json.dumps(v, sort_keys=True)
        return out
    a, b = flat(old), flat(new)
    return [f"{k}: {a.get(k, '(none)')} -> {b.get(k, '(none)')}" for k in sorted(set(a) | set(b)) if a.get(k) != b.get(k)]


def trail_entry(k: int, res, pr, js: dict, changed: list) -> dict:
    """One round of the history shown to the LLM: its verdict, what the checker said, what it changed."""
    if res.status == "invalid":
        said = list(dict.fromkeys(pr.errors))
    else:
        said = list(dict.fromkeys(c["messages"][0] for c in js.get("cores", []) if c.get("messages")))
        rf = getattr(res, "refine", None)
        said += [c.message for c in (rf.conflicts if rf else [])]
    return {"round": k, "status": res.status, "said": said, "changed": changed}


def history_text(trail: list, max_items: int = 8) -> str:
    """The previous proposals as a history: each round's verdict, the checker's findings, and the
    slots it changed from the round before (with the full latest proposal, every earlier one can
    be rebuilt). Repeating a change that a later round undid means two conflicts pull one value two
    ways: change a slot both of them name instead."""
    if not trail:
        return ""
    out = ["", "# Your previous proposals (oldest first)", "",
           "Each round: the checker's verdict and findings, and the slots you changed from the round",
           "before. If you are undoing an earlier change, the two conflicts pull one value two ways:",
           "change a slot that both of them involve instead.", ""]
    for e in trail:
        out.append(f"Round {e['round']}: {e['status'].upper()}")
        if e["changed"]:
            out.append(f"  changed ({len(e['changed'])}):")
            out += [f"    {c}" for c in e["changed"][:max_items * 3]]
            if len(e["changed"]) > max_items * 3:
                out.append(f"    ... and {len(e['changed']) - max_items * 3} more")
        out.append(f"  checker ({len(e['said'])}):")
        out += [f"    {m}" for m in e["said"][:max_items]]
        if len(e["said"]) > max_items:
            out.append(f"    ... and {len(e['said']) - max_items} more")
        out.append("")
    return "\n".join(out)


def full_context(p: str, src) -> str:
    """The project's original C (`c/**/*.c|h`) that the checked source leaves out, as read-only
    context: the slice holds the functions in scope, these show how the rest of the program uses
    them (callers, struct uses, the bodies of functions only declared in the slice)."""
    seen = {f.resolve() for f in src.files}
    extra = [f for f in sorted(Path(f"datasets/{p}/c").rglob("*"))
             if f.suffix in (".c", ".h") and f.resolve() not in seen]
    if not extra:
        return ""
    out = ["# Full original C (read-only context)",
           "The rest of the project, for context only: how the functions below are called and how their",
           "structs are used. Type only the slots listed under \"# Slots to type\"; the checker verifies",
           "your proposal against \"# C source\".", ""]
    for f in extra:
        out += [f"// ---- {f.relative_to(f'datasets/{p}')}", f.read_text(errors="replace").rstrip(), ""]
    return "\n".join(out) + "\n\n"


def parse_reply(text: str):
    t = (text or "").strip()
    if t.startswith("```"):
        t = t.split("\n", 1)[1].rsplit("```", 1)[0]
    d = json.loads(t)
    if not isinstance(d, dict) or "functions" not in d:
        raise ValueError("the reply is not a proposal (no \"functions\")")
    return d


def submit(client, reqs, batch: bool):
    """A round: one provider batch, or every request as its own synchronous call in parallel (the
    responses are merged into one handle with every request done)."""
    if batch:
        return client.submit(reqs)
    from concurrent.futures import ThreadPoolExecutor
    with ThreadPoolExecutor(max_workers=min(len(reqs), 16)) as ex:     # within the rate limits
        hs = list(ex.map(lambda r: client.submit([r]), reqs))
    h = hs[0]
    for x in hs[1:]:
        h.done.update(x.done)
    h.order = [r.id for r in reqs]
    return h


_G: dict = {}        # set by main before each round's pool: funcs, sources, config, a (inherited by fork)


def _check_job(job):
    """One project's checking for a round, in a worker: the verdict, the report and record, the full
    checker's verdict for comparison, and the feedback with the free set (plain data only)."""
    p, doc, k, changed = job
    funcs, sources, config, a = _G["funcs"], _G["sources"], _G["config"], _G["a"]
    try:
        text, js, res, pr, gen = check_proposal(funcs[p], doc, source=sources[p], config=config)
    except Exception as e:  # noqa: BLE001 — record, never lose the round
        return {"status": "checker error", "error": f"{type(e).__name__}: {e}"}
    o = {"text": text, "status": res.status, "cores": len(res.cores), "errors": len(pr.errors),
         "refine_conflicts": len(res.refine.conflicts) if getattr(res, "refine", None) else 0}
    try:
        with using(config):
            rec = check_record(funcs[p], doc, res, pr, gen, source=sources[p])
        o.update(rec=json.dumps(rec, indent=1, default=str, ensure_ascii=False), rec_hash=rec["checker"]["hash"],
                 hard_violated=rec["summary"]["hard_violated"])
    except Exception as e:  # noqa: BLE001 — the record is extra; never lose the round over it
        o["record_error"] = f"{type(e).__name__}: {e}"
    if a.history:
        o["trail"] = trail_entry(k, res, pr, js, changed)
    if config is not None:          # the same proposal under the full checker, for comparison
        try:
            o["status_all_on"] = check_proposal(lower_source(sources[p]), unpinned(doc), source=sources[p])[2].status
        except Exception as e:  # noqa: BLE001
            o["status_all_on"] = f"error: {type(e).__name__}"
    with using(config):
        fb = feedback(res, pr, gen, unpinned(doc))
        if a.feedback == "minset" and res.status == "rejected":
            fb = minset_prompt(res, pr, gen, unpinned(doc))
    # pin only after a checked (rejected) proposal: all of it outside the cores holds; an invalid one
    # was never checked, so nothing of it is known to be right
    if fb is not None and not a.no_pin and res.status == "rejected":
        with using(config):
            free_f, free_s = blamed(res, pr, doc, gen)
        if free_f or free_s:
            o["free"] = [sorted(free_f), sorted(free_s)]
            fb += ("\n\nOnly these parts may change; everything else is fixed and any change to it is "
                   "discarded:\n  functions: " + (", ".join(sorted(free_f)) or "(none)") +
                   "\n  structs: " + (", ".join(sorted(free_s)) or "(none)"))
    o["fb"] = fb
    return o


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--rounds", type=int, default=4, help="1 propose + (rounds - 1) repairs")
    ap.add_argument("--fake", action="store_true")
    ap.add_argument("--batch", action="store_true", help="OpenAI Batch API (half price, slower)")
    ap.add_argument("--no-pin", action="store_true", help="let a repair change any slot")
    ap.add_argument("--all", action="store_true", help="every project under datasets/ (not just PROJECTS)")
    ap.add_argument("--projects", help="comma-separated projects (instead of PROJECTS / --all)")
    ap.add_argument("--out", default=str(ROOT))
    ap.add_argument("--config", choices=["all", "no-static-analysis", "types-null-live", "types-null-rules", "draft"], default="all",
                    help="checker conditions (semadapt/mtypes/config.py): all on, types only (no static analyses, "
                         "no refinement layer), or the draft")
    ap.add_argument("--cache-dir", help="LLM response cache (default: llm_cache/ of the tree; a fresh "
                    "directory makes every call new)")
    ap.add_argument("--feedback", choices=["cores", "minset"], default="cores",
                    help="after a rejected round: every core (cores), or the fewest slots that meet every "
                         "core, each with one conflict (minset: report.minset_prompt)")
    ap.add_argument("--jobs", type=int, default=32, help="projects checked in parallel per round")
    ap.add_argument("--history", action="store_true",
                    help="repair prompts also show every previous round (verdict, findings, changed slots)")
    a = ap.parse_args(argv)
    config = {"all": None, "no-static-analysis": CheckerConfig.no_static_analysis(),
              "types-null-live": CheckerConfig.types_with_null_live(),
              "types-null-rules": CheckerConfig.types_with_null_live().replace(null_narrow_vars=True,
                                                                             null_narrow_fields=True),
              "draft": CheckerConfig.draft()}[a.config]
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    if a.fake:
        cfg = LLMConfig("fake", "fake", "", batch=True, poll_interval=0, cache_dir=str(out / "cache"), record=False)
        canned = json.dumps({"functions": {"leftpad": {"params": {}, "ret": "i32"}}})
        client = make_client(cfg, fn=lambda req: canned, fake_batch=True, sleep=lambda s: None)
    else:
        key_from_secrets()
        cfg = LLMConfig("openai", MODEL, "OPENAI_API_KEY", batch=a.batch, poll_interval=60, max_wait=86400,
                        cache_dir=a.cache_dir or str(Path(__file__).resolve().parents[2] / "llm_cache"))
        client = make_client(cfg)

    sp = out / "state.json"
    st = json.loads(sp.read_text()) if sp.exists() else {"round": 0, "handle": None, "projects": {}, "spent": 0.0}
    funcs, sources, base = {}, {}, {}
    projects = sorted(d.name for d in Path("datasets").iterdir() if d.is_dir() and not d.name.startswith("_")) \
        if a.all else a.projects.split(",") if a.projects else PROJECTS
    for p in projects:
        sources[p] = load(f"datasets/{p}")
        funcs[p] = lower_source(sources[p], config=config)
        base[p] = full_context(p, sources[p]) + propose_prompt(funcs[p], sources[p].text, sources[p].skipped)
        st["projects"].setdefault(p, {"status": "pending", "next": base[p], "history": []})
        (out / p).mkdir(exist_ok=True)
        (out / p / "lowered.txt").write_text(lowered_text(funcs[p]) + "\n")
    st.setdefault("checker", []).append({"started": time.strftime("%Y-%m-%d %H:%M:%S"), **checker_version(),
                                         "config_off": config.off() if config else [], "feedback": a.feedback})

    def save():
        sp.write_text(json.dumps(st, indent=1))

    while st["round"] < a.rounds or st["handle"]:
        todo = [p for p, s in st["projects"].items() if s["next"] is not None]
        if not st["handle"]:
            if not todo or st["round"] >= a.rounds:
                break
            # worst case of this round: every prompt plus MAX_TOKENS of output at the batch price
            worst = sum(len(st["projects"][p]["next"]) / 3 * PRICE[0] + MAX_TOKENS * PRICE[1] for p in todo) / 1e6
            if st["spent"] + worst > BUDGET:
                print(f"budget: spent ${st['spent']:.2f}, round could add ${worst:.2f} > ${BUDGET}: stopping")
                break
            st["round"] += 1
            reqs = [Request(f"mt:{p}:r{st['round']}", st["projects"][p]["next"], system=SYSTEM,
                            max_tokens=MAX_TOKENS, json=True) for p in todo]
            for p in todo:
                d = out / p
                d.mkdir(exist_ok=True)
                (d / f"round{st['round']}.prompt.txt").write_text(st["projects"][p]["next"])
            h = submit(client, reqs, a.batch or a.fake)
            failed = [d.get("error") for d in h.done.values() if str(d.get("error", "")).startswith("batch submission failed")]
            if failed:
                st["round"] -= 1          # nothing was sent: do not use up a round
                save()
                print(f"round {st['round'] + 1}: {failed[0]}; stopping (rerun after fixing)", flush=True)
                return 4
            st["handle"] = h.to_dict()
            save()
            print(f"round {st['round']}: submitted {len(reqs)} requests (batch {h.batch_id})", flush=True)
        h = client.resume(st["handle"])
        status = client.wait(h)
        if status != "done":
            print(f"round {st['round']}: batch {h.batch_id} still {status}; rerun to resume", flush=True)
            save()
            return 3
        res_all = client.results(h)
        k = st["round"]
        if res_all and all(r.text is None for r in res_all.values()):
            err = next(iter(res_all.values())).error
            st["round"] -= 1             # every call failed (auth, network, model name): not a round
            st["handle"] = None
            save()
            print(f"round {k}: every request failed ({err}); stopping", flush=True)
            return 5
        jobs = []
        for rid, resp in res_all.items():
            p = rid.split(":")[1]
            s, d = st["projects"][p], out / p
            c = cost(resp.usage)
            st["spent"] += c
            entry = {"round": k, "usage": resp.usage, "cost": round(c, 4), "error": resp.error}
            (d / f"round{k}.reply.txt").write_text(resp.text or f"<no reply: {resp.error}>")
            doc = None
            if resp.text:
                try:
                    doc = parse_reply(resp.text)
                except Exception as e:  # noqa: BLE001 — an unparsable reply is a failed round
                    entry["error"] = f"unparsable reply: {e}"
            if doc is None:
                entry["status"] = "no proposal"
                # retry the same prompt next round (a truncated / malformed answer)
                s["history"].append(entry)
                continue
            if s.get("free") is not None and s.get("last_doc") is not None:
                doc, entry["discarded_slots"] = pin(doc, s["last_doc"], set(s["free"][0]), set(s["free"][1]))
            (d / f"round{k}.json").write_text(json.dumps(doc, indent=1))
            changed = changes(s["last_doc"], unpinned(doc)) if s.get("last_doc") is not None else []
            if s.get("last_doc") is not None:
                # a repair returns the whole proposal: how much of it changed (the feedback names only
                # the slots of the conflicts)
                entry["changed_slots"], entry["total_slots"] = churn(s["last_doc"], unpinned(doc))
            s["last_doc"] = unpinned(doc)
            jobs.append((p, doc, entry, changed))
        # checking is the slow part (and the comparison under the full checker): one process per
        # project, forked so that the workers share the lowered programs; results applied in order
        _G.update(funcs=funcs, sources=sources, config=config, a=a)
        if jobs:
            import multiprocessing as mp
            from concurrent.futures import ProcessPoolExecutor
            with ProcessPoolExecutor(max_workers=min(len(jobs), a.jobs), mp_context=mp.get_context("fork")) as ex:
                outs = list(ex.map(_check_job, [(p, doc, k, ch) for p, doc, _, ch in jobs]))
        else:
            outs = []
        for (p, doc, entry, changed), o in zip(jobs, outs):
            s, d = st["projects"][p], out / p
            if o["status"] == "checker error":
                entry.update(status="checker error", error=o["error"])
                s["history"].append(entry)
                s["next"] = None
                continue
            (d / f"round{k}.report.txt").write_text(o["text"])
            if o.get("rec") is not None:
                (d / f"round{k}.check.json").write_text(o["rec"])
                entry["checker"], entry["hard_violated"] = o["rec_hash"], o["hard_violated"]
            else:
                entry["record_error"] = o["record_error"]
            if a.history:
                s.setdefault("trail", []).append(o["trail"])
            if "status_all_on" in o:
                entry["status_all_on"] = o["status_all_on"]
            entry.update(status=o["status"], cores=o["cores"], errors=o["errors"], refine_conflicts=o["refine_conflicts"])
            s["status"] = o["status"]
            s["history"].append(entry)
            fb = o["fb"]
            s["free"] = None
            if o.get("free") is not None:
                s["free"] = o["free"]
                entry["free"] = s["free"]
            s["next"] = None if fb is None else base[p] + "\n\n# Checker feedback on your previous answer\n\n" + fb \
                + (history_text(s.get("trail", [])) if a.history else "")
        st["handle"] = None
        save()
        done = [rid.split(":")[1] for rid in res_all]
        print(f"round {k}: " + ", ".join(f"{p}={st['projects'][p]['history'][-1]['status']}" for p in done)
              + f"; spent ${st['spent']:.2f}", flush=True)

    summary = {p: {"final": s["status"], "rounds": len(s["history"]),
                   "trace": [e["status"] for e in s["history"]], "cost": round(sum(e["cost"] for e in s["history"]), 4)}
               for p, s in st["projects"].items()}
    summary["_total"] = {"spent": round(st["spent"], 4), "accepted": sum(1 for p in projects if st["projects"][p]["status"] == "accepted"),
                         "projects": len(projects), "price_per_1M": PRICE, "model": MODEL if not a.fake else "fake"}
    (out / "summary.json").write_text(json.dumps(summary, indent=1))
    print(json.dumps(summary, indent=1))
    return 0


if __name__ == "__main__":
    sys.exit(main())
