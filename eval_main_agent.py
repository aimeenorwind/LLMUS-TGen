import os
import sys
from datetime import datetime

ROOT = os.path.dirname(os.path.abspath(__file__))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

EVAL_DIR = os.path.join(ROOT, "src", "evaluation")
if EVAL_DIR not in sys.path:
    sys.path.insert(0, EVAL_DIR)

from config import us, ac
import get_method_group
import eva1_test_count
import eval2_stability

from workflow.orchestrator import Orchestrator
from workflow.run_logger import append_run_record


class Tee:
    """同时输出到终端和日志文件"""

    def __init__(self, *files):
        self.files = files

    def write(self, obj):
        for f in self.files:
            f.write(obj)
            f.flush()

    def flush(self):
        for f in self.files:
            f.flush()


if __name__ == "__main__":
    log_dir = os.path.join(ROOT, "logs")
    os.makedirs(log_dir, exist_ok=True)
    log_filename = os.path.join(
        log_dir, f"ours_agent_{datetime.now().strftime('%Y%m%d_%H%M%S')}.log"
    )
    log_file = open(log_filename, "w", encoding="utf-8")
    sys.stdout = Tee(sys.stdout, log_file)
    sys.stderr = Tee(sys.stderr, log_file)

    RUNS = int(os.environ.get("EVAL_RUNS", "10"))
    our_method_runs = []
    ours_counts = []
    all_metrics = []

    orchestrator = Orchestrator()
    for run_idx in range(RUNS):
        print(f"\n========== Run {run_idx + 1}/{RUNS} ==========")
        state = orchestrator.run(us, ac)
        count, descriptions = get_method_group.count_and_extract_test_cases(
            state.test_cases
        )
        print("=== Our (Agent Workflow) Test Cases ===")
        print(descriptions)
        ours_counts.append(count)
        our_method_runs.append(descriptions)
        all_metrics.append(state.metrics)
        # 每次运行追加一行结构化记录到 logs/runs.jsonl
        append_run_record(state)

    print("\n" + "=" * 50)
    print("Metrics per run (LLM calls / duration / TC count):")
    for i, m in enumerate(all_metrics, 1):
        print(f"  Run {i}: {m}")
    print(f"\nRun records appended to: {os.path.join(ROOT, 'logs', 'runs.jsonl')}")

    print("Our method:", eva1_test_count.evaluate_consistency(ours_counts))

    if RUNS >= 2:
        evaluator = eval2_stability.SemanticStabilityEvaluator()
        our_stability = evaluator.run_evaluation(
            "Our Method (Agent Workflow)", our_method_runs
        )

        print("\n" + "=" * 50)
        print(f"Our Method Final Stability Score: {our_stability:.4f}")
        print("=" * 50)
    else:
        print("\n[Skipped] Semantic stability needs at least 2 runs (EVAL_RUNS=1 is a smoke test).")
    log_file.close()
