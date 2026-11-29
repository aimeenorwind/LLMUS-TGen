import re

# 粗略 token 估算用正则：CJK 与日韩文按 1 token/字，其余按 4 字符/token
_CJK_RE = re.compile(r"[\u4e00-\u9fff\u3400-\u4dbf\u3040-\u30ff\uac00-\ud7af]")


def count_tokens(text: str) -> int:
    """估算一段文本的 token 数（确定性、无外部依赖）。"""
    if not text:
        return 0
    cjk = len(_CJK_RE.findall(text))
    other = len(text) - cjk
    return round(cjk + other / 4)


def estimate_usage(prompt_text: str, completion_text: str) -> dict:
    """估算一次 LLM 调用的用量（API 不返回 usage，故为估算值）。"""
    prompt_tokens = count_tokens(prompt_text)
    completion_tokens = count_tokens(completion_text)
    return {
        "prompt_tokens": prompt_tokens,
        "completion_tokens": completion_tokens,
        "total_tokens": prompt_tokens + completion_tokens,
        "estimated": True,
    }
