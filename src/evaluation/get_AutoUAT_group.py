import re
import step1_structure_use_case as step1
import step2_CFG_paths as step2
import check_use_case as check
import json

def process_autouat_results(runs):
    """
    解析 AutoUAT 的多次运行结果
    返回格式：[[run1_path1, run1_path2...], [run2_path1...]]
    """
    all_runs_paths = []
    
    # 定义需要剔除的干扰词
    noise_pattern = re.compile(r'\b(Given|When|Then|And|But|Feature:|Background:)\b', re.IGNORECASE)

    for run_text in runs:
        current_run_paths = []
        
        # 1. 使用正则表达式切分 Scenario
        # 它会寻找 "Scenario:" 开头的行，并捕获之后的内容
        # scenarios = re.split(r'Scenario:', run_text, flags=re.IGNORECASE)
        scenarios = re.split(r'Scenario(?:\s+Outline)?:', run_text, flags=re.IGNORECASE)
        
        # 第一个块通常是 Feature 或 Background，我们根据需求决定是否忽略
        # 这里处理每一个 Scenario 块
        for chunk in scenarios[1:]:
            if not chunk.strip():
                continue
            
            # 2. 将块按行拆分，提取第一行作为 Title
            lines = [line.strip() for line in chunk.strip().split('\n') if line.strip()]
            if not lines:
                continue
                
            title = lines[0]
            # 剩余行作为步骤内容
            steps_content = " ".join(lines[1:])
            
            # 3. 清洗步骤内容：移除 Given/When/Then 等
            clean_steps = noise_pattern.sub('', steps_content)
            
            # 4. 移除多余的符号（如引号、逗号、星号）
            clean_steps = re.sub(r'[\*#]', '', clean_steps)
            
            # 5. 格式化最终 Path：标题 + 句号 + 清洗后的步骤
            # 使用 split().join() 彻底清除多余的空格和换行
            final_path = f"{title}. {' '.join(clean_steps.split())}"
            
            current_run_paths.append(final_path.strip().lower()) # 转小写利于 SBERT 匹配
            
        all_runs_paths.append(current_run_paths)
        
    return all_runs_paths

# # 获取5次运行结果
# autouat_runs = []
# autouat_runs.append()

# # 执行解析
# autouat_path_groups = process_autouat_results(autouat_runs)

# # --- 打印展示验证 ---
# for i, group in enumerate(autouat_path_groups):
#     print(f"=== Group {i+1} (Run {i+1}) | Total Paths: {len(group)} ===")
#     # 打印前两个 Path 示例
#     for j, path in enumerate(group):
#         print(f"  path{j+1}: {path}")
