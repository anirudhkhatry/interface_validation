"""Projects accepted after each round, this run (relations off) against the earlier run with
relations on (unchecked relations and len_of; the same configuration otherwise; its folder,
eval/mtypes_types_null_rules_full, was removed: its counts are below): one line each.

    python3 eval/mtypes_types_no_relations/plot_compare.py       # writes compare.png
"""
import json
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402

HERE = Path(__file__).resolve().parent
RELATIONS_ON = [63, 81, 90, 90, 93, 96, 97, 97, 97, 97, 99]
RUNS = [(RELATIONS_ON, "relations on (unchecked relations, len_of)", "#9aa5b1"),
        (HERE, "relations off (types only)", "#2a7f62")]


def cumulative(run: Path) -> list:
    st = json.loads((run / "state.json").read_text())
    done, out = set(), []
    for k in range(1, st["round"] + 1):
        done |= {p for p, v in st["projects"].items() for e in v["history"] if e["round"] == k and e["status"] == "accepted"}
        out.append(len(done))
    return out


def main():
    fig, ax = plt.subplots(figsize=(10, 4.2))
    for run, label, color in RUNS:
        ys = run if isinstance(run, list) else cumulative(run)
        ax.plot(range(len(ys)), ys, color=color, linewidth=2, marker="o", markersize=8,
                markeredgecolor="white", markeredgewidth=2, label=f"{label}: {ys[-1]}/100")
        for i, y in enumerate(ys):
            ax.text(i, y + (1.6 if color == "#2a7f62" else -4.2), str(y), ha="center", fontsize=8.5, color="#1f2a30")
        print(label, ys)
    n = len(ys)
    ax.set_xticks(range(n), ["propose"] + [f"repair {k}" for k in range(1, n)], fontsize=9)
    ax.set_ylim(55, 104)
    ax.set_ylabel("projects accepted (of 100)")
    ax.set_title("Migration types: projects accepted after each round", fontsize=11)
    ax.spines[["top", "right"]].set_visible(False)
    ax.grid(axis="y", color="#eeeeee")
    ax.set_axisbelow(True)
    ax.legend(frameon=False, fontsize=9, loc="lower right")
    fig.tight_layout()
    fig.savefig(HERE / "compare.png", dpi=170)


if __name__ == "__main__":
    main()
