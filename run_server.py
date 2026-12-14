# -*- coding: utf-8 -*-
"""MCP 服务入口：给 MCP 客户端（DSH 等）用，走 stdio。"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent / "src"))

from wechat_mcp.server import main  # noqa: E402

if __name__ == "__main__":
    main()