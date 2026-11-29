import requests
import json
import os
import time
import re
import traceback
import time
import token_utils

# LLM credentials are supplied at runtime and are never stored in the repository.
LLM_API_URL = os.environ.get("LLM_API_URL", "").strip()
LLM_API_KEY = os.environ.get("LLM_API_KEY", "").strip()

class UATLogic:
    def __init__(self):
        # 定义学术级 Prompt 模板
        self.UAT_PROMPT_TEMPLATE = """
You are an expert assistant specializing in creating User Acceptance Tests using Gherkin language. 
Your behavior should be that of a meticulous and detail-oriented professional, dedicated to producing clear, comprehensive, and precise User Acceptance Tests. 
Your objective is to generate high-quality User Acceptance Tests based on the provided User Story titles and descriptions, ensuring no ambiguities. 
The tests should be thorough and follow the Gherkin syntax accurately.

The User Acceptance Tests you generate will be used by a development team to validate that the functionality of the application meets the specified requirements. 
It is crucial that the tests cover various scenarios, including edge cases, to ensure robust validation. 
The User Stories provided will include a title and a description, and your task is to translate these into Gherkin language tests.  

Here is a User Story title and description. 

Generate User Acceptance Tests in Gherkin language for this User Story.  
User Story Title: {userstory}
User Story Description: {acceptance_criteria}

Here are the User Acceptance Tests in Gherkin language for the given User Story: 
# [OUTPUT]
"""
        # 运行期捕获：每次成功调用的 token id 与用量估算
        self.token_ids = []
        self.token_usages = []

    def generate_structured_scenarios(self, userstory, acceptance_criteria):
        """
        根据 User Story 和 AC 调用 LLM 生成结构化 Use Case
        """
        start_time = time.time()
        count = 0
        timeout = 4
        
        # 填充 Prompt 模板
        full_prompt = self.UAT_PROMPT_TEMPLATE.format(
            userstory=userstory, 
            acceptance_criteria=acceptance_criteria
        )

        while True:
            try:
                data = {
                    "modelType": "gpt-5.5", 
                    # "modelType": "google/gemini-3.6-flash",
                    # "modelType": "kimi-k3",
                    # "modelType": "claude-opus-4-6",
                    "sessionId": "",
                    "message": full_prompt,
                    "temperature": 0.0, # 设为 0 以保证学术研究的确定性/可重复性
                    "top_p": 1,
                    "max_tokens": 4000
                }
                headers = {
                    "Content-Type": "application/json",
                    "Authorization": f"Bearer {LLM_API_KEY}"
                }
                
                # 发送请求
                response = requests.post(LLM_API_URL, headers=headers, json=data, verify=False)
                response.raise_for_status()
                response_data = response.json()
                
                # 获取回复内容
                res = response_data["data"]["chat"]

                # 捕获 token id 与用量估算（在 markdown 剥离前统计完整回复）
                token_id = response_data["data"].get("id")
                if token_id is not None:
                    self.token_ids.append(token_id)
                self.token_usages.append(token_utils.estimate_usage(full_prompt, res))
                
                # 即使不是 JSON 格式，我们也保留 markdown 提取逻辑，防止 LLM 用代码块包裹输出
                match = re.search(r'```(?:markdown|text)?\n(.*?)\n```', res, re.DOTALL)
                if match:
                    res = match.group(1)
                
                print("Testcase_token_id:", token_id)
                print(f"--- AutoUAT scenarios Generated Success (Retry: {count}) ---")
                return res

            except Exception as e:
                print(f"Error encountered: {e}")
                print(traceback.format_exc())
                
                # 指数退避重试逻辑
                if count >= 3: # 设置最大重试次数，防止无限死循环
                    return None
                    
                time.sleep(timeout)
                timeout = timeout * 2
                count += 1

# 示例调用（us/ac 统一从 V4 根目录 config.py 读取）
if __name__ == "__main__":
    import os
    import sys
    root_dir = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
    if root_dir not in sys.path:
        sys.path.insert(0, root_dir)
    from config import us, ac

    uat = UATLogic()

    start_time = time.time()
    
    
    result = uat.generate_structured_scenarios(us, ac)
    print(result)
    scenario_count = len(re.findall(r'^\s*(?:Scenario|Scenario Outline):', result, re.MULTILINE))
    print(f"\n[Summary] Number of scenarios generated: {scenario_count}")
    print(f"\n[Summary] Generation Complete. Duration: {time.time() - start_time:.2f}s")
