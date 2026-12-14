# -*- coding: utf-8 -*-
"""Worker：单次微信操作的执行进程。

设计要点
--------
1. 一次调用一个进程：每次操作都重新建立 wechatauto 状态，避免 UIA 句柄、
   会话上下文在长驻进程里残留导致误发。
2. stdout 只输出一行结果 JSON：进程启动时把 fd 1 复制给结果流，再把 fd 1
   重定向到 stderr，这样 wechatauto / uiautomation 的任何 print 都不会污染结果。
3. 入参从 stdin 读 JSON，避免 Windows 命令行对中文/引号的转义问题。
4. 发送前用 ChatInfo 校验当前会话名，杜绝"发到上一次打开的窗口"。
"""
from __future__ import annotations

import json
import os
import sys
import time
import traceback
from pathlib import Path

# ---- 结果通道：先占住 stdout，再把默认 stdout 接到 stderr ----
_RESULT_FD = os.dup(1)
os.dup2(2, 1)
RESULT_OUT = os.fdopen(_RESULT_FD, "w", encoding="utf-8", newline="\n")
sys.stdout = sys.stderr

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from wechat_mcp.messages import clean as _clean  # noqa: E402
from wechat_mcp.messages import fmt_time, normalize_message, to_int  # noqa: E402


# ---------------------------------------------------------------- 环境信息


def _wechat_client_info() -> dict:
    """从运行中的进程读出客户端版本与安装路径，便于排查版本兼容问题。"""
    info = {"running": False, "version": "", "path": ""}
    try:
        import psutil
        import win32api

        for p in psutil.process_iter(["name", "exe"]):
            name = (p.info.get("name") or "").lower()
            exe = p.info.get("exe") or ""
            if name in ("weixin.exe", "wechat.exe") and exe:
                info["running"] = True
                info["path"] = exe
                try:
                    vi = win32api.GetFileVersionInfo(exe, "\\")
                    ms, ls = vi["FileVersionMS"], vi["FileVersionLS"]
                    info["version"] = "%d.%d.%d.%d" % (ms >> 16, ms & 0xFFFF, ls >> 16, ls & 0xFFFF)
                except Exception:
                    pass
                break
    except Exception:
        pass
    return info


# ---------------------------------------------------------------- 具体命令


def _wx():
    import wechatauto as w

    return w, w.WeChat()


def cmd_status(payload):
    w, wx = _wx()
    return {
        "account": (w.list_accounts() or [{}])[0].get("wxid", ""),
        "nickname": getattr(wx, "nickname", None),
        "client": _wechat_client_info(),
        "current_chat": wx.ChatInfo(),
        "library": getattr(w, "__version__", "unknown"),
    }


def cmd_list_sessions(payload):
    _, wx = _wx()
    limit = int(payload.get("limit") or 20)
    rows = []
    for s in wx.GetSession()[:limit]:
        last_ts = to_int(getattr(s, "last_time", "") or "")
        try:
            unread = int(getattr(s, "unread", 0) or 0)
        except Exception:
            unread = 0
        rows.append(
            {
                "name": str(getattr(s, "name", "") or ""),
                "username": str(getattr(s, "username", "") or ""),
                "summary": _clean(getattr(s, "summary", ""), 120),
                "unread": unread,
                "last_time": fmt_time(last_ts),
                "ts": last_ts,
            }
        )
    return {"count": len(rows), "sessions": rows}


def _open_chat(wx, target: str):
    """切到目标会话并校验，避免把消息发到上一次打开的窗口。"""
    wx.ChatWith(target)
    info = wx.ChatInfo() or {}
    got = str(info.get("chat_name", "") or "").strip()
    if got != target.strip():
        raise RuntimeError("会话校验失败：期望「%s」，实际打开了「%s」" % (target, got))
    return info


def cmd_get_messages(payload):
    _, wx = _wx()
    chat = str(payload["chat"]).strip()
    limit = int(payload.get("limit") or 20)
    _open_chat(wx, chat)
    msgs = [normalize_message(m) for m in wx.GetAllMessage()[:limit]]
    msgs.reverse()  # 按时间正序返回，便于阅读
    return {"chat": chat, "count": len(msgs), "messages": msgs}


def _verify_sent(wx, target: str, needle: str, since_ts: int, kind: str) -> dict:
    """回读数据库确认消息真的落到会话里。"""
    deadline = time.time() + 20
    last_err = ""
    while time.time() < deadline:
        time.sleep(1.2)
        try:
            _open_chat(wx, target)
            for m in wx.GetAllMessage()[:8]:
                nm = normalize_message(m)
                if not nm["is_self"] or nm["ts"] < since_ts - 2:
                    continue
                if kind == "text":
                    if needle and needle in nm["text"]:
                        return {"verified": True, "matched": nm}
                elif kind == "image":
                    # 图片消息没有可比的文本，按"我方 + 时间窗 + 类型"确认
                    if nm["type"] == "image":
                        return {"verified": True, "matched": nm}
                elif nm["type"] == kind and needle and needle in nm["text"]:
                    return {"verified": True, "matched": nm}
            last_err = "回读窗口内未找到刚发送的消息"
        except Exception as e:  # 回读失败不影响"已发送"的事实，但要说清楚
            last_err = repr(e)
    return {"verified": False, "reason": last_err or "回读超时"}


def _send(payload, kind: str):
    _, wx = _wx()
    target = str(payload["to"]).strip()
    started = int(time.time())
    _open_chat(wx, target)

    if kind == "text":
        text = str(payload["text"])
        resp = wx.SendMsg(text, who=target)
        needle = text.strip()[:40]
    else:
        path = Path(str(payload["path"]))
        if not path.is_file():
            raise FileNotFoundError("文件不存在：%s" % path)
        max_mb = float(payload.get("_max_file_mb") or 100)
        size_mb = path.stat().st_size / 1048576
        if size_mb > max_mb:
            raise ValueError("文件 %.1fMB 超过上限 %.0fMB" % (size_mb, max_mb))
        resp = wx.SendFiles(str(path), who=target)
        needle = path.name

    ok = bool(getattr(resp, "is_success", False))
    detail = resp.to_dict() if hasattr(resp, "to_dict") else str(resp)
    if not ok:
        raise RuntimeError("发送接口返回失败：%s" % detail)

    out = {"to": target, "kind": kind, "accepted": ok, "response": detail}
    if payload.get("verify"):
        out["verify"] = _verify_sent(wx, target, needle, started, kind)
    return out


def cmd_send_text(payload):
    return _send(payload, "text")


def cmd_send_file(payload):
    return _send(payload, "file")


def cmd_send_image(payload):
    return _send(payload, "image")


COMMANDS = {
    "status": cmd_status,
    "list_sessions": cmd_list_sessions,
    "get_messages": cmd_get_messages,
    "send_text": cmd_send_text,
    "send_file": cmd_send_file,
    "send_image": cmd_send_image,
}


def main() -> int:
    raw = sys.stdin.read()
    t0 = time.time()
    try:
        payload = json.loads(raw or "{}")
    except Exception as e:
        RESULT_OUT.write(json.dumps({"ok": False, "error": {"code": "bad_request", "message": repr(e)}}, ensure_ascii=False) + "\n")
        RESULT_OUT.flush()
        return 2

    cmd = payload.get("cmd")
    fn = COMMANDS.get(cmd)
    if not fn:
        RESULT_OUT.write(json.dumps({"ok": False, "error": {"code": "unknown_command", "message": str(cmd)}}, ensure_ascii=False) + "\n")
        RESULT_OUT.flush()
        return 2

    try:
        data = fn(payload)
        result = {"ok": True, "cmd": cmd, "data": data, "elapsed_ms": int((time.time() - t0) * 1000)}
        code = 0
    except Exception as e:
        traceback.print_exc()
        result = {
            "ok": False,
            "cmd": cmd,
            "error": {"code": type(e).__name__, "message": str(e) or repr(e)},
            "elapsed_ms": int((time.time() - t0) * 1000),
        }
        code = 1

    RESULT_OUT.write(json.dumps(result, ensure_ascii=False, default=str) + "\n")
    RESULT_OUT.flush()
    return code


if __name__ == "__main__":
    sys.exit(main())