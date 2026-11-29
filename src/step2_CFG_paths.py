import networkx as nx
import re
import json
from tabulate import tabulate

class UseCaseCFGEngine:
    def clean_semantic_text(self, text):
        if not text:
            return ""
        text = re.sub(r'\[Ref:.*?\]|\*\*', '', text)
        text = re.sub(r'^(?:AF\d+[:：]\s*|\[Step\s+\d+\]\s*|\d+[\.\s\)]*|If\s+)', '', text, flags=re.IGNORECASE)
        return " ".join(text.split()).strip()

    def _append_path(self, scenario_paths, p, G, scenario_name, last_main_step):
        """辅助方法：统一处理路径的语义化和类型判定"""
        # 判定路径类型：
        # 如果路径终点是主流程最后一步，且路径中没有 AF 节点，则是 Happy Path
        is_happy = (p[-1] == last_main_step and not any("_AF_" in node for node in p))
        
        semantic_path = f"{scenario_name}."
        for n in p:
            node = G.nodes[n]
            # 拼接 Action 和 Expected Response
            action = node.get('label', '')
            expected = node.get('expected', '')
            semantic_path += f" {action}, {expected}."
            
        scenario_paths.append({
            "path_type": "Happy Path" if is_happy else "Exception Path",
            "node_ids": p,
            "semantic_path": semantic_path.strip().lower()
        })
    
    def process_runs(self, use_case_text):
        # 1. 预处理：截断干扰内容
        parts = re.split(r'### Internal Reasoning|The use case consolidates', use_case_text, flags=re.IGNORECASE)
        main_content = parts[0]
        
        # 2. 切分 Scenario
        scenarios = re.split(r'###\s*Scenario', main_content, flags=re.IGNORECASE)
        all_scenarios_data = []

        if len(scenarios) <= 1:
            print("[Warning] No Scenarios found. Check if '### Scenario' exists in text.")
            return []

        for idx, sc_text in enumerate(scenarios[1:], 1):
            G = nx.DiGraph()
            main_flow_nodes = {}
            af_edges = []
            
            # 2.1 提取标题
            first_line = sc_text.strip().split('\n')[0]
            scenario_name = self.clean_semantic_text(re.sub(r'^[:：\s\d]*', '', first_line))
            scenario_id = f"S{idx}"
            
            # 2.2 解析 Main Flow (增强正则：兼容无 -> 的情况)
            main_section = re.search(r'Main Flow:(.*?)(?=(?:Alternative Flows:|$))', sc_text, re.S | re.I)
            if main_section:
                # 正则：匹配编号、Action，以及可选的 -> Response
                steps = re.findall(r'(\d+)[.\s\)]+\s*(.*?)(?:\s*->\s*(.*?))?(?=\s*(?:\d+[.\s\)]+|$))', main_section.group(1), re.S)
                for num, action, response in steps:
                    s_num = int(num)
                    node_id = f"{scenario_id}_Step_{s_num}"
                    res_text = self.clean_semantic_text(response) if response else "system processes action"
                    G.add_node(node_id, 
                               label=self.clean_semantic_text(action), 
                               expected=res_text, 
                               category="MainFlow")
                    main_flow_nodes[s_num] = node_id
            
            # 2.3 解析 Alternative Flows (AF)
            af_section = re.search(r'Alternative Flows:(.*)', sc_text, re.S | re.I)
            if af_section and "None." not in af_section.group(1):
                # af_blocks = re.findall(r'AF(\d+):.*?\n\s*\[Step\s+(\d+)\]\s*If\s+(.*?)\s*->\s*(.*?)(?=\s*(?:AF\d+:|###|---|$))', af_section.group(1), re.S | re.I)
                # 建议修改后的正则（去掉了强制的 If，增加了对开头横线的兼容）
                af_blocks = re.findall(
                    r'(?:-\s*)?AF(\d+):.*?\n\s*\[Step\s+(\d+)\]\s*(?:If\s+)?(.*?)\s*->\s*(.*?)(?=\s*(?:AF\d+:|###|---|$))', 
                    af_section.group(1), 
                    re.S | re.I
                )
                for af_num, ref_step, condition, response in af_blocks:
                    af_node_id = f"{scenario_id}_AF_{af_num}"
                    G.add_node(af_node_id, 
                               label=self.clean_semantic_text(condition), 
                               expected=self.clean_semantic_text(response), 
                               category="AlternativeFlow")
                    ref_node = f"{scenario_id}_Step_{ref_step}"
                    if ref_node in G:
                        af_edges.append((ref_node, af_node_id))

            # 3. 构建图连接
            sorted_steps = sorted(main_flow_nodes.keys())
            # 串联 Main Flow
            for i in range(len(sorted_steps) - 1):
                G.add_edge(main_flow_nodes[sorted_steps[i]], main_flow_nodes[sorted_steps[i+1]], type="next")
            # 连接 AF
            for u, v in af_edges:
                G.add_edge(u, v, type="exception")

            # 4. 路径提取逻辑
            scenario_paths = []
            if sorted_steps:
                start_node = f"{scenario_id}_Step_{sorted_steps[0]}"
                last_main_step = f"{scenario_id}_Step_{max(sorted_steps)}"
                
                # 确定潜在终点：叶子节点 + 主流程最后一步
                leaf_nodes = [n for n, d in G.out_degree() if d == 0]
                potential_targets = set(leaf_nodes) 
                potential_targets.add(last_main_step)
                
                for target in potential_targets:
                    if start_node == target:
                        # 处理单节点路径或起点即终点的情况
                        self._append_path(scenario_paths, [start_node], G, scenario_name, last_main_step)
                    else:
                        # 查找所有简单路径
                        try:
                            paths = list(nx.all_simple_paths(G, source=start_node, target=target))
                            for p in paths:
                                self._append_path(scenario_paths, p, G, scenario_name, last_main_step)
                        except nx.NetworkXNoPath:
                            continue

            # 5. 存储结果
            all_scenarios_data.append({
                "scenario_name": scenario_name,
                "cfg_json": {
                    "scenario": scenario_name,
                    "nodes": [{"id": n, "label": d.get("label"), "expected": d.get("expected"), "type": d.get("category")} for n, d in G.nodes(data=True)],
                    "edges": [{"source": u, "target": v, "type": d.get("type")} for u, v, d in G.edges(data=True)]
                },
                "paths": scenario_paths
            })
            
        return all_scenarios_data
# ================= 运行 =================
# engine = UseCaseCFGEngine()
# 请确保 sample_input 变量存在
# results = engine.process_runs(result) 

# if not results:
#     print("Final result list is empty. Possible regex mismatch.")
# else:
#     for res in results:
#         print(f"\nScenario: {res['scenario_name']}")
#         print(json.dumps(res['cfg_json'], indent=2, ensure_ascii=False))
#         for p in res['paths']:
#             print(f"Path: {p['semantic_path']}")