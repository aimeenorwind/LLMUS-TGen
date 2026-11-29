# -*- coding: utf-8 -*-
"""RQ1 评估入口：自动处理输入格式并执行 RTC / FR / FF / RUR 计算。

支持两种输入模式：

模式 A（JSON 请求，一次评估一种方法）：
    python rq_evaluator.py --input request.json [--output result.json]
    request.json 顶层字段:
        "userstory"             (别名 user_story / us)
        "acceptance_criteria"   (别名 ac; 字符串或数组)
        "reference_test_cases"  (人工参考测试用例列表)
        "generated_test_cases"  (某一种方法的生成结果列表)

模式 B（原始文档，自动识别所有方法 / 或用 --method 指定一种）：
    python rq_evaluator.py --input document.txt [--method proposed|autouat|llmdirect]

--method 在模式 A（JSON 请求）中也可以使用：只作为方法名标签与日志文件名
标识，不改变评估内容。
    document.txt 形如论文里粘贴的原始内容，由多个二级标题组成:
        ## User story
        us = "..." / ac = "...（多行文本）"
        ## 人工编写的human-authored reference test case   (JSON 数组)
        ## Generated Test cases by our proposed approach  (相邻 JSON 对象)
        ## Generated Test cases by AutoUAT                (Gherkin 文本)
        ## Generated Test cases by LLMDirect              (JSON 数组)
    格式解析细节见 input_parser.py；程序自动把每种方法的结果规范化后
    逐方法调用 LLM 评估并计算指标。

日志：
    每次运行默认把终端输出同时写入
    evaluation_v3/logs/rq_evaluator_<方法名>_<时间戳>.log
    （方法名 = proposed / autouat / llmdirect / single / all；
    可用 --log-dir 指定目录，用 --no-log 关闭）。
"""

import argparse
import json
import os
import sys
from datetime import datetime

# Make ../token_utils.py importable when this file is run directly
# (same pattern as src/evaluation/eval_main_autouat.py).
_SRC_DIR = os.path.abspath(
    os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
)
if _SRC_DIR not in sys.path:
    sys.path.insert(0, _SRC_DIR)

from input_parser import parse_raw_document  # noqa: E402
from llm_evaluator import RQ1LLMEvaluator  # noqa: E402
from rq1_metrics import calculate_rq1_metrics  # noqa: E402

_REQUEST_ALIASES = ("userstory", "user_story", "us")


class Tee:
    """同时输出到多个文件（终端 + 日志文件），每次写入后立即 flush。"""

    def __init__(self, *files):
        self.files = files

    def write(self, obj):
        for f in self.files:
            f.write(obj)
            f.flush()

    def flush(self):
        for f in self.files:
            f.flush()


def request_from_dict(data: dict) -> dict:
    """校验并规范化一个 JSON 请求对象（模式 A）。"""
    if not isinstance(data, dict):
        raise ValueError("The JSON request must be an object.")

    userstory = (
        data.get("userstory")
        or data.get("user_story")
        or data.get("us")
    )
    acceptance_criteria = data.get("acceptance_criteria", data.get("ac", ""))
    reference_test_cases = data.get(
        "reference_test_cases", data.get("reference_tcs")
    )
    generated_test_cases = data.get(
        "generated_test_cases",
        data.get("generated_tcs", data.get("test_cases")),
    )

    if userstory is None:
        raise ValueError("Missing 'userstory' in the JSON request.")
    if reference_test_cases is None:
        raise ValueError("Missing 'reference_test_cases' in the JSON request.")
    if generated_test_cases is None:
        raise ValueError("Missing 'generated_test_cases' in the JSON request.")

    return {
        "userstory": userstory,
        "acceptance_criteria": acceptance_criteria or "",
        "reference_test_cases": reference_test_cases,
        "generated_test_cases": generated_test_cases,
    }


def load_request(path: str) -> dict:
    """读取模式 A 的 JSON 请求文件（保留给外部脚本 / 旧接口使用）。"""
    with open(path, "r", encoding="utf-8") as f:
        data = json.load(f)
    return request_from_dict(data)


def _make_evaluator(args) -> RQ1LLMEvaluator:
    return RQ1LLMEvaluator(
        api_url=args.api_url,
        api_key=args.api_key,
        model_type=args.model_type,
        verify=args.verify,
    )


def _method_tag(method: str):
    """把 --method 归一化成日志/标签用的短名，None 表示未指定。"""
    if not method:
        return None
    tag = method.strip().lower().replace("_", "").replace("-", "")
    aliases = {"ours": "proposed", "our": "proposed",
               "direct": "llmdirect", "llm": "llmdirect"}
    return aliases.get(tag, tag)


def run_single_evaluation(request: dict, evaluator: RQ1LLMEvaluator,
                          lenient: bool, label: str = ""):
    """执行一次评估并打印指标；成功返回 metrics dict，失败返回 None。"""
    num_refs = len(request["reference_test_cases"])
    num_gens = len(request["generated_test_cases"])
    prefix = f"[{label}] " if label else ""
    print(
        f"{prefix}Evaluating {num_gens} generated test case(s) against "
        f"{num_refs} human reference test case(s) ..."
    )

    evaluation_result = evaluator.evaluate(**request)
    if evaluation_result is None:
        print(
            f"{prefix}Evaluation failed (LLM call or JSON parsing error).",
            file=sys.stderr,
        )
        return None

    metrics = calculate_rq1_metrics(
        request["reference_test_cases"],
        request["generated_test_cases"],
        evaluation_result,
        require_complete=not lenient,
    )

    title = f"{label}: " if label else ""
    print(f"\n===== RQ1 Metrics {title}=====")
    print(f"RTC: {metrics['RTC']:.4f}  "
          f"({metrics['num_covered_reference_tests']}/"
          f"{metrics['num_reference_tests']} reference TCs covered)")
    print(f"FR:  {metrics['FR']:.4f}  "
          f"({metrics['num_fragmented_reference_tests']}/"
          f"{metrics['num_covered_reference_tests']} covered reference TCs fragmented)")
    print(f"FF:  {metrics['FF']:.4f}  "
          f"(average generated TCs per covered reference TC)")
    print(f"RUR: {metrics['RUR']:.4f}  "
          f"({metrics['num_rur_generated_tests']}/"
          f"{metrics['num_generated_tests']} C3+C5 unsupported TCs)")
    # SUPPORTED 但未映射到任何人工参考 TC 的用例（便于快速发现/审计）
    print(f"Supported-unmapped: {metrics['num_supported_unmapped_tests']}  "
          f"({metrics['num_supported_unmapped_tests']}/"
          f"{metrics['num_supported_generated_tests']} SUPPORTED TCs without "
          f"a reference mapping)")
    if metrics["supported_unmapped_ids"]:
        print("     supported-unmapped IDs:",
              ", ".join(metrics["supported_unmapped_ids"]))
    # 五类状态分布，便于快速核对指标口径
    cc = metrics["category_counts"]
    print(f"Categories: C1={cc['C1']} C2={cc['C2']} C3={cc['C3']} "
          f"C4={cc['C4']} C5={cc['C5']}")
    if metrics["rur_ids"]:
        print("     RUR IDs (C3+C5):",
              ", ".join(metrics["rur_ids"]))
    return metrics


def _write_output(path: str, results: dict) -> None:
    if len(results) == 1:
        only = next(iter(results.values()))
        output = {"metrics": only, "evaluations": only["evaluations"]}
    else:
        output = {"by_method": results}
    with open(path, "w", encoding="utf-8") as f:
        json.dump(output, f, ensure_ascii=False, indent=2)
    print(f"\nFull result saved to: {path}")


def _run(args) -> int:
    with open(args.input, "r", encoding="utf-8") as f:
        raw_text = f.read()

    # ------------------------------------------------------------------
    # 模式 A：结构化 JSON 请求
    # ------------------------------------------------------------------
    try:
        data = json.loads(raw_text)
        if isinstance(data, dict) and any(
            key in data for key in _REQUEST_ALIASES + ("reference_test_cases",)
        ):
            request = request_from_dict(data)
            metrics = run_single_evaluation(
                request, _make_evaluator(args), args.lenient,
                label=args.method or "",
            )
            if metrics is None:
                return 1
            if args.output:
                _write_output(args.output, {"result": metrics})
            return 0
    except json.JSONDecodeError:
        pass
    except ValueError as e:
        print(f"Invalid JSON request: {e}", file=sys.stderr)
        return 2

    # ------------------------------------------------------------------
    # 模式 B：原始文档（含 ## 小节的文本）
    # ------------------------------------------------------------------
    try:
        document = parse_raw_document(raw_text)
    except ValueError as e:
        print(f"Raw document parsing failed: {e}", file=sys.stderr)
        return 2

    available = list(document["methods"].keys())
    methods = available
    if args.method:
        wanted = args.method.strip().lower().replace("_", "").replace("-", "")
        alias = {"ours": "proposed", "our": "proposed",
                 "direct": "llmdirect", "llm": "llmdirect"}
        wanted = alias.get(wanted, wanted)
        if wanted not in available:
            print(
                f"Method {args.method!r} not found in the document; "
                f"available sections: {available}",
                file=sys.stderr,
            )
            return 2
        methods = [wanted]

    results: dict = {}
    for method in methods:
        print("\n" + "=" * 60)
        print(f"Method: {method}")
        print("=" * 60)
        request = {
            "userstory": document["userstory"],
            "acceptance_criteria": document["acceptance_criteria"],
            "reference_test_cases": document["reference_test_cases"],
            "generated_test_cases": document["methods"][method],
        }
        metrics = run_single_evaluation(
            request, _make_evaluator(args), args.lenient, label=method
        )
        if metrics is not None:
            results[method] = metrics

    if not results:
        print("All evaluations failed.", file=sys.stderr)
        return 1

    if len(results) > 1:
        print("\n===== RQ1 Summary =====")
        for method, metrics in results.items():
            print(
                f"{method:<12} RTC={metrics['RTC']:.4f}  "
                f"FR={metrics['FR']:.4f}  FF={metrics['FF']:.4f}  "
                f"RUR={metrics['RUR']:.4f}  "
                f"SUN={metrics['num_supported_unmapped_tests']}"
            )

    if args.output:
        _write_output(args.output, results)

    return 0


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(
        description="RQ1: auto-parse raw inputs, run LLM evaluation, "
        "and compute RTC/FR/FF/RUR."
    )
    parser.add_argument(
        "--input", required=True,
        help="JSON request file (mode A) or raw document file with "
        "'## User story' sections (mode B).",
    )
    parser.add_argument("--output", default=None, help="Optional JSON result file.")
    parser.add_argument(
        "--method", default=None,
        help="Mode B: evaluate only this method section "
        "(proposed / ours, autouat, llmdirect). Mode A: used as the method "
        "label and log-file name only.",
    )
    parser.add_argument(
        "--log-dir", default=None,
        help="Directory for run logs (default: evaluation_v3/logs).",
    )
    parser.add_argument(
        "--no-log", action="store_true",
        help="Do not write a log file (terminal output only).",
    )
    parser.add_argument("--api-url", default=None, help="LLM proxy URL.")
    parser.add_argument("--api-key", default=None, help="LLM API key.")
    parser.add_argument("--model-type", default=None, help="LLM model name.")
    parser.add_argument(
        "--verify", action="store_true",
        help="Enable TLS verification (disabled by default, like the rest "
        "of the repo).",
    )
    parser.add_argument(
        "--lenient", action="store_true",
        help="Skip (instead of fail on) invalid / missing evaluation entries.",
    )
    args = parser.parse_args(argv)

    # ------------------------------------------------------------------
    # 日志：终端输出同时写入 evaluation_v3/logs/rq_evaluator_<方法>_<时间戳>.log
    # ------------------------------------------------------------------
    log_file = None
    log_path = None
    original_stdout = sys.stdout
    original_stderr = sys.stderr
    if not args.no_log:
        log_dir = args.log_dir or os.path.join(
            os.path.dirname(os.path.abspath(__file__)), "logs"
        )
        os.makedirs(log_dir, exist_ok=True)
        method_tag = _method_tag(args.method)
        if method_tag is None:
            # 未指定方法时，根据输入类型区分 single(JSON) / all(原始文档)
            method_tag = "all"
            try:
                with open(args.input, "r", encoding="utf-8") as f:
                    probe = json.loads(f.read())
                if isinstance(probe, dict) and any(
                    key in probe
                    for key in _REQUEST_ALIASES + ("reference_test_cases",)
                ):
                    method_tag = "single"
            except Exception:
                pass
        log_path = os.path.join(
            log_dir,
            f"rq_evaluator_{method_tag}_"
            f"{datetime.now().strftime('%Y%m%d_%H%M%S')}.log",
        )
        log_file = open(log_path, "w", encoding="utf-8")
        sys.stdout = Tee(sys.stdout, log_file)
        sys.stderr = Tee(sys.stderr, log_file)
        print(f"[Log] terminal output is also saved to: {log_path}")

    try:
        return _run(args)
    finally:
        if log_file is not None:
            if log_path is not None:
                print(f"\n[Log saved to] {log_path}")
            # 先恢复终端输出，再关闭日志文件，避免解释器退出时对已关闭文件 flush
            sys.stdout = original_stdout
            sys.stderr = original_stderr
            log_file.close()


if __name__ == "__main__":
    sys.exit(main())
