"""Tables and plots for the types-only run in this folder (state.json of eval/mtypes_llm/run.py).

    PYTHONPATH=. python3 eval/mtypes_types_only/report.py

Writes REPORT.md, rounds.png (projects accepted after each round, and the state of the rest) and
projects.png (every project's verdict per round).
"""
import json
from collections import Counter
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
from matplotlib.colors import ListedColormap  # noqa: E402

HERE = Path(__file__).resolve().parent
COLORS = {"accepted": "#2a7f62", "rejected": "#d1495b", "invalid": "#edae49", "no proposal": "#8d99ae",
          "checker error": "#5c5c5c", "done": "#d9e7e0"}


def load():
    st = json.loads((HERE / "state.json").read_text())
    rounds = st["round"]
    hist = {p: {e["round"]: e for e in v["history"]} for p, v in st["projects"].items()}
    return st, rounds, hist


def per_round(rounds, hist):
    rows, done = [], set()
    for k in range(1, rounds + 1):
        es = {p: h[k] for p, h in hist.items() if k in h}
        c = Counter(e["status"] for e in es.values())
        new = {p for p, e in es.items() if e["status"] == "accepted"} - done
        done |= new
        rows.append(dict(round=k, sent=len(es), accepted=c.get("accepted", 0), rejected=c.get("rejected", 0),
                         invalid=c.get("invalid", 0), other=sum(v for s, v in c.items()
                                                                 if s not in ("accepted", "rejected", "invalid")),
                         new=len(new), total=len(done), cost=round(sum(e.get("cost", 0) for e in es.values()), 2),
                         cores=sum(e.get("cores", 0) or 0 for e in es.values() if e["status"] == "rejected")))
    return rows


def state_at(hist, p, k):
    """A project's state after round k: its verdict that round, or `done` once accepted earlier."""
    h = hist[p]
    if k in h:
        return h[k]["status"]
    last = max((r for r in h if r < k), default=None)
    return "done" if last is not None and h[last]["status"] == "accepted" else h[last]["status"] if last else "no proposal"


def plot_rounds(rows, hist, rounds):
    ks = [r["round"] for r in rows]
    labels = ["propose"] + [f"repair {k - 1}" for k in ks[1:]]
    fig, (a1, a2) = plt.subplots(1, 2, figsize=(11, 3.8), gridspec_kw={"width_ratios": [1, 1.3]})
    tot = [r["total"] for r in rows]
    a1.plot(range(len(ks)), tot, marker="o", color=COLORS["accepted"], lw=2)
    for i, v in enumerate(tot):
        a1.annotate(str(v), (i, v), textcoords="offset points", xytext=(0, 7), ha="center", fontsize=9)
    a1.set_xticks(range(len(ks)), labels, rotation=20, fontsize=8)
    a1.set_ylim(0, 105)
    a1.set_ylabel("projects accepted (of 100)")
    a1.set_title("Accepted after each round", fontsize=10)
    a1.grid(axis="y", color="#eee")
    # the state of all 100 projects after each round
    order = ["done", "accepted", "rejected", "invalid", "no proposal", "checker error"]
    names = {"done": "accepted earlier", "accepted": "accepted this round"}
    bottom = [0] * len(ks)
    for s in order:
        vals = [sum(1 for p in hist if state_at(hist, p, k) == s) for k in ks]
        if not any(vals):
            continue
        a2.bar(range(len(ks)), vals, bottom=bottom, color=COLORS[s], edgecolor="white", linewidth=1.5,
               label=names.get(s, s), width=0.7)
        bottom = [b + v for b, v in zip(bottom, vals)]
    a2.set_xticks(range(len(ks)), labels, rotation=20, fontsize=8)
    a2.set_ylabel("projects")
    a2.set_title("State of the 100 projects after each round", fontsize=10)
    a2.legend(fontsize=8, frameon=False, loc="upper left", bbox_to_anchor=(1.0, 1.0))
    fig.tight_layout()
    fig.savefig(HERE / "rounds.png", dpi=160)


def plot_projects(hist, rounds):
    ps = sorted(hist, key=lambda p: (min((k for k, e in hist[p].items() if e["status"] == "accepted"), default=99), p.lower()))
    states = ["done", "accepted", "rejected", "invalid", "no proposal", "checker error"]
    grid = [[states.index(state_at(hist, p, k)) for k in range(1, rounds + 1)] for p in ps]
    fig, ax = plt.subplots(figsize=(5.2, 15))
    ax.imshow(grid, aspect="auto", cmap=ListedColormap([COLORS[s] for s in states]), vmin=0, vmax=len(states) - 1,
              interpolation="nearest")
    ax.set_yticks(range(len(ps)), ps, fontsize=6)
    ax.set_xticks(range(rounds), ["propose"] + [f"repair {k}" for k in range(1, rounds)], rotation=30, fontsize=7)
    ax.set_xticks([x - 0.5 for x in range(1, rounds)], minor=True)
    ax.set_yticks([y - 0.5 for y in range(1, len(ps))], minor=True)
    ax.grid(which="minor", color="white", linewidth=0.6)
    ax.tick_params(which="minor", length=0)
    shown = [s for s in states if any(s == states[v] for row in grid for v in row)]
    handles = [plt.Rectangle((0, 0), 1, 1, color=COLORS[s]) for s in shown]
    ax.legend(handles, [{"done": "accepted earlier"}.get(s, s) for s in shown], fontsize=7, frameon=False,
              loc="lower center", bbox_to_anchor=(0.4, 1.0), ncol=3)
    fig.tight_layout()
    fig.savefig(HERE / "projects.png", dpi=160)


def main():
    st, rounds, hist = load()
    rows = per_round(rounds, hist)
    plot_rounds(rows, hist, rounds)
    plot_projects(hist, rounds)
    final = {p: h[max(h)] for p, h in hist.items()}
    acc = [p for p, e in final.items() if e["status"] == "accepted"]
    allon = Counter(e.get("status_all_on") for p, e in final.items() if e["status"] == "accepted")
    new_cost = sum(e.get("cost", 0) for h in hist.values() for k, e in h.items() if k > 1)
    lines = [f"# Migration types (type layer + If-Let + Null-Live), with repair history: propose + {rounds - 1} "
             f"repair rounds, 100 projects", "",
             f"Checker: the type layer plus rules If-Let (null_narrow_vars, null_narrow_fields) and Null-Live "
             f"(dead_stores); no VCs, value ranges or path facts (`--config types-null-rules --history`; off: "
             f"{', '.join(st['checker'][-1].get('config_off', []))}), checker version {st['checker'][-1].get('hash')}. "
             f"gpt-6.1-sol, pinning on, all cores as feedback. Round 1 replays the proposals of eval/mtypes_types_only "
             f"from a pooled cache of earlier runs; every repair call is new. Cost of the new calls (repair rounds "
             f"1-{rounds - 1}): ${new_cost:.2f} (the cost column below also counts the replayed round 1).", "",
             "![rounds](rounds.png)", "",
             "| round | projects sent | accepted | rejected | invalid | newly accepted | **accepted so far** | cores (rejected) | cost |",
             "|---|---|---|---|---|---|---|---|---|"]
    for r in rows:
        name = "1 (propose)" if r["round"] == 1 else f"{r['round']} (repair {r['round'] - 1})"
        lines.append(f"| {name} | {r['sent']} | {r['accepted']} | {r['rejected']} | {r['invalid']} | {r['new']} | "
                     f"**{r['total']}** | {r['cores']} | ${r['cost']:.2f} |")
    lines += ["", f"Final: {len(acc)} accepted. The full checker (every condition on) on the same final proposals: "
              + ", ".join(f"{v} {k}" for k, v in allon.items()) + ".", "",
              "## Not accepted", "", "| project | verdict per round | cores per round (rejected) | full checker, last round |",
              "|---|---|---|---|"]
    for p in sorted((p for p in final if p not in acc), key=str.lower):
        h = hist[p]
        lines.append(f"| {p} | {' → '.join(h[k]['status'] for k in sorted(h))} | "
                     f"{', '.join(str(h[k].get('cores', '')) for k in sorted(h) if h[k]['status'] == 'rejected') or '—'} | "
                     f"{final[p].get('status_all_on', '?')} |")
    lines += ["", "## Notes", "",
              "- Repair prompts include the earlier rounds (`--history`): each round's verdict, what the checker "
              "said, and what changed.",
              "- The per-round `check.json` files (each report as data: every constraint with its verdict) are not "
              "committed; regenerate them from the proposals, with the run's checker configuration: "
              "`PYTHONPATH=. python3 eval/mtypes_llm/save_artifacts.py eval/mtypes_types_null_rules_full --jobs 40`. "
              "Checked against the run's own: 198 of 199 identical in verdict, summary and every constraint's "
              "verdict (one differs in which minimal core z3 reports, not in the verdict).",
              "- The run was made in two steps (rounds 1-6, then resumed for rounds 7-11 with the same options); "
              "`run.log` has both.",
              "- \"full checker\": every condition on, VCs included, on the same final proposals (`status_all_on`), "
              "for comparison only; it was never fed back. Its `TypeError` is a crash of the refinement layer on "
              "Simple-Config's proposal (refine_logic.py, binop).",
              "", "![projects](projects.png)", "",
              "Files: `state.json` (every round's verdict, cores, cost, and `status_all_on`), `summary.json`, "
              "`<project>/round<k>.{prompt.txt, reply.txt, json, report.txt}` (and `check.json`, regenerated), `llm_cache/` (not committed)."]
    (HERE / "REPORT.md").write_text("\n".join(lines) + "\n")
    print("\n".join(lines[6:6 + len(rows) + 2]))


if __name__ == "__main__":
    main()
