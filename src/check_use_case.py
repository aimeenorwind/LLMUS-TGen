import re
import step1_structure_use_case as step1

def quality_control_report(text):
    """
    针对自动化 Pipeline 设计的 Use Case 质量巡检脚本
    返回 report 字典，包含状态和详细错误日志
    """
    report = {
        "status": "PASS",
        "scenarios_count": 0,
        "errors": [],
        "warnings": []
    }

    # 1. 检查是否包含 Scenario 块
    scenario_blocks = re.split(r'### Scenario', text)[1:]
    if not scenario_blocks:
        report["status"] = "FAIL"
        report["errors"].append("CRITICAL: No scenario blocks found. Use '### Scenario' as header.")
        return report
    
    report["scenarios_count"] = len(scenario_blocks)

    for idx, sc_body in enumerate(scenario_blocks, 1):
        context = f"Scenario {idx}"
        
        # --- A. 基础部分检测 ---
        if "Main Flow:" not in sc_body:
            report["errors"].append(f"{context}: Missing 'Main Flow:' section.")
        if "Alternative Flows:" not in sc_body:
            report["errors"].append(f"{context}: Missing 'Alternative Flows:' section.")

        # --- B. Main Flow 深度检测 ---
        main_match = re.search(r'Main Flow:(.*?)(?:Alternative Flows:|$)', sc_body, re.S)
        step_nums = []
        if main_match:
            main_content = main_match.group(1).strip()
            # 匹配步骤行: "1. Action -> Response"
            steps = re.findall(r'^(\d+)\.(.*)', main_content, re.MULTILINE)
            
            if not steps:
                report["errors"].append(f"{context}: Main Flow contains no numbered steps (e.g., '1. ...').")
            else:
                for num_str, content in steps:
                    step_num = int(num_str)
                    step_nums.append(step_num)
                    # 检测 Action -> Response 格式
                    if "->" not in content:
                        report["errors"].append(f"{context}: Step {step_num} missing '->' separator.")
                    # 检测是否带有可追溯标签 [Ref: AC] (作为 Warning)
                    if not re.search(r'\[Ref:.*?\]', content):
                        report["warnings"].append(f"{context}: Step {step_num} missing traceability tag [Ref: AC#].")
                
                # 检测编号连续性
                expected_nums = list(range(1, len(step_nums) + 1))
                if step_nums != expected_nums:
                    report["errors"].append(f"{context}: Steps are not sequential. Found: {step_nums}")

        # --- C. Alternative Flows 深度检测 ---
        af_match = re.search(r'Alternative Flows:(.*)', sc_body, re.S)
        if af_match:
            af_content = af_match.group(1).strip()
            if "None." not in af_content:
                # 检查 AF 标题与锚点数量是否匹配
                af_titles = re.findall(r'AF\d+:', af_content)
                step_anchors = re.findall(r'\[Step\s+(\d+)\]', af_content, re.I)
                
                if len(af_titles) != len(step_anchors):
                    report["errors"].append(f"{context}: Mismatch between AF count and [Step X] anchors.")
                
                # 检查锚点是否指向存在的步骤
                for s_ref in step_anchors:
                    if int(s_ref) not in step_nums:
                        report["errors"].append(f"{context}: AF references undefined Step {s_ref}.")

    if report["errors"]:
        report["status"] = "FAIL"
    
    return report

# --- 测试运行 ---
# qc_results = quality_control_report(result)

# print(f"Final Status: {qc_results['status']}")
# if qc_results['errors']:
#     print("Errors Found:")
#     for err in qc_results['errors']:
#         print(f" - {err}")