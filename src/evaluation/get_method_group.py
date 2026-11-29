import re
import json
from typing import Optional, Tuple, List, Dict, Any

def extract_json_content(raw_text: str) -> Tuple[bool, Optional[str], Optional[str]]:
    """
    从 LLM 返回的文本中提取 JSON 字符串。
    
    Args:
        raw_text: LLM 返回的原始文本
        
    Returns:
        (success, json_str, error_message)
        - success: 是否提取成功
        - json_str: 提取出的 JSON 字符串（成功时返回）
        - error_message: 错误信息（失败时返回）
    """
    if not raw_text or not isinstance(raw_text, str):
        return False, None, "Input is empty or not a string"
    
    # 策略 1: 匹配 markdown 代码块
    # 匹配 ```json ... ``` 或 ``` ... ```
    match = re.search(r'```(?:json)?\s*\n(.*?)\n```', raw_text, re.DOTALL)
    if match:
        return True, match.group(1).strip(), None
    
    # 策略 2: 直接提取 JSON 数组或对象
    # 尝试匹配以 [ 或 { 开头，以 ] 或 } 结尾的内容
    match = re.search(r'(\[.*\]|\{.*\})', raw_text, re.DOTALL)
    if match:
        return True, match.group(1).strip(), None
    
    # 策略 3: 如果以上都不匹配，尝试直接清理后返回原文本
    # 有些 LLM 可能直接返回纯 JSON
    cleaned = raw_text.strip()
    if cleaned.startswith('[') or cleaned.startswith('{'):
        return True, cleaned, None
    
    return False, None, "No JSON content found in the response"


def parse_test_cases(raw_text: str) -> Tuple[bool, List[Dict[str, Any]], str]:
    """
    从 LLM 返回的文本中提取并解析 Test Cases。
    
    Args:
        raw_text: LLM 返回的原始文本
        
    Returns:
        (success, test_cases_list, error_message)
        - success: 是否解析成功
        - test_cases_list: 解析后的 Test Case 列表
        - error_message: 错误信息（失败时返回）
    """
    # 1. 提取 JSON 字符串
    success, json_str, error = extract_json_content(raw_text)
    if not success:
        return False, [], error
    
    # 2. 解析 JSON
    try:
        data = json.loads(json_str)
    except json.JSONDecodeError as e:
        return False, [], f"JSON parse error: {str(e)}"
    
    # 3. 验证是否为列表
    if not isinstance(data, list):
        return False, [], f"Expected a JSON array, got {type(data).__name__}"
    
    return True, data, ""


def extract_test_case_names(test_cases: List[Dict[str, Any]]) -> List[str]:
    """
    从 Test Case 列表中提取用于语义比较的描述文本。
    
    Args:
        test_cases: Test Case 列表（已解析的 JSON）
        
    Returns:
        描述文本列表
    """
    names = []
    for tc in test_cases:
        # 优先使用 DESCRIPTION 字段
        if 'DESCRIPTION' in tc and tc['DESCRIPTION']:
            names.append(tc['DESCRIPTION'])
        # 其次使用 ID
        elif 'ID' in tc:
            names.append(f"TC: {tc['ID']}")
        # 否则用整个 JSON 字符串
        else:
            names.append(json.dumps(tc))
    return names


def count_and_extract_test_cases(raw_text: str) -> Tuple[int, List[str]]:
    """
    一站式函数：提取 Test Cases 并返回数量和描述列表。
    
    Args:
        raw_text: LLM 返回的原始文本
        
    Returns:
        (count, descriptions)
        - count: Test Case 数量（解析失败时返回 0）
        - descriptions: 描述列表（解析失败时返回空列表）
    """
    raw_text = json.dumps(raw_text)
    success, data, error = parse_test_cases(raw_text)
    if not success:
        print(f"Warning: {error}")
        return 0, []
    
    count = len(data)
    descriptions = extract_test_case_names(data)
    return count, descriptions