# -*- coding: utf-8 -*-
"""只运行 LLM-Direct 这一个方法：独立进程、独立日志、独立记录文件。

用法（在 V4 根目录执行）:
    python run_llmdirect.py                # 跑 1 次
    python run_llmdirect.py --repeat 3     # 跑 3 次
    python run_llmdirect.py --tag kimi     # 文件名加 _kimi 后缀
    python run_llmdirect.py --dry-run      # 不调 LLM，自检日志链路（写入 logs/_dryrun）

产物:
    文本日志   logs/llmdirect_<时间戳>.log
    结构化记录 logs/runs_llmdirect.jsonl（每次运行追加一行）
    Excel 汇总 logs/llmdirect.xlsx（每次成功运行追加一行；失败不写）

本脚本只写上面两个文件，可与 run_ours.py / run_autouat.py 同时并行执行。
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from method_runner import run_method

if __name__ == "__main__":
    sys.exit(run_method("llmdirect"))
