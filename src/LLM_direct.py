import requests
import json
import os
import time
import re
import token_utils

# LLM credentials are supplied at runtime and are never stored in the repository.
LLM_API_URL = os.environ.get("LLM_API_URL", "").strip()
LLM_API_KEY = os.environ.get("LLM_API_KEY", "").strip()

class DirectTestGenerator:
    def __init__(self):
        # 定义直接生成的 Prompt 模板
        self.DIRECT_PROMPT_TEMPLATE = """
# Role: Senior QA Automation Engineer. 

# Task:
Analyze the the User Story and AC, then generate corresponding test cases based on the User Story and AC. 

# Mandatory Output Format (JSON Array):
[
  {{
    "ID": "TC_001",
    "DESCRIPTION": "A comprehensive scenario title covering a complete user workflow",
    "ACTOR": "Primary user",
    "PRECONDITION": "Initial state",
    "TEST": [
      {{
        "STEP": 1,
        "INPUT": "User action (e.g., 'Enter credentials and click login')",
        "RESULT": "System response"
      }},
      {{
        "STEP": 2,
        "INPUT": "Next logical action in the same journey",
        "RESULT": "Expected feedback"
      }}
    ]
  }}
]

# Requirements:
1. Valid JSON Only: Output ONLY the raw parsable JSON array. No markdown, no explanations.

---

# [INPUT DATA]
User Story: {userstory}
Acceptance Criteria: {acceptance_criteria}

# [JSON OUTPUT]
"""
        # 运行期捕获：每次成功调用的 token id 与用量估算
        self.token_ids = []
        self.token_usages = []

    def generate_test_cases(self, userstory, acceptance_criteria):
        """
        直接调用 LLM 生成测试用例
        """
        full_prompt = self.DIRECT_PROMPT_TEMPLATE.format(
            userstory=userstory, 
            acceptance_criteria=acceptance_criteria
        )

        data = {
            "modelType": "gpt-5.5", 
            # "modelType": "google/gemini-3.6-flash",
            # "modelType": "kimi-k3",
            # "modelType": "claude-opus-4-6",
            "message": full_prompt,
            "temperature": 0.0,
            "max_tokens": 4000
        }
        
        headers = {
            "Content-Type": "application/json",
            "Authorization": f"Bearer {LLM_API_KEY}"
        }

        try:
            response = requests.post(LLM_API_URL, headers=headers, json=data, verify=False)
            response.raise_for_status()
            response_data = response.json()
            res = response_data["data"]["chat"]

            # 捕获 token id 与用量估算
            token_id = response_data["data"].get("id")
            if token_id is not None:
                self.token_ids.append(token_id)
            self.token_usages.append(token_utils.estimate_usage(full_prompt, res))

            print("Testcase_token_id:", token_id)
            return res
        except Exception as e:
            return f"Error: {e}"

def extract_json_content(raw_text):
  """
  从 LLM 返回的文本中提取 JSON 数组内容
  支持提取 markdown 代码块（```json ... ```）或纯文本中的 JSON
  """
  import re
  # 优先匹配 markdown 代码块中的 JSON
  match = re.search(r'```(?:json)?\s*\n(.*?)\n```', raw_text, re.DOTALL)
  if match:
      return match.group(1).strip()
  return raw_text.strip()

# 示例调用（us/ac 统一从 V4 根目录 config.py 读取）
if __name__ == "__main__":
    import os
    import sys
    root_dir = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
    if root_dir not in sys.path:
        sys.path.insert(0, root_dir)
    from config import us, ac

    generator = DirectTestGenerator()

    start_time = time.time()
    # test_cases = generator.generate_test_cases(us, ac)
    # print(test_cases)

    # print(f"\n[Summary] Generation Complete. Duration: {time.time() - start_time:.2f}s")
    raw_result = generator.generate_test_cases(us, ac)
    if raw_result:
        # 1. 提取出干净的 JSON 字符串
        json_str = extract_json_content(raw_result)
        print("=== Raw JSON String ===")
        print(json_str)
        # print(json_str[:200] + "..." if len(json_str) > 200 else json_str)
        
        try:
            # 2. 解析 JSON
            test_cases_data = json.loads(json_str)
            
            # 3. 验证是否为列表，并统计个数
            if isinstance(test_cases_data, list):
                test_case_count = len(test_cases_data)
                print(f"\n[Summary] Number of test cases generated: {test_case_count}")
            else:
                print("\n[Warning] Parsed JSON is not a list, cannot count.")
        except json.JSONDecodeError as e:
            print(f"\n[JSON Parse Error] {e}")
            print("Please check if the LLM output is valid JSON.")
    else:
        print("Generation failed.")
    
    print(f"[Summary] Generation Complete. Duration: {time.time() - start_time:.2f}s")
