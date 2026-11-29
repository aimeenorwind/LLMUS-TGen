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
log_filename = os.path.join(log_dir, f"llmdirect_{datetime.now().strftime('%Y%m%d_%H%M%S')}.log")
log_file = open(log_filename, 'w', encoding='utf-8')

# 重定向标准输出（print 的内容）和标准错误（报错信息）
sys.stdout = Tee(sys.stdout, log_file)
sys.stderr = Tee(sys.stderr, log_file)

if __name__ == '__main__':

    
    # LLM-Direct start============
    # 获取5次运行结果
    llmdirect = LLMDirect.DirectTestGenerator()
    llmdirect_runs = []      # 存储每次运行的 Test Case 描述列表
    llmdirect_counts = []    # 存储每次运行的 Test Case 数量
    
    for run_idx in range(10):
        # 重置本次运行的 token 统计
        llmdirect.token_ids = []
        llmdirect.token_usages = []
        start_time = time.time()
        raw_result = llmdirect.generate_test_cases(us, ac)
        
        # 调用统一函数
        count, descriptions = get_llmdirect_group.count_and_extract_test_cases(raw_result)
        print("=== LLM-Direct Test Cases ===")
        print(descriptions)
        llmdirect_counts.append(count)
        llmdirect_runs.append(descriptions)

        metrics = {
            "llm_calls": len(llmdirect.token_ids),
            "total_tokens": sum(u["total_tokens"] for u in llmdirect.token_usages),
            "tokens_estimated": True,
            "duration_sec": round(time.time() - start_time, 2),
            "tc_count": count,
        }
        append_baseline_record(
            method="llmdirect",
            user_story=us,
            acceptance_criteria=ac,
            token_ids={"llmdirect": list(llmdirect.token_ids)},
            token_usages=list(llmdirect.token_usages),
            metrics=metrics,
            output=raw_result,
        )
        
        print(f"Run {run_idx+1}: {count} test cases")
        print(f"[Summary] Generation Complete. Duration: {time.time() - start_time:.2f}s")
    
    # 数量稳定性评估
    print("LLM-Direct Count Stability:", eva1_test_count.evaluate_consistency(llmdirect_counts))
    
    # 语义稳定性评估
    evaluator = eval2_stability.SemanticStabilityEvaluator()
    llmdirect_stability = evaluator.run_evaluation("LLM-Direct", llmdirect_runs)
    print(f"LLM-Direct Semantic Stability Score: {llmdirect_stability:.4f}")
    
    # LLM-Direct end============
    log_file.close()
