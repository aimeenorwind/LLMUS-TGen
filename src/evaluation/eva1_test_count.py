#!/usr/bin/env python3
# -*- coding: utf-8 -*-



import numpy as np
from collections import Counter
from scipy.stats import entropy

def evaluate_consistency(counts):
    n = len(counts)
    counts_dict = Counter(counts)
    
    # 1. 众数占比 (Mode Concentration)
    mode_val = counts_dict.most_common(1)[0][0]
    mode_freq = counts_dict.most_common(1)[0][1]
    mode_prob = mode_freq / n
    
    # 2. 信息熵 (Entropy)
    probs = [freq / n for freq in counts_dict.values()]
    ent = entropy(probs, base=2) # 使用 base 2，单位是 bit

    # 3. 标准差 (Standard Deviation) 
    std_dev = np.std(counts)  # 使用总体标准差（若需样本标准差，改为 ddof=1）
    
    return {
        "Mode": mode_val,
        "Mode Probability": f"{mode_prob:.2%}",
        "Entropy (bits)": round(ent, 4),
        "Std Dev": round(std_dev, 4)
    }

# 测试你的两组数据
# data1 = [3, 2, 1, 1, 1, 1, 1, 4, 1, 1]
# data2 = [3, 2, 4, 5, 2, 3, 5, 4, 2, 3]

# print("方法 A (你的预期):", evaluate_consistency(data1))
# print("方法 B (对照组):", evaluate_consistency(data2))