#!/usr/bin/env python3
"""Build the two overview figures of the manuscript from the frozen article tables.

* Figure 1: original-case Decision Accuracy and Logical Hallucination per
  configuration with Wilson 95% intervals, from
  ``tables/table_main_original_performance.csv``.
* Figure 2: semantic flip rate per configuration and metamorphic transformation
  family, from ``tables/table_metamorphic_semantic_flip_rates.csv``.

Every plotted value is read from those tables; nothing is entered by hand and no
model is called. The script was added after the Alpha 8 study freeze and does not
change any analysis.
"""

from __future__ import annotations

import argparse
import csv
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
import numpy as np  # noqa: E402

# One journal page width (7.2 in) once the tight bounding box has added its padding; smallest text 7 pt.
PAGE_WIDTH_IN = 7.08
STYLE = {
    "font.size": 9,
    "axes.titlesize": 9,
    "axes.labelsize": 9,
    "legend.fontsize": 8,
    "xtick.labelsize": 7,
    "ytick.labelsize": 7,
    "axes.spines.top": False,
    "axes.spines.right": False,
    "xtick.direction": "out",
    "ytick.direction": "out",
    "legend.frameon": False,
    "savefig.dpi": 400,
    "savefig.bbox": "tight",
    "pdf.fonttype": 42,
    "ps.fonttype": 42,
    "svg.hashsalt": "constraint-aware-llm-decision-evaluation",
}
ACCURACY_COLOR = "#2F6B9A"
LH_COLOR = "#B5482A"
GRID_COLOR = "#D9D9D9"
FAMILIES = (
    ("constraint_order", "Constraint\norder"),
    ("constraint_paraphrase", "Constraint\nparaphrase"),
    ("irrelevant_context", "Irrelevant\ncontext"),
    ("label_rotation", "Label\nrotation"),
    ("numeric_format", "Numeric\nformat"),
    ("option_order", "Option\norder"),
)
# Metadata keys cleared so that repeated runs write identical files.
SAVE_METADATA = {"pdf": {"CreationDate": None}, "svg": {"Date": None}, "png": {}}


def read_csv(path: Path) -> list[dict[str, str]]:
    with path.open(encoding="utf-8", newline="") as handle:
        return list(csv.DictReader(handle))


def figure_main_performance(rows: list[dict[str, str]]) -> plt.Figure:
    """Figure 1: two panels sharing the configuration axis."""
    ordered = sorted(rows, key=lambda row: float(row["accuracy_pct"]))
    labels = [row["model"] for row in ordered]
    y = np.arange(len(ordered))
    panels = (
        ("Decision Accuracy (%)", "accuracy_pct", "accuracy_wilson_ci95_low_pct", "accuracy_wilson_ci95_high_pct",
         ACCURACY_COLOR, "o"),
        ("Logical Hallucination rate (%)", "logical_hallucination_pct", "lh_wilson_ci95_low_pct",
         "lh_wilson_ci95_high_pct", LH_COLOR, "s"),
    )
    with plt.rc_context(STYLE):
        fig, axes = plt.subplots(1, 2, figsize=(PAGE_WIDTH_IN, 2.9), sharey=True, layout="constrained")
        for ax, (xlabel, value, low, high, color, marker) in zip(axes, panels):
            estimate = np.asarray([float(row[value]) for row in ordered])
            lower = np.asarray([float(row[low]) for row in ordered])
            upper = np.asarray([float(row[high]) for row in ordered])
            ax.xaxis.grid(True, color=GRID_COLOR, linewidth=0.6, zorder=0)
            ax.set_axisbelow(True)
            ax.errorbar(
                estimate, y, xerr=np.vstack([estimate - lower, upper - estimate]),
                fmt=marker, color=color, markersize=5, capsize=2.5, linewidth=1.1, zorder=3,
            )
            ax.set_xlim(-4, 104)
            ax.set_xticks(range(0, 101, 20))
            ax.set_ylim(-0.6, len(ordered) - 0.4)
            ax.set_xlabel(xlabel)
            ax.tick_params(axis="y", length=0)
            ax.spines["left"].set_visible(False)
        axes[0].set_yticks(y, labels)
    return fig


def _text_color(rgba: tuple[float, float, float, float]) -> str:
    """Black or white, whichever has the higher contrast on the cell colour."""
    channels = [c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4 for c in rgba[:3]]
    luminance = 0.2126 * channels[0] + 0.7152 * channels[1] + 0.0722 * channels[2]
    return "black" if (luminance + 0.05) / 0.05 >= 1.05 / (luminance + 0.05) else "white"


def figure_flip_heatmap(rows: list[dict[str, str]]) -> plt.Figure:
    """Figure 2: configuration by transformation-family heatmap with printed values."""
    labels = [row["model"] for row in rows]
    values = np.asarray(
        [[float(row[f"{family}_semantic_flip_rate_pct"]) for family, _ in FAMILIES] for row in rows]
    )
    upper = float(10 * np.ceil(values.max() / 10))
    with plt.rc_context(STYLE):
        fig, ax = plt.subplots(figsize=(PAGE_WIDTH_IN, 3.3), layout="constrained")
        image = ax.imshow(values, cmap="viridis", vmin=0, vmax=upper, aspect="auto")
        for i in range(values.shape[0]):
            for j in range(values.shape[1]):
                ax.text(
                    j, i, f"{values[i, j]:.1f}", ha="center", va="center", fontsize=8,
                    color=_text_color(image.cmap(image.norm(values[i, j]))),
                )
        ax.set_xticks(range(len(FAMILIES)), [label for _, label in FAMILIES])
        ax.set_yticks(range(len(labels)), labels)
        ax.tick_params(length=0)
        for spine in ax.spines.values():
            spine.set_visible(False)
        colorbar = fig.colorbar(image, ax=ax, pad=0.02)
        colorbar.set_label("Semantic flip rate (%)")
        colorbar.outline.set_visible(False)
    return fig


def save(fig: plt.Figure, out: Path, stem: str, formats: list[str]) -> list[Path]:
    out.mkdir(parents=True, exist_ok=True)
    written = []
    with plt.rc_context(STYLE):
        for extension in formats:
            path = out / f"{stem}.{extension}"
            fig.savefig(path, format=extension, metadata=SAVE_METADATA.get(extension, {}))
            written.append(path)
    plt.close(fig)
    return written


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--tables", required=True, type=Path, help="Folder with the article-ready CSV tables")
    parser.add_argument("--out", required=True, type=Path)
    parser.add_argument("--formats", nargs="+", default=["pdf", "svg", "png"], choices=["pdf", "svg", "png"])
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    written = save(
        figure_main_performance(read_csv(args.tables / "table_main_original_performance.csv")),
        args.out, "figure_main_original_performance", args.formats,
    )
    written += save(
        figure_flip_heatmap(read_csv(args.tables / "table_metamorphic_semantic_flip_rates.csv")),
        args.out, "figure_metamorphic_semantic_flip_rates", args.formats,
    )
    for path in written:
        print(path.as_posix())


if __name__ == "__main__":
    main()
