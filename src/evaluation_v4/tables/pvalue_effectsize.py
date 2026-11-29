#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Paired p-value and effect-size computation (RQ1 / RQ3 style).

The algorithms are ported from ``RQ3_pvalue_effectsize_w.ipynb``:

* Wilcoxon signed-rank test  -- scipy, zero_method='wilcox', two-sided, approx
* Wilcoxon effect size r     -- r = Z / sqrt(N), both the notebook variant and a
                                self-consistent variant derived from the p-value
* Vargha-Delaney A12         -- the notebook's pooled (two-sample) formula, plus
                                the paired variant for paired designs
* Holm correction            -- over the whole family of comparisons

Kendall's W and Friedman are intentionally not included: the notebook used them
for agreement among human raters, while every result in this study comes from an
LLM judge and has no human evaluation. How consistently the effect holds across
user stories is expressed instead by the win/tie/loss counts and A12 (a win share
of 58/60 is the same statement as A12 = 0.975).

Usage
-----
    # RQ1: all 24 paired comparisons (proposed vs each baseline, 3 LLM groups)
    python pvalue_effectsize.py

    # one cell, verbose
    python pvalue_effectsize.py --llm gpt --metric ff --baseline autouat -v

    # use the frozen per-user-story snapshot instead of the result workbooks
    python pvalue_effectsize.py --json E:/codex/phd/RQ1_frozen_20260927/frozen_data.json

    # arbitrary paired vectors (e.g. the RQ3 expert ratings)
    python pvalue_effectsize.py --x "4,5,5" --y "5,5,3" -v

    # reproduce the notebook's RQ3 numbers as a port sanity check
    python pvalue_effectsize.py --demo

Optional CSV / LaTeX export is written only when --csv / --latex are given.
"""

from __future__ import annotations

import argparse
import csv
import json
import os
import sys
from pathlib import Path

import numpy as np
from scipy.stats import norm, rankdata, wilcoxon

HERE = Path(__file__).resolve().parent
BASE = HERE.parent  # .../src/evaluation_v4

LLMS = ("gpt", "kimi", "claude")
METHODS = ("proposed", "autouat", "llmdirect")
BASELINES = ("autouat", "llmdirect")

# Orientation: +1 = larger is better, -1 = smaller is better.
METRICS = {
    "n_tc": {"orientation": -1, "tex": r"\#TC"},
    "rtc": {"orientation": +1, "tex": "RTC"},
    "ff": {"orientation": -1, "tex": "FF"},
    "rur": {"orientation": -1, "tex": "RUR"},
}

WORKBOOK_COLUMNS = {
    "proposed": {"n_tc": 4, "rtc": 5, "fr": 6, "ff": 7, "sun": 8, "rur": 9},
    "autouat": {"n_tc": 10, "rtc": 11, "fr": 12, "ff": 13, "sun": 14, "rur": 15},
    "llmdirect": {"n_tc": 16, "rtc": 17, "fr": 18, "ff": 19, "sun": 20, "rur": 21},
}
US_COLUMN, N_REFERENCE_COLUMN = 2, 3
FIRST_ROW, LAST_ROW = 5, 64

# The notebook forces method='approx'. That is fine for the 60-pair RQ1 design but
# inaccurate for very small samples; use --wilcoxon-method auto|exact there.
WILCOXON_METHOD = "approx"


# --------------------------------------------------------------------------- #
# effect size and test primitives (ported from the notebook)
# --------------------------------------------------------------------------- #
def wilcoxon_signed_rank(x, y, method: str | None = None):
    """Wilcoxon signed-rank test exactly as called in the notebook."""
    method = method or WILCOXON_METHOD
    statistic, p_value = wilcoxon(
        np.asarray(x, float),
        np.asarray(y, float),
        zero_method="wilcox",
        alternative="two-sided",
        method=method,
    )
    return float(statistic), float(p_value)


def signed_rank_sums(x, y) -> tuple[float, float, int]:
    """W+ (rank sum of positive differences) and W- (rank sum of negative ones)."""
    diff = np.asarray(x, float) - np.asarray(y, float)
    diff = diff[diff != 0]
    if diff.size == 0:
        return 0.0, 0.0, 0
    ranks = rankdata(np.abs(diff), method="average")
    return (
        float(ranks[diff > 0].sum()),
        float(ranks[diff < 0].sum()),
        int(diff.size),
    )


def direction_of_effect(x, y) -> int:
    """+1 when the first sample tends to be larger, -1 when it tends to be smaller."""
    w_plus, w_minus, n_nonzero = signed_rank_sums(x, y)
    if n_nonzero == 0:
        return 0
    if w_plus == w_minus:
        return int(np.sign(np.mean(np.asarray(x, float) - np.asarray(y, float))))
    return 1 if w_plus > w_minus else -1


def wilcoxon_effect_size_r_notebook(x, y) -> tuple[float, float, int]:
    """r = Z / sqrt(N) following the notebook implementation.

    The notebook derives Z from scipy's rank-sum statistic with the
    no-ties/no-correction variance and divides by sqrt(N) where N counts only
    the non-zero differences. It is reproduced here verbatim so the RQ3 numbers
    can be checked, but see ``wilcoxon_effect_size_r_consistent`` for the
    ambiguity this creates when a design has many ties.
    """
    statistic, p_value = wilcoxon_signed_rank(x, y)
    diff = np.asarray(x, float) - np.asarray(y, float)
    diff = diff[diff != 0]
    n = len(diff)
    if n == 0:
        return float("nan"), float("nan"), 0
    mean_w = n * (n + 1) / 4
    std_w = np.sqrt(n * (n + 1) * (2 * n + 1) / 24)
    z = abs((statistic - mean_w) / std_w) * (np.sign(np.mean(diff)) or direction_of_effect(x, y))
    return float(z), float(z / np.sqrt(n)), n


def wilcoxon_effect_size_r_consistent(x, y, denominator: int | None = None):
    """Self-consistent r = Z / sqrt(N) with Z taken from the reported p-value.

    ``denominator`` defaults to the number of pairs, which keeps r comparable
    across cells regardless of how many pairs are tied.
    """
    _statistic, p_value = wilcoxon_signed_rank(x, y)
    if p_value <= 0:
        return float("nan"), float("nan")
    z = norm.isf(p_value / 2) * direction_of_effect(x, y)
    n = len(x) if denominator is None else denominator
    return float(z), float(z / np.sqrt(n))


def vargha_delaney_a12_pooled(x, y) -> float:
    """The notebook's A12: both samples pooled before ranking (independent version)."""
    x = np.asarray(x, float)
    y = np.asarray(y, float)
    m, n = len(x), len(y)
    ranks = rankdata(np.concatenate([x, y]), method="average")
    r1 = ranks[:m].sum()
    return float((r1 / m - (m + 1) / 2) / n)


def vargha_delaney_a12_paired(x, y) -> tuple[float, int, int, int]:
    """A12 for paired data: (wins + 0.5 * ties) / pairs, with win/tie/loss counts."""
    diff = np.asarray(x, float) - np.asarray(y, float)
    wins = int((diff > 0).sum())
    ties = int((diff == 0).sum())
    losses = int((diff < 0).sum())
    return float((wins + 0.5 * ties) / len(diff)), wins, ties, losses


def magnitude_a12(a12: float) -> str:
    """Vargha-Delaney thresholds on the distance from 0.5."""
    gap = abs(a12 - 0.5)
    if gap < 0.06:
        return "negligible"
    if gap < 0.14:
        return "small"
    if gap < 0.21:
        return "medium"
    return "large"


def magnitude_r(r: float) -> str:
    """Cohen's conventional thresholds for r (0.1 / 0.3 / 0.5)."""
    gap = abs(r)
    if gap < 0.1:
        return "negligible"
    if gap < 0.3:
        return "small"
    if gap < 0.5:
        return "medium"
    return "large"


def holm_adjust(p_values) -> list[float]:
    """Holm-Bonferroni adjustment; preserves the input order."""
    p_values = list(map(float, p_values))
    order = sorted(range(len(p_values)), key=lambda i: p_values[i])
    adjusted = [0.0] * len(p_values)
    previous = 0.0
    for rank, index in enumerate(order):
        value = min(1.0, max(previous, (len(p_values) - rank) * p_values[index]))
        adjusted[index] = value
        previous = value
    return adjusted


def stars(p_value: float) -> str:
    if p_value < 0.001:
        return "***"
    if p_value < 0.01:
        return "**"
    if p_value < 0.05:
        return "*"
    return ""


def paired_comparison(x, y, higher_is_better: bool = True) -> dict:
    """Everything the notebook computes for one paired comparison."""
    x = np.asarray(x, float)
    y = np.asarray(y, float)
    if x.shape != y.shape:
        raise ValueError(f"paired vectors must have equal length, got {x.shape} and {y.shape}")
    if not higher_is_better:
        x, y = -x, -y
    statistic, p_value = wilcoxon_signed_rank(x, y)
    a12_paired, wins, ties, losses = vargha_delaney_a12_paired(x, y)
    z_notebook, r_notebook, n_nonzero = wilcoxon_effect_size_r_notebook(x, y)
    z_consistent, r_consistent = wilcoxon_effect_size_r_consistent(x, y)
    return {
        "pairs": len(x),
        "wins": wins,
        "ties": ties,
        "losses": losses,
        "discordant": wins + losses,
        "statistic": statistic,
        "p": p_value,
        "a12_paired": a12_paired,
        "a12_pooled": vargha_delaney_a12_pooled(x, y),
        "cliff_delta": 2 * a12_paired - 1,
        "magnitude_a12": magnitude_a12(a12_paired),
        "z_notebook": z_notebook,
        "r_notebook": r_notebook,
        "n_nonzero": n_nonzero,
        "z_consistent": z_consistent,
        "r_consistent": r_consistent,
        "magnitude_r": magnitude_r(r_consistent),
    }


# --------------------------------------------------------------------------- #
# data access
# --------------------------------------------------------------------------- #
def workbook_path(llm: str) -> Path:
    return BASE / f"datasets_{llm}" / f"{llm}_results" / f"Evaluation_results_{llm}.xlsx"


def load_from_workbooks(base=None) -> dict:
    """Read the per-user-story metrics straight from the result workbooks."""
    import openpyxl

    base = Path(base) if base else BASE
    data: dict[str, dict[str, dict[str, float]]] = {}
    for llm in LLMS:
        path = base / f"datasets_{llm}" / f"{llm}_results" / f"Evaluation_results_{llm}.xlsx"
        if not path.exists():
            raise SystemExit(f"workbook not found: {path}")
        sheet = openpyxl.load_workbook(path, data_only=True).worksheets[0]
        data[llm] = {}
        for row in range(FIRST_ROW, LAST_ROW + 1):
            us = sheet.cell(row=row, column=US_COLUMN).value
            if not us:
                continue
            story = str(us).strip()
            data[llm][story] = {"n_reference": sheet.cell(row=row, column=N_REFERENCE_COLUMN).value}
            for method, columns in WORKBOOK_COLUMNS.items():
                for metric, column in columns.items():
                    value = sheet.cell(row=row, column=column).value
                    data[llm][story][f"{method}:{metric}"] = value
    return data


def load_from_frozen(path) -> dict:
    """Read the per-user-story metrics from the frozen snapshot JSON."""
    with open(path, encoding="utf-8") as handle:
        rows = json.load(handle)["per_us"]
    data: dict[str, dict[str, dict[str, float]]] = {}
    for row in rows:
        data.setdefault(row["llm"], {}).setdefault(row["us"], {})
        story = data[row["llm"]][row["us"]]
        story["n_reference"] = row["n_reference"]
        for metric in ("n_tc", "rtc", "ff", "rur"):
            story[f"{row['method']}:{metric}"] = row[metric]
    return data


def paired_vectors(data, llm, method_a, method_b, metric):
    """Return (x, y) arrays from method_a and method_b aligned by user story."""
    stories = sorted(data[llm])
    x, y, used = [], [], []
    for story in stories:
        record = data[llm][story]
        a = record.get(f"{method_a}:{metric}")
        b = record.get(f"{method_b}:{metric}")
        if a is None or b is None:
            continue
        x.append(float(a))
        y.append(float(b))
        used.append(story)
    return np.array(x), np.array(y), used


# --------------------------------------------------------------------------- #
# reporting
# --------------------------------------------------------------------------- #
FIELDS = [
    "llm", "metric", "baseline", "pairs", "wins", "ties", "losses", "discordant",
    "a12_paired", "a12_pooled", "cliff_delta", "magnitude_a12",
    "z_notebook", "r_notebook", "z_consistent", "r_consistent", "magnitude_r",
    "statistic", "p", "p_holm", "stars",
]


def build_rows(data, llms=LLMS, metrics=None, baselines=BASELINES, family: str = "all") -> list[dict]:
    metrics = metrics or list(METRICS)
    rows = []
    for llm in llms:
        for metric in metrics:
            for baseline in baselines:
                x, y, _ = paired_vectors(data, llm, "proposed", baseline, metric)
                result = paired_comparison(x, y, METRICS[metric]["orientation"] > 0)
                result.update({"llm": llm, "metric": metric, "baseline": baseline})
                rows.append(result)

    if family == "per-metric":
        for metric in metrics:
            subset = [r for r in rows if r["metric"] == metric]
            for row, adjusted in zip(subset, holm_adjust([r["p"] for r in subset])):
                row["p_holm"] = adjusted
    else:
        for row, adjusted in zip(rows, holm_adjust([r["p"] for r in rows])):
            row["p_holm"] = adjusted
    for row in rows:
        row["stars"] = stars(row["p_holm"])
    return rows


def print_table(rows: list[dict]) -> None:
    header = ("%-7s %-5s %-10s %4s %4s %4s %4s %8s %8s %8s %8s %8s %11s %11s %-10s" % (
        "llm", "metric", "baseline", "n", "W", "T", "L",
        "A12pair", "A12pool", "cliffD", "r_nb", "r_cons", "p", "p_Holm", "mag(A12)",
    ))
    print(header)
    print("-" * len(header))
    for row in rows:
        print("%-7s %-5s %-10s %4d %4d %4d %4d %8.3f %8.3f %8.3f %8.3f %8.3f %11.2e %11.2e %-10s"
              % (row["llm"], row["metric"], row["baseline"], row["pairs"], row["wins"],
                 row["ties"], row["losses"], row["a12_paired"], row["a12_pooled"],
                 row["cliff_delta"], row["r_notebook"], row["r_consistent"],
                 row["p"], row["p_holm"], row["magnitude_a12"]))
    print("\nA12pair = (wins + 0.5*ties)/pairs (paired); A12pool = notebook's pooled formula;")
    print("cliffD = 2*A12pair - 1; r_nb = notebook's Z/sqrt(N) with N = non-tied pairs;")
    print("r_cons = Z/sqrt(pairs) with Z recovered from p; W/T/L = proposed better/tied/worse.")


def write_csv(rows: list[dict], path) -> None:
    with open(path, "w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=FIELDS, extrasaction="ignore")
        writer.writeheader()
        writer.writerows(rows)
    print(f"wrote {path}")


def write_latex(rows: list[dict], path) -> None:
    lines = [
        "% generated by tables/pvalue_effectsize.py",
        "\\begin{tabular}{llrrrrrrr}",
        "\\toprule",
        "LLM & Metric & $W$ & $T$ & $L$ & $\\hat A_{12}$ & $r$ & $p$ & $p_{Holm}$ \\\\",
        "\\midrule",
    ]
    for row in rows:
        lines.append(
            "%s & %s & %d & %d & %d & %.3f & %.3f & %.2e & %.2e \\\\"
            % (row["llm"], METRICS[row["metric"]]["tex"], row["wins"], row["ties"],
               row["losses"], row["a12_paired"], row["r_consistent"], row["p"],
               row["p_holm"])
        )
    lines += ["\\bottomrule", "\\end{tabular}"]
    with open(path, "w", encoding="utf-8") as handle:
        handle.write("\n".join(lines) + "\n")
    print(f"wrote {path}")


# --------------------------------------------------------------------------- #
# notebook port sanity check
# --------------------------------------------------------------------------- #
DEMO_TGEN = [4, 5, 5, 5, 5, 5, 3, 5, 4, 5, 5, 5, 5, 5, 5, 5, 5, 5, 5, 4, 4, 4, 4, 5, 4, 4,
             5, 4, 5, 4, 5, 5, 5, 5, 4, 4, 5, 5, 5, 4, 4, 4, 3, 4, 5, 3, 4, 4, 4, 3, 3, 3,
             3, 3, 3, 3, 4, 3, 3, 3, 4, 3, 5, 4, 5, 5, 4, 4, 5, 5, 5, 4, 3, 4, 4, 4, 4, 4,
             5, 4, 4, 4, 4, 3, 4, 5, 5, 5, 3, 5, 4, 3, 3, 4, 4, 4, 3, 4, 3, 3, 4, 3, 5, 4,
             5, 5, 4, 4, 5, 5, 5, 4, 3, 4, 4, 4, 4, 4, 5, 4]

DEMO_BASELINE = [5, 5, 3, 5, 5, 5, 4, 5, 3, 5, 5, 5, 3, 4, 4, 4, 4, 3, 4, 3, 4, 5, 4, 5, 4,
                 5, 4, 5, 4, 5, 5, 5, 4, 5, 5, 4, 4, 4, 4, 4, 4, 4, 4, 5, 4, 5, 5, 5, 4, 5,
                 5, 4, 5, 4, 5, 4, 5, 4, 4, 5, 5, 5, 5, 3, 5, 5, 5, 5, 5, 5, 5, 5, 5, 5, 5,
                 5, 5, 5, 5, 5, 2, 4, 3, 5, 4, 5, 4, 5, 4, 5, 5, 5, 5, 3, 4, 4, 4, 4, 5, 5,
                 5, 5, 5, 3, 5, 5, 5, 5, 5, 5, 5, 5, 5, 5, 5, 5, 5, 5, 5, 5]


def run_demo() -> None:
    print("RQ3 notebook port check (expected: p=2.46e-04, Z=-3.4591, r=-0.3917, A12=0.3644)")
    print(f"tgen n={len(DEMO_TGEN)}  baseline n={len(DEMO_BASELINE)}")
    result = paired_comparison(DEMO_TGEN, DEMO_BASELINE, higher_is_better=True)
    print("  p            = %.4e" % result["p"])
    print("  Z (notebook) = %.4f   r (notebook, N=%d) = %.4f"
          % (result["z_notebook"], result["n_nonzero"], result["r_notebook"]))
    print("  Z (from p)   = %.4f   r (N=%d)            = %.4f"
          % (result["z_consistent"], result["pairs"], result["r_consistent"]))
    print("  A12 (pooled) = %.4f   A12 (paired) = %.4f"
          % (result["a12_pooled"], result["a12_paired"]))
    print("  wins/ties/losses = %d/%d/%d" % (result["wins"], result["ties"], result["losses"]))


# --------------------------------------------------------------------------- #
def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="Paired p-values and effect sizes (RQ1/RQ3 style).")
    parser.add_argument("--json", default=None, help="frozen per-user-story snapshot to use instead of the workbooks")
    parser.add_argument("--llm", default=None, choices=list(LLMS), help="restrict to one LLM group")
    parser.add_argument("--metric", default=None, choices=list(METRICS), help="restrict to one metric")
    parser.add_argument("--baseline", default=None, choices=list(BASELINES), help="restrict to one baseline")
    parser.add_argument("--family", default="all", choices=("all", "per-metric"),
                        help="Holm correction family (all comparisons, or within each metric)")
    parser.add_argument("--demo", action="store_true", help="reproduce the notebook's RQ3 numbers")
    parser.add_argument("--wilcoxon-method", default="approx", choices=("approx", "auto", "exact"),
                        help="scipy method for the signed-rank test (notebook uses approx)")
    parser.add_argument("--x", default=None, help="comma separated first sample (paired with --y)")
    parser.add_argument("--y", default=None, help="comma separated second sample")
    parser.add_argument("--higher-is-better", action="store_true", default=True,
                        help="orient samples so that larger means better (default)")
    parser.add_argument("--lower-is-better", dest="higher_is_better", action="store_false")
    parser.add_argument("--csv", default=None, help="optional CSV output path")
    parser.add_argument("--latex", default=None, help="optional LaTeX output path")
    parser.add_argument("-v", "--verbose", action="store_true")
    args = parser.parse_args(argv)

    global WILCOXON_METHOD
    WILCOXON_METHOD = args.wilcoxon_method

    if args.demo:
        run_demo()
        return 0

    if args.x is not None or args.y is not None:
        if args.x is None or args.y is None:
            parser.error("--x and --y must be given together")
        x = [float(v) for v in args.x.split(",")]
        y = [float(v) for v in args.y.split(",")]
        result = paired_comparison(x, y, args.higher_is_better)
        result.update({"llm": "input", "metric": "input", "baseline": "input", "p_holm": result["p"],
                       "stars": stars(result["p"])})
        for key in FIELDS:
            print("%-14s %s" % (key, result.get(key)))
        return 0

    if args.json:
        data = load_from_frozen(args.json)
        source = args.json
    else:
        data = load_from_workbooks()
        source = str(BASE)
    if args.verbose:
        print(f"# source: {source}")

    llms = [args.llm] if args.llm else list(LLMS)
    metrics = [args.metric] if args.metric else list(METRICS)
    baselines = [args.baseline] if args.baseline else list(BASELINES)

    rows = build_rows(data, llms, metrics, baselines, family=args.family)
    print_table(rows)
    if args.csv:
        write_csv(rows, args.csv)
    if args.latex:
        write_latex(rows, args.latex)
    if args.verbose:
        print(f"\n# {len(rows)} comparisons; Holm family = {args.family}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
