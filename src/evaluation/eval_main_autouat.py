# 首先添加这几行代码，解决模块导入问题
import os
import sys
# 获取当前文件的目录
current_dir = os.path.dirname(os.path.abspath(__file__))
# 拼接src目录的路径（根据你的项目实际结构调整，核心是找到src的上级目录）
# 假设src和evaluation目录同级，路径拼接示例：
src_parent_dir = os.path.abspath(os.path.join(current_dir, '../'))
# 将路径添加到sys.path
sys.path.append(src_parent_dir)
# V4 项目根目录（用于导入 workflow.run_logger）
root_dir = os.path.abspath(os.path.join(current_dir, '../../'))
sys.path.append(root_dir)

import time
import get_method_group
import get_AutoUAT_group
import get_llmdirect_group
import eva1_test_count
import eval2_stability
import step1_structure_use_case as step1  
import check_use_case as check  
import AutoUAT as AutoUAT
import LLM_direct as LLMDirect
from config import us, ac

import sys
from datetime import datetime
from workflow.run_logger import append_baseline_record

class Tee:
    """同时输出到终端和日志文件"""
    def __init__(self, *files):
        self.files = files

    def write(self, obj):
        for f in self.files:
            f.write(obj)
            f.flush()   # 实时写入，避免程序意外终止时丢失

    def flush(self):
        for f in self.files:
            f.flush()

# 生成带时间戳的日志文件名，统一保存在 V4/logs 目录
log_dir = os.path.join(root_dir, "logs")
os.makedirs(log_dir, exist_ok=True)
log_filename = os.path.join(log_dir, f"autouat_{datetime.now().strftime('%Y%m%d_%H%M%S')}.log")
log_file = open(log_filename, 'w', encoding='utf-8')

# 重定向标准输出（print 的内容）和标准错误（报错信息）
sys.stdout = Tee(sys.stdout, log_file)
sys.stderr = Tee(sys.stderr, log_file)

if __name__ == '__main__':

    
    # AutoUAT start============
    autouat_runs = []
    autouat_counts = []
    run_records = []
    autouat = AutoUAT.UATLogic()
    for run_idx in range(10):
        # 重置本次运行的 token 统计
        autouat.token_ids = []
        autouat.token_usages = []
        start_time = time.time()
        result = autouat.generate_structured_scenarios(us, ac)
        autouat_runs.append(result)
        run_records.append({
            "index": run_idx + 1,
            "output": result,
            "token_ids": list(autouat.token_ids),
            "token_usages": list(autouat.token_usages),
            "duration_sec": round(time.time() - start_time, 2),
        })
        print(result)
        print(f"\n[Summary] Generation Complete. Duration: {time.time() - start_time:.2f}s")
    # 执行解析
    autouat_path_groups = get_AutoUAT_group.process_autouat_results(autouat_runs)

    # --- 打印展示验证 + 逐次运行记录 ---
    for i, group in enumerate(autouat_path_groups):
        print(f"=== Group {i+1} (Run {i+1}) | Total Scenarios: {len(group)} ===")
        autouat_counts.append(len(group))
        record = run_records[i]
        metrics = {
            "llm_calls": len(record["token_ids"]),
            "total_tokens": sum(u["total_tokens"] for u in record["token_usages"]),
            "tokens_estimated": True,
            "duration_sec": record["duration_sec"],
            "scenario_count": len(group),
        }
        append_baseline_record(
            method="autouat",
            user_story=us,
            acceptance_criteria=ac,
            token_ids={"autouat": record["token_ids"]},
            token_usages=record["token_usages"],
            metrics=metrics,
            output=record["output"],
        )
        # 打印 Path 示例
        # for j, path in enumerate(group):
        #     print(f"  path{j+1}: {path}")

    print("AutoUAT:", eva1_test_count.evaluate_consistency(autouat_counts))
    # 计算 AutoUAT 稳定性
    evaluator = eval2_stability.SemanticStabilityEvaluator()
    autouat_stability = evaluator.run_evaluation("AutoUAT", autouat_path_groups)
    print("\n" + "="*40)
    print(f"AutoUAT Final Stability Score: {autouat_stability:.4f}")
    print("="*40)
    # AutoUAT end============
    
    log_file.close()

