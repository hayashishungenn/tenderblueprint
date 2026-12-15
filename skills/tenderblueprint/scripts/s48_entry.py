#!/usr/bin/env python3
"""兼容转发薄入口：语义化主入口为同目录 ``intent_entry.py``。

保留旧名以避免破坏既有脚本与测试引用。本模块只转发参数与退出码，
不复制解析逻辑；一句话调用核心在包内 ``tenderblueprint.skill``。
运行时定位与错误输出见同目录 ``_runtime.py``。
"""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from intent_entry import main  # noqa: E402

if __name__ == "__main__":
    raise SystemExit(main())
