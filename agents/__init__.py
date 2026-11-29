import os
import sys

# 与 workflow/__init__.py 相同的路径引导，保证单独导入 agents 包也可用
SRC_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "src"))
if SRC_DIR not in sys.path:
    sys.path.insert(0, SRC_DIR)
