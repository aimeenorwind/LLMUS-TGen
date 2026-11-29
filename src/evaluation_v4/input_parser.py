# -*- coding: utf-8 -*-
"""原始输入格式解析（User Story / 人工参考 TC / 三种方法的生成 TC）。

支持两类输入：

1) 结构化 JSON 请求（见 rq_evaluator.py），不需要本模块；

2) 一份类似论文附录/直接粘贴的“原始文档”，由若干个二级标题（##）小节组成：

   ## User story
   us = "As a user, ..."
   ac = \"\"\"
   1. ...
   \"\"\"

   ## 人工编写的human-authored reference test case
   [ { ... JSON 测试用例数组 ... } ]

   ## Generated Test cases by our proposed approach
   { ... } { ... }          # 相邻的两个 JSON 对象（proposed 方法的原始输出）

   ## Generated Test cases by AutoUAT
   Scenario: ...
   Scenario Outline: ...
     Examples: ...

   ## Generated Test cases by LLMDirect
   [ { ... JSON 测试用例数组 ... } ]

各方法解析规则：
* human reference / LLMDirect：合法 JSON 数组（大写或小写 schema 均可）；
* proposed：多个相邻 JSON 对象，自动逐个取出并拼成数组；
* AutoUAT：Gherkin 文本，一个 Scenario 视为一条测试用例；
  Scenario Outline 按 Examples 的每一行展开为一条
  （与仓库里 AutoUAT scenario_count 的计数口径一致）。
"""

import json
import re
from typing import Any, Dict, List, Optional

_HEADING_RE = re.compile(r"^#{2,}\s+(.+?)\s*$", re.M)
_SCENARIO_RE = re.compile(r"^\s*(?:Scenario Outline|Scenario)\s*:", re.I)


def split_sections(text: str) -> Dict[str, str]:
    """按 '## 标题' 切分原始文档，返回 {小写标题: 小节正文}。"""
    matches = list(_HEADING_RE.finditer(text))
    sections: Dict[str, str] = {}
    for i, m in enumerate(matches):
        title = m.group(1).strip().lower()
        end = matches[i + 1].start() if i + 1 < len(matches) else len(text)
        sections[title] = text[m.end():end].strip()
    return sections


def _find_section(sections: Dict[str, str], *fragments: str) -> Optional[str]:
    for title, body in sections.items():
        if all(fragment in title for fragment in fragments):
            return body
    return None


def extract_us_ac(body: str):
    """从 "us = ... / ac = ..." 形式的正文中取出 (us, ac)。"""
    us_match = re.search(r'us\s*=\s*"([^"]*)"', body)
    ac_match = re.search(r'ac\s*=\s*"""\s*(.*?)\s*"""', body, re.S)
    if us_match is None:
        raise ValueError(
            "User story section must contain: us = \"...\""
        )
    us = us_match.group(1)
    ac = ac_match.group(1).strip() if ac_match else ""
    return us, ac


def _strip_code_fences(body: str) -> str:
    match = re.search(r"```(?:json)?\s*(.*?)```", body, re.S)
    return match.group(1).strip() if match else body.strip()


def parse_json_objects(body: str) -> Optional[List[Any]]:
    """解析 JSON 数组 / 单个 JSON 对象 / 多个相邻 JSON 对象。

    返回测试用例对象列表；无法解析时返回 None。
    """
    body = _strip_code_fences(body)
    if not body:
        return None

    # 快速路径：本身就是合法 JSON（数组或单对象）
    try:
        data = json.loads(body)
        if isinstance(data, list):
            return data
        if isinstance(data, dict):
            return [data]
        return None
    except json.JSONDecodeError:
        pass

    # 慢速路径：proposed 等输出是多个紧挨着的 JSON 对象
    decoder = json.JSONDecoder()
    objects: List[Any] = []
    buf = body
    while buf:
        buf = buf.lstrip()
        if not buf:
            break
        try:
            obj, end = decoder.raw_decode(buf)
        except json.JSONDecodeError:
            break  # 忽略结尾的说明性文字
        if isinstance(obj, list):
            objects.extend(obj)
        else:
            objects.append(obj)
        buf = buf[end:]
    return objects if objects else None


def parse_reference_test_cases(body: str) -> List[Any]:
    """解析人工编写的 human-authored reference test cases（JSON）。"""
    objects = parse_json_objects(body)
    if objects is None:
        raise ValueError(
            "Human reference test cases must be a JSON array "
            "(or a single JSON object)."
        )
    return objects


def parse_proposed_generated(body: str) -> List[Any]:
    """解析 proposed 方法的生成结果（多个相邻 JSON 对象）。"""
    objects = parse_json_objects(body)
    if objects is None:
        raise ValueError(
            "Proposed-method generated test cases must be one or more "
            "adjacent JSON objects."
        )
    return objects


def parse_llmdirect_generated(body: str) -> List[Any]:
    """解析 LLMDirect 方法的生成结果（JSON 数组）。"""
    objects = parse_json_objects(body)
    if objects is None:
        raise ValueError(
            "LLMDirect generated test cases must be a JSON array."
        )
    return objects


def parse_autouat_generated(body: str) -> List[str]:
    """解析 AutoUAT 的 Gherkin 输出。

    一个 Scenario 算一条；Scenario Outline 按 Examples 每行展开成一条，
    每条都是纯文本，程序在评估时会自动编号 G1/G2/...
    """
    if not body or not body.strip():
        return []

    # 去掉空行与注释行（# 开头的分隔线等），保留 Given/When/Then 等正文
    lines = [
        line.rstrip()
        for line in body.splitlines()
        if line.strip() and not line.lstrip().startswith("#")
    ]
    starts = [i for i, line in enumerate(lines) if _SCENARIO_RE.match(line)]
    if not starts:
        return [body.strip()]

    generated: List[str] = []
    for k, start in enumerate(starts):
        end = starts[k + 1] if k + 1 < len(starts) else len(lines)
        block = "\n".join(lines[start:end]).strip()

        if not block.lstrip().startswith("Scenario Outline"):
            generated.append(block)
            continue

        block_lines = block.splitlines()
        examples_index = next(
            (i for i, line in enumerate(block_lines)
             if line.strip().startswith("Examples:")),
            None,
        )
        if examples_index is None:
            generated.append(block)
            continue

        body_text = "\n".join(block_lines[:examples_index]).strip()
        data_rows: List[List[str]] = []
        for line in block_lines[examples_index + 2:]:
            line = line.strip()
            if not line.startswith("|"):
                continue
            cells = [cell.strip() for cell in line.strip("|").split("|")]
            if cells and all(re.fullmatch(r"-+", cell) for cell in cells):
                continue  # 表格分隔行 |---|---|
            data_rows.append(cells)

        if not data_rows:
            generated.append(block)
            continue

        for cells in data_rows:
            generated.append(
                body_text + "\nExample values: " + " | ".join(cells)
            )

    return generated


def parse_generated_test_cases(body: str, method: Optional[str] = None) -> List[Any]:
    """按方法解析生成测试用例；method 为空时自动识别格式。"""
    hint = (method or "").strip().lower().replace("_", "").replace("-", "").replace(" ", "")
    if hint in ("proposed", "ours", "our"):
        return parse_proposed_generated(body)
    if hint in ("llmdirect", "direct", "llm"):
        return parse_llmdirect_generated(body)
    if hint == "autouat":
        return parse_autouat_generated(body)

    # 自动识别：先试 JSON，再试 Gherkin，最后当作一段纯文本
    objects = parse_json_objects(body)
    if objects is not None:
        return objects
    if any(_SCENARIO_RE.match(line) for line in body.splitlines()):
        return parse_autouat_generated(body)
    stripped = body.strip()
    return [stripped] if stripped else []


def parse_raw_document(text: str) -> Dict[str, Any]:
    """解析整份原始文档，返回可直接评估的请求与各方法生成结果。

    返回结构:
    {
        "userstory": str,
        "acceptance_criteria": str,
        "reference_test_cases": [...],
        "methods": {"proposed": [...], "autouat": [...], "llmdirect": [...]}
    }
    """
    sections = split_sections(text)
    if not sections:
        raise ValueError(
            "No '##' section headings found. Expected sections such as "
            "'## User story', '## 人工编写的human-authored reference test case', "
            "'## Generated Test cases by ...'."
        )

    us_body = _find_section(sections, "user story") or _find_section(sections, "userstory")
    ref_body = (
        _find_section(sections, "human-authored")
        or _find_section(sections, "reference test")
        or _find_section(sections, "reference test cases")
    )
    if us_body is None:
        raise ValueError("Missing '## User story' section.")
    if ref_body is None:
        raise ValueError("Missing human-authored reference test case section.")

    userstory, acceptance_criteria = extract_us_ac(us_body)
    reference_test_cases = parse_reference_test_cases(ref_body)

    methods: Dict[str, List[Any]] = {}
    for title, body in sections.items():
        if (
            "user story" in title
            or "userstory" in title
            or "human-authored" in title
            or "reference test" in title
        ):
            continue

        key = None
        if "proposed" in title or "ours" in title:
            key = "proposed"
        elif "autouat" in title:
            key = "autouat"
        elif "llmdirect" in title or "llm direct" in title or "direct" in title:
            key = "llmdirect"

        if key is not None:
            methods[key] = parse_generated_test_cases(body, key)
        elif "generated" in title or "test case" in title or "testcase" in title:
            fallback_key = f"method_{len(methods) + 1}"
            methods[fallback_key] = parse_generated_test_cases(body)

    if not methods:
        raise ValueError(
            "No '## Generated Test cases by ...' section found for any method."
        )

    return {
        "userstory": userstory,
        "acceptance_criteria": acceptance_criteria,
        "reference_test_cases": reference_test_cases,
        "methods": methods,
    }
