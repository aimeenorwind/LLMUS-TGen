# -*- coding: utf-8 -*-
"""RQ1 LLM evaluator.

Design (same as the paper protocol):
* the LLM performs semantic judgement (reference mapping + requirement
  support) and returns JSON;
* Python computes the RQ1 metrics in rq1_metrics.py.

LLM API 调用方式与 src/LLM_direct.py（DirectTestGenerator）保持一致：
LLM_API_URL / LLM_API_KEY environment configuration,
data = {"modelType": ..., "message": ..., "temperature": 0.0,
        "max_tokens": ...}、requests.post(..., verify=False)、
从 response_data["data"]["chat"] 取结果、用 token_utils.estimate_usage
记录 token 用量。
"""

import json
import os
import re

import requests
import token_utils

from evaluation_prompt import EVALUATION_PROMPT_TEMPLATE
from tc_utils import normalize_test_case, normalize_test_cases, render_test_case


# LLM credentials are supplied at runtime and are never stored in the repository.
LLM_API_URL = os.environ.get("LLM_API_URL", "").strip()
LLM_API_KEY = os.environ.get("LLM_API_KEY", "").strip()


class RQ1LLMEvaluator:
    """调用 LLM 一次，并把返回文本解析成 JSON 评估结果。"""

    def __init__(
        self,
        api_url=None,
        api_key=None,
        model_type=None,
        temperature=0.0,
        max_tokens=6000,
        verify=False,
        prompt_template=EVALUATION_PROMPT_TEMPLATE,
    ):
        self.api_url = api_url or LLM_API_URL
        self.api_key = api_key or LLM_API_KEY
        self.model_type = model_type or "gemini-3.8-flash"
        # "modelType": "kimi-k3",qwen3.5-plus, gpt-5.5,gemini-3.8-flash
        self.temperature = temperature
        self.max_tokens = max_tokens
        self.verify = verify

        # 保留为实例属性，与早期草稿兼容
        self.EVALUATION_PROMPT_TEMPLATE = prompt_template

        # 运行期捕获：每次成功调用的 token id 与用量估算
        self.token_ids = []
        self.token_usages = []

    # ------------------------------------------------------------------
    # Formatting helpers（委托给 tc_utils）
    # ------------------------------------------------------------------
    def format_test_case(self, tc, prefix="T", index=1):
        """把一条测试用例（任意支持的结构）格式化成纯文本。"""
        return render_test_case(normalize_test_case(tc, prefix=prefix, index=index))

    def format_test_cases(self, test_cases, prefix="T"):
        """把多条测试用例格式化成纯文本，用例之间空一行。"""
        normalized = normalize_test_cases(test_cases, prefix=prefix)
        return "\n\n".join(render_test_case(tc) for tc in normalized)

    # ------------------------------------------------------------------
    # Core evaluation
    # ------------------------------------------------------------------
    def evaluate(
        self,
        userstory,
        acceptance_criteria,
        reference_test_cases,
        generated_test_cases,
    ):
        """构建提示词并调用 LLM，返回解析后的 JSON 字典。

        调用成功但 JSON 解析失败或请求异常时返回 None。
        """
        reference_text = self.format_test_cases(
            reference_test_cases, prefix="H"
        )
        generated_text = self.format_test_cases(
            generated_test_cases, prefix="G"
        )

        if isinstance(acceptance_criteria, str):
            ac_text = acceptance_criteria
        else:
            ac_text = (
                json.dumps(acceptance_criteria, ensure_ascii=False, indent=2)
                if acceptance_criteria is not None
                else ""
            )

        full_prompt = self.EVALUATION_PROMPT_TEMPLATE.format(
            userstory=userstory if userstory is not None else "",
            acceptance_criteria=ac_text,
            reference_test_cases=reference_text,
            generated_test_cases=generated_text,
        )

        data = {
            "modelType": self.model_type,
            # "modelType": "google/gemini-3.6-flash",
            # "modelType": "kimi-k3",
            # "modelType": "claude-opus-4-6",
            "message": full_prompt,
            "temperature": self.temperature,
            "max_tokens": self.max_tokens,
        }

        headers = {
            "Content-Type": "application/json",
            "Authorization": f"Bearer {self.api_key}",
        }

        try:
            response = requests.post(
                self.api_url,
                headers=headers,
                json=data,
                verify=self.verify,
            )
            response.raise_for_status()
            response_data = response.json()
            res = response_data["data"]["chat"]

            # 捕获 token id 与用量估算（与 DirectTestGenerator 一致）
            token_id = response_data["data"].get("id")
            if token_id is not None:
                self.token_ids.append(token_id)
            self.token_usages.append(token_utils.estimate_usage(full_prompt, res))

            print("Evaluator_token_id:", token_id)
            return self.parse_json(res)

        except Exception as e:
            print("RQ1 evaluator error:", e)
            return None

    # ------------------------------------------------------------------
    # JSON parsing
    # ------------------------------------------------------------------
    @staticmethod
    def parse_json(text):
        """从 LLM 原始返回文本中解析 JSON 对象。

        支持：直接 JSON、Markdown 代码围栏（```json / ```）、
        以及夹在说明文字中间的 JSON。
        """
        if not text or not isinstance(text, str):
            return None

        text = text.strip()
        try:
            return json.loads(text)
        except json.JSONDecodeError:
            pass

        candidate = None
        match = re.search(r"```(?:json)?\s*(.*?)```", text, re.DOTALL)
        if match:
            candidate = match.group(1).strip()
        else:
            start = text.find("{")
            end = text.rfind("}")
            if start != -1 and end > start:
                candidate = text[start:end + 1].strip()

        if candidate:
            try:
                return json.loads(candidate)
            except json.JSONDecodeError as e:
                print("Unable to parse evaluator JSON:")
                print(candidate)
                print("Parse error:", e)
                return None

        print("Unable to parse evaluator JSON (no JSON object found):")
        print(text)
        return None


# 向后兼容的再导出：指标计算逻辑在 rq1_metrics.py
from rq1_metrics import calculate_rq1_metrics  # noqa: E402
