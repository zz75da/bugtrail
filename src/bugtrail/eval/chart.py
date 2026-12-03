"""Grouped bar chart of the main metrics per strategy, as a PNG for the README."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402

# categorical slots in fixed order, keyed by strategy (color follows the entity, never its rank)
COLORS = {
    "bm25": "#257de0",
    "vector": "#f47230",
    "hybrid": "#00b894",
    "hybrid_graph": "#f2a600",
    "hybrid_mentions": "#ee7fac",
}
INK, INK2, GRID = "#191919", "#666666", "#e6e6e6"
METRICS = [
    ("file_acc@1", "File Acc@1"),
    ("file_acc@5", "File Acc@5"),
    ("file_mrr", "File MRR"),
    ("fn_recall@10", "Function Recall@10"),
]


def bar_chart(summary: dict[str, Any], out: Path, subtitle: str) -> None:
    strategies = list(summary)
    n = len(strategies)
    width = 0.8 / n
    fig, ax = plt.subplots(figsize=(9, 4.2), dpi=150)
    for i, s in enumerate(strategies):
        vals = [summary[s]["all"].get(m, 0.0) for m, _ in METRICS]
        xs = [j + (i - (n - 1) / 2) * width for j in range(len(METRICS))]
        bars = ax.bar(
            xs,
            vals,
            width - 0.02,
            color=COLORS.get(s, "#666666"),
            label=s,
            edgecolor="white",
            linewidth=1,
        )
        for b, v in zip(bars, vals, strict=True):  # small value labels above each bar
            ax.text(
                b.get_x() + b.get_width() / 2,
                v + 0.01,
                f"{v:.2f}",
                ha="center",
                va="bottom",
                fontsize=7,
                color=INK2,
            )
    ax.set_xticks(range(len(METRICS)), [label for _, label in METRICS], color=INK)
    ax.set_ylim(0, 1.05)
    ax.set_ylabel("score (higher is better)", color=INK2)
    ax.yaxis.grid(True, color=GRID, linewidth=0.8)
    ax.set_axisbelow(True)
    for side in ("top", "right", "left"):
        ax.spines[side].set_visible(False)
    ax.spines["bottom"].set_color(INK2)
    ax.tick_params(colors=INK2, length=0)
    ax.set_title(
        f"BugTrail bug localization by strategy ({subtitle})", color=INK, loc="left", fontsize=11
    )
    ax.legend(frameon=False, ncols=n, loc="upper left", bbox_to_anchor=(0, -0.08), labelcolor=INK)
    fig.tight_layout()
    fig.savefig(out, facecolor="white")
    plt.close(fig)
