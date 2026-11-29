# -*- coding: utf-8 -*-
"""把成功运行的结果追加写入 xlsx（每个方法一个文件）+ 从 jsonl 重建 xlsx 的共用工具。

列定义：
  ours_agent.xlsx : Timestamp | Model | user story | Use Case | UseCase Token ID |
                    Test Cases (json) | #Test Case number | Test Case Token ID | Duration
  autouat.xlsx    : Timestamp | Model | user story | AutoUAT generate Test cases |
                    Token id | #Test Case number | Duration
  llmdirect.xlsx  : Timestamp | Model | user story | LLM-Direct generate Test cases |
                    Token id | #Test Case number | Duration

约定：
  * 只写**成功**的那次运行；失败的那次不写 Excel（只留在 log 与 runs_*.jsonl 里）。
  * 多个 token id 用 "; " 拼成一格（如 "id1; id2; id3"）。
  * AutoUAT 那一列去掉 Markdown 包装，从 "Feature:" 开始记录（见 strip_autouat_wrapper）。
  * 写入前会去掉 Excel 非法控制字符，并对超过单元格上限的内容做截断保护。
  * 每次写入都会先拿文件锁（<xlsx>.lock），避免同一方法并行运行时互相覆盖。
  * 本模块不改动任何现有脚本；数据来源就是 workflow.run_logger 写出的 runs_*.jsonl。
"""
from __future__ import annotations

import ast
import json
import os
import re
import time
from contextlib import contextmanager

from openpyxl import Workbook, load_workbook
from openpyxl.cell.cell import ILLEGAL_CHARACTERS_RE
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter

# Excel 单元格文本上限 32767，留出截断提示语的空间
MAX_CELL_CHARS = 32000
TRUNCATE_SUFFIX = "…[已截断，完整内容见同名 log 与 runs_*.jsonl]"

EXCEL_FILES = {
    "ours": "ours_agent.xlsx",
    "autouat": "autouat.xlsx",
    "llmdirect": "llmdirect.xlsx",
}
SHEET_NAMES = {"ours": "ours_agent", "autouat": "autouat", "llmdirect": "llmdirect"}

HEADERS = {
    "ours": [
        "ID",
        "Timestamp",
        "Model",
        "user story",
        "Use Case",
        "UseCase Token ID",
        "Test Cases (json)",
        "#Test Case number",
        "Test Case Token ID",
        "Duration",
    ],
    "autouat": [
        "ID",
        "Timestamp",
        "Model",
        "user story",
        "AutoUAT generate Test cases",
        "Token id",
        "#Test Case number",
        "Duration",
    ],
    "llmdirect": [
        "ID",
        "Timestamp",
        "Model",
        "user story",
        "LLM-Direct generate Test cases",
        "Token id",
        "#Test Case number",
        "Duration",
    ],
}

# 旧版表头（没有 ID 列）：遇到这类文件时自动插入 ID 列并回填历史行
LEGACY_HEADERS = {
    "ours": [
        "Timestamp", "Model", "user story", "Use Case", "UseCase Token ID",
        "Test Cases (json)", "#Test Case number", "Test Case Token ID", "Duration",
    ],
    "autouat": [
        "Timestamp", "Model", "user story", "AutoUAT generate Test cases",
        "Token id", "#Test Case number", "Duration",
    ],
    "llmdirect": [
        "Timestamp", "Model", "user story", "LLM-Direct generate Test cases",
        "Token id", "#Test Case number", "Duration",
    ],
}

# 需要自动换行的列（长文本）
WRAP_COLUMNS = {
    "ours": {"user story", "Use Case", "Test Cases (json)"},
    "autouat": {"user story", "AutoUAT generate Test cases"},
    "llmdirect": {"user story", "LLM-Direct generate Test cases"},
}

COLUMN_WIDTHS = {
    "ID": 9,
    "Timestamp": 21,
    "Model": 14,
    "user story": 46,
    "Use Case": 60,
    "UseCase Token ID": 26,
    "Test Cases (json)": 60,
    "#Test Case number": 16,
    "Test Case Token ID": 44,
    "Duration": 12,
    "AutoUAT generate Test cases": 60,
    "LLM-Direct generate Test cases": 60,
    "Token id": 26,
}

# 默认数据集文件（含每个 user story 的编号、us、ac）
BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DEFAULT_DATASET_PATH = os.path.join(BASE_DIR, "Input_dataset.txt")

# 各方法的模型来源文件（解析其中生效的 "modelType"，注释行会被忽略）
MODEL_SOURCES = {
    "ours": ("src/step1_structure_use_case.py", "src/step3_generate_test_cases.py"),
    "autouat": ("src/AutoUAT.py",),
    "llmdirect": ("src/LLM_direct.py",),
}
_MODEL_RE = re.compile(r'^\s*"modelType"\s*:\s*"([^"]+)"', re.MULTILINE)

# AutoUAT 输出常带 Markdown 包装，例如：
#     # User Acceptance Tests – Weather Alerts for Current Location
#     ```gherkin
#     Feature: ...
#     ...
#     ```
# 写入 Excel 时只保留从 "Feature:" 开始的 Gherkin 正文，去掉头部标题/说明/代码围栏。
# 只影响 Excel 单元格，runs_autouat.jsonl 与 log 里保存的仍是原始输出。
AUTOUAT_KEEP_FROM_FEATURE = True
# 结尾若还有一行单独的代码围栏（``` 或 ```gherkin），一并去掉；改成 False 则保留。
AUTOUAT_STRIP_TRAILING_FENCE = True
# 结尾若还跟着 "## Coverage Summary"、说明性表格、"Would you like me to..." 之类的
# 汇总/问答文字，也一并去掉，只保留 Gherkin 正文（场景数量见 #Test Case number 列）。
# 判定方式：从最后一个 Scenario 往下扫，遇到第一个既不是步骤/小节/标签/数据表/围栏的行
# 就截断；并保证 Scenario 数量在裁剪前后完全一致。
AUTOUAT_STRIP_TRAILING_COMMENTARY = True
_FEATURE_LINE_RE = re.compile(r"^[ \t]*Feature[ \t]*:", re.IGNORECASE | re.MULTILINE)
_CLOSING_FENCE_RE = re.compile(r"^[ \t]*`{3,}[ \t]*[A-Za-z0-9_-]*[ \t]*$")

# Gherkin 行识别（用于判断正文到哪里结束）
_STEP_LINE_RE = re.compile(r"^[ \t]*(\*|Given|When|Then|And|But|Or|Also)\b", re.IGNORECASE)
_SECTION_LINE_RE = re.compile(
    r"^[ \t]*(Feature|Background|Rule|Scenario|Scenario\s+Outline|Scenario\s+Template"
    r"|Scenarios|Examples)\s*:",
    re.IGNORECASE,
)
_SCENARIO_LINE_RE = re.compile(
    r"^[ \t]*(?:[#*\s]*)?Scenario(?:\s+(?:Outline|Template|\d+))?\s*:", re.IGNORECASE
)
_TABLE_ROW_LINE_RE = re.compile(r"^[ \t]*\|.*\|[ \t]*$")
_TAG_LINE_RE = re.compile(r"^[ \t]*@\S")
_DOCSTRING_LINE_RE = re.compile(r"^[ \t]*(\"\"\"|'''|`{3,})[ \t]*$")


class ExcelWriteError(RuntimeError):
    """Excel 写入失败（文件被占用、表头不一致、等锁超时等）。"""


def _cut_trailing_commentary(body: str) -> str:
    """截掉最后一个 Scenario 之后不属于 Gherkin 的说明/汇总文字。

    找不到 Scenario 行时原样返回；裁剪前后 Scenario 数量若发生变化也原样返回，
    保证只会去掉尾部噪声，绝不删掉测试场景。
    """
    lines = body.splitlines()
    scenario_rows = [i for i, line in enumerate(lines) if _SCENARIO_LINE_RE.match(line)]
    if not scenario_rows:
        return body

    cut_at = len(lines)
    prev_kind = "section"
    for index in range(scenario_rows[-1] + 1, len(lines)):
        line = lines[index]
        if not line.strip():
            continue
        if _STEP_LINE_RE.match(line):
            prev_kind = "step"
            continue
        if _SECTION_LINE_RE.match(line):
            prev_kind = "section"
            continue
        if _TAG_LINE_RE.match(line):
            prev_kind = "tag"
            continue
        if _DOCSTRING_LINE_RE.match(line):
            prev_kind = "fence"
            continue
        if _TABLE_ROW_LINE_RE.match(line):
            # 数据表要跟着步骤/小节（或紧接上一行表格）才算 Gherkin 正文
            prev_kind = "table"
            continue
        cut_at = index
        break

    if cut_at == len(lines):
        return body

    trimmed = "\n".join(lines[:cut_at]).rstrip()
    if len(_SCENARIO_LINE_RE.findall(trimmed)) != len(
        _SCENARIO_LINE_RE.findall(body)
    ):
        return body  # 安全兜底：宁可留噪声也不丢场景
    return trimmed


def strip_autouat_wrapper(text: str) -> str:
    """去掉 AutoUAT 输出的 Markdown 包装，只留从 'Feature:' 开始的正文。

    * 头部：从 'Feature:' 行开始（去掉 '# User Acceptance Tests …'、```gherkin 等）。
    * 尾部：去掉最后一个 Scenario 之后的 Coverage Summary / 表格 / 问答文字。
    找不到 'Feature:' 行时原样返回，避免把内容裁没了。
    """
    if not text:
        return text
    if not AUTOUAT_KEEP_FROM_FEATURE:
        return text

    match = _FEATURE_LINE_RE.search(text)
    if not match:
        return text

    body = text[match.start():].rstrip()
    if AUTOUAT_STRIP_TRAILING_COMMENTARY:
        body = _cut_trailing_commentary(body)
    if AUTOUAT_STRIP_TRAILING_FENCE:
        lines = body.splitlines()
        while lines and _CLOSING_FENCE_RE.match(lines[-1].strip()):
            lines.pop()
        body = "\n".join(lines).rstrip()
    return body


# --------------------------------------------------------------------------
# 路径 / 模型 / 记录读取
# --------------------------------------------------------------------------
def excel_path_for(method: str, excel_dir: str, tag: str = "") -> str:
    name = EXCEL_FILES[method]
    if tag:
        stem, ext = os.path.splitext(name)
        name = f"{stem}_{tag}{ext}"
    return os.path.join(excel_dir, name)


def detect_model(method: str, root: str) -> str:
    """从脚本源码里解析当前生效的 modelType；两个阶段不一致时用 ' + ' 连接。"""
    found = []
    for rel in MODEL_SOURCES[method]:
        path = os.path.join(root, rel)
        try:
            with open(path, encoding="utf-8") as handle:
                text = handle.read()
        except OSError:
            continue
        found.extend(_MODEL_RE.findall(text))
    uniq = list(dict.fromkeys(found))
    if not uniq:
        return "unknown"
    return uniq[0] if len(uniq) == 1 else " + ".join(uniq)


def read_last_record(record_path: str) -> dict | None:
    """读取 jsonl 的最后一条记录（只读文件尾部，避免整文件加载）。"""
    try:
        with open(record_path, "rb") as handle:
            handle.seek(0, os.SEEK_END)
            size = handle.tell()
            handle.seek(max(0, size - 262144))
            tail = handle.read().decode("utf-8", "ignore")
    except OSError:
        return None
    for line in reversed(tail.splitlines()):
        line = line.strip()
        if not line:
            continue
        try:
            return json.loads(line)
        except json.JSONDecodeError:
            continue
    return None


# --------------------------------------------------------------------------
# Input_dataset.txt（编号 + us + ac）
# --------------------------------------------------------------------------
_ID_LINE_SPLIT_RE = re.compile(r"^[ \t]*(\d+\.\d+)[ \t]*$", re.MULTILINE)
_DATASET_US_RE = re.compile(
    r'^[ \t]*us[ \t]*=[ \t]*("(?:[^"\\]|\\.)*"|\'(?:[^\'\\]|\\.)*\')[ \t]*$',
    re.MULTILINE,
)
_DATASET_AC_RE = re.compile(
    r'^[ \t]*ac[ \t]*=[ \t]*("""(?:.|\n)*?"""|\'\'\'(?:.|\n)*?\'\'\')',
    re.MULTILINE,
)
_STORY_ID_CACHE: dict = {}


def _id_sort_key(story_id: str):
    major, minor = story_id.split(".", 1)
    return int(major), int(minor)


def parse_dataset(dataset_path: str = DEFAULT_DATASET_PATH) -> list:
    """解析 Input_dataset.txt，返回按编号排序的 [(id, us, ac), ...]。"""
    with open(dataset_path, encoding="utf-8") as handle:
        text = handle.read()
    parts = _ID_LINE_SPLIT_RE.split(text)
    stories = []
    for story_id, block in zip(parts[1::2], parts[2::2]):
        us_match = _DATASET_US_RE.search(block)
        ac_match = _DATASET_AC_RE.search(block)
        if not us_match:
            raise ValueError(f"数据集里 {story_id} 这一条没找到 us = \"...\"")
        us_text = ast.literal_eval(us_match.group(1))
        ac_text = ast.literal_eval(ac_match.group(1)) if ac_match else ""
        stories.append((story_id, us_text, ac_text))
    stories.sort(key=lambda item: _id_sort_key(item[0]))
    return stories


def story_id_map(dataset_path: str = DEFAULT_DATASET_PATH) -> dict:
    """{user story 文本(去空白): 编号}，用于按文本反查 ID 或回填历史行。"""
    if dataset_path not in _STORY_ID_CACHE:
        _STORY_ID_CACHE[dataset_path] = {
            us.strip(): story_id for story_id, us, _ac in parse_dataset(dataset_path)
        }
    return _STORY_ID_CACHE[dataset_path]


def lookup_story_id(us_text: str, dataset_path: str = DEFAULT_DATASET_PATH) -> str:
    """按 user story 文本查编号，查不到返回空字符串。"""
    try:
        return story_id_map(dataset_path).get((us_text or "").strip(), "")
    except OSError:
        return ""


# --------------------------------------------------------------------------
# 记录 -> Excel 行
# --------------------------------------------------------------------------
def _join_ids(ids) -> str:
    """多个 token id 拼成一格：id1; id2; id3"""
    return "; ".join(str(x) for x in (ids or []))


def row_from_record(method: str, record: dict, model: str, story_id: str = "") -> list:
    """把一条 runs_*.jsonl 记录转成 Excel 的一行（第一列是 user story 编号 ID）。"""
    metrics = record.get("metrics") or {}
    token_ids = record.get("token_ids") or {}
    duration = metrics.get("duration_sec")
    if not story_id:
        story_id = lookup_story_id(record.get("user_story") or "")

    if method == "ours":
        test_cases = record.get("test_cases") or []
        count = metrics.get("tc_count")
        if count is None:
            count = len(test_cases)
        return [
            story_id,
            record.get("timestamp", ""),
            model,
            record.get("user_story", ""),
            record.get("use_case_text", ""),
            _join_ids(token_ids.get("usecase")),
            json.dumps(test_cases, ensure_ascii=False, indent=2),
            count,
            _join_ids(token_ids.get("testcase")),
            duration,
        ]

    if method == "autouat":
        return [
            story_id,
            record.get("timestamp", ""),
            model,
            record.get("user_story", ""),
            strip_autouat_wrapper(record.get("output") or ""),
            _join_ids(token_ids.get("autouat")),
            metrics.get("scenario_count"),
            duration,
        ]

    return [
        story_id,
        record.get("timestamp", ""),
        model,
        record.get("user_story", ""),
        record.get("output") or "",
        _join_ids(token_ids.get("llmdirect")),
        metrics.get("tc_count"),
        duration,
    ]


# --------------------------------------------------------------------------
# 写 xlsx
# --------------------------------------------------------------------------
def _clean(value):
    """去掉 Excel 非法字符，并对超长文本做截断保护。"""
    if value is None:
        return ""
    if isinstance(value, bool):
        return str(value)
    if isinstance(value, (int, float)):
        return value
    text = ILLEGAL_CHARACTERS_RE.sub("", str(value))
    if len(text) > MAX_CELL_CHARS:
        text = text[:MAX_CELL_CHARS] + TRUNCATE_SUFFIX
    return text


@contextmanager
def _file_lock(lock_path: str, timeout: float = 180.0, poll: float = 0.2):
    """跨进程文件锁：同一方法并行运行时串行化 xlsx 的读-改-写。"""
    os.makedirs(os.path.dirname(lock_path) or ".", exist_ok=True)
    handle = open(lock_path, "a+b")
    handle.seek(0)
    locked = False
    deadline = time.time() + timeout
    try:
        while True:
            try:
                if os.name == "nt":
                    import msvcrt

                    msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
                else:
                    import fcntl

                    fcntl.flock(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
                locked = True
                break
            except OSError:
                if time.time() >= deadline:
                    raise ExcelWriteError(
                        f"等待 Excel 写入锁超时（{timeout:.0f}s）: {lock_path}"
                    )
                time.sleep(poll)
        yield
    finally:
        try:
            if locked:
                handle.seek(0)
                if os.name == "nt":
                    import msvcrt

                    msvcrt.locking(handle.fileno(), msvcrt.LK_UNLCK, 1)
                else:
                    import fcntl

                    fcntl.flock(handle.fileno(), fcntl.LOCK_UN)
        finally:
            handle.close()


def _apply_layout(ws, headers, method: str) -> None:
    wrap_columns = WRAP_COLUMNS[method]
    for index, header in enumerate(headers, 1):
        letter = get_column_letter(index)
        width = COLUMN_WIDTHS.get(header)
        if width:
            ws.column_dimensions[letter].width = width
        cell = ws.cell(row=1, column=index)
        cell.font = Font(bold=True)
        cell.fill = PatternFill("solid", fgColor="DDEBF7")
        cell.alignment = Alignment(vertical="center", wrap_text=header in wrap_columns)
    ws.freeze_panes = "A2"


def _write_header(ws, headers, method: str) -> None:
    for index, header in enumerate(headers, 1):
        ws.cell(row=1, column=index, value=header)
    _apply_layout(ws, headers, method)


def _sheet_is_empty(ws) -> bool:
    return ws.max_row <= 1 and all(
        ws.cell(row=1, column=column).value in (None, "")
        for column in range(1, ws.max_column + 1 or 2)
    )


def _check_header(ws, headers, excel_path: str, sheet_name: str) -> None:
    existing = [ws.cell(row=1, column=i).value for i in range(1, len(headers) + 1)]
    if existing != list(headers):
        raise ExcelWriteError(
            f"{excel_path} 的 {sheet_name} 表头与预期不一致：\n"
            f"  现有: {existing}\n  预期: {list(headers)}\n"
            "请先重命名/移走该文件，或让列名与预期一致后再写。"
        )


def _sheet_header(ws, width: int) -> list:
    return [ws.cell(row=1, column=i).value for i in range(1, width + 1)]


def migrate_sheet(ws, method: str, story_id_lookup: dict | None = None,
                  retrim_autouat: bool = True) -> dict:
    """给旧版（没有 ID 列）的工作表补上 ID 列并按 user story 回填历史行的编号。

    返回统计信息：{"rows": 行数, "filled": 回填成功的行数, "unmatched": [...]}。
    """
    headers = HEADERS[method]
    story_id_lookup = story_id_lookup or {}
    us_column = headers.index("user story") + 1
    output_column = None
    if method == "autouat":
        output_column = headers.index("AutoUAT generate Test cases") + 1

    rows = ws.max_row
    ws.insert_cols(1)
    _write_header(ws, headers, method)

    wrap_columns = WRAP_COLUMNS[method]
    filled = 0
    unmatched = []
    for row_index in range(2, rows + 1):
        us_text = str(ws.cell(row=row_index, column=us_column).value or "").strip()
        story_id = story_id_lookup.get(us_text, "")
        cell = ws.cell(row=row_index, column=1, value=story_id)
        cell.data_type = "s"
        cell.alignment = Alignment(vertical="top")
        if story_id:
            filled += 1
        elif us_text:
            unmatched.append(row_index)

        if retrim_autouat and output_column:
            payload = ws.cell(row=row_index, column=output_column)
            if isinstance(payload.value, str) and payload.value:
                payload.value = _clean(strip_autouat_wrapper(payload.value))
                payload.data_type = "s"

        for column in range(1, len(headers) + 1):
            ws.cell(row=row_index, column=column).alignment = Alignment(
                vertical="top", wrap_text=headers[column - 1] in wrap_columns
            )

    return {"rows": max(rows - 1, 0), "filled": filled, "unmatched": unmatched}


def migrate_workbook(method: str, excel_path: str, dataset_path: str = DEFAULT_DATASET_PATH,
                     retrim_autouat: bool = True) -> dict:
    """把某个 xlsx 从旧表头迁移到含 ID 列的新表头（幂等：已是新表头则跳过）。"""
    if not os.path.exists(excel_path):
        return {"status": "missing", "path": excel_path}
    sheet_name = SHEET_NAMES[method]
    headers = HEADERS[method]
    with _file_lock(excel_path + ".lock"):
        workbook = load_workbook(excel_path)
        try:
            sheet = workbook[sheet_name] if sheet_name in workbook.sheetnames else workbook.active
            existing = _sheet_header(sheet, len(headers))
            legacy = _sheet_header(sheet, len(LEGACY_HEADERS[method]))
            if existing == list(headers):
                return {"status": "already", "path": excel_path}
            if legacy != list(LEGACY_HEADERS[method]):
                raise ExcelWriteError(
                    f"{excel_path} 的表头既不是新版也不是旧版，无法自动迁移：\n"
                    f"  现有: {legacy}\n  旧版应为: {list(LEGACY_HEADERS[method])}"
                )
            try:
                lookup = story_id_map(dataset_path)
            except OSError:
                lookup = {}
            stats = migrate_sheet(sheet, method, lookup, retrim_autouat)
            workbook.save(excel_path)
        except PermissionError as exc:
            raise ExcelWriteError(
                f"无法写入 {excel_path}（文件可能正在 Excel 中打开），请关闭后重试"
            ) from exc
        finally:
            workbook.close()
    return {"status": "migrated", "path": excel_path, **stats}


def append_row(method: str, row: list, excel_dir: str, tag: str = "",
               dataset_path: str = DEFAULT_DATASET_PATH) -> str:
    """把一行结果追加到该方法的 xlsx（不存在则新建并写表头），返回文件路径。"""
    excel_path = excel_path_for(method, excel_dir, tag)
    sheet_name = SHEET_NAMES[method]
    headers = HEADERS[method]
    os.makedirs(excel_dir, exist_ok=True)

    with _file_lock(excel_path + ".lock"):
        created = False
        if os.path.exists(excel_path):
            try:
                workbook = load_workbook(excel_path)
            except Exception as exc:  # 文件损坏 / 被占用
                raise ExcelWriteError(f"无法读取 {excel_path}: {exc}") from exc
            if sheet_name in workbook.sheetnames:
                sheet = workbook[sheet_name]
            else:
                sheet = workbook.create_sheet(sheet_name)
                created = True
        else:
            workbook = Workbook()
            sheet = workbook.active
            sheet.title = sheet_name
            created = True

        if created or _sheet_is_empty(sheet):
            _write_header(sheet, headers, method)
        elif _sheet_header(sheet, len(headers)) == list(LEGACY_HEADERS[method]):
            # 旧版文件：先自动补上 ID 列并回填历史行
            try:
                lookup = story_id_map(dataset_path)
            except OSError:
                lookup = {}
            stats = migrate_sheet(sheet, method, lookup)
            print(
                f"[excel_writer] 已自动迁移旧表 {excel_path}："
                f"补 ID 列，回填 {stats['filled']}/{stats['rows']} 行"
            )
        else:
            _check_header(sheet, headers, excel_path, sheet_name)

        target_row = sheet.max_row + 1
        wrap_columns = WRAP_COLUMNS[method]
        for column, value in enumerate(row, 1):
            cell = sheet.cell(row=target_row, column=column, value=_clean(value))
            if isinstance(cell.value, str):
                cell.data_type = "s"  # 防止以 = 开头的内容被当成公式
            cell.alignment = Alignment(
                vertical="top", wrap_text=headers[column - 1] in wrap_columns
            )

        try:
            workbook.save(excel_path)
        except PermissionError as exc:
            raise ExcelWriteError(
                f"无法写入 {excel_path}（文件可能正在 Excel 中打开），请关闭后重试"
            ) from exc
        finally:
            workbook.close()

    return excel_path


def write_rows(method: str, rows: list, excel_dir: str, tag: str = "") -> str:
    """用给定行重建该方法的 xlsx（导出脚本用），返回文件路径。"""
    excel_path = excel_path_for(method, excel_dir, tag)
    sheet_name = SHEET_NAMES[method]
    headers = HEADERS[method]
    os.makedirs(excel_dir, exist_ok=True)

    with _file_lock(excel_path + ".lock"):
        workbook = Workbook()
        sheet = workbook.active
        sheet.title = sheet_name
        _write_header(sheet, headers, method)
        wrap_columns = WRAP_COLUMNS[method]
        for row_index, row in enumerate(rows, start=2):
            for column, value in enumerate(row, 1):
                cell = sheet.cell(row=row_index, column=column, value=_clean(value))
                if isinstance(cell.value, str):
                    cell.data_type = "s"
                cell.alignment = Alignment(
                    vertical="top", wrap_text=headers[column - 1] in wrap_columns
                )
        try:
            workbook.save(excel_path)
        except PermissionError as exc:
            raise ExcelWriteError(
                f"无法写入 {excel_path}（文件可能正在 Excel 中打开），请关闭后重试"
            ) from exc
        finally:
            workbook.close()

    return excel_path
