# -*- coding: utf-8 -*-
"""命令行入口：手工验证 / 脚本调用，输出纯 JSON。

用法：
  python run_cli.py status
  python run_cli.py sessions --limit 10
  python run_cli.py messages --chat 文件传输助手 --limit 10
  python run_cli.py send-text --to 文件传输助手 --text "hello" [--no-verify]
  python run_cli.py send-file --to 文件传输助手 --path D:\\x\\a.pdf
  python run_cli.py send-image --to 文件传输助手 --path D:\\x\\a.png
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent / "src"))

from wechat_mcp.bridge import BridgeError, run  # noqa: E402
from wechat_mcp.config import CONFIG_HINT, is_allowed, load_config  # noqa: E402


def emit(obj) -> None:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    print(json.dumps(obj, ensure_ascii=False, indent=2, default=str))


def main() -> int:
    ap = argparse.ArgumentParser(prog="wechat-cli")
    sub = ap.add_subparsers(dest="cmd", required=True)

    sub.add_parser("status")

    p = sub.add_parser("sessions")
    p.add_argument("--limit", type=int, default=20)

    p = sub.add_parser("messages")
    p.add_argument("--chat", required=True)
    p.add_argument("--limit", type=int, default=20)

    for name in ("send-text", "send-file", "send-image"):
        p = sub.add_parser(name)
        p.add_argument("--to", required=True)
        if name == "send-text":
            p.add_argument("--text", required=True)
        else:
            p.add_argument("--path", required=True)
        p.add_argument("--no-verify", action="store_true")

    args = ap.parse_args()
    cfg = load_config()

    try:
        if args.cmd == "status":
            out = run("status")
        elif args.cmd == "sessions":
            out = run("list_sessions", limit=args.limit)
        elif args.cmd == "messages":
            out = run("get_messages", chat=args.chat.strip(), limit=args.limit)
        else:
            if not is_allowed(args.to, cfg):
                emit({"ok": False, "error": {"code": "blocked_target", "message": "「%s」不在白名单" % args.to, "hint": CONFIG_HINT}})
                return 3
            verify = not args.no_verify and bool(cfg.get("verify_by_default"))
            if args.cmd == "send-text":
                out = run("send_text", to=args.to.strip(), text=args.text, verify=verify)
            elif args.cmd == "send-file":
                out = run("send_file", to=args.to.strip(), path=args.path, verify=verify)
            else:
                out = run("send_image", to=args.to.strip(), path=args.path, verify=verify)
    except BridgeError as e:
        emit({"ok": False, "error": {"code": e.code, "message": str(e)}})
        return 1

    emit(out)
    return 0 if out.get("ok") else 1


if __name__ == "__main__":
    raise SystemExit(main())