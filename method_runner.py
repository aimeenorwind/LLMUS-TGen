# -*- coding: utf-8 -*-
"""三个方法各自独立运行所共用的工具：Tee 日志、记录路径、xlsx 汇总、单方法运行逻辑。

设计目标：每个方法跑在**自己的进程**里，写**自己的日志**和**自己的 runs_*.jsonl**，
因此三个方法可以同时在三个终端并行执行，互不干扰：

    python run_ours.py       -> logs/ours_agent_<ts>.log + logs/runs.jsonl        + logs/ours_agent.xlsx
    python run_autouat.py    -> logs/autouat_<ts>.log    + logs/runs_autouat.jsonl + logs/autouat.xlsx
    python run_llmdirect.py  -> logs/llmdirect_<ts>.log  + logs/runs_llmdirect.jsonl + logs/llmdirect.xlsx

本模块不修改任何现有脚本，只复用 workflow.run_logger 里的记录函数。
Excel 只写成功的那次运行（失败不写），具体列见 excel_writer.py。
一般不需要直接运行本文件（它是被三个入口脚本 import 的）。
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import time
import traceback
from datetime import datetime

ROOT = os.path.dirname(os.path.abspath(__file__))
SRC_DIR = os.path.join(ROOT, "src")
EVAL_DIR = os.path.join(SRC_DIR, "evaluation")
for _path in (EVAL_DIR, SRC_DIR, ROOT):
    if _path not in sys.path:
        sys.path.insert(0, _path)

import excel_writer
from config import us, ac
from workflow.run_logger import append_baseline_record, append_run_record
from workflow.orchestrator import Orchestrator
import AutoUAT
import LLM_direct
import get_AutoUAT_group
import get_llmdirect_group

CONSOLE_OUT = sys.stdout
CONSOLE_ERR = sys.stderr

METHODS = {
    "ours": {
        "title": "ours_agent (Agent Workflow)",
        "log_prefix": "ours_agent",
        "record": "runs.jsonl",
    },
    "autouat": {
        "title": "autouat (AutoUAT)",
        "log_prefix": "autouat",
        "record": "runs_autouat.jsonl",
    },
    "llmdirect": {
        "title": "llmdirect (LLM-Direct)",
        "log_prefix": "llmdirect",
        "record": "runs_llmdirect.jsonl",
    },
}


class Tee:
    """把 print / traceback 同时写到控制台与日志文件。"""

    encoding = "utf-8"
    errors = "replace"

    def __init__(self, streams):
        self.streams = list(streams)

    def attach(self, stream):
        if stream not in self.streams:
            self.streams.append(stream)

    def detach(self, stream):
        if stream in self.streams:
            self.streams.remove(stream)

    def write(self, data):
        for stream in list(self.streams):
            try:
                stream.write(data)
                stream.flush()
            except UnicodeEncodeError:
                enc = getattr(stream, "encoding", None) or "utf-8"
                stream.write(str(data).encode(enc, "replace").decode(enc, "replace"))
                stream.flush()

    def flush(self):
        for stream in list(self.streams):
            stream.flush()

    def isatty(self):
        return False


def record_path_for(log_dir: str, method: str, tag: str = "") -> str:
    """该方法的结构化记录文件路径（带 tag 时在文件名中插入后缀）。"""
    name = METHODS[method]["record"]
    if tag:
        stem, ext = os.path.splitext(name)
        name = f"{stem}_{tag}{ext}"
    return os.path.join(log_dir, name)


def count_records(path: str) -> int:
    if not os.path.exists(path):
        return 0
    with open(path, encoding="utf-8") as handle:
        return sum(1 for line in handle if line.strip())


def display_path(path: str) -> str:
    """优先显示相对 V4 根目录的路径；跨盘符时退回绝对路径。"""
    try:
        return os.path.relpath(path, ROOT)
    except ValueError:
        return path


# --------------------------------------------------------------------------
# 单次运行：分别对应 agent_main.py / src/AutoUAT.py / src/LLM_direct.py 的动作
# --------------------------------------------------------------------------
def _run_ours_once(record_path: str, dry_run: bool = False) -> None:
    state = _fake_state() if dry_run else Orchestrator().run(us, ac)

    print("\n===== Final Test Suite =====")
    for tc in state.test_cases:
        print(json.dumps(tc, indent=2, ensure_ascii=False))
    print("\n[Summary]", json.dumps(state.metrics, ensure_ascii=False))

    path = append_run_record(state, filepath=record_path)
    print(
        f"[ours_agent] tc_count={state.metrics.get('tc_count')} "
        f"total_llm_calls={state.metrics.get('total_llm_calls')} "
        f"total_tokens={state.metrics.get('total_tokens')} "
        f"duration={state.metrics.get('duration_sec')}s"
    )
    print(f"[ours_agent] 记录已追加: {path}")


def _run_autouat_once(uat, record_path: str) -> None:
    uat.token_ids = []
    uat.token_usages = []
    start = time.time()
    result = uat.generate_structured_scenarios(us, ac)
    wall = round(time.time() - start, 2)

    if not result or not str(result).strip():
        raise RuntimeError("AutoUAT 本次运行没有拿到结果（重试已耗尽），未写入 jsonl 记录")

    print(result)
    scenarios = get_AutoUAT_group.process_autouat_results([result])[0]
    metrics = {
        "llm_calls": len(uat.token_ids),
        "total_tokens": sum(u["total_tokens"] for u in uat.token_usages),
        "tokens_estimated": True,
        "duration_sec": wall,
        "scenario_count": len(scenarios),
    }
    print(
        f"[autouat] scenario_count={metrics['scenario_count']} "
        f"llm_calls={metrics['llm_calls']} total_tokens={metrics['total_tokens']} "
        f"duration={wall}s"
    )
    path = append_baseline_record(
        method="autouat",
        user_story=us,
        acceptance_criteria=ac,
        token_ids={"autouat": list(uat.token_ids)},
        token_usages=list(uat.token_usages),
        metrics=metrics,
        output=result,
        filepath=record_path,
    )
    print(f"[autouat] 记录已追加: {path}")


def _run_llmdirect_once(generator, record_path: str) -> None:
    generator.token_ids = []
    generator.token_usages = []
    start = time.time()
    raw_result = generator.generate_test_cases(us, ac)
    wall = round(time.time() - start, 2)

    if not raw_result or str(raw_result).startswith("Error:"):
        raise RuntimeError(f"LLM-Direct 本次运行失败：{raw_result}，未写入 jsonl 记录")

    count, descriptions = get_llmdirect_group.count_and_extract_test_cases(raw_result)
    print("=== LLM-Direct Test Cases ===")
    print(descriptions)
    metrics = {
        "llm_calls": len(generator.token_ids),
        "total_tokens": sum(u["total_tokens"] for u in generator.token_usages),
        "tokens_estimated": True,
        "duration_sec": wall,
        "tc_count": count,
    }
    print(
        f"[llmdirect] tc_count={count} llm_calls={metrics['llm_calls']} "
        f"total_tokens={metrics['total_tokens']} duration={wall}s"
    )
    path = append_baseline_record(
        method="llmdirect",
        user_story=us,
        acceptance_criteria=ac,
        token_ids={"llmdirect": list(generator.token_ids)},
        token_usages=list(generator.token_usages),
        metrics=metrics,
        output=raw_result,
        filepath=record_path,
    )
    print(f"[llmdirect] 记录已追加: {path}")


# --------------------------------------------------------------------------
# 入口：每个方法一个进程、一份日志、一个记录文件
# --------------------------------------------------------------------------
def build_parser(method: str) -> argparse.ArgumentParser:
    title = METHODS[method]["title"]
    parser = argparse.ArgumentParser(
        description=f"只运行 {title}，独立进程 + 独立日志 + 独立 runs_*.jsonl。"
    )
    parser.add_argument("--repeat", type=int, default=1, help="本方法运行次数（默认 1）")
    parser.add_argument("--tag", default="", help="给日志/记录文件名加后缀，如 --tag kimi")
    parser.add_argument(
        "--log-dir",
        default="",
        help="日志与记录的输出目录（默认 V4/logs；--dry-run 默认 V4/logs/_dryrun）",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="不调用 LLM，用假数据跑通日志链路（默认写入 logs/_dryrun）",
    )
    parser.add_argument(
        "--excel-dir",
        default="",
        help="xlsx 的输出目录（默认与日志/记录同目录）",
    )
    parser.add_argument(
        "--no-excel",
        action="store_true",
        help="只写 log 与 runs_*.jsonl，不写 xlsx",
    )
    parser.add_argument(
        "--delay",
        type=float,
        default=0.0,
        help="同一方法重复运行（--repeat>1）时，每次之间的等待秒数，默认 0（不等待）",
    )
    return parser


def _append_excel_row(method: str, record_path: str, excel_dir: str, tag: str,
                      model: str, story_id: str = ""):
    """把刚写入 jsonl 的那条成功记录追加到 xlsx；失败只警告，不影响实验。"""
    record = excel_writer.read_last_record(record_path)
    if not record:
        print(f"[{method}] !! 读取不到刚写入的记录，跳过 Excel（log 与 jsonl 已保存）")
        return None
    row = excel_writer.row_from_record(method, record, model, story_id=story_id)
    try:
        excel_path = excel_writer.append_row(method, row, excel_dir, tag)
    except excel_writer.ExcelWriteError as exc:
        print(f"[{method}] !! Excel 写入失败：{exc}")
        print(f"[{method}]    本次结果仍已保存在 {record_path}")
        return None
    print(f"[{method}] Excel 已更新: {excel_path}")
    return excel_path


def run_method(method: str, argv=None, us_text: str | None = None,
               ac_text: str | None = None, story_id: str = "") -> int:
    """运行单个方法，返回进程退出码（0 成功，1 有失败）。

    us_text / ac_text / story_id 供批处理脚本传入：只覆盖本进程内存里的输入，
    不会写 config.py，因此多个进程/多个方法可以并行而互不干扰。
    """
    global us, ac
    parser = build_parser(method)
    args = parser.parse_args(argv)
    if args.repeat < 1:
        parser.error("--repeat 必须 >= 1")

    if us_text is not None:
        us = us_text
    if ac_text is not None:
        ac = ac_text
    if not story_id:
        story_id = excel_writer.lookup_story_id(us)

    timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    if args.log_dir:
        log_dir = os.path.abspath(args.log_dir)
    else:
        log_dir = os.path.join(ROOT, "logs")
        if args.dry_run:
            log_dir = os.path.join(log_dir, "_dryrun")
    os.makedirs(log_dir, exist_ok=True)

    suffix = f"_{args.tag}" if args.tag else ""
    id_part = f"_{story_id}" if story_id else ""
    log_path = os.path.join(
        log_dir, f"{METHODS[method]['log_prefix']}{suffix}_{timestamp}{id_part}.log"
    )
    record_path = record_path_for(log_dir, method, args.tag)
    excel_dir = os.path.abspath(args.excel_dir) if args.excel_dir else log_dir
    model = excel_writer.detect_model(method, ROOT)

    # 以「调用时的 stdout/stderr」为基准，这样被别的脚本（如 run_batch）嵌套调用时，
    # 输出会同时进入外层日志，结束后也能正确还原外层 stdout。
    outer_out, outer_err = sys.stdout, sys.stderr
    log_handle = open(log_path, "w", encoding="utf-8")
    tee_out = Tee([outer_out, log_handle])
    tee_err = Tee([outer_err, log_handle])
    sys.stdout, sys.stderr = tee_out, tee_err

    # dry-run 用的假对象只建一次；真实运行时 lazy 创建，避免多余的初始化
    inner = None
    if not args.dry_run:
        if method == "autouat":
            inner = AutoUAT.UATLogic()
        elif method == "llmdirect":
            inner = LLM_direct.DirectTestGenerator()

    before = count_records(record_path)
    failures = []
    excel_warnings = []
    try:
        print(f"[{method}] 方法: {METHODS[method]['title']}")
        print(f"[{method}] 时间: {datetime.now().isoformat(timespec='seconds')}")
        print(f"[{method}] 进程 PID: {os.getpid()} | 运行次数: {args.repeat} | dry_run: {args.dry_run}")
        print(f"[{method}] 文本日志: {log_path}")
        print(f"[{method}] 记录文件: {record_path}")
        print(
            f"[{method}] Excel 文件: "
            f"{'(未启用)' if args.no_excel else excel_writer.excel_path_for(method, excel_dir, args.tag)}"
        )
        print(f"[{method}] Model: {model}")
        print(f"[{method}] Story ID: {story_id or '(未识别)'}")
        print(f"[{method}] User Story: {us}")
        print(f"[{method}] Acceptance Criteria: {ac.strip()}")
        print(f"[{method}] 提示: 模型由脚本内部 modelType 配置决定")

        for index in range(args.repeat):
            print(f"\n{'=' * 70}\n[{method}] run {index + 1}/{args.repeat}\n{'=' * 70}")
            start = time.time()
            try:
                if method == "ours":
                    _run_ours_once(record_path, args.dry_run)
                elif method == "autouat":
                    _run_autouat_once(_FakeAutoUAT() if args.dry_run else inner, record_path)
                else:
                    _run_llmdirect_once(
                        _FakeLLMDirect() if args.dry_run else inner, record_path
                    )
            except Exception:
                failures.append(index + 1)
                print(f"\n[{method}] run {index + 1} 出错，traceback：")
                traceback.print_exc()
            else:
                if not args.no_excel:
                    if _append_excel_row(
                        method, record_path, excel_dir, args.tag, model, story_id
                    ) is None:
                        excel_warnings.append(index + 1)
                print(f"[{method}] run {index + 1} 完成，用时 {round(time.time() - start, 2)}s")

            # 同一故事重复采样时，每次之间也留出间隔（最后一次不等）
            if args.delay > 0 and index + 1 < args.repeat:
                print(
                    f"[{method}] 已写入 log/jsonl/excel，等待 {args.delay:g}s "
                    f"后继续第 {index + 2}/{args.repeat} 次 …"
                )
                time.sleep(args.delay)
    finally:
        added = count_records(record_path) - before
        print("\n" + "=" * 70)
        print(f"[{method}] 结果: 新增 {added} 条记录（共请求 {args.repeat} 次）-> {record_path}")
        if failures:
            print(f"[{method}] 失败的 run: {', '.join(str(x) for x in failures)}")
        if excel_warnings:
            print(f"[{method}] !! 未写入 Excel 的 run: {', '.join(str(x) for x in excel_warnings)}")
        print(f"[{method}] 查看记录: python view_runs.py {display_path(record_path)}")
        sys.stdout, sys.stderr = outer_out, outer_err
        tee_out.detach(log_handle)
        tee_err.detach(log_handle)
        log_handle.close()
        print(f"[{method}] 文本日志已保存: {log_path}")

    return 1 if failures else 0


# --------------------------------------------------------------------------
# --dry-run 用的假实现：不联网、不消耗 token，只用于自检日志链路
# --------------------------------------------------------------------------
_FAKE_USAGE = {
    "prompt_tokens": 120,
    "completion_tokens": 180,
    "total_tokens": 300,
    "estimated": True,
}


class _FakeAutoUAT:
    def __init__(self):
        self.token_ids = []
        self.token_usages = []

    def generate_structured_scenarios(self, userstory, acceptance_criteria):
        self.token_ids.append("dryrun-autouat-token")
        self.token_usages.append(dict(_FAKE_USAGE))
        return (
            "Feature: Weather alerts\n\n"
            "  Scenario: Alerts delivered for the current location\n"
            "    Given a user has enabled weather alerts\n"
            "    When severe weather is forecast for the current location\n"
            "    Then the user receives a timely alert\n\n"
            "  Scenario: No alert when the location is unknown\n"
            "    Given the user location cannot be determined\n"
            "    When severe weather occurs\n"
            "    Then no location specific alert is sent\n"
        )


class _FakeLLMDirect:
    def __init__(self):
        self.token_ids = []
        self.token_usages = []

    def generate_test_cases(self, userstory, acceptance_criteria):
        self.token_ids.append("dryrun-llmdirect-token")
        self.token_usages.append(dict(_FAKE_USAGE))
        return json.dumps(
            [
                {
                    "ID": "TC_001",
                    "DESCRIPTION": "Receive alerts for the current location",
                    "ACTOR": "Primary user",
                    "PRECONDITION": "Weather alerts are enabled",
                    "TEST": [
                        {
                            "STEP": 1,
                            "INPUT": "Stay in the current location during severe weather",
                            "RESULT": "An alert is received",
                        }
                    ],
                },
                {
                    "ID": "TC_002",
                    "DESCRIPTION": "No alert when the location is unavailable",
                    "ACTOR": "Primary user",
                    "PRECONDITION": "Location cannot be determined",
                    "TEST": [
                        {
                            "STEP": 1,
                            "INPUT": "Trigger severe weather",
                            "RESULT": "No location specific alert is sent",
                        }
                    ],
                },
            ],
            ensure_ascii=False,
            indent=2,
        )


def _fake_state():
    from workflow.state import PipelineState

    state = PipelineState(user_story=us, acceptance_criteria=ac)
    state.use_case_text = (
        "Use Case: Receive weather alerts\n"
        "1. The user shares the current location.\n"
        "2. The system retrieves real time severe weather data.\n"
        "3. The system pushes an alert to the user.\n"
    )
    state.scenarios = [
        {
            "scenario_name": "Receive weather alerts",
            "paths": [
                {
                    "path_type": "basic",
                    "semantic_path": "share location -> retrieve weather data -> receive alert",
                }
            ],
        }
    ]
    state.test_cases = [
        {
            "ID": "TC_001",
            "DESCRIPTION": "Receive an alert for the current location",
            "ACTOR": "Primary user",
            "PRECONDITION": "Weather alerts are enabled",
            "TEST": [
                {"STEP": 1, "INPUT": "Share the current location", "RESULT": "An alert is received"}
            ],
        }
    ]
    state.token_ids = {"usecase": ["dryrun-uc-token"], "testcase": ["dryrun-tc-token"]}
    state.token_usages = [dict(_FAKE_USAGE), dict(_FAKE_USAGE)]
    state.metrics = {
        "uc_attempts": 1,
        "path_count": 1,
        "tc_llm_calls": 1,
        "total_llm_calls": 2,
        "total_tokens": 600,
        "tokens_estimated": True,
        "duration_sec": 0.0,
        "tc_count": 1,
    }
    return state
