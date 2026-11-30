"""Per round of the run in this folder: the mean number of unsat cores of a rejected proposal, and the
invalid proposals (how many, and the mean number of well-formedness errors of one).

    python3 eval/mtypes_types_null_rules_full/plot_cores_invalid.py    # writes cores_invalid.png
"""
import json
import statistics
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402

HERE = Path(__file__).resolve().parent
REJ, INV = "#d1495b", "#d08c17"


def main():
    st = json.loads((HERE / "state.json").read_text())
    rounds = st["round"]
    rows = []
    for k in range(1, rounds + 1):
        es = [e for v in st["projects"].values() for e in v["history"] if e["round"] == k]
        rej = [e.get("cores", 0) for e in es if e["status"] == "rejected"]
        inv = [e.get("errors", 0) for e in es if e["status"] == "invalid"]
        rows.append(dict(sent=len(es), n_rej=len(rej), cores=statistics.mean(rej) if rej else 0,
                         median=statistics.median(rej) if rej else 0, n_inv=len(inv),
                         errors=statistics.mean(inv) if inv else 0))
    labels = ["propose"] + [f"repair {k}" for k in range(1, rounds)]
    x = list(range(rounds))
    fig, (a1, a2, a3) = plt.subplots(3, 1, figsize=(10, 9.2), sharex=True)
    for ax, key, color, title, fmt in (
            (a1, "cores", REJ, "Mean unsat cores per rejected proposal (n = rejected proposals that round)", "{:.1f}"),
            (a2, "n_inv", INV, "Invalid proposals per round", "{:d}"),
            (a3, "errors", INV, "Mean well-formedness errors per invalid proposal", "{:.1f}")):
        vals = [r[key] for r in rows]
        ax.bar(x, vals, width=0.62, color=color)
        top = max(vals) if max(vals) else 1
        for i, (v, r) in enumerate(zip(vals, rows)):
            lab = fmt.format(v) if key != "n_inv" else str(v)
            if key == "cores":
                lab += f"\n(n={r['n_rej']})"
            if key == "errors":
                lab += f"\n(n={r['n_inv']})"
            ax.text(i, v + top * 0.03, lab, ha="center", va="bottom", fontsize=8.5, color="#1f2a30", linespacing=1.05)
        ax.set_ylim(0, top * 1.35)
        ax.set_title(title, fontsize=10, loc="left")
        ax.spines[["top", "right"]].set_visible(False)
        ax.grid(axis="y", color="#eeeeee")
        ax.set_axisbelow(True)
    a3.set_xticks(x, labels, fontsize=9)
    fig.suptitle("Migration types: conflicts and invalid proposals per round", fontsize=11)
    fig.tight_layout()
    fig.savefig(HERE / "cores_invalid.png", dpi=170)
    print("round      sent  rejected  mean cores  median  invalid  mean errors")
    for l, r in zip(labels, rows):
        print(f"{l:10} {r['sent']:4}  {r['n_rej']:8}  {r['cores']:10.1f}  {r['median']:6}  {r['n_inv']:7}  {r['errors']:11.1f}")


if __name__ == "__main__":
    main()
