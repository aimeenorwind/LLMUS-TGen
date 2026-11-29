import json
import os
import time
import requests
import traceback
import re
from concurrent.futures import ThreadPoolExecutor, as_completed
import prompt
import token_utils

# LLM credentials are supplied at runtime and are never stored in the repository.
api_url = os.environ.get("LLM_API_URL", "").strip()
api_key = os.environ.get("LLM_API_KEY", "").strip()


def _is_alternative_flow(node_id, node) -> bool:
    """判定路径上的节点是否为 Alternative Flow（exception 分支）节点。

    step2 产出的 cfg_json 中，AF 节点带有两个标记：
    节点 id 含 "_AF_"、node["type"] == "AlternativeFlow"（取任一即可）。
    AF 分支表示该分支点上的主流程系统响应不成立。
    """
    if not node_id:
        return False
    if "_AF_" in node_id:
        return True
    return (node or {}).get("type") == "AlternativeFlow"


class TestCaseGenerator:
    def __init__(self):
        self.api_url = api_url
        self.api_key = api_key
        # 系统级 Instruction 强化对原子步骤的遵循
        self.system_instruction = prompt.TESTCASE_INSTRUCTION
        # 运行期捕获：每次成功调用的 token id 与用量估算
        self.token_ids = []
        self.token_usages = []
        # 每次 generate_all_test_cases 的路径完整性统计（供 pipeline 指标使用）
        self.last_path_stats = {}

    def generate_all_test_cases(self, us, ac, extracted_scenario_results):
        start_time = time.time()
        all_test_cases = []
        flattened_paths = []

        for scene in extracted_scenario_results:
            node_lookup = {n['id']: n for n in scene['cfg_json']['nodes']}
            for p_obj in scene['paths']:
                flattened_paths.append({
                    "scenario": scene['scenario_name'],
                    "path_data": p_obj,
                    "node_lookup": node_lookup,
                    "base_id": f"TC-{len(flattened_paths)+1:03d}"  # 为每条路径分配基础 ID
                })

        print(f"[Info] Found {len(flattened_paths)} total paths. Starting LLM generation (with splitting) ...")

        paths_with_cases = 0
        failed_paths = []

        with ThreadPoolExecutor(max_workers=5) as executor:
            future_to_cases = {
                executor.submit(
                    self.call_llm_for_test_cases, 
                    us, ac, item
                ): item for item in flattened_paths
            }

            for future in as_completed(future_to_cases):
                item = future_to_cases[future]
                try:
                    result_list = future.result()
                    if result_list:
                        # 为拆分出的每个 test case 赋予完整 ID: base_id-序号
                        for idx, tc in enumerate(result_list, 1):
                            tc["ID"] = f"{item['base_id']}-{idx}"
                        all_test_cases.extend(result_list)
                        paths_with_cases += 1
                    else:
                        # 该 path 的 LLM 调用重试耗尽，返回 None
                        failed_paths.append(item['base_id'])
                except Exception as e:
                    failed_paths.append(item['base_id'])
                    traceback.print_exc()

        all_test_cases.sort(key=lambda d: d.get('ID', ''))
        self.last_path_stats = {
            "paths_total": len(flattened_paths),
            "paths_with_cases": paths_with_cases,
            "paths_failed": len(failed_paths),
            "failed_path_ids": sorted(set(failed_paths)),
        }
        print(f"\n[Summary] Generation Complete. Total test cases: {len(all_test_cases)}. Duration: {time.time() - start_time:.2f}s")
        if failed_paths:
            print(
                f"[Summary] WARNING: {len(failed_paths)} path(s) produced NO test case "
                f"{sorted(set(failed_paths))} -> generation is INCOMPLETE for this US; re-run it."
            )
        return all_test_cases
    
    def call_llm_for_test_cases(self, us, ac, scenario_item):
        """
        对一条 path 调用 LLM，返回一个 test case 列表（可能拆分为多个）
        """
        path_obj = scenario_item['path_data']
        scenario_name = scenario_item['scenario']
        node_lookup = scenario_item['node_lookup']

        # 构造详细的路径描述：包含步骤编号、动作、预期结果，同时尽量结构化
        # 折叠规则：若某一步之后紧跟 AF 节点（即该步发生了 exception 分支），
        # 则该步的主流程系统响应不成立 —— 用 AF 的 expected 作为该步的 RESULT，
        # 并把 AF 的条件并入该步的 Action 文本，AF 不再单列为一个步骤。
        node_ids = list(path_obj['node_ids'])
        path_execution_text = ""
        step_no, idx = 0, 0
        while idx < len(node_ids):
            node = node_lookup.get(node_ids[idx], {})
            action = node.get('label', 'N/A')
            expected = node.get('expected', 'N/A')

            next_id = node_ids[idx + 1] if idx + 1 < len(node_ids) else None
            next_node = node_lookup.get(next_id, {})
            if _is_alternative_flow(next_id, next_node):
                condition = next_node.get('label', '')
                if condition:
                    action = f"{action} [Condition: {condition}]"
                expected = next_node.get('expected', 'N/A')
                idx += 2  # AF 已折叠进本步，跳过该 AF 节点
            else:
                idx += 1

            step_no += 1
            path_execution_text += f"{step_no}. Action: {action} -> Expected: {expected}\n"

        print(path_execution_text)
        user_prompt = f"""
### INPUT CONTEXT
- **User Story:** {us}
- **Acceptance Criteria:** {ac}
- **Scenario Name:** {scenario_name}
- **Path Type:** {path_obj.get('path_type', 'normal')}

### LOGICAL EXECUTION PATH (step sequence)
{path_execution_text}

### TASK
Analyze the path above. Determine if it contains multiple independent testable units.
For example, if the path includes different parameter choices (like Market vs Limit), or different conditions (overdue vs not overdue), they should be separate test cases.
If the path is a single coherent flow, keep it as one.

Output a JSON array of test case objects as specified in the system instruction.
"""
        max_retries = 5
        for attempt in range(max_retries):
            try:
                payload = {
                    # "modelType": "gpt-5.5", 
                    # "modelType": "google/gemini-3.6-flash",
                    # "modelType": "kimi-k3",
                    "modelType": "claude-opus-4-6", 
                    # gpt-5.6-sol
                    "message": self.system_instruction + "\n\n" + user_prompt,
                    "temperature": 0.0,
                    "max_tokens": 4000
                }
                headers = {
                    "Content-Type": "application/json",
                    "Authorization": f"Bearer {self.api_key}"
                }

                response = requests.post(self.api_url, json=payload, headers=headers, timeout=60)
                response.raise_for_status()
                

                response_data = response.json()
                data = response_data.get("data") if isinstance(response_data, dict) else None
                if not data or not isinstance(data, dict) or not data.get("chat"):
                    raise RuntimeError(
                        "API returned an empty 'data' payload (server-side error): "
                        f"{str(response_data)[:180]}"
                    )
                raw_res = data["chat"]
                clean_json = self.clean_json_response(raw_res)
                token_id = data.get("id")
                if token_id is not None:
                    self.token_ids.append(token_id)
                self.token_usages.append(token_utils.estimate_usage(
                    self.system_instruction + "\n\n" + user_prompt, raw_res
                ))
                print("Testcase_token_id:", token_id)

                # 解析 JSON 数组
                test_cases = json.loads(clean_json)
                if not isinstance(test_cases, list):
                    # 如果 LLM 只返回单个对象，包装成列表
                    test_cases = [test_cases]

                print(f"[{scenario_item['base_id']}] OK - {scenario_name} ({len(test_cases)} test cases)")
                
                return test_cases

            except Exception as e:
                print(f"[{scenario_item['base_id']}] Attempt {attempt+1}/{max_retries} failed: {str(e)}")
                # 打印响应体以调试（response 可能是上一次尝试留下的，需判空）
                if 'response' in locals() and response is not None:
                    try:
                        print("Response status:", response.status_code)
                        print("Response body:", response.text[:300])
                    except Exception:
                        pass
                time.sleep(min(2 ** attempt, 10))

        # 全部尝试失败：返回 None。调用方会把它计入 paths_failed，
        # 并在 metrics 与 run_batch 汇总里报告，提示该 US 需要重跑。
        print(
            f"[{scenario_item['base_id']}] GAVE UP after {max_retries} attempts "
            f"-> this path yields 0 test case (US generation becomes incomplete)"
        )
        return None
    def clean_json_response(self, text):
        text = text.strip()
        if "```json" in text:
            match = re.search(r'```json\s*(.*?)\s*```', text, re.DOTALL)
            if match:
                return match.group(1)
        elif "```" in text:
            match = re.search(r'```\s*(.*?)\s*```', text, re.DOTALL)
            if match:
                return match.group(1)
        return text.strip()

# --- 运行示例 (Stage 3) ---
# 这里的 results 是 Stage 2 (CFG Processor) 返回的列表
# generator = TestCaseGenerator(LLM_API_URL, LLM_API_KEY)
# final_test_suite = generator.generate_all_test_cases(us, ac, results)

# for tc in final_test_suite:
#     print(json.dumps(tc, indent=2, ensure_ascii=False))
