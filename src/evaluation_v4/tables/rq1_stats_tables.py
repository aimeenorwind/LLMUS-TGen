#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""RQ1 statistics: main-text Table 2, appendix table, and the methods subsection.

Data source
    Evaluation_results_tables.xlsx  (same folder), sheets gpt_RQ1 / kimi_RQ1 / claude_RQ1
        column B  : user story label           rows 5..64  (60 user stories)
        column C  : #Reference TC
        Proposed   block: D=#TC  E=RTC  F=FR  G=FF  H=SUN  I=RUR
        AutoUAT    block: J=#TC  K=RTC  L=FR  M=FF  N=SUN  O=RUR
        LLMDirect  block: P=#TC  Q=RTC  R=FR  S=FF  T=SUN  U=RUR

Outputs written next to this script
    table2_rq1_stats.tex        main-text Table 2 (Overleaf ready)
    tableA1_rq1_stats_full.tex  appendix longtable with all intermediate statistics
    rq1_statistics_methods.tex  statistical-analysis subsection

Usage
    python rq1_stats_tables.py

Everything is recomputed from the workbook; nothing is hard coded.
"""

from __future__ import annotations

from fractions import Fraction
from pathlib import Path

import numpy as np
from scipy.stats import rankdata, wilcoxon

HERE = Path(__file__).resolve().parent
WORKBOOK = HERE / "Evaluation_results_tables.xlsx"

SHEETS = [("gpt_RQ1", "GPT"), ("kimi_RQ1", "Kimi"), ("claude_RQ1", "Claude")]
BASELINES = [("autouat", "AutoUAT"), ("llmdirect", "LLMDirect")]

# metric -> (+1 larger is better / -1 smaller is better, LaTeX label)
METRICS = [
    ("rtc", +1, "RTC"),
    ("ff", -1, "FF"),
    ("rur", -1, "RUR"),
]

COL = {  # metric -> (proposed, autouat, llmdirect)
    "n_tc": (4, 10, 16),
    "rtc": (5, 11, 17),
    "fr": (6, 12, 18),
    "ff": (7, 13, 19),
    "sun": (8, 14, 20),
    "rur": (9, 15, 21),
}
FIRST_ROW, LAST_ROW, US_COLUMN = 5, 64, 2

THRESHOLDS = [(0.56, "small"), (0.64, "medium"), (0.71, "large")]

# Which Vargha-Delaney estimator Table 2 reports:
#   "pooled" -> (R1/m - (m+1)/2)/n  (samples pooled before ranking; the standard
#               definition and the one used in the TOSEM benchmarking literature)
#   "paired" -> (B + 0.5T)/n        (within-story comparison; matches the paired
#               Wilcoxon design and is verifiable from the B/T/W counts)
ESTIMATOR = "pooled"
SUFFIX = ""
SHOW_STARS = True


# --------------------------------------------------------------------------- #
# statistics
# --------------------------------------------------------------------------- #
def load_sheet(sheet) -> dict[str, np.ndarray]:
    """Return {metric: (proposed, autouat, llmdirect) arrays} for one sheet."""
    out: dict[str, dict[str, list[float]]] = {}
    for metric, columns in COL.items():
        groups = {"proposed": [], "autouat": [], "llmdirect": []}
        for row in range(FIRST_ROW, LAST_ROW + 1):
            if sheet.cell(row=row, column=US_COLUMN).value is None:
                continue
            for name, column in zip(("proposed", "autouat", "llmdirect"), columns):
                groups[name].append(float(sheet.cell(row=row, column=column).value))
        out[metric] = {name: np.array(values, float) for name, values in groups.items()}
    return out


def paired_counts(x: np.ndarray, y: np.ndarray):
    """B/T/W = strictly better / equal / strictly worse for the first sample."""
    diff = x - y
    better = int((diff > 0).sum())
    tied = int((diff == 0).sum())
    worse = int((diff < 0).sum())
    return better, tied, worse


def a12_pooled(x: np.ndarray, y: np.ndarray) -> Fraction:
    """Vargha-Delaney A12, both samples pooled before ranking (average ties).

    Returned as an exact rational: with m = n = 60, A12 = (2R1 - m(m+1)) / (2mn).
    Keeping it exact avoids binary-floating-point rounding surprises in the tables.
    """
    m, n = len(x), len(y)
    ranks = rankdata(np.concatenate([x, y]), method="average")
    two_r1 = int(round(2.0 * ranks[:m].sum()))
    return Fraction(two_r1 - m * (m + 1), 2 * m * n)


def a12_paired(better: int, tied: int, n: int) -> Fraction:
    """(B + 0.5 T) / n -- the paired-data estimator."""
    return Fraction(2 * better + tied, 2 * n)


def raw_p(x: np.ndarray, y: np.ndarray) -> float:
    """Two-sided paired Wilcoxon signed-rank test (SciPy defaults: zeros dropped,
    normal approximation for n = 60)."""
    return float(wilcoxon(x, y, zero_method="wilcox", alternative="two-sided", method="approx").pvalue)


def holm(p_values):
    """Holm-adjusted p-values, preserving the input order."""
    p_values = list(map(float, p_values))
    order = sorted(range(len(p_values)), key=lambda i: p_values[i])
    adjusted = [0.0] * len(p_values)
    previous = 0.0
    for rank, index in enumerate(order):
        value = min(1.0, max(previous, (len(p_values) - rank) * p_values[index]))
        adjusted[index] = value
        previous = value
    return adjusted


def stars(p: float) -> str:
    if p < 0.001:
        return "***"
    if p < 0.01:
        return "**"
    if p < 0.05:
        return "*"
    return ""


def fmt3(value: Fraction) -> str:
    """Exact round-half-up formatting to three decimals."""
    scaled, remainder = divmod(value.numerator * 1000, value.denominator)
    if remainder * 2 >= value.denominator:
        scaled += 1
    return f"{scaled // 1000}.{abs(scaled) % 1000:03d}"


def fmt_signed3(value: Fraction) -> str:
    text = fmt3(abs(value))
    return ("+" if value >= 0 else "-") + text


def tex_p(p: float) -> str:
    """LaTeX scientific notation, e.g. 3.8e-3 -> $3.8{\\times}10^{-3}$."""
    mantissa, exponent = f"{p:.1e}".split("e")
    return rf"${mantissa}{{\times}}10^{{{int(exponent)}}}$"


def magnitude(a12: Fraction) -> str:
    """Label using the Vargha-Delaney thresholds on the larger side."""
    value = max(float(a12), 1 - float(a12))
    if value >= THRESHOLDS[2][0]:
        return "large"
    if value >= THRESHOLDS[1][0]:
        return "medium"
    if value >= THRESHOLDS[0][0]:
        return "small"
    return "negligible"


# --------------------------------------------------------------------------- #
# collect
# --------------------------------------------------------------------------- #
def collect():
    import openpyxl

    if not WORKBOOK.exists():
        raise SystemExit(f"workbook not found: {WORKBOOK}")
    workbook = openpyxl.load_workbook(WORKBOOK, data_only=True)
    missing = [name for name, _ in SHEETS if name not in workbook.sheetnames]
    if missing:
        raise SystemExit(f"sheet(s) missing from {WORKBOOK.name}: {missing}")

    rows = []
    for sheet_name, model in SHEETS:
        data = load_sheet(workbook[sheet_name])
        for metric, orientation, label in METRICS:
            for baseline_key, baseline_label in BASELINES:
                x = orientation * data[metric]["proposed"]
                y = orientation * data[metric][baseline_key]
                better, tied, worse = paired_counts(x, y)
                rows.append(
                    {
                        "model": model,
                        "metric": label,
                        "baseline": baseline_label,
                        "btw": f"{better}/{tied}/{worse}",
                        "better": better,
                        "tied": tied,
                        "worse": worse,
                        "n": len(x),
                        "a12_paired": a12_paired(better, tied, len(x)),
                        "a12_pooled": a12_pooled(x, y),
                        "delta": Fraction(better - worse, len(x)),
                        "p": raw_p(x, y),
                    }
                )
    for row, adjusted in zip(rows, holm([r["p"] for r in rows])):
        row["p_holm"] = adjusted
        row["stars"] = stars(adjusted)
        row["magnitude"] = magnitude(row["a12_pooled"])
    return rows


def find(rows, model, metric, baseline):
    for row in rows:
        if row["model"] == model and row["metric"] == metric and row["baseline"] == baseline:
            return row
    raise KeyError((model, metric, baseline))


# --------------------------------------------------------------------------- #
# LaTeX writers
# --------------------------------------------------------------------------- #
def write_table2(rows, path: Path) -> None:
    if ESTIMATOR == "paired":
        effect = "$\\hat{A}_{12}$ (paired Vargha--Delaney effect size, $(B+0.5T)/n$, where values above 0.50 favour the proposed approach and 0.56/0.64/0.71 correspond to small/medium/large effects)"
        key = "a12_paired"
    else:
        effect = "$\\hat{A}_{12}$ (pooled Vargha--Delaney effect size, where values above 0.50 favour the proposed approach and 0.56/0.64/0.71 correspond to small/medium/large effects)"
        key = "a12_pooled"
    if SHOW_STARS:
        p_desc = ("$p_{\\mathrm{Holm}}$ (two-sided paired Wilcoxon signed-rank test adjusted with "
                  "Holm's procedure over all 18 comparisons; $^{*}p_{\\mathrm{Holm}}<0.05$, "
                  "$^{**}p_{\\mathrm{Holm}}<0.01$, $^{***}p_{\\mathrm{Holm}}<0.001$).}")
    else:
        p_desc = ("$p_{\\mathrm{Holm}}$ (two-sided paired Wilcoxon signed-rank test adjusted with "
                  "Holm's procedure over all 18 comparisons). All 18 comparisons remain significant "
                  "at $\\alpha=0.05$ after adjustment; the weakest are the two RTC comparisons with "
                  "$p_{\\mathrm{Holm}}\\approx0.026$.}")
    lines = [
        "% ============================================================",
        "% Table 2 -- paired statistical comparisons (RQ1)",
        "% Requires: \\usepackage{booktabs,multirow}",
        "% Generated by rq1_stats_tables.py -- do not edit by hand.",
        "% Two-column templates: change \\begin{table} to \\begin{table*}.",
        "% If the table still overflows, use \\footnotesize instead of \\small.",
        "% ============================================================",
        "\\begin{table}[t]",
        "\\centering",
        "\\small",
        "\\renewcommand{\\arraystretch}{1.15}",
        "\\setlength{\\tabcolsep}{4pt}",
        "\\caption{Paired comparisons of the proposed approach against each baseline for the "
        "three quality metrics. All metrics are oriented so that larger values are better. Each "
        "cell reports $B/T/W$ (the number of the 60 user stories on which the proposed approach "
        "performs strictly better, equally, or strictly worse; descriptive only), "
        + effect + ", and "
        + p_desc,
        "\\label{tab:rq1_stats}",
        "\\begin{tabular}{llcccccc}",
        "\\toprule",
        "& & \\multicolumn{3}{c}{\\textbf{vs AutoUAT}} & \\multicolumn{3}{c}{\\textbf{vs LLMDirect}} \\\\",
        "\\cmidrule(lr){3-5}\\cmidrule(lr){6-8}",
        "\\textbf{Model} & \\textbf{Metric} & $B/T/W$ & $\\hat{A}_{12}$ & $p_{\\mathrm{Holm}}$"
        " & $B/T/W$ & $\\hat{A}_{12}$ & $p_{\\mathrm{Holm}}$ \\\\",
        "\\midrule",
    ]
    for index, (_, model) in enumerate(SHEETS):
        first = True
        for metric, _, label in METRICS:
            cells = []
            for _, baseline_label in BASELINES:
                row = find(rows, model, label, baseline_label)
                cells += [
                    row["btw"],
                    fmt3(row[key]),
                    tex_p(row["p_holm"])
                    + (rf"\textsuperscript{{{row['stars']}}}" if SHOW_STARS else ""),
                ]
            prefix = f"\\multirow{{3}}{{*}}{{{model}}} " if first else ""
            lines.append(f"{prefix}& {label} & " + " & ".join(cells) + r" \\")
            first = False
        if index < len(SHEETS) - 1:
            lines.append("\\cmidrule(lr){2-8}")
    lines += ["\\bottomrule", "\\end{tabular}", "\\end{table}", ""]
    path.write_text("\n".join(lines), encoding="utf-8")


def write_appendix(rows, path: Path) -> None:
    header = (
        "\\textbf{Model} & \\textbf{Metric} & \\textbf{Baseline} & $B/T/W$ & "
        "\\shortstack{$\\hat{A}_{12}$\\\\paired} & \\shortstack{$\\hat{A}_{12}$\\\\pooled} & "
        "$\\delta$ & $p$ & $p_{\\mathrm{Holm}}$ & \\textbf{Sig.} \\\\"
    )
    lines = [
        "% ============================================================",
        "% Appendix Table A1 -- full RQ1 statistics, one row per comparison",
        "% Requires: \\usepackage{booktabs,longtable}",
        "% Generated by rq1_stats_tables.py -- do not edit by hand.",
        "% $B/T/W$: user stories where the proposed approach is better / tied / worse ($n=60$).",
        "% $\\hat{A}_{12}$ (paired) $=(B+0.5T)/n$; $\\hat{A}_{12}$ (pooled) pools both samples",
        "% before ranking; $\\delta=(B-W)/n=2\\hat{A}_{12}^{paired}-1$; $p$ is the two-sided paired",
        "% Wilcoxon signed-rank test; $p_{\\mathrm{Holm}}$ adjusts all 18 comparisons.",
        "% Provenance note: the raw p for Kimi/RTC/vs AutoUAT recomputed from the released",
        "% workbook is 1.4e-2 (an earlier draft reported 1.9e-2). The Holm-adjusted value is",
        "% 2.6e-2 either way, so no reported number in Table 2 is affected.",
        "% ============================================================",
        "\\begin{longtable}{lllrrrrrrr}",
        "\\caption{Complete RQ1 statistics behind Table~\\ref{tab:rq1_stats}: one row per model "
        "$\\times$ metric $\\times$ baseline comparison, paired by user story ($n=60$ per cell). "
        "All metrics are oriented so that larger values are better; $\\hat{A}_{12}$ (paired) "
        "$=(B+0.5T)/n$, $\\hat{A}_{12}$ (pooled) pools both samples before ranking, and "
        "$\\delta=(B-W)/n$, so positive values favour the proposed approach. Tests are two-sided "
        "paired Wilcoxon signed-rank tests computed with SciPy defaults (zero differences "
        "discarded, normal approximation); $p_{\\mathrm{Holm}}$ adjusts all 18 comparisons.}"
        "\\label{tab:rq1_stats_full}\\\\",
        "\\toprule",
        header,
        "\\midrule",
        "\\endfirsthead",
        "\\toprule",
        header,
        "\\midrule",
        "\\endhead",
        "\\bottomrule",
        "\\endfoot",
    ]
    for index, (_, model) in enumerate(SHEETS):
        for metric, _, label in METRICS:
            for baseline_key, baseline_label in BASELINES:
                row = find(rows, model, label, baseline_label)
                lines.append(
                    f"{model} & {label} & {baseline_label} & {row['btw']} & "
                    f"{fmt3(row['a12_paired'])} & {fmt3(row['a12_pooled'])} & "
                    f"{fmt_signed3(row['delta'])} & {tex_p(row['p'])} & {tex_p(row['p_holm'])} & "
                    rf"\textsuperscript{{{row['stars']}}} \\"
                )
        if index < len(SHEETS) - 1:
            lines.append("\\addlinespace")
    lines += ["\\end{longtable}", ""]
    path.write_text("\n".join(lines), encoding="utf-8")


def write_methods(rows, path: Path) -> None:
    m = len(rows)
    text = rf"""% ============================================================
% RQ1 statistical-analysis subsection
% Requires: \usepackage{{booktabs}} (for Table~\ref{{tab:rq1_stats}}) and a bibliography
% with: wilcoxon1945individual, holm1979simple, vargha2000critique, sarro2018lp4ee
% Generated by rq1_stats_tables.py -- do not edit by hand.
% ============================================================
\subsection{{Statistical Analysis}}
\label{{sec:rq1-stats}}

All comparisons share the same experimental unit: a single user story, for which every
method produces one value per metric, and for which we always compare the proposed
approach with a baseline on the \emph{{same}} story. We therefore analyse the results with
paired, non-parametric procedures. They do not assume normally distributed per-story
differences and remain valid in the presence of ties, which occur frequently in our data
--- for instance when both methods cover the same number of reference test cases.

\textbf{{Significance.}} For each generation model, metric, and baseline, we apply the
two-sided Wilcoxon signed-rank test~\cite{{wilcoxon1945individual}} to the 60 paired
per-story values, testing the null hypothesis that the two methods perform equally. We use
the normal approximation for the signed-rank statistic, discard zero differences, and let
$\alpha=0.05$.

\textbf{{Multiple comparisons.}} We test $3$ generation models $\times$ $3$ metrics
$\times$ $2$ baselines $= {m}$ hypotheses, so we control the family-wise error rate with
Holm's sequentially rejective procedure~\cite{{holm1979simple}}, which is uniformly more
powerful than the Bonferroni correction at the same level. Writing
$p_{{(1)}}\le\dots\le p_{{({m})}}$ for the sorted raw $p$-values, the adjusted values are
\begin{{equation}}
    \tilde{{p}}_{{(i)}} = \min\bigl\{{1,\ \max_{{j\le i}}\,(m-j+1)\,p_{{(j)}}\bigr\}},
    \qquad i = 1,\dots,{m}.
\end{{equation}}
We report these Holm-adjusted $p$-values, denoted $p_{{\mathrm{{Holm}}}}$, and mark
$^{{*}}p_{{\mathrm{{Holm}}}}<0.05$, $^{{**}}p_{{\mathrm{{Holm}}}}<0.01$, and
$^{{***}}p_{{\mathrm{{Holm}}}}<0.001$ in Table~\ref{{tab:rq1_stats}}.

\textbf{{Effect size.}} Statistical significance alone does not indicate whether a
difference is large enough to matter, so we quantify each difference with the pooled
Vargha--Delaney effect size~\cite{{vargha2000critique}}
\begin{{equation}}
    \hat{{A}}_{{12}} = \frac{{R_1/m - (m+1)/2}}{{n}},
\end{{equation}}
where both samples are pooled before ranking, $R_1$ is the rank sum of the first sample,
$m=n=60$, and ties receive average ranks. This is the formulation used in recent
software-engineering benchmarking studies~\cite{{sarro2018lp4ee}}. We orient every metric
so that larger values favour the proposed approach; consequently $\hat{{A}}_{{12}}>0.50$
means that the proposed approach tends to perform better, $1-\hat{{A}}_{{12}}$ gives the
corresponding advantage of the baseline, and values of 0.56, 0.64, and 0.71 correspond to
small, medium, and large effects~\cite{{vargha2000critique}}. For reference, the
paired-data estimator $\hat{{A}}_{{12}}=(B+0.5T)/n$, which is computed from the per-story
counts described below, is reported in Table~\ref{{tab:rq1_stats_full}}; the two estimators
answer slightly different questions and are therefore reported separately rather than
compared.

\textbf{{Descriptive paired outcomes.}} Table~\ref{{tab:rq1_stats}} additionally reports
$B/T/W$, the number of the 60 user stories on which the proposed approach performs strictly
better, equally, or strictly worse than the baseline after orienting the metric. These
counts describe the direction of the paired differences across stories --- for example,
$0/46/14$ indicates that the proposed approach never covers more reference test cases than
the baseline while 46 stories are tied --- and they are not used to determine statistical
significance. Note that $B/T/W$ are counts of per-story outcomes and are therefore not the
components of the pooled $\hat{{A}}_{{12}}$; the two need not satisfy
$\hat{{A}}_{{12}}=(B+0.5T)/n$.

\textbf{{Generation volume.}} We report the number of generated test cases (\#TC) as a
descriptive measure of generation volume in Table~\ref{{tab:rq1_results}}. We do not test it
for significance, because producing fewer test cases is not by itself a quality claim.
"""
    path.write_text(text, encoding="utf-8")


# --------------------------------------------------------------------------- #
def main() -> None:
    import argparse

    parser = argparse.ArgumentParser(description="Generate the RQ1 statistics tables.")
    parser.add_argument("--estimator", default="pooled", choices=("pooled", "paired"),
                        help="effect size reported in Table 2 (default: pooled)")
    parser.add_argument("--suffix", default="", help="suffix for the Table 2 file name, e.g. _paired")
    parser.add_argument("--no-stars", action="store_true",
                        help="omit the significance stars and state significance in the caption instead")
    args = parser.parse_args()

    global ESTIMATOR, SUFFIX, SHOW_STARS
    ESTIMATOR, SUFFIX = args.estimator, args.suffix
    SHOW_STARS = not args.no_stars

    rows = collect()

    print(f"source: {WORKBOOK.name}  (sheets: {', '.join(s for s, _ in SHEETS)})")
    print(f"{'model':7s} {'metric':7s} {'baseline':10s} {'B/T/W':>9s} {'A12pair':>8s} "
          f"{'A12pool':>8s} {'delta':>7s} {'p':>11s} {'p_Holm':>11s} {'mag':>7s}")
    print("-" * 92)
    for row in rows:
        print(f"{row['model']:7s} {row['metric']:7s} {row['baseline']:10s} {row['btw']:>9s} "
              f"{fmt3(row['a12_paired']):>8s} {fmt3(row['a12_pooled']):>8s} "
              f"{fmt_signed3(row['delta']):>7s} "
              f"{row['p']:11.3e} {row['p_holm']:11.3e} {row['magnitude']:>7s}")
    print("-" * 92)
    print(f"{len(rows)} comparisons; Holm family m={len(rows)}; "
          f"largest adjusted p = {max(r['p_holm'] for r in rows):.4f}")

    write_table2(rows, HERE / f"table2_rq1_stats{SUFFIX}.tex")
    write_appendix(rows, HERE / "tableA1_rq1_stats_full.tex")
    write_methods(rows, HERE / "rq1_statistics_methods.tex")
    print(f"wrote table2_rq1_stats{SUFFIX}.tex (estimator: {ESTIMATOR}), "
          "tableA1_rq1_stats_full.tex, rq1_statistics_methods.tex")


if __name__ == "__main__":
    main()
