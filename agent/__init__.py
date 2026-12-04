# -*- coding: utf-8 -*-
"""「启思 ThinkFlow」学科问题求解智能体"""

import sys

# 本项目向下兼容到 Python 3.8（不使用 3.9+ 的语法与标准库 API）。
# 版本过低时直接给出明确提示，避免出现难以定位的 ImportError / AttributeError。
if sys.version_info < (3, 8):
    raise RuntimeError(
        "ThinkFlow 需要 Python 3.8 或更高版本，当前为 %s。"
        "请升级解释器，或改用 `py -3.8 webapp.py` 启动。" % sys.version.split()[0]
    )

__version__ = "1.0.0"
APP_NAME = "启思 ThinkFlow · 学科问题求解智能体"
