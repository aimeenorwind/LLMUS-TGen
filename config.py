# ============================================================
# 统一输入配置：agent_main.py / eval_main_agent.py /
# eval_main_autouat.py / eval_main_llmdirect.py 都从这里读取
# User Story (us) 与 Acceptance Criteria (ac)。
# 修改实验输入时，只改这个文件即可。
# ============================================================

us = "As a library member, I want to renew books online, so I can keep them longer without visiting the library."
ac = """
1.The system should provide the option to renew a book that is not overdue and not reserved by another member. 
2.After renewal, the due date should be extended.
"""