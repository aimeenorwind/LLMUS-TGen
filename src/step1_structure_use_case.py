import requests
import json
import os
import time
import re
import traceback
import prompt
import token_utils

# LLM credentials are supplied at runtime and are never stored in the repository.
LLM_API_URL = os.environ.get("LLM_API_URL", "").strip()
LLM_API_KEY = os.environ.get("LLM_API_KEY", "").strip()

class UATLogic:
    def __init__(self):
        # 定义学术级 Prompt 模板
        self.USE_CASE_PROMPT_TEMPLATE = prompt.USE_CASE_PROMPT
        # 运行期捕获：每次成功调用的 token id 与用量估算
        self.token_ids = []
        self.token_usages = []

    def generate_structured_use_case(self, userstory, acceptance_criteria):
        """
        根据 User Story 和 AC 调用 LLM 生成结构化 Use Case
        """
        start_time = time.time()
        count = 0
        timeout = 4
        
        # 填充 Prompt 模板
        full_prompt = self.USE_CASE_PROMPT_TEMPLATE.format(
            userstory=userstory, 
            acceptance_criteria=acceptance_criteria
        )

        while True:
            try:
                data = {
                    # "modelType": "gpt-5.5", 
                    # "modelType": "google/gemini-3.6-flash",
                    # "modelType": "kimi-k3",
                    "modelType": "claude-opus-4-6",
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
                response = requests.post(LLM_API_URL, headers=headers, json=data, verify=False, timeout=120)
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
                
                print("Usecase_token_id:", token_id)
                print(f"--- Use Case Generated Success (Retry: {count}) ---")
                # print(res)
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

# 示例调用
if __name__ == "__main__":
    uat = UATLogic()
    us = "As an event planner, I want to be able to create and manage multiple events, so that I can keep track of all my projects in one place."
    ac = """
    1.The event planning software should allow me to create and store information for multiple events.
 	2.The software should allow me to customize each event with its own name, date, time, location, and other details.
 	3.The software should allow me to view all my events in a calendar or list view.
 	4.The software should allow me to search and filter events by name, date, or status.
 	5.The software should allow me to add team members or collaborators to each event and assign tasks or responsibilities.
    """
    
    result = uat.generate_structured_use_case(us, ac)
    print(result)
