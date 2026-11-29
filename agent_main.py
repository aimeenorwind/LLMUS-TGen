import json
import os
import sys

ROOT = os.path.dirname(os.path.abspath(__file__))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from workflow.orchestrator import Orchestrator
from workflow.run_logger import append_run_record
from config import us, ac


def main():
    state = Orchestrator().run(us, ac)

    print("\n===== Final Test Suite =====")
    for tc in state.test_cases:
        print(json.dumps(tc, indent=2, ensure_ascii=False))

    print("\n[Summary]", json.dumps(state.metrics, ensure_ascii=False))

    log_path = append_run_record(state)
    print(f"\n[Run Record] saved to: {log_path}")


if __name__ == "__main__":
    main()
