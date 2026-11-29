# -*- coding: utf-8 -*-
"""按 Input_dataset.txt 的编号批量运行某个方法：逐条把 user story 喂给方法，
每个编号产出自己的 log，并把结果（含 ID 列）追加到对应的 jsonl 与 xlsx。

用法（在 V4 根目录执行）:
    python run_batch.py --method autouat --ids 2.1-2.10
    python run_batch.py --method ours --ids 1.1 3.5-3.7
    python run_batch.py --method llmdirect --ids 2.1-2.10 --skip-done
    python run_batch.py --method autouat --ids 2.1-2.3 --dry-run     # 不调 API 预演

说明:
  * us/ac 直接来自数据集，只覆盖本进程内存，**不会写 config.py**；
  * 三个方法可以各起一个进程并行跑（各写自己的 log / jsonl / xlsx，无共享文件）；
  * 编号范围按数值排序展开（2.1 → 2.2 → … → 2.10）；
  * 某条失败时跳过该条（不写 Excel/jsonl）继续跑后面的，结束时汇总失败列表。
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sys
import time
from datetime import datetime

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import excel_writer
import method_runner


def expand_ids(specs: list, order: list) -> list:
    """把 ['2.1-2.10', '1.1'] 展开成有序编号列表；范围按数据集顺序切分。"""
    tokens = []
    for spec in specs:
        tokens.extend(t for t in re.split(r"[,\s]+", spec.strip()) if t)

    expanded = []
    for token in tokens:
        if "-" in token:
            start, end = (part.strip() for part in token.split("-", 1))
            if start not in order or end not in order:
                raise SystemExit(
                    f"[run_batch] 范围 {token} 里的编号不在数据集中；可用编号：{', '.join(order)}"
                )
            i, j = order.index(start), order.index(end)
            if i > j:
                i, j = j, i
            expanded.extend(order[i:j + 1])
        else:
            if token not in order:
                raise SystemExit(
                    f"[run_batch] 编号 {token} 不在数据集中；可用编号：{', '.join(order)}"
                )
            expanded.append(token)

    seen, result = set(), []
    for story_id in expanded:
        if story_id not in seen:
            seen.add(story_id)
            result.append(story_id)
    return result


def done_story_texts(record_path: str) -> set:
    """已经跑过的 user story 文本（用于 --skip-done）。"""
    done = set()
    if not os.path.exists(record_path):
        return done
    with open(record_path, encoding="utf-8") as handle:
        for line in handle:
            line = line.strip()
            if not line:
                continue
            try:
                done.add((json.loads(line).get("user_story") or "").strip())
            except json.JSONDecodeError:
                continue
    return done


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="按 Input_dataset.txt 的编号批量运行某个方法。"
    )
    parser.add_argument("--method", required=True, choices=list(method_runner.METHODS))
    parser.add_argument(
        "--ids", nargs="+", required=True, help='编号或范围，如 "2.1-2.10" 或 "1.1 3.5-3.7"'
    )
    parser.add_argument(
        "--dataset", default=excel_writer.DEFAULT_DATASET_PATH, help="数据集文件"
    )
    parser.add_argument("--repeat", type=int, default=1, help="每个编号重复运行次数（默认 1）")
    parser.add_argument("--log-dir", default="", help="log/jsonl/xlsx 输出目录（默认 V4/logs）")
    parser.add_argument("--excel-dir", default="", help="xlsx 输出目录（默认与 log 同目录）")
    parser.add_argument("--tag", default="", help="文件名后缀，如 --tag kimi")
    parser.add_argument("--dry-run", action="store_true", help="不调 LLM，用假数据预演")
    parser.add_argument("--skip-done", action="store_true", help="跳过 jsonl 里已经跑过的 user story")
    parser.add_argument("--no-excel", action="store_true", help="只写 log 与 jsonl，不写 xlsx")
    parser.add_argument(
        "--delay",
        type=float,
        default=3.0,
        help="每条 story 写完 log/jsonl/excel 之后等待的秒数，默认 3（--delay 0 关闭）",
    )
    return parser


def main() -> int:
    args = build_parser().parse_args()
    stories = excel_writer.parse_dataset(args.dataset)
    by_id = {story_id: (us_text, ac_text) for story_id, us_text, ac_text in stories}
    order = [story_id for story_id, _us, _ac in stories]
    target_ids = expand_ids(args.ids, order)

    log_dir = os.path.abspath(args.log_dir) if args.log_dir else os.path.join(
        method_runner.ROOT, "logs"
    )
    os.makedirs(log_dir, exist_ok=True)
    record_path = method_runner.record_path_for(log_dir, args.method, args.tag)
    excel_dir = os.path.abspath(args.excel_dir) if args.excel_dir else log_dir
    model = excel_writer.detect_model(args.method, method_runner.ROOT)

    # 批处理自己的日志（记录进度、等待、汇总；每条 story 另有独立 log）
    timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    tag_part = f"_{args.tag}" if args.tag else ""
    batch_log_path = os.path.join(
        log_dir, f"run_batch_{args.method}{tag_part}_{timestamp}.log"
    )
    batch_log = open(batch_log_path, "w", encoding="utf-8")
    outer_out, outer_err = sys.stdout, sys.stderr
    sys.stdout = method_runner.Tee([outer_out, batch_log])
    sys.stderr = method_runner.Tee([outer_err, batch_log])

    already = done_story_texts(record_path) if args.skip_done else set()
    todo, skipped = [], []
    for story_id in target_ids:
        us_text = by_id[story_id][0].strip()
        (skipped if us_text in already else todo).append(story_id)

    print("=" * 72)
    print(f"[run_batch] 方法: {args.method} ({method_runner.METHODS[args.method]['title']})")
    print(f"[run_batch] Model: {model}")
    print(f"[run_batch] 数据集: {args.dataset}")
    print(f"[run_batch] 编号: {', '.join(target_ids)}  共 {len(target_ids)} 条")
    if skipped:
        print(f"[run_batch] --skip-done 跳过（已跑过）: {', '.join(skipped)}")
    print(f"[run_batch] 待运行: {len(todo)} 条 | 每条重复 {args.repeat} 次 | dry_run: {args.dry_run}")
    print(f"[run_batch] 条间隔等待: {args.delay:g}s（含重复之间的间隔；最后一条不等）")
    print(f"[run_batch] 记录文件: {record_path}")
    print(f"[run_batch] Excel: {'(未启用)' if args.no_excel else excel_writer.excel_path_for(args.method, excel_dir, args.tag)}")
    print(f"[run_batch] 批处理日志: {batch_log_path}")
    print("=" * 72)

    if not todo:
        print("[run_batch] 没有需要运行的编号。")
        sys.stdout, sys.stderr = outer_out, outer_err
        batch_log.close()
        print(f"[run_batch] 批处理日志已保存: {batch_log_path}")
        return 0

    run_argv = ["--repeat", str(args.repeat), "--delay", str(args.delay)]
    if args.log_dir:
        run_argv += ["--log-dir", args.log_dir]
    if args.excel_dir:
        run_argv += ["--excel-dir", args.excel_dir]
    if args.tag:
        run_argv += ["--tag", args.tag]
    if args.dry_run:
        run_argv.append("--dry-run")
    if args.no_excel:
        run_argv.append("--no-excel")

    started = time.time()
    ok_ids, failed_ids = [], []
    incomplete_ids = []
    run_time_total = 0.0
    for index, story_id in enumerate(todo, 1):
        us_text, ac_text = by_id[story_id]
        print("\n" + "#" * 72)
        print(f"[run_batch] [{index}/{len(todo)}] 开始 {story_id} | 已用时 {format_duration(time.time() - started)}")
        print("#" * 72)
        story_started = time.time()
        code = method_runner.run_method(
            args.method, run_argv, us_text=us_text, ac_text=ac_text, story_id=story_id
        )
        elapsed = time.time() - story_started
        run_time_total += elapsed
        if code == 0:
            ok_ids.append(story_id)
            print(f"[run_batch] [{index}/{len(todo)}] {story_id} 成功，用时 {format_duration(elapsed)}")
            record = excel_writer.read_last_record(record_path)
            metrics = (record or {}).get("metrics") or {}
            if metrics.get("paths_failed"):
                incomplete_ids.append(
                    (story_id, metrics.get("paths_failed"), metrics.get("paths_total"))
                )
                print(
                    f"[run_batch]   ⚠️ 路径不完整: {metrics.get('paths_failed')}/"
                    f"{metrics.get('paths_total')} 条路径未产出用例（接口重试耗尽）"
                    " -> 结果不可信，建议重跑该 US"
                )
        else:
            failed_ids.append(story_id)
            print(f"[run_batch] [{index}/{len(todo)}] {story_id} 失败，用时 {format_duration(elapsed)}")
        remaining = len(todo) - index
        if remaining:
            avg_run = run_time_total / index
            # 当前 story 之后的每条 story 前面都会有一次等待，所以剩余等待 = delay * remaining
            eta = avg_run * remaining + args.delay * remaining
            print(
                f"[run_batch] 已完成 {index}/{len(todo)}，"
                f"预计剩余约 {format_duration(eta)}（含等待）"
            )
            if args.delay > 0:
                print(
                    f"[run_batch] 已写入 log/jsonl/excel，等待 {args.delay:g}s "
                    f"后继续 {todo[index]} …"
                )
                time.sleep(args.delay)

    total = time.time() - started
    print("\n" + "=" * 72)
    print("[run_batch] 汇总")
    print(f"  成功 {len(ok_ids)}/{len(todo)} 条" + (f": {', '.join(ok_ids)}" if ok_ids else ""))
    if failed_ids:
        print(f"  失败 {len(failed_ids)} 条: {', '.join(failed_ids)}")
    if incomplete_ids:
        print(
            f"  路径不完整（有些路径未产出用例，结果不可信，建议重跑）{len(incomplete_ids)} 条: "
            + ", ".join(f"{s}(丢{p}/{t})" for s, p, t in incomplete_ids)
        )
    if skipped:
        print(f"  跳过 {len(skipped)} 条: {', '.join(skipped)}")
    waits = max(len(todo) - 1, 0) + len(todo) * max(args.repeat - 1, 0)
    print(
        f"  总耗时: {format_duration(total)}"
        + (f"（其中等待约 {format_duration(waits * args.delay)}）" if waits and args.delay else "")
    )
    print(f"  记录文件: {record_path}")
    if not args.no_excel:
        print(f"  Excel: {excel_writer.excel_path_for(args.method, excel_dir, args.tag)}")
    print(f"  批处理日志: {batch_log_path}")
    print("=" * 72)

    sys.stdout, sys.stderr = outer_out, outer_err
    batch_log.close()
    print(f"[run_batch] 批处理日志已保存: {batch_log_path}")
    return 1 if failed_ids else 0


def format_duration(seconds: float) -> str:
    seconds = int(round(seconds))
    if seconds < 60:
        return f"{seconds}s"
    minutes, sec = divmod(seconds, 60)
    if minutes < 60:
        return f"{minutes}m{sec:02d}s"
    hours, minutes = divmod(minutes, 60)
    return f"{hours}h{minutes:02d}m"


if __name__ == "__main__":
    sys.exit(main())
