from dataclasses import dataclass, field


@dataclass
class PipelineState:
    """Agent-Oriented Workflow 的共享状态与指标。

    每个 Agent / Tool 从 state 读取输入、更新输出，
    最终由 Orchestrator 汇总 metrics 供论文 Cost / Stability 指标使用。
    """

    user_story: str = ""
    acceptance_criteria: str = ""
    use_case_text: str = ""                       # Requirement Agent 输出
    qc_report: dict = field(default_factory=dict)  # 最终 QC 报告
    scenarios: list = field(default_factory=list)  # CFG/Path 工具输出
    test_cases: list = field(default_factory=list)  # 最终测试用例
    token_ids: dict = field(default_factory=dict)   # {"usecase": [...], "testcase": [...]}
    token_usages: list = field(default_factory=list)  # 每次 LLM 调用的用量估算

    # 指标：uc_attempts / path_count / tc_llm_calls / total_llm_calls /
    # duration_sec / tc_count / total_tokens
    metrics: dict = field(default_factory=dict)
