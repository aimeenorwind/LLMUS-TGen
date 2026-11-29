# -*- coding: utf-8 -*-
"""RQ1 (evaluation_v4) metric computation.

LLM 输出每个 generated TC 的三个判断：
    mapped_reference_test   (参考 TC ID 或 null)
    requirement_support     (SUPPORTED / UNSUPPORTED)
    acceptability           (ACCEPTABLE / UNACCEPTABLE)

程序据此派生五类状态：
    C1 = Mapped + Supported + Acceptable
    C2 = Mapped + Unsupported + Acceptable          (合理细化)
    C3 = Mapped + Unsupported + Unacceptable        (映射但实质越界)
    C4 = Unmapped + Supported + Acceptable          (valid additional)
    C5 = Unmapped + Unsupported                     (无依据生成；
         acceptability 对 unmapped+unsupported 不再区分，归为 C5)

指标口径（v4 冻结版）：
    RTC = |R_covered| / |R|            —— 只统计 C1+C2 的有效映射
    FR  = |{r: F(r)>1}| / |R_covered|  —— F(r) 只统计 C1+C2
    FF  = mean(F(r)) over R_covered    —— 同上
    RUR = (|C3| + |C5|) / |G|   —— 分母严格为全部生成 TC（|G|）
    C4  = 合理新场景，单独诊断，不进四个核心指标

支持字段兼容：
* mapping 可来自单数 mapped_reference_test 或复数
  mapped_reference_tests；但每个生成 TC 至多映射一条参考，
  多映射在严格模式下会报错；
* SUPPORTED 时 acceptability 必须为 ACCEPTABLE；
* UNSUPPORTED 时 acceptability 必须为 ACCEPTABLE 或 UNACCEPTABLE。

命名区分（与论文表格一致）：
* num_unsupported_generated_tests = C2 + C3 + C5
  （requirement_support 标签意义上的 unsupported，含可接受细化 C2）；
* num_rur_generated_tests = C3 + C5（真正进入 RUR 的用例）；
* unsupported_ids = C2+C3+C5；rur_ids = C3+C5。

边界约定（0/0）：
当 num_reference=0 或 num_covered_reference=0 时，RTC/FR/FF 数学上未定义
（0/0）。代码按工程惯例返回 0.0，仅用于避免 undefined，不代表“0 碎片”
等自然含义。请结合返回的 has_reference / has_covered_reference 判断指标
是否可解释；正式实验建议每条 US 至少 1 条参考、且至少 1 条被覆盖。
"""

from __future__ import annotations

from collections import Counter
from typing import Any, Dict, List

from tc_utils import normalize_test_cases

_LABEL_NORMALIZATION = {
    "SUPPORTED": "SUPPORTED",
    "UNSUPPORTED": "UNSUPPORTED",
    "PLAUSIBLE_UNSUPPORTED": "UNSUPPORTED",  # 兼容旧三分类
    "CONTRADICTORY": "UNSUPPORTED",           # 兼容旧三分类
}

_ACCEPTABILITY_NORMALIZATION = {
    "ACCEPTABLE": "ACCEPTABLE",
    "UNACCEPTABLE": "UNACCEPTABLE",
}


def _check_unique_ids(ids: List[str], kind: str) -> None:
    counts = Counter(ids)
    duplicates = [tc_id for tc_id, n in counts.items() if n > 1]
    if duplicates:
        raise ValueError(
            f"Duplicate {kind} test case IDs make evaluation ambiguous: "
            f"{duplicates}. Prefix them per method/run before evaluating."
        )


def _extract_mapped_refs(raw_eval: Dict[str, Any]) -> List[str]:
    """从单数字段 mapped_reference_test 或复数字段中取映射列表。"""
    plural = raw_eval.get("mapped_reference_tests")
    single = raw_eval.get("mapped_reference_test")
    if isinstance(plural, list) and len(plural) > 0:
        return plural
    if isinstance(plural, str) and plural.strip():
        return [plural]
    if isinstance(single, list) and len(single) > 0:
        return single
    if isinstance(single, str) and single.strip():
        return [single]
    return []


def classify_category(mapped: bool, support: str, acceptability: str) -> str:
    """由三个判断派生 C1-C5。"""
    if mapped and support == "SUPPORTED":
        return "C1"
    if mapped and support == "UNSUPPORTED":
        return "C2" if acceptability == "ACCEPTABLE" else "C3"
    if not mapped and support == "SUPPORTED":
        return "C4"
    # unmapped + unsupported -> C5（acceptability 不再区分）
    return "C5"


def calculate_rq1_metrics(
    reference_test_cases,
    generated_test_cases,
    evaluation_result,
    require_complete: bool = True,
) -> Dict[str, Any]:
    """基于三判断注解计算五类状态与 RTC/FR/FF/RUR。

    Args:
        reference_test_cases: 人工参考测试用例（任意支持的结构）。
        generated_test_cases: 某一方法的生成测试用例。
        evaluation_result: LLM 输出，形如
            {"evaluations": [
                {"generated_test_id": "G1",
                 "mapped_reference_test": "TC-001" | null,
                 "requirement_support": "SUPPORTED"|"UNSUPPORTED",
                 "acceptability": "ACCEPTABLE"|"UNACCEPTABLE",
                 "evidence": {...}}
            ]}
        require_complete: True 时要求每个生成 TC 恰好一次、字段合法且自洽，
            否则抛错；False 时跳过非法条目并在结果中报告。
    """
    references = normalize_test_cases(reference_test_cases, prefix="H")
    generated = normalize_test_cases(generated_test_cases, prefix="G")

    reference_ids = [tc["id"] for tc in references]
    generated_ids = [tc["id"] for tc in generated]
    _check_unique_ids(reference_ids, "reference")
    _check_unique_ids(generated_ids, "generated")

    reference_set = set(reference_ids)
    generated_set = set(generated_ids)

    raw_evaluations = []
    if isinstance(evaluation_result, dict):
        raw_evaluations = evaluation_result.get("evaluations") or []
    if not isinstance(raw_evaluations, list):
        raise TypeError("evaluation_result['evaluations'] must be a list.")

    problems: List[str] = []
    valid_evaluations: List[Dict[str, Any]] = []
    seen_generated: set = set()

    for idx, raw_eval in enumerate(raw_evaluations, start=1):
        if not isinstance(raw_eval, dict):
            problems.append(f"evaluation #{idx}: not a JSON object; skipped")
            continue

        gid = raw_eval.get("generated_test_id")
        if gid not in generated_set:
            problems.append(
                f"evaluation #{idx}: unknown generated_test_id {gid!r}; skipped"
            )
            continue
        if gid in seen_generated:
            problems.append(
                f"generated test {gid!r} is evaluated more than once; "
                "later entries are skipped"
            )
            continue

        label = raw_eval.get("requirement_support")
        normalized_label = _LABEL_NORMALIZATION.get(label)
        if normalized_label is None:
            problems.append(
                f"evaluation #{idx} ({gid}): invalid requirement_support "
                f"{label!r}; skipped"
            )
            continue

        acceptability = raw_eval.get("acceptability")
        normalized_acceptability = _ACCEPTABILITY_NORMALIZATION.get(acceptability)
        if normalized_acceptability is None:
            problems.append(
                f"evaluation #{idx} ({gid}): missing/invalid acceptability "
                f"{acceptability!r}; expected ACCEPTABLE or UNACCEPTABLE; skipped"
            )
            continue

        if normalized_label == "SUPPORTED" and normalized_acceptability != "ACCEPTABLE":
            problems.append(
                f"evaluation #{idx} ({gid}): SUPPORTED test case must have "
                "acceptability=ACCEPTABLE; skipped"
            )
            continue

        mapped_refs = _extract_mapped_refs(raw_eval)
        if not all(isinstance(rid, str) for rid in mapped_refs):
            problems.append(
                f"evaluation #{idx} ({gid}): mapped reference IDs must be "
                "strings; skipped"
            )
            continue

        invalid_refs = [rid for rid in mapped_refs if rid not in reference_set]
        if invalid_refs:
            problems.append(
                f"evaluation #{idx} ({gid}): unknown reference IDs "
                f"{invalid_refs}; they are removed from the mapping"
            )
        valid_refs = [rid for rid in mapped_refs if rid in reference_set]
        if len(valid_refs) > 1:
            problems.append(
                f"evaluation #{idx} ({gid}): a generated test case may map "
                f"to at most one reference test case, but got "
                f"{valid_refs}; skipped"
            )
            continue

        category = classify_category(
            mapped=bool(valid_refs),
            support=normalized_label,
            acceptability=normalized_acceptability,
        )

        evidence = raw_eval.get("evidence", "")
        valid_evaluations.append(
            {
                "generated_test_id": gid,
                "mapped_reference_tests": list(valid_refs),
                "requirement_support": normalized_label,
                "acceptability": normalized_acceptability,
                "category": category,
                "evidence": evidence,
            }
        )
        seen_generated.add(gid)

    unevaluated_ids = sorted(generated_set - seen_generated)
    if unevaluated_ids:
        problems.append(
            f"generated tests with no evaluation entry: {unevaluated_ids}"
        )

    if require_complete and problems:
        raise ValueError(
            "Invalid/incomplete evaluation result:\n- "
            + "\n- ".join(problems)
        )

    # ------------------------------------------------------------------
    # 五类状态
    # ------------------------------------------------------------------
    categories_by_id: Dict[str, List[str]] = {f"C{i}": [] for i in range(1, 6)}
    for evaluation in valid_evaluations:
        categories_by_id[evaluation["category"]].append(
            evaluation["generated_test_id"]
        )

    category_counts = {
        f"C{i}": len(categories_by_id[f"C{i}"]) for i in range(1, 6)
    }
    c1_plus_c2 = set(categories_by_id["C1"] + categories_by_id["C2"])

    # ------------------------------------------------------------------
    # RTC / FR / FF：只统计 C1+C2 的有效映射
    # ------------------------------------------------------------------
    reference_to_generated = {rid: [] for rid in reference_ids}
    for evaluation in valid_evaluations:
        if evaluation["generated_test_id"] not in c1_plus_c2:
            continue
        for rid in evaluation["mapped_reference_tests"]:
            reference_to_generated[rid].append(evaluation["generated_test_id"])

    covered_reference_ids = [
        rid for rid in reference_ids if reference_to_generated[rid]
    ]
    fragmented_reference_ids = [
        rid for rid in reference_ids if len(reference_to_generated[rid]) >= 2
    ]
    mapped_counts = [
        len(reference_to_generated[rid]) for rid in covered_reference_ids
    ]

    num_reference = len(reference_ids)
    num_generated = len(generated_ids)
    num_covered_reference = len(covered_reference_ids)
    num_fragmented_reference = len(fragmented_reference_ids)

    rtc = num_covered_reference / num_reference if num_reference > 0 else 0.0
    fr = (
        num_fragmented_reference / num_covered_reference
        if num_covered_reference > 0
        else 0.0
    )
    ff = sum(mapped_counts) / len(mapped_counts) if mapped_counts else 0.0

    # ------------------------------------------------------------------
    # RUR = (C3 + C5) / |G|
    # ------------------------------------------------------------------
    num_evaluated = len(valid_evaluations)
    num_rur_cases = category_counts["C3"] + category_counts["C5"]
    # 冻结公式：RUR 分母 = |G|（全部生成 TC），即使 lenient 模式存在缺判
    # 也使用 |G|；缺判条目不计入分子。正式报告仍建议 require_complete=True。
    rur = num_rur_cases / num_generated if num_generated > 0 else 0.0

    num_supported = category_counts["C1"] + category_counts["C4"]
    num_unsupported = category_counts["C2"] + category_counts["C3"] + category_counts["C5"]
    supported_unmapped_ids = list(categories_by_id["C4"])
    unsupported_ids = list(
        categories_by_id["C2"] + categories_by_id["C3"] + categories_by_id["C5"]
    )
    rur_ids = list(categories_by_id["C3"] + categories_by_id["C5"])

    return {
        # counts ---------------------------------------------------------
        "num_reference_tests": num_reference,
        "num_generated_tests": num_generated,
        "num_evaluated_generated_tests": num_evaluated,
        "num_unevaluated_generated_tests": num_generated - num_evaluated,
        "num_covered_reference_tests": num_covered_reference,
        "num_fragmented_reference_tests": num_fragmented_reference,
        "num_supported_generated_tests": num_supported,
        "num_unsupported_generated_tests": num_unsupported,
        "num_rur_generated_tests": num_rur_cases,
        "num_supported_mapped_tests": category_counts["C1"],
        "num_supported_unmapped_tests": category_counts["C4"],
        "category_counts": category_counts,
        "requirement_support_counts": {
            "SUPPORTED": num_supported,
            "UNSUPPORTED": num_unsupported,
        },
        # rates ----------------------------------------------------------
        "RTC": rtc,
        "FR": fr,
        "FF": ff,
        "RUR": rur,
        # definedness ----------------------------------------------------
        "has_reference": num_reference > 0,
        "has_covered_reference": num_covered_reference > 0,
        "has_generated": num_generated > 0,
        # audit lists ----------------------------------------------------
        "covered_reference_ids": covered_reference_ids,
        "fragmented_reference_ids": fragmented_reference_ids,
        "reference_to_generated": {
            rid: list(gs) for rid, gs in reference_to_generated.items()
        },
        "category_ids": {
            key: list(ids) for key, ids in categories_by_id.items()
        },
        "supported_unmapped_ids": supported_unmapped_ids,
        "unsupported_ids": unsupported_ids,
        "rur_ids": rur_ids,
        "unevaluated_generated_ids": unevaluated_ids,
        "evaluations": valid_evaluations,
    }
