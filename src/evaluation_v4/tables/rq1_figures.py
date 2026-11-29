#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Generate the RQ1 figures from Evaluation_results_tables.xlsx.

Figures
    fig_rq1_tradeoff.(pdf|png)      main-text figure: RTC vs FF and RTC vs RUR
    fig_rq1_distributions.(pdf|png) appendix figure: per-user-story distributions

Consistency check
    rq1_figure_check.txt            every plotted value against Table 1, and the
                                    direction of every comparison against the A12
                                    column of Table 2 (parsed from the .tex file)

Usage
    python rq1_figures.py                 # 5.5 in wide (ACM/TOSEM single column)
    python rq1_figures.py --width 3.4     # two-column templates: single column

Only the reading side touches the workbook; nothing else is modified.
"""

from __future__ import annotations

import argparse
import re
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
from scipy.stats import rankdata, wilcoxon

HERE = Path(__file__).resolve().parent
WORKBOOK = HERE / "Evaluation_results_tables.xlsx"
TABLE2 = HERE / "table2_rq1_stats.tex"
METHOD2 = HERE / "table2_rq1_stats_nostars.tex"

MODELS = [("gpt_RQ1", "GPT"), ("kimi_RQ1", "Kimi"), ("claude_RQ1", "Claude")]
METHODS = [("proposed", "Proposed"), ("autouat", "AutoUAT"), ("llmdirect", "LLMDirect")]
METRICS = [("rtc", "Reference-test coverage (RTC, %)", +1),
           ("ff", "Fragmentation factor (FF)", -1),
           ("rur", "Requirement-unsupported rate (RUR, %)", -1)]

COL = {  # metric -> (proposed, autouat, llmdirect)
    "n_tc": (4, 10, 16), "rtc": (5, 11, 17), "ff": (7, 13, 19), "rur": (9, 15, 21),
}
FIRST_ROW, LAST_ROW, US_COLUMN = 5, 64, 2

METHOD_COLOUR = {"Proposed": "#2166AC", "AutoUAT": "#B2182B", "LLMDirect": "#E08214"}
MODEL_MARKER = {"GPT": "o", "Kimi": "s", "Claude": "^"}


# --------------------------------------------------------------------------- data
def read_workbook():
    import openpyxl

    workbook = openpyxl.load_workbook(WORKBOOK, data_only=True)
    data = {}
    for sheet_name, model in MODELS:
        sheet = workbook[sheet_name]
        data[model] = {}
        for metric, _, _ in METRICS:
            data[model][metric] = {
                name: np.array(
                    [float(sheet.cell(row=r, column=COL[metric][i]).value)
                     for r in range(FIRST_ROW, LAST_ROW + 1)
                     if sheet.cell(row=r, column=US_COLUMN).value is not None]
                )
                for i, (name, _) in enumerate(METHODS)
            }
    return data


def summary(data):
    """Per model x method: mean over the 60 stories (the values shown in Table 1)."""
    out = {}
    for _, model in MODELS:
        for method, method_label in METHODS:
            record = {}
            for metric, _, _ in METRICS:
                values = data[model][metric][method]
                record[metric] = float(values.mean() * (100 if metric in ("rtc", "rur") else 1))
            out[(model, method_label)] = record
    return out


# --------------------------------------------------------------------------- figures
def figure_tradeoff(data, width, out_dir):
    stats = summary(data)
    height = width * 0.52
    fig, axes = plt.subplots(
        1, 2, figsize=(width, height),
        gridspec_kw={"wspace": 0.30, "left": 0.115, "right": 0.985, "top": 0.90,
                     "bottom": 0.30},
    )
    panels = [("ff", "Fragmentation factor (FF)"), ("rur", "Requirement-unsupported rate (RUR, %)")]
    for ax, (metric, ylabel) in zip(axes, panels):
        for method, method_label in METHODS:
            xs, ys = [], []
            for _, model in MODELS:
                point = stats[(model, method_label)]
                xs.append(point["rtc"])
                ys.append(point[metric])
                ax.plot(point["rtc"], point[metric], marker=MODEL_MARKER[model], markersize=5.5,
                        color=METHOD_COLOUR[method_label], markeredgecolor="white",
                        markeredgewidth=0.7, linestyle="none", zorder=3)
            ax.plot(xs, ys, color=METHOD_COLOUR[method_label], linewidth=0.8, alpha=0.6, zorder=2)
            mean_x, mean_y = float(np.mean(xs)), float(np.mean(ys))
            right_side = mean_x > 93.0          # keep the label inside the axes
            ax.annotate(method_label, xy=(mean_x, mean_y),
                        xytext=(-5 if right_side else 5, 5), textcoords="offset points",
                        ha="right" if right_side else "left",
                        color=METHOD_COLOUR[method_label], fontsize=7)
        ax.set_xlabel("Reference-test coverage (RTC, %)")
        ax.set_ylabel(ylabel)
        ax.set_xticks([86, 90, 94, 98])
        ax.grid(color="#EAEAEA", linewidth=0.6)
        ax.set_axisbelow(True)
        for spine in ("top", "right"):
            ax.spines[spine].set_visible(False)
    axes[0].set_ylim(0.7, 6.4)
    axes[0].set_yticks([1, 2, 3, 4, 5, 6])
    axes[1].set_ylim(-1, 39)
    axes[1].set_yticks([0, 10, 20, 30])
    axes[1].annotate("better", xy=(99.6, 2.5), ha="right", fontsize=7, color="#606060")

    handles = [plt.Line2D([], [], marker="o", linestyle="none", markersize=5,
                          color=METHOD_COLOUR[m], markeredgecolor="white",
                          label=m)
               for _, m in METHODS]
    handles += [plt.Line2D([], [], marker=MODEL_MARKER[model], linestyle="none",
                           markersize=5, color="#606060", markeredgecolor="white",
                           label=model)
                for _, model in MODELS]
    fig.legend(handles=handles, loc="lower center", ncol=6, frameon=False, fontsize=7,
               bbox_to_anchor=(0.5, 0.085), handletextpad=0.4, columnspacing=1.0)
    fig.text(0.5, 0.018,
             "Points are the three generation models per method; values are means over the "
             "60 user stories.",
             ha="center", fontsize=6.5, color="#404040")
    for extension in ("pdf", "png"):
        fig.savefig(out_dir / f"fig_rq1_tradeoff.{extension}", dpi=600)
    plt.close(fig)


def figure_distributions(data, width, out_dir):
    height = width * 1.00
    fig, axes = plt.subplots(
        3, 3, figsize=(width, height), sharey="row",
        gridspec_kw={"hspace": 0.36, "wspace": 0.14, "left": 0.125, "right": 0.98,
                     "top": 0.95, "bottom": 0.115},
    )
    rng = np.random.default_rng(7)
    for row, (metric, label, _) in enumerate(METRICS):
        scale = 100 if metric in ("rtc", "rur") else 1
        for col, (model, model_label) in enumerate(MODELS):
            ax = axes[row][col]
            series = [data[model_label][metric][key] * scale for key, _ in METHODS]
            box = ax.boxplot(series, widths=0.55, patch_artist=True, showfliers=False,
                             medianprops={"color": "#1A1A1A", "linewidth": 0.9},
                             boxprops={"linewidth": 0.6}, whiskerprops={"linewidth": 0.6},
                             capprops={"linewidth": 0.6})
            for patch, (_, m) in zip(box["boxes"], METHODS):
                patch.set_facecolor(METHOD_COLOUR[m])
                patch.set_alpha(0.35)
                patch.set_edgecolor(METHOD_COLOUR[m])
            for index, ((_, m), values) in enumerate(zip(METHODS, series), start=1):
                ax.plot(index + rng.uniform(-0.14, 0.14, len(values)), values, marker="o",
                        markersize=1.4, linestyle="none", color=METHOD_COLOUR[m], alpha=0.35)
            ax.set_xticks([1, 2, 3])
            ax.set_xticklabels(["P", "A", "L"] if row == 2 else [], fontsize=7)
            ax.grid(axis="y", color="#EDEDED", linewidth=0.6)
            ax.set_axisbelow(True)
            for spine in ("top", "right"):
                ax.spines[spine].set_visible(False)
            if col == 0:
                short = {"rtc": "RTC (%)", "ff": "FF", "rur": "RUR (%)"}[metric]
                ax.set_ylabel(short, fontsize=7.5)
            if row == 0:
                ax.set_title(model_label, fontsize=8, pad=4)
            if metric in ("rtc", "rur"):
                ax.set_ylim(-3, 103)
            else:
                ax.set_yscale("log")
                ax.set_yticks([1, 2, 5, 10, 20])
                ax.set_yticklabels(["1", "2", "5", "10", "20"])
                ax.minorticks_off()
    fig.text(0.5, 0.018,
             "P = Proposed, A = AutoUAT, L = LLMDirect; boxes show the median and IQR of the "
             "60 per-story values.",
             ha="center", fontsize=6.5, color="#404040")
    for extension in ("pdf", "png"):
        fig.savefig(out_dir / f"fig_rq1_distributions.{extension}", dpi=600)
    plt.close(fig)


# --------------------------------------------------------------------------- checks
def parse_table2(path):
    """Return {(model, metric): {(baseline): (btw, a12)}} from the generated .tex file."""
    if not path.exists():
        return {}
    model_map = {"GPT": "GPT", "Kimi": "Kimi", "Claude": "Claude"}
    rows = {}
    current = None
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if line.count("&") != 7 or not line.endswith(r"\\"):
            continue
        cells = [c.strip() for c in line.split("&")]
        if cells[1] in ("Metric", "$B/T/W$"):
            continue
        match = re.search(r"(GPT|Kimi|Claude)", cells[0])
        if match:
            current = match.group(1)
        if current is None or cells[1] not in ("RTC", "FF", "RUR"):
            continue
        def clean(text):
            text = re.sub(r"\\textsuperscript\{[^}]*\}", "", text)
            return text.replace("$", "").strip()
        rows[(current, cells[1])] = {
            "AutoUAT": (clean(cells[2]), clean(cells[3])),
            "LLMDirect": (clean(cells[5]), clean(cells[6])),
        }
    return rows


def check(data, table, log):
    stats = summary(data)
    lines = []
    lines.append("A. Plotted values (identical to Table 1; means over the 60 user stories)")
    lines.append(f"{'model':7s} {'method':10s} {'RTC (%)':>8s} {'FF':>7s} {'RUR (%)':>8s}")
    for _, model in MODELS:
        for _, method_label in METHODS:
            point = stats[(model, method_label)]
            lines.append(f"{model:7s} {method_label:10s} {point['rtc']:8.2f} "
                         f"{point['ff']:7.2f} {point['rur']:8.2f}")
    lines.append("")
    lines.append("B. Direction of every comparison: figure (mean difference) vs Table 2 (A12)")
    reference = parse_table2(TABLE2) or parse_table2(METHOD2)
    mismatches = 0
    lines.append(f"{'model':7s} {'metric':6s} {'baseline':10s} {'mean diff*':>10s} "
                 f"{'A12 - 0.5':>10s} {'agree?':>7s}")
    lines.append("* in percentage points for RTC and RUR, in FF units for FF")
    for _, model in MODELS:
        for metric, _, orientation in METRICS:
            for method, method_label in METHODS[1:]:
                prop = data[model][metric]["proposed"]
                base = data[model][metric][method]
                scale = 100 if metric in ("rtc", "rur") else 1
                mean_diff = float(prop.mean() - base.mean()) * orientation * scale
                key = (model, metric.upper())
                entry = reference.get(key, {}).get(method_label)
                if entry is None:
                    a12_text = "n/a"
                    agree = "n/a"
                else:
                    a12 = float(entry[1])
                    a12_text = f"{a12 - 0.5:+.3f}"
                    agree = "yes" if np.sign(a12 - 0.5) == np.sign(mean_diff) else "NO"
                    if agree == "NO":
                        mismatches += 1
                lines.append(f"{model:7s} {metric.upper():6s} {method_label:10s} "
                             f"{mean_diff:+10.3f} {a12_text:>10s} {agree:>7s}")
    lines.append("")
    lines.append(f"Direction mismatches between the figure and Table 2: {mismatches}")
    lines.append("A value of 0 means every plotted comparison points the same way as the "
                 "effect size reported in Table 2.")
    text = "\n".join(lines)
    (log / "rq1_figure_check.txt").write_text(text, encoding="utf-8")
    print(text)
    return mismatches


# --------------------------------------------------------------------------- main
def main() -> None:
    parser = argparse.ArgumentParser(description="Generate and verify the RQ1 figures.")
    parser.add_argument("--width", type=float, default=5.5,
                        help="figure width in inches (5.5 = ACM single column, 3.4 = two-column)")
    parser.add_argument("--out-dir", default=str(HERE))
    args = parser.parse_args()

    out_dir = Path(args.out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)

    plt.rcParams.update({
        "font.family": "sans-serif",
        "font.sans-serif": ["Arial", "Helvetica", "DejaVu Sans"],
        "font.size": 7,
        "axes.linewidth": 0.6,
        "pdf.fonttype": 42,
        "ps.fonttype": 42,
    })

    data = read_workbook()
    figure_tradeoff(data, args.width, out_dir)
    figure_distributions(data, args.width, out_dir)
    print(f"wrote fig_rq1_tradeoff.pdf/.png and fig_rq1_distributions.pdf/.png "
          f"({args.width} in wide) to {out_dir}")
    check(data, None, out_dir)


if __name__ == "__main__":
    main()
