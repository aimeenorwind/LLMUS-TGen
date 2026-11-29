import step1_structure_use_case as step1

from tools.qc_tool import QCTool


class RequirementAgent:
    """需求分析 Agent：US + AC -> 结构化 Use Case。

    复用现有 step1 的 LLM 调用逻辑，并将原有的无界重试循环
    改造为有界的"生成 -> 规则 QC 验证 -> 重试"循环，
    重试次数计入 Cost 指标（uc_attempts）。

    健壮性约定（2026-09-25）：
    * 每次 QC FAIL 都把被拒的 Use Case 全文打印进运行日志
      （method_runner 的 Tee 会写入 logs/ours_agent_<ts>.log），
      便于事后定位是哪种格式违规造成的失败；
    * 重试耗尽后不再抛异常终止整条 US，而是降级返回最后一次
      生成的 Use Case，并在 QC 报告里标记 degraded=True /
      qc_warning（status 保持真实值 FAIL）；只有一次都没生成出
      文本时才抛 RuntimeError。降级可用 degrade_on_qc_fail=False 关闭。
    """

    def __init__(self, max_attempts: int = 5, degrade_on_qc_fail: bool = True):
        self._engine = step1.UATLogic()
        self._qc = QCTool()
        self.max_attempts = max_attempts
        self.degrade_on_qc_fail = degrade_on_qc_fail

    def _print_rejected(self, text: str, report: dict, attempt: int) -> None:
        """把被 QC 拒绝的 Use Case 全文写进日志，供失败归因使用。"""
        print(f"[RequirementAgent] attempt {attempt}: QC FAIL, retrying ...")
        print(f"[RequirementAgent] QC errors: {report.get('errors')}")
        print(f"[RequirementAgent] QC warnings: {report.get('warnings')}")
        print(f"[RequirementAgent] --- rejected Use Case (attempt {attempt}) begin ---")
        print(text)
        print(f"[RequirementAgent] --- rejected Use Case (attempt {attempt}) end ---")

    def run(self, user_story: str, acceptance_criteria: str):
        self._engine.token_ids = []
        self._engine.token_usages = []
        attempts = 0
        last_report = None
        last_text = None
        while attempts < self.max_attempts:
            attempts += 1
            text = self._engine.generate_structured_use_case(
                user_story, acceptance_criteria
            )
            if text is None:
                print(f"[RequirementAgent] attempt {attempts}: LLM returned None, retrying ...")
                continue
            last_text = text
            report = self._qc.check(text)
            if report["status"] == "PASS":
                print(f"[RequirementAgent] Use Case generated and QC PASS on attempt {attempts}")
                return (
                    text,
                    report,
                    attempts,
                    list(self._engine.token_ids),
                    list(self._engine.token_usages),
                )
            last_report = report
            self._print_rejected(text, report, attempts)

        errors = last_report.get("errors") if last_report else None

        if self.degrade_on_qc_fail and last_text is not None:
            degraded_report = dict(last_report or {})
            degraded_report["status"] = "FAIL"
            degraded_report["degraded"] = True
            degraded_report["qc_warning"] = (
                f"Requirement Agent exhausted {self.max_attempts} attempt(s) "
                f"without QC PASS; degraded to the last generated Use Case. "
                f"Last QC errors: {errors}"
            )
            print(
                f"[RequirementAgent] WARNING: {self.max_attempts} attempt(s) failed QC; "
                f"degrading to the last generated Use Case (qc_degraded=True). "
                f"Last QC errors: {errors}"
            )
            return (
                last_text,
                degraded_report,
                attempts,
                list(self._engine.token_ids),
                list(self._engine.token_usages),
            )

        raise RuntimeError(
            f"Requirement Agent failed after {self.max_attempts} attempts. "
            f"Last QC errors: {errors}"
        )
