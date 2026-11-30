"""Bar chart of the run in this folder: projects accepted after each round (accepted in an earlier
round + newly accepted in this round), with the total and the new count on each bar.

    python3 eval/mtypes_types_no_relations/plot_rounds_bar.py       # writes rounds_bar.png
"""
import json
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402

HERE = Path(__file__).resolve().parent
EARLIER, NEW = "#b7d3c6", "#2a7f62"


def main():
    st = json.loads((HERE / "state.json").read_text())
    rounds = st["round"]
    done, earlier, new = set(), [], []
    for k in range(1, rounds + 1):
        acc = {p for p, v in st["projects"].items() for e in v["history"] if e["round"] == k and e["status"] == "accepted"}
        earlier.append(len(done))
        new.append(len(acc - done))
        done |= acc
    labels = ["propose"] + [f"repair {k}" for k in range(1, rounds)]
    x = range(rounds)
    fig, ax = plt.subplots(figsize=(10, 4.2))
    ax.bar(x, earlier, width=0.66, color=EARLIER, label="accepted in an earlier round")
    ax.bar(x, new, width=0.66, bottom=earlier, color=NEW, edgecolor="white", linewidth=1.5,
           label="accepted in this round")
    for i, (e, n) in enumerate(zip(earlier, new)):
        ax.text(i, e + n + 1.0, f"{e + n}\n(+{n})", ha="center", va="bottom", fontsize=9.5, color="#1f2a30",
                linespacing=1.1)
    ax.set_xticks(list(x), labels, fontsize=9)
    ax.set_ylim(0, 112)
    ax.set_ylabel("projects accepted (of 100)")
    ax.set_title("Migration types (relations off): projects accepted after each round", fontsize=11)
    ax.spines[["top", "right"]].set_visible(False)
    ax.grid(axis="y", color="#eeeeee")
    ax.set_axisbelow(True)
    ax.legend(frameon=False, fontsize=9, loc="upper left", bbox_to_anchor=(0, -0.12), ncol=2)
    fig.tight_layout()
    fig.savefig(HERE / "rounds_bar.png", dpi=170)
    print("\n".join(f"{l:10} accepted {e + n:3}  (+{n})" for l, e, n in zip(labels, earlier, new)))


if __name__ == "__main__":
    main()
