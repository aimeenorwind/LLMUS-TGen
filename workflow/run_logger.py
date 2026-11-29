import json
import os
from datetime import datetime

# 默认记录文件：V4/logs/runs.jsonl（每跑一次追加一行 JSON）
DEFAULT_LOG_PATH = os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
    "logs",
    "runs.jsonl",
)


def _write_record(record: dict, filepath: str) -> str:
    os.makedirs(os.path.dirname(filepath), exist_ok=True)
    with open(filepath, "a", encoding="utf-8") as f:
        f.write(json.dumps(record, ensure_ascii=False) + "\n")
    return filepath


def _aggregate_usage(usages: list) -> dict:
    if not usages:
        return {"prompt_tokens": 0, "completion_tokens": 0, "total_tokens": 0, "estimated": True}
    return {
        "prompt_tokens": sum(u["prompt_tokens"] for u in usages),
        "completion_tokens": sum(u["completion_tokens"] for u in usages),
        "total_tokens": sum(u["total_tokens"] for u in usages),
        "estimated": all(u.get("estimated", False) for u in usages),
    }


def append_run_record(state, filepath: str = None) -> str:
    """将一次完整运行追加为 JSONL 中的一行，返回实际写入路径。"""
    filepath = filepath or DEFAULT_LOG_PATH

    record = {
        "timestamp": datetime.now().isoformat(timespec="seconds"),
        "user_story": state.user_story,
        "acceptance_criteria": state.acceptance_criteria,
        "use_case_text": state.use_case_text,
        "token_ids": state.token_ids,
        "token_usage": _aggregate_usage(state.token_usages),
        "metrics": state.metrics,
        "test_cases": state.test_cases,
    }
    return _write_record(record, filepath)


def append_baseline_record(
    *,
    method: str,
    user_story: str,
    acceptance_criteria: str,
    token_ids: dict,
    token_usages: list,
    metrics: dict,
    output,
    filepath: str = None,
) -> str:
    """基线方法（AutoUAT / LLM-Direct）的运行记录：无 use case 字段。

    每个方法默认写入 logs/runs_{method}.jsonl，每次运行追加一行。
    """
    if filepath is None:
        filepath = os.path.join(
            os.path.dirname(DEFAULT_LOG_PATH), f"runs_{method}.jsonl"
        )
    record = {
        "timestamp": datetime.now().isoformat(timespec="seconds"),
        "method": method,
        "user_story": user_story,
        "acceptance_criteria": acceptance_criteria,
        "token_ids": token_ids,
        "token_usage": _aggregate_usage(token_usages),
        "metrics": metrics,
        "output": output,
    }
    return _write_record(record, filepath)
