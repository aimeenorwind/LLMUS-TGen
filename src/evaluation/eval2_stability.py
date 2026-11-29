import numpy as np
import itertools
from sentence_transformers import SentenceTransformer
from scipy.spatial.distance import cdist
from tabulate import tabulate
from scipy.optimize import linear_sum_assignment

# ================= 配置区 =================
SIMILARITY_THRESHOLD = 0.70  # 语义一致性阈值
SBERT_MODEL_NAME = 'all-MiniLM-L6-v2'

class SemanticStabilityEvaluator:
    def __init__(self, threshold=0.80):
        print(f"Loading {SBERT_MODEL_NAME} for semantic analysis...")
        self.model = SentenceTransformer(SBERT_MODEL_NAME)
        self.threshold = threshold

    def calculate_semantic_jaccard(self, set_a, set_b):
        """计算两个 Path 集合之间的语义 Jaccard 相似度"""
        if not set_a and not set_b: return 1.0
        if not set_a or not set_b: return 0.0

        # 获取向量嵌入
        emb_a = self.model.encode(set_a, convert_to_numpy=True, normalize_embeddings=True)
        emb_b = self.model.encode(set_b, convert_to_numpy=True, normalize_embeddings=True)

        # 计算余弦相似度矩阵 (1 - cosine_distance)
        sim_matrix = 1 - cdist(emb_a, emb_b, metric='cosine')
        
        # 贪心匹配最大相似度对
        matched_count = 0
        used_b = set()
        
        # 遍历 A 中的每个 path，看在 B 中是否有相似度 > 阈值且未被占用的匹配
        # Hungarian maximum matching
        row_ind, col_ind = linear_sum_assignment(
            -sim_matrix
        )

        matched_count = 0

        for i, j in zip(row_ind, col_ind):
            if sim_matrix[i, j] >= SIMILARITY_THRESHOLD:
                matched_count += 1

        # Jaccard = 交集 / 并集
        union_size = len(set_a) + len(set_b) - matched_count
        coverage = matched_count / min(
            len(set_a),
            len(set_b)
        )
        return matched_count / union_size if union_size > 0 else 0

    def run_evaluation(self, method_name, path_groups):
        """执行矩阵计算并打印"""
        n = len(path_groups)
        matrix = np.ones((n, n))
        
        # 计算两两之间的相似度
        for i, j in itertools.combinations(range(n), 2):
            sim = self.calculate_semantic_jaccard(path_groups[i], path_groups[j])
            matrix[i, j] = matrix[j, i] = sim

        # 打印矩阵
        headers = [f"Run {k+1}" for k in range(n)]
        table_data = []
        for i in range(n):
            row = [f"Run {i+1}"] + [f"{matrix[i, j]:.4f}" for j in range(n)]
            table_data.append(row)
        
        print(f"\n=== {method_name}: Pairwise Semantic Jaccard Matrix ===")
        print(tabulate(table_data, headers=[""] + headers, tablefmt="grid"))
        
        # 计算稳定性：非对角线元素的平均值
        stability = np.mean(matrix[np.triu_indices(n, k=1)])
        return stability

# ================= 执行评估 =================

# 假设你已经通过 process_autouat_results(autouat_runs) 拿到了 autouat_path_groups
# 并且你也有类似处理后的 our_method_path_groups

# evaluator = SemanticStabilityEvaluator()

# # 计算 AutoUAT 稳定性
# # our_stability = evaluator.run_evaluation("AutoUAT", our_method_path_groups)

# # 计算我们的方法稳定性（这里假设你也处理好了 group）
# our_stability = evaluator.run_evaluation("Our Method", our_method_path_groups)

# print("\n" + "="*40)
# # print(f"AutoUAT Final Stability Score: {our_stability:.4f}")
# print(f"Our Method Final Stability Score: {our_stability:.4f}")
# print("="*40)