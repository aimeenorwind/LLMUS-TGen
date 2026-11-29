import time

from workflow.state import PipelineState
from agents.requirement_agent import RequirementAgent
from agents.test_generation_agent import TestGenerationAgent
from tools.cfg_path_tool import CFGPathTool


class Orchestrator:
    """固定 Workflow 编排器：

    Requirement Agent（含 QC 验证-重试循环）
        -> CFG/Path 确定性工具
        -> Test Generation Agent（逐 Path 并行）
    """

    def __init__(self, max_attempts: int = 5):
        self.requirement_agent = RequirementAgent(max_attempts=max_attempts)
        self.cfg_path_tool = CFGPathTool()
        self.test_agent = TestGenerationAgent()

    def run(self, user_story: str, acceptance_criteria: str) -> PipelineState:
        state = PipelineState(
            user_story=user_story,
            acceptance_criteria=acceptance_criteria,
        )
        start = time.time()

        # 1. Requirement Agent（内部含规则 QC 重试循环）
        (
            state.use_case_text,
            state.qc_report,
            uc_attempts,
            uc_token_ids,
            uc_usages,
        ) = self.requirement_agent.run(user_story, acceptance_criteria)
        print(state.use_case_text)

        # 2. CFG + Path 确定性工具
        state.scenarios = self.cfg_path_tool.run(state.use_case_text)
        if not state.scenarios:
            print("[Orchestrator] Warning: CFGPathTool returned no scenarios (regex mismatch?).")
        else:
            for res in state.scenarios:
                print(f"\nScenario: {res['scenario_name']}")
                for p in res["paths"]:
                    print(f"[{p['path_type']}] Path: {p['semantic_path']}")

        # 3. 测试生成 Agent（step3 内部按 Path 并行）
        state.test_cases, tc_token_ids, tc_usages = self.test_agent.run(
            user_story, acceptance_criteria, state.scenarios
        )
        path_stats = dict(getattr(self.test_agent, "last_path_stats", {}) or {})

        # 4. 指标：LLM 调用数 = 需求阶段调用数(含重试) + 每条 Path 一次
        state.token_ids = {"usecase": uc_token_ids, "testcase": tc_token_ids}
        state.token_usages = uc_usages + tc_usages
        path_count = sum(len(res["paths"]) for res in state.scenarios)
        total_tokens = sum(u["total_tokens"] for u in state.token_usages)
        state.metrics = {
            "uc_attempts": uc_attempts,
            "qc_status": state.qc_report.get("status"),
            "qc_degraded": bool(state.qc_report.get("degraded", False)),
            "qc_errors": state.qc_report.get("errors") or [],
            "paths_total": path_stats.get("paths_total"),
            "paths_with_cases": path_stats.get("paths_with_cases"),
            "paths_failed": path_stats.get("paths_failed", 0),
            "path_count": path_count,
            "tc_llm_calls": path_count,
            "total_llm_calls": uc_attempts + path_count,
            "total_tokens": total_tokens,
            "tokens_estimated": True,
            "duration_sec": round(time.time() - start, 2),
            "tc_count": len(state.test_cases),
        }
        print(f"\n[Summary] Agent Workflow Complete. Metrics: {state.metrics}")
        return state
