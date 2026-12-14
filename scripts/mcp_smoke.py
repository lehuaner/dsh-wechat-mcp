# -*- coding: utf-8 -*-
"""MCP 端到端冒烟测试：用真实 MCP 客户端连本项目，列出工具并调 wechat_status。

用法：
  python scripts/mcp_smoke.py            # 只列工具 + status（只读）
  python scripts/mcp_smoke.py --send     # 额外给白名单首个目标发一条文本
"""
from __future__ import annotations

import asyncio
import json
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / "src"))

from mcp import ClientSession, StdioServerParameters  # noqa: E402
from mcp.client.stdio import stdio_client  # noqa: E402

from wechat_mcp.bridge import venv_python  # noqa: E402
from wechat_mcp.config import load_config  # noqa: E402


async def main(send: bool) -> int:
    params = StdioServerParameters(
        command=venv_python(),
        args=[str(REPO / "run_server.py")],
        cwd=str(REPO),
    )
    async with stdio_client(params) as (read, write):
        async with ClientSession(read, write) as session:
            init = await session.initialize()
            info = getattr(init, "server_info", None) or getattr(init, "serverInfo", None)
            print("server:", getattr(info, "name", "?"), getattr(info, "version", "?"))

            tools = (await session.list_tools()).tools
            print("tools:", ", ".join(t.name for t in tools))

            res = await session.call_tool("wechat_status", {})
            payload = json.loads(res.content[0].text)
            print("status ok:", payload.get("ok"), "| nickname:", payload.get("nickname"),
                  "| wechat:", (payload.get("client") or {}).get("version"))

            if send:
                target = (load_config().get("allowlist") or ["文件传输助手"])[0]
                res = await session.call_tool(
                    "wechat_send_text",
                    {"to": target, "text": "【MCP 冒烟】链路打通"},
                )
                out = json.loads(res.content[0].text)
                print("send ok:", out.get("ok"), "| verify:", (out.get("verify") or {}).get("verified"))
                if not out.get("ok"):
                    print(json.dumps(out, ensure_ascii=False, indent=2))
                    return 1
    return 0


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    raise SystemExit(asyncio.run(main("--send" in sys.argv)))