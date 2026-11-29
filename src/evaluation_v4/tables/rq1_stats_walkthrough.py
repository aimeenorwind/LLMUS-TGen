#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Step-by-step reproduction of every number in Table 2 / Appendix Table A1.

This script is written for *reading*, not for speed. It prints every intermediate
quantity so that the values in the paper can be reproduced and audited by hand:

    Part 0  which cells of the workbook are read
    Part 1  one worked example cell (GPT / RTC / vs AutoUAT), step by step
            - paired values -> oriented differences -> B/T/W counts
            - paired A12, pooled A12 (with the actual ranks)
            - Wilcoxon signed-rank: W+, W-, tie-corrected variance, z, p
            - Cliff's delta
    Part 2  the same computation for all 18 cells
    Part 3  Holm adjustment of the 18 raw p-values, showing the multipliers
    Part 4  cross-check of the printed values against the generated Table 2 file

Run:
    python rq1_stats_walkthrough.py

It only reads files; nothing is written (except Python's own __pycache__ if the
generated tables are imported, which they are not).
"""

from __future__ import annotations

import math
import re
from fractions import Fraction
from pathlib import Path

import numpy as np
from scipy.stats import norm, rankdata, wilcoxon

HERE = Path(__file__).resolve().parent
WORKBOOK = HERE / "Evaluation_results_tables.xlsx"
TABLE2 = HERE / "table2_rq1_stats.tex"

# ---------------------------------------------------------------- workbook layout
# rows 5..64 are the 60 user stories; column B holds the story label.
METRIC_COLUMN = {          # metric -> (proposed, autouat, llmdirect)
    "RTC": (5, 11, 17),
    "FF": (7, 13, 19),
    "RUR": (9, 15, 21),
}
ORIENTATION = {"RTC": +1, "FF": -1, "RUR": -1}   # +1: larger is better
MODELS = [("gpt_RQ1", "GPT"), ("kimi_RQ1", "Kimi"), ("claude_RQ1", "Claude")]
BASELINES = [("autouat", "AutoUAT", 1), ("llmdirect", "LLMDirect", 2)]
METRICS = ["RTC", "FF", "RUR"]


def read_column(sheet, column: int) -> np.ndarray:
    """The 60 per-story values of one metric for one method."""
    values = []
    for row in range(5, 65):
        if sheet.cell(row=row, column=2).value is None:
            continue
        values.append(float(sheet.cell(row=row, column=column).value))
    return np.array(values)


def read_all():
    import openpyxl

    workbook = openpyxl.load_workbook(WORKBOOK, data_only=True)
    data = {}
    for sheet_name, model in MODELS:
        sheet = workbook[sheet_name]
        data[model] = {}
        for metric in METRICS:
            proposed_col, autouat_col, llmdirect_col = METRIC_COLUMN[metric]
            data[model][metric] = {
                "Proposed": read_column(sheet, proposed_col),
                "AutoUAT": read_column(sheet, autouat_col),
                "LLMDirect": read_column(sheet, llmdirect_col),
            }
    return data


# ---------------------------------------------------------------- statistics
def bt_w_counts(x, y):
    """B/T/W = strictly better / equal / strictly worse for the first sample."""
    diff = x - y
    return int((diff > 0).sum()), int((diff == 0).sum()), int((diff < 0).sum())


def a12_paired_exact(better: int, tied: int, n: int) -> Fraction:
    """(B + 0.5T)/n, kept exact."""
    return Fraction(2 * better + tied, 2 * n)


def a12_pooled_exact(x, y):
    """Pooled A12 with all intermediate quantities, kept exact.

    Ranks are assigned with average ties, which can produce half-integers, so we
    work with 2*rank (always an integer) and return
        A12 = (R1/m - (m+1)/2)/n = (2*R1 - m*(m+1)) / (2*m*n).
    """
    m, n = len(x), len(y)
    pooled = np.concatenate([x, y])
    ranks = rankdata(pooled, method="average")
    ranks_x = ranks[:m]
    two_r1 = int(round(2.0 * ranks_x.sum()))
    value = Fraction(two_r1 - m * (m + 1), 2 * m * n)
    return value, ranks, two_r1


def wilcoxon_details(x, y):
    """Signed-rank quantities, incl. the tie-corrected variance (no continuity corr.)."""
    diff = x - y
    nonzero = diff[diff != 0]
    n = len(nonzero)
    ranks = rankdata(np.abs(nonzero), method="average")
    w_plus = float(ranks[nonzero > 0].sum())
    w_minus = float(ranks[nonzero < 0].sum())
    mean_w = n * (n + 1) / 4
    var_w = float((ranks ** 2).sum()) / 4.0      # Var(W+) = 1/4 * sum(r_i^2)
    z = (w_plus - mean_w) / math.sqrt(var_w) if n else 0.0
    p_manual = 2 * norm.sf(abs(z)) if n else 1.0
    p_scipy = float(
        wilcoxon(x, y, zero_method="wilcox", alternative="two-sided", method="approx").pvalue
    )
    return nonzero, ranks, w_plus, w_minus, mean_w, var_w, z, p_manual, p_scipy


def holm(p_values):
    order = sorted(range(len(p_values)), key=lambda i: p_values[i])
    adjusted, previous = [0.0] * len(p_values), 0.0
    for rank, index in enumerate(order):
        previous = adjusted[index] = min(1.0, max(previous, (len(p_values) - rank) * p_values[index]))
    return adjusted


def stars(p):
    return "***" if p < 0.001 else "**" if p < 0.01 else "*" if p < 0.05 else ""


def fmt3(value: Fraction) -> str:
    """Exact round-half-up to three decimals (so 389/400 -> 0.973, not 0.972)."""
    scaled, remainder = divmod(value.numerator * 1000, value.denominator)
    if remainder * 2 >= value.denominator:
        scaled += 1
    return f"{scaled // 1000}.{abs(scaled) % 1000:03d}"


# ---------------------------------------------------------------- part 1
def part1(data):
    metric, model, baseline = "RTC", "GPT", "AutoUAT"
    orientation = ORIENTATION[metric]
    print("=" * 100)
    print(f"PART 1 -- worked example: {model} / {metric} / Proposed vs {baseline}")
    print("=" * 100)
    print(f"Read columns: sheet {[s for s, m in MODELS if m == model][0]}, "
          f"Proposed = column {METRIC_COLUMN[metric][0]}, {baseline} = column {METRIC_COLUMN[metric][1]}, rows 5-64")
    print(f"Orientation: {metric} has orientation {orientation:+d} "
          f"({'larger' if orientation > 0 else 'smaller'} is better), so we compare "
          f"{'x - y' if orientation > 0 else '(-x) - (-y)'} = oriented_proposed - oriented_baseline.")

    x = orientation * data[model][metric]["Proposed"]
    y = orientation * data[model][metric][baseline]
    diff = x - y

    print("\n(1) the first 12 of the 60 paired differences")
    print(f"    {'i':>3} {'proposed':>9} {'baseline':>9} {'oriented diff':>14}")
    for i in range(12):
        print(f"    {i + 1:>3} {x[i]:>9.2f} {y[i]:>9.2f} {diff[i]:>14.2f}")
    print("    ...")

    better, tied, worse = bt_w_counts(x, y)
    print(f"\n(2) B/T/W counts    B = {better} (diff > 0), T = {tied} (diff == 0), "
          f"W = {worse} (diff < 0)   ->  {better}/{tied}/{worse}, sum = {better + tied + worse}")
    values, counts = np.unique(np.round(diff, 6), return_counts=True)
    print("    distribution of the difference values: "
          + ", ".join(f"{v:+.2f}: {c}" for v, c in zip(values, counts)))

    a12p = a12_paired_exact(better, tied, len(x))
    print(f"\n(3) paired A12      = (B + 0.5*T)/n = ({better} + 0.5*{tied})/{len(x)} "
          f"= {a12p} = {float(a12p):.4f}  -> reported in the appendix")

    a12pool, ranks, two_r1 = a12_pooled_exact(x, y)
    print("\n(4) pooled A12      both samples (60 + 60) pooled, ranks with average ties")
    print(f"    2*R1 = {two_r1}  (R1 = {two_r1 / 2:.1f} = sum of the ranks of the 60 proposed values)")
    print(f"    A12 = (R1/m - (m+1)/2)/n = ({two_r1 / 2:.1f}/60 - 30.5)/60 = {a12pool} "
          f"= {float(a12pool):.4f}  -> reported in Table 2")

    nonzero, nz_ranks, w_plus, w_minus, mean_w, var_w, z, p_manual, p_scipy = wilcoxon_details(x, y)
    print("\n(5) Wilcoxon signed-rank test (non-zero differences only)")
    print(f"    non-zero differences: {len(nonzero)}  (the other {tied} are dropped)")
    print(f"    W+ = {w_plus:.1f} (sum of ranks of positive differences), W- = {w_minus:.1f}")
    print(f"    E[W+] = n(n+1)/4 = {len(nonzero)}*{len(nonzero) + 1}/4 = {mean_w:.1f}")
    print(f"    Var[W+] = sum(rank^2)/4 = {var_w:.2f}   (this form handles ties automatically)")
    print(f"    z = (W+ - E[W+]) / sd = ({w_plus:.1f} - {mean_w:.1f}) / {math.sqrt(var_w):.3f} = {z:+.4f}")
    print(f"    p (manual, 2*(1-Phi(|z|))) = {p_manual:.4e}")
    print(f"    p (scipy.stats.wilcoxon)   = {p_scipy:.4e}")

    delta = Fraction(better - worse, len(x))
    print(f"\n(6) Cliff's delta   = (B - W)/n = ({better} - {worse})/{len(x)} = {float(delta):+.4f} "
          f"(= 2*A12_paired - 1 = {float(2 * a12p - 1):+.4f})")


# ---------------------------------------------------------------- parts 2-4
def compute_table(data):
    rows = []
    for _, model in MODELS:
        for metric in METRICS:
            orientation = ORIENTATION[metric]
            for baseline_key, baseline_label, _ in BASELINES:
                x = orientation * data[model][metric]["Proposed"]
                y = orientation * data[model][metric][baseline_label]
                better, tied, worse = bt_w_counts(x, y)
                a12p = a12_paired_exact(better, tied, len(x))
                a12pool, _, _ = a12_pooled_exact(x, y)
                p = float(wilcoxon(x, y, zero_method="wilcox", alternative="two-sided",
                                   method="approx").pvalue)
                rows.append({"model": model, "metric": metric, "baseline": baseline_label,
                             "btw": f"{better}/{tied}/{worse}", "a12p": a12p, "a12pool": a12pool,
                             "delta": Fraction(better - worse, len(x)), "p": p})
    for row, adjusted in zip(rows, holm([r["p"] for r in rows])):
        row["p_holm"] = adjusted
        row["stars"] = stars(adjusted)
    return rows


def part2(rows):
    print("\n" + "=" * 100)
    print("PART 2 -- the same six steps for all 18 comparisons")
    print("=" * 100)
    print(f"{'model':7s} {'metric':5s} {'baseline':10s} {'B/T/W':>9s} {'A12pair':>8s} "
          f"{'A12pool':>8s} {'delta':>7s} {'p':>11s}")
    for row in rows:
        print(f"{row['model']:7s} {row['metric']:5s} {row['baseline']:10s} {row['btw']:>9s} "
              f"{fmt3(row['a12p']):>8s} {fmt3(row['a12pool']):>8s} "
              f"{float(row['delta']):+7.3f} {row['p']:11.3e}")


def part3(rows):
    print("\n" + "=" * 100)
    print("PART 3 -- Holm adjustment of the 18 raw p-values (family m = 18)")
    print("=" * 100)
    m = len(rows)
    order = sorted(rows, key=lambda r: r["p"])
    previous = 0.0
    print(f"{'rank':>4} {'comparison':38s} {'raw p':>11s} {'x(m-k+1)':>9s} {'candidate':>11s} "
          f"{'p_Holm':>11s} {'raw*mult':>11s} {'stars':>5s}")
    for rank, row in enumerate(order, start=1):
        multiplier = m - rank + 1
        candidate = row["p"] * multiplier
        adjusted = min(1.0, max(previous, candidate))
        previous = adjusted
        name = f"{row['model']}/{row['metric']}/{row['baseline']}"
        print(f"{rank:>4} {name:38s} {row['p']:11.3e} {multiplier:>9d} {candidate:11.3e} "
              f"{adjusted:11.3e} {candidate:11.3e} {stars(adjusted):>5s}")
    print("Note: when a candidate is smaller than the previous adjusted value, the")
    print("monotonicity step raises it to that previous value (last rows above).")
    print(f"largest Holm-adjusted p = {max(r['p_holm'] for r in rows):.4f}")


def part4(rows):
    print("\n" + "=" * 100)
    print("PART 4 -- cross-check against the generated Table 2 file")
    print("=" * 100)
    if not TABLE2.exists():
        print(f"    {TABLE2.name} not found; run rq1_stats_tables.py first.")
        return
    text = TABLE2.read_text(encoding="utf-8")
    cells = [c.strip() for line in text.splitlines() if "&" in line for c in line.split("&")]
    mismatches = []
    for row in rows:
        for token in (row["btw"], fmt3(row["a12pool"])):
            if token not in cells:
                mismatches.append((row["model"], row["metric"], row["baseline"], token))
    print(f"    parsed {len(cells)} cells from {TABLE2.name}")
    if mismatches:
        print("    MISMATCHES:")
        for item in mismatches:
            print("      ", item)
    else:
        print("    all B/T/W counts and pooled A12 values appear in Table 2 "
              "(p-values are formatted there in scientific notation)")


def main() -> None:
    data = read_all()
    part1(data)
    rows = compute_table(data)
    part2(rows)
    part3(rows)
    part4(rows)


if __name__ == "__main__":
    main()
