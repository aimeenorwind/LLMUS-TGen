from step3_generate_test_cases import TestCaseGenerator


class TestGenerationAgent:
    """测试生成 Agent：每条 Path -> 一个或多个 Test Case。

    复用现有 step3 的实现（内部 ThreadPoolExecutor 逐 Path 并行、
    JSON 清洗、ID 编号全部保留），本类仅提供 Agent 语义外壳。
    """

    def __init__(self):
        self._generator = TestCaseGenerator()
        # step3 内部记录的路径完整性统计（paths_total / paths_with_cases / paths_failed）
        self.last_path_stats = {}

    def run(self, user_story: str, acceptance_criteria: str, scenarios: list):
        self._generator.token_ids = []
        self._generator.token_usages = []
        test_cases = self._generator.generate_all_test_cases(
            user_story, acceptance_criteria, scenarios
        )
        self.last_path_stats = dict(
            getattr(self._generator, "last_path_stats", {}) or {}
        )
        return test_cases, list(self._generator.token_ids), list(self._generator.token_usages)
