#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Batch RQ1 evaluation for evaluation_v4 (kimi / gpt / claude).

This script does not modify rq_evaluator.py. For every input_document_x.x.txt
and every method it invokes the existing CLI:

    python rq_evaluator.py --input <dataset file> --method <method>
        --output <result json> --model-type gemini-3.8-flash --no-log

--flavor picks where the results go (each path can still be overridden):

    kimi    -> datasets_kimi/kimi_results/Evaluation_results_kimi.xlsx,
               results_kimi, logs/batch_kimi
    gpt     -> datasets_gpt/gpt_results/Evaluation_results_gpt.xlsx,
               results_gpt, logs/batch_gpt
    claude  -> datasets_claude/claude_results/Evaluation_results_claude.xlsx,
               results_claude, logs/batch_claude

The wrapper captures the terminal output to <log-dir>/US<id>_<method>.log,
keeps the per-run JSON in <result-dir>/US<id>_<method>.json, and fills the
flavor's Evaluation_results_<flavor>.xlsx. --dataset-dir is independent of
--flavor (default: evaluation_v4/datasets).

Typical usage:

    python run_batch_rq1.py --dry-run
    python run_batch_rq1.py --flavor gpt --ids 1.1 1.2   # one or a few US
    python run_batch_rq1.py --flavor gpt --range 1.1-1.10
    python run_batch_rq1.py --workers 3                  # resume all 60 US
    python run_batch_rq1.py --rebuild-excel              # no LLM calls
"""

from __future__ import annotations

import argparse
import json
import logging
import os
import re
import shutil
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Callable, Iterable, Optional, Sequence

import openpyxl


HERE = Path(__file__).resolve().parent
DEFAULT_DATASET_DIR = HERE / "datasets"
DEFAULT_EVALUATOR = HERE / "rq_evaluator.py"

FLAVORS = ("kimi", "gpt", "claude")
DEFAULT_FLAVOR = "kimi"

# Where each flavor keeps its evaluation outputs. --excel / --result-dir /
# --log-dir override the individual entries.
FLAVOR_OUTPUTS: dict[str, dict[str, Path]] = {
    "kimi": {
        "excel": (
            HERE / "datasets_kimi" / "kimi_results"
            / "Evaluation_results_kimi.xlsx"
        ),
        "result_dir": HERE / "results_kimi",
        "log_dir": HERE / "logs" / "batch_kimi",
    },
    "gpt": {
        "excel": (
            HERE / "datasets_gpt" / "gpt_results"
            / "Evaluation_results_gpt.xlsx"
        ),
        "result_dir": HERE / "results_gpt",
        "log_dir": HERE / "logs" / "batch_gpt",
    },
    "claude": {
        "excel": (
            HERE / "datasets_claude" / "claude_results"
            / "Evaluation_results_claude.xlsx"
        ),
        "result_dir": HERE / "results_claude",
        "log_dir": HERE / "logs" / "batch_claude",
    },
}

# Historical kimi defaults, kept for callers that import them.
DEFAULT_EXCEL_PATH = FLAVOR_OUTPUTS[DEFAULT_FLAVOR]["excel"]
DEFAULT_RESULT_DIR = FLAVOR_OUTPUTS[DEFAULT_FLAVOR]["result_dir"]
DEFAULT_LOG_DIR = FLAVOR_OUTPUTS[DEFAULT_FLAVOR]["log_dir"]

METHODS = ("proposed", "autouat", "llmdirect")
DOCUMENT_RE = re.compile(r"^input_document_(.+)\.txt$")
ID_RANGE_RE = re.compile(
    r"^(?P<section>[^.]+)\.(?P<start>\d+)-"
    r"(?P<end_section>[^.]+)\.(?P<end>\d+)$"
)

REQUIRED_METRIC_KEYS = {
    "num_reference_tests",
    "num_generated_tests",
    "RTC",
    "FR",
    "FF",
    "RUR",
    "num_supported_unmapped_tests",
}


class BatchError(RuntimeError):
    """Raised for configuration or data-layout errors."""


def story_sort_key(story_id: str):
    parts = re.split(r"[._-]", story_id)
    return [
        (0, int(part)) if part.isdigit() else (1, part)
        for part in parts
    ]


@dataclass(frozen=True)
class OutputPaths:
    """Resolved output locations for one run."""

    flavor: str
    excel: Path
    result_dir: Path
    log_dir: Path


def resolve_flavor_paths(
    flavor: str = DEFAULT_FLAVOR,
    excel: Optional[Path] = None,
    result_dir: Optional[Path] = None,
    log_dir: Optional[Path] = None,
) -> OutputPaths:
    """Combine a flavor preset with explicitly given output paths."""
    name = str(flavor or DEFAULT_FLAVOR).strip().lower()
    if name not in FLAVOR_OUTPUTS:
        raise BatchError(
            f"unknown flavor: {flavor!r}; expected one of "
            f"{', '.join(FLAVORS)}"
        )
    preset = FLAVOR_OUTPUTS[name]
    return OutputPaths(
        flavor=name,
        excel=Path(excel) if excel is not None else preset["excel"],
        result_dir=(
            Path(result_dir) if result_dir is not None else preset["result_dir"]
        ),
        log_dir=Path(log_dir) if log_dir is not None else preset["log_dir"],
    )


def expand_id_range(spec: str) -> list[str]:
    """Expand a range such as "1.1-1.10" into the story IDs it covers."""
    text = str(spec).strip()
    if not text:
        raise BatchError("empty --range value")

    match = ID_RANGE_RE.match(text)
    if match is None:
        raise BatchError(
            f"invalid --range value {spec!r}: expected "
            "'<section>.<first>-<section>.<last>', e.g. --range 1.1-1.10"
        )

    section = match.group("section")
    end_section = match.group("end_section")
    if section != end_section:
        raise BatchError(
            f"invalid --range value {spec!r}: both ends must use the same "
            f"section ({section!r} != {end_section!r}), e.g. --range 1.1-1.10"
        )

    start = int(match.group("start"))
    end = int(match.group("end"))
    if end < start:
        raise BatchError(
            f"invalid --range value {spec!r}: last story "
            f"({end}) is before the first ({start})"
        )
    return [f"{section}.{index}" for index in range(start, end + 1)]


def combine_story_ids(
    ids: Optional[Iterable[str]] = None,
    id_ranges: Optional[Iterable[str]] = None,
) -> Optional[list[str]]:
    """Merge literal --ids and --range values, keeping order and uniqueness.

    Returns None when nothing was given, which means "every story ID found in
    the dataset directory".
    """
    expanded: list[str] = []
    for spec in id_ranges or []:
        expanded.extend(expand_id_range(spec))

    if ids is None and not expanded:
        return None

    combined: list[str] = []
    seen: set[str] = set()
    for item in list(ids or []) + expanded:
        text = str(item).strip()
        if text and text not in seen:
            seen.add(text)
            combined.append(text)
    return combined


def _null_logger() -> logging.Logger:
    logger = logging.getLogger("run_batch_rq1.null")
    logger.setLevel(logging.CRITICAL + 1)
    logger.propagate = False
    if not logger.handlers:
        logger.addHandler(logging.NullHandler())
    return logger


def configure_logger(
    log_dir: Optional[Path],
    log_name: Optional[str] = None,
) -> tuple[logging.Logger, Optional[Path]]:
    logger = logging.getLogger("run_batch_rq1")
    logger.setLevel(logging.INFO)
    logger.propagate = False
    logger.handlers.clear()

    formatter = logging.Formatter(
        "%(asctime)s %(levelname)s %(message)s"
    )
    stream_handler = logging.StreamHandler(sys.stdout)
    stream_handler.setFormatter(formatter)
    logger.addHandler(stream_handler)

    log_path: Optional[Path] = None
    if log_dir is not None:
        log_dir = Path(log_dir)
        log_dir.mkdir(parents=True, exist_ok=True)
        stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        log_path = log_dir / (log_name or f"batch_run_{stamp}.log")
        file_handler = logging.FileHandler(log_path, encoding="utf-8")
        file_handler.setFormatter(formatter)
        logger.addHandler(file_handler)

    return logger, log_path


@dataclass(frozen=True)
class Task:
    story_id: str
    method: str
    input_path: Path
    output_path: Path
    log_path: Path


@dataclass
class TaskOutcome:
    task: Task
    status: str
    metrics: Optional[dict] = None
    error: Optional[str] = None


@dataclass
class BatchSummary:
    total: int = 0
    planned: int = 0
    succeeded: int = 0
    skipped: int = 0
    failed: int = 0
    outcomes: list[TaskOutcome] = field(default_factory=list)
    excel_saved: bool = True
    dry_run: bool = False


def discover_documents(dataset_dir: Path) -> dict[str, Path]:
    dataset_dir = Path(dataset_dir)
    if not dataset_dir.exists():
        raise BatchError(f"dataset directory does not exist: {dataset_dir}")

    documents: dict[str, Path] = {}
    for path in dataset_dir.iterdir():
        if not path.is_file():
            continue
        match = DOCUMENT_RE.match(path.name)
        if match:
            documents[match.group(1)] = path.resolve()
    return dict(
        sorted(documents.items(), key=lambda item: story_sort_key(item[0]))
    )


def build_tasks(
    dataset_dir: Path,
    result_dir: Path,
    log_dir: Path,
    ids: Optional[Iterable[str]] = None,
    methods: Sequence[str] = METHODS,
) -> tuple[list[Task], dict[str, Path]]:
    dataset_dir = Path(dataset_dir)
    result_dir = Path(result_dir)
    log_dir = Path(log_dir)

    bad_methods = [method for method in methods if method not in METHODS]
    if bad_methods:
        raise BatchError(
            f"unknown method(s): {', '.join(bad_methods)}; "
            f"expected one of {', '.join(METHODS)}"
        )

    documents = discover_documents(dataset_dir)
    if ids is None:
        selected = list(documents)
    else:
        selected = [str(item).strip() for item in ids if str(item).strip()]
        missing = [story_id for story_id in selected if story_id not in documents]
        if missing:
            raise BatchError(
                "no input_document file found for ID(s): "
                + ", ".join(missing)
            )

    tasks: list[Task] = []
    for story_id in selected:
        for method in methods:
            tasks.append(
                Task(
                    story_id=story_id,
                    method=method,
                    input_path=documents[story_id],
                    output_path=result_dir / f"US{story_id}_{method}.json",
                    log_path=log_dir / f"US{story_id}_{method}.log",
                )
            )
    return tasks, documents


def read_metrics(path: Path, method: Optional[str] = None) -> Optional[dict]:
    path = Path(path)
    if not path.exists():
        return None
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None
    if not isinstance(data, dict):
        return None

    metrics = data.get("metrics")
    if not isinstance(metrics, dict) and method:
        by_method = data.get("by_method")
        if isinstance(by_method, dict):
            metrics = by_method.get(method)
    if not isinstance(metrics, dict):
        return None
    if not REQUIRED_METRIC_KEYS.issubset(metrics.keys()):
        return None
    return metrics


def _archive_existing_output(path: Path, logger: logging.Logger) -> None:
    if not path.exists():
        return
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    backup = path.with_name(path.name + f".bak_{stamp}")
    counter = 2
    while backup.exists():
        backup = path.with_name(path.name + f".bak_{stamp}_{counter}")
        counter += 1
    shutil.move(str(path), str(backup))
    logger.info("archived stale result: %s -> %s", path.name, backup.name)


def run_task(
    task: Task,
    runner: Callable[[Task], None],
    retries: int = 1,
    retry_delay: float = 5.0,
    force: bool = False,
    logger: Optional[logging.Logger] = None,
) -> TaskOutcome:
    logger = logger or _null_logger()
    cached = read_metrics(task.output_path, task.method)
    if cached is not None and not force:
        logger.info("[skip] US%s %s", task.story_id, task.method)
        return TaskOutcome(task=task, status="skipped", metrics=cached)

    if task.output_path.exists():
        _archive_existing_output(task.output_path, logger)

    attempts = max(int(retries), 0) + 1
    last_error = "unknown error"
    for attempt in range(1, attempts + 1):
        try:
            runner(task)
            metrics = read_metrics(task.output_path, task.method)
            if metrics is None:
                raise BatchError(
                    f"result JSON is missing or invalid: {task.output_path}"
                )
            logger.info("[ok] US%s %s", task.story_id, task.method)
            return TaskOutcome(task=task, status="succeeded", metrics=metrics)
        except Exception as exc:  # noqa: BLE001 - keep the batch alive
            last_error = f"{type(exc).__name__}: {exc}"
            logger.warning(
                "[fail %s/%s] US%s %s: %s",
                attempt,
                attempts,
                task.story_id,
                task.method,
                last_error,
            )
            if attempt < attempts:
                time.sleep(max(float(retry_delay), 0.0))

    return TaskOutcome(task=task, status="failed", error=last_error)


def make_subprocess_runner(
    evaluator_path: Path = DEFAULT_EVALUATOR,
    model_type: str = "gemini-3.8-flash",
    timeout: int = 1800,
    python_exe: Optional[str] = None,
    cwd: Optional[Path] = None,
) -> Callable[[Task], None]:
    evaluator_path = Path(evaluator_path).resolve()
    if not evaluator_path.exists():
        raise BatchError(f"rq_evaluator.py does not exist: {evaluator_path}")
    python_exe = python_exe or sys.executable
    cwd = Path(cwd).resolve() if cwd else evaluator_path.parent

    def runner(task: Task) -> None:
        task.output_path.parent.mkdir(parents=True, exist_ok=True)
        task.log_path.parent.mkdir(parents=True, exist_ok=True)
        command = [
            python_exe,
            str(evaluator_path),
            "--input",
            str(task.input_path),
            "--method",
            task.method,
            "--output",
            str(task.output_path),
            "--model-type",
            model_type,
            "--no-log",
        ]
        environment = os.environ.copy()
        environment["PYTHONIOENCODING"] = "utf-8"
        environment["PYTHONUTF8"] = "1"

        with task.log_path.open("wb") as log_handle:
            header = f"COMMAND: {subprocess.list2cmdline(command)}\n\n"
            log_handle.write(header.encode("utf-8"))
            log_handle.flush()
            process = subprocess.run(
                command,
                cwd=str(cwd),
                stdout=log_handle,
                stderr=subprocess.STDOUT,
                timeout=max(int(timeout), 1),
                env=environment,
            )
        if process.returncode != 0:
            raise BatchError(
                f"rq_evaluator exited with code {process.returncode}; "
                f"see {task.log_path}"
            )

    return runner


class ResultWorkbook:
    """Thin wrapper around the existing Evaluation_results_<flavor>.xlsx."""

    SHEET_NAME = "kimi_RQ1"
    FIRST_DATA_ROW = 5
    LAST_DATA_ROW = 64
    US_COLUMN = 2
    RTC_COUNT_COLUMN = 3

    METHOD_COLUMNS = {
        "proposed": {
            "num_generated_tests": 4,
            "RTC": 5,
            "FR": 6,
            "FF": 7,
            "num_supported_unmapped_tests": 8,
            "RUR": 9,
        },
        "autouat": {
            "num_generated_tests": 10,
            "RTC": 11,
            "FR": 12,
            "FF": 13,
            "num_supported_unmapped_tests": 14,
            "RUR": 15,
        },
        "llmdirect": {
            "num_generated_tests": 16,
            "RTC": 17,
            "FR": 18,
            "FF": 19,
            "num_supported_unmapped_tests": 20,
            "RUR": 21,
        },
    }

    def __init__(self, path: Path):
        self.path = Path(path)
        if not self.path.exists():
            raise BatchError(
                f"result workbook does not exist: {self.path}; create it first "
                "(copy a template with the same layout) or pass --excel"
            )
        with self.path.open("rb") as handle:
            self.workbook = openpyxl.load_workbook(handle, data_only=False)
        if self.SHEET_NAME in self.workbook.sheetnames:
            self.sheet = self.workbook[self.SHEET_NAME]
        else:
            self.sheet = self.workbook.active

        self.rows: dict[str, int] = {}
        for row in range(self.FIRST_DATA_ROW, self.LAST_DATA_ROW + 1):
            label = self.sheet.cell(row=row, column=self.US_COLUMN).value
            if label is None or not str(label).strip():
                continue
            self.rows[str(label).strip()] = row
        self.dirty = False

    def validate_ids(self, story_ids: Iterable[str]) -> None:
        missing = [
            story_id
            for story_id in story_ids
            if f"US{story_id}" not in self.rows
        ]
        if missing:
            raise BatchError(
                "workbook has no row for ID(s): " + ", ".join(missing)
            )

    def write_metrics(self, story_id: str, method: str, metrics: dict) -> int:
        if method not in self.METHOD_COLUMNS:
            raise BatchError(f"unknown method for Excel: {method}")
        label = f"US{story_id}"
        row = self.rows.get(label)
        if row is None:
            raise BatchError(f"workbook has no row for {label}")

        for key, column in self.METHOD_COLUMNS[method].items():
            if key not in metrics:
                raise BatchError(f"{label} {method}: missing metric {key}")
            self.sheet.cell(row=row, column=column, value=metrics[key])

        if "num_reference_tests" not in metrics:
            raise BatchError(f"{label} {method}: missing num_reference_tests")
        self.sheet.cell(
            row=row,
            column=self.RTC_COUNT_COLUMN,
            value=metrics["num_reference_tests"],
        )
        self.dirty = True
        return row

    def save(self) -> None:
        self.workbook.save(self.path)
        self.dirty = False

    def close(self) -> None:
        self.workbook.close()


def _execute_tasks(
    tasks: Sequence[Task],
    runner: Callable[[Task], None],
    workers: int,
    retries: int,
    retry_delay: float,
    force: bool,
    logger: logging.Logger,
):
    if workers <= 1:
        for task in tasks:
            yield run_task(
                task,
                runner=runner,
                retries=retries,
                retry_delay=retry_delay,
                force=force,
                logger=logger,
            )
        return

    with ThreadPoolExecutor(max_workers=workers) as executor:
        futures = {
            executor.submit(
                run_task,
                task,
                runner,
                retries,
                retry_delay,
                force,
                logger,
            ): task
            for task in tasks
        }
        for future in as_completed(futures):
            task = futures[future]
            try:
                yield future.result()
            except Exception as exc:  # noqa: BLE001
                yield TaskOutcome(
                    task=task,
                    status="failed",
                    error=f"{type(exc).__name__}: {exc}",
                )


def run_batch(
    dataset_dir: Path = DEFAULT_DATASET_DIR,
    excel_path: Path = DEFAULT_EXCEL_PATH,
    result_dir: Path = DEFAULT_RESULT_DIR,
    log_dir: Path = DEFAULT_LOG_DIR,
    ids: Optional[Iterable[str]] = None,
    id_ranges: Optional[Iterable[str]] = None,
    methods: Sequence[str] = METHODS,
    runner: Optional[Callable[[Task], None]] = None,
    workers: int = 1,
    retries: int = 1,
    retry_delay: float = 5.0,
    force: bool = False,
    dry_run: bool = False,
    rebuild_excel: bool = False,
    logger: Optional[logging.Logger] = None,
    model_type: str = "gemini-3.8-flash",
    timeout: int = 1800,
    evaluator_path: Path = DEFAULT_EVALUATOR,
    python_exe: Optional[str] = None,
) -> BatchSummary:
    logger = logger or _null_logger()
    requested_ids = combine_story_ids(ids, id_ranges)
    tasks, _ = build_tasks(
        dataset_dir=dataset_dir,
        result_dir=result_dir,
        log_dir=log_dir,
        ids=requested_ids,
        methods=methods,
    )
    summary = BatchSummary(total=len(tasks), dry_run=dry_run)

    if dry_run:
        for task in tasks:
            cached = read_metrics(task.output_path, task.method)
            if cached is not None and not force:
                summary.skipped += 1
                logger.info(
                    "[dry-run][skip] US%s %s -> %s",
                    task.story_id,
                    task.method,
                    task.output_path.name,
                )
            else:
                summary.planned += 1
                logger.info(
                    "[dry-run][run]  US%s %s -> %s",
                    task.story_id,
                    task.method,
                    task.output_path.name,
                )
        return summary

    if rebuild_excel:
        effective_runner = None
    else:
        effective_runner = runner or make_subprocess_runner(
            evaluator_path=evaluator_path,
            model_type=model_type,
            timeout=timeout,
            python_exe=python_exe,
        )

    selected_ids = list(dict.fromkeys(task.story_id for task in tasks))
    workbook = ResultWorkbook(excel_path)
    workbook.validate_ids(selected_ids)

    rtc_seen: dict[str, int] = {}
    try:
        if rebuild_excel:
            outcomes: Iterable[TaskOutcome] = []
            rebuilt: list[TaskOutcome] = []
            for task in tasks:
                metrics = read_metrics(task.output_path, task.method)
                if metrics is None:
                    rebuilt.append(
                        TaskOutcome(
                            task=task,
                            status="failed",
                            error=f"missing result: {task.output_path}",
                        )
                    )
                else:
                    rebuilt.append(
                        TaskOutcome(
                            task=task,
                            status="skipped",
                            metrics=metrics,
                        )
                    )
            outcomes = rebuilt
        else:
            outcomes = _execute_tasks(
                tasks,
                runner=effective_runner,
                workers=max(int(workers), 1),
                retries=max(int(retries), 0),
                retry_delay=retry_delay,
                force=force,
                logger=logger,
            )

        for outcome in outcomes:
            summary.outcomes.append(outcome)
            if outcome.status == "succeeded":
                summary.succeeded += 1
            elif outcome.status == "skipped":
                summary.skipped += 1
            else:
                summary.failed += 1

            if outcome.metrics is None:
                continue

            story_id = outcome.task.story_id
            rtc_count = outcome.metrics.get("num_reference_tests")
            if rtc_count is not None:
                previous = rtc_seen.get(story_id)
                if previous is not None and previous != rtc_count:
                    logger.warning(
                        "US%s has inconsistent #RTC values: %s vs %s",
                        story_id,
                        previous,
                        rtc_count,
                    )
                rtc_seen[story_id] = rtc_count

            try:
                workbook.write_metrics(
                    story_id,
                    outcome.task.method,
                    outcome.metrics,
                )
                workbook.save()
            except Exception as exc:  # noqa: BLE001
                summary.excel_saved = False
                logger.error(
                    "failed to write Excel row for US%s %s: %s",
                    story_id,
                    outcome.task.method,
                    exc,
                )
    finally:
        workbook.close()

    logger.info(
        "batch summary: total=%s succeeded=%s skipped=%s failed=%s",
        summary.total,
        summary.succeeded,
        summary.skipped,
        summary.failed,
    )
    return summary


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = argparse.ArgumentParser(
        description=(
            "Batch-run rq_evaluator.py over evaluation_v4/datasets and fill "
            "the --flavor workbook (kimi / gpt / claude)."
        )
    )
    parser.add_argument(
        "--dataset-dir",
        type=Path,
        default=DEFAULT_DATASET_DIR,
        help=(
            "directory containing input_document_*.txt "
            "(default: evaluation_v4/datasets; independent of --flavor)"
        ),
    )
    parser.add_argument(
        "--flavor",
        choices=list(FLAVORS),
        default=DEFAULT_FLAVOR,
        help=(
            "output preset: kimi (default) -> Evaluation_results_kimi.xlsx "
            "+ results_kimi + logs/batch_kimi; gpt -> ..._gpt.xlsx + "
            "results_gpt + logs/batch_gpt; claude -> ..._claude.xlsx + "
            "results_claude + logs/batch_claude"
        ),
    )
    parser.add_argument(
        "--excel",
        type=Path,
        default=None,
        help="Evaluation_results_<flavor>.xlsx path (default: from --flavor)",
    )
    parser.add_argument(
        "--result-dir",
        type=Path,
        default=None,
        help="directory for per-run result JSON files (default: from --flavor)",
    )
    parser.add_argument(
        "--log-dir",
        type=Path,
        default=None,
        help="directory for batch and per-run log files (default: from --flavor)",
    )
    parser.add_argument(
        "--evaluator",
        type=Path,
        default=DEFAULT_EVALUATOR,
        help="path to rq_evaluator.py (default: evaluation_v4/rq_evaluator.py)",
    )
    parser.add_argument(
        "--ids",
        nargs="*",
        default=None,
        help="optional story IDs, e.g. --ids 1.1 1.2",
    )
    parser.add_argument(
        "--range",
        dest="id_ranges",
        nargs="+",
        default=None,
        metavar="A.1-A.10",
        help=(
            "story ID ranges expanded in order, e.g. --range 1.1-1.10 or "
            "--range 1.1-1.10 2.1-2.10; combines with --ids"
        ),
    )
    parser.add_argument(
        "--methods",
        nargs="*",
        default=list(METHODS),
        help="methods to evaluate (default: proposed autouat llmdirect)",
    )
    parser.add_argument(
        "--workers",
        type=int,
        default=1,
        help="number of parallel rq_evaluator subprocesses (default: 1)",
    )
    parser.add_argument(
        "--retries",
        type=int,
        default=1,
        help="retries after the first attempt (default: 1)",
    )
    parser.add_argument(
        "--retry-delay",
        type=float,
        default=5.0,
        help="seconds between retries (default: 5)",
    )
    parser.add_argument(
        "--timeout",
        type=int,
        default=1800,
        help="timeout per rq_evaluator subprocess in seconds (default: 1800)",
    )
    parser.add_argument(
        "--model-type",
        default="gemini-3.8-flash",
        help="evaluation model type passed to rq_evaluator.py",
    )
    parser.add_argument(
        "--force",
        action="store_true",
        help="rerun even if a valid result JSON already exists",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="show what would run without writing logs/results/Excel",
    )
    parser.add_argument(
        "--rebuild-excel",
        action="store_true",
        help="fill Excel from existing result JSON files without LLM calls",
    )
    args = parser.parse_args(argv)

    paths = resolve_flavor_paths(
        args.flavor,
        excel=args.excel,
        result_dir=args.result_dir,
        log_dir=args.log_dir,
    )

    if args.dry_run:
        logger, log_path = configure_logger(None)
    else:
        logger, log_path = configure_logger(paths.log_dir)
        if log_path is not None:
            logger.info("batch log: %s", log_path)
    logger.info(
        "flavor: %s -> excel=%s | result-dir=%s | log-dir=%s",
        paths.flavor,
        paths.excel,
        paths.result_dir,
        paths.log_dir,
    )

    try:
        summary = run_batch(
            dataset_dir=args.dataset_dir,
            excel_path=paths.excel,
            result_dir=paths.result_dir,
            log_dir=paths.log_dir,
            ids=args.ids,
            id_ranges=args.id_ranges,
            methods=args.methods,
            workers=args.workers,
            retries=args.retries,
            retry_delay=args.retry_delay,
            force=args.force,
            dry_run=args.dry_run,
            rebuild_excel=args.rebuild_excel,
            logger=logger,
            model_type=args.model_type,
            timeout=args.timeout,
            evaluator_path=args.evaluator,
        )
    except BatchError as exc:
        logger.error("%s", exc)
        return 2

    if summary.dry_run:
        logger.info(
            "dry-run: total=%s planned=%s skipped=%s",
            summary.total,
            summary.planned,
            summary.skipped,
        )
        return 0

    if not summary.excel_saved:
        logger.error(
            "Excel was not fully saved. Close the workbook and run "
            "--rebuild-excel to rebuild it from result JSON files."
        )
    if summary.failed:
        logger.error("%s task(s) failed.", summary.failed)
        return 1
    if not summary.excel_saved:
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
