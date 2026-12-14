# -*- coding: utf-8 -*-
"""Bridge：MCP 服务与 worker 进程之间的调用层。

职责
----
* 单实例锁：同一时刻只允许一个微信操作在跑（UIA / 剪贴板都是全局资源）。
* 超时与错误归一：worker 崩溃 / 超时 / 非 JSON 输出都转成结构化错误。
* 审计日志：每次发送记一行 JSONL，便于回溯"什么时候给谁发了什么"。
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
import time
from contextlib import contextmanager
from pathlib import Path

from .config import data_dir, load_config

REPO_ROOT = Path(__file__).resolve().parents[2]
WORKER = REPO_ROOT / "src" / "wechat_mcp" / "worker.py"


class BridgeError(RuntimeError):
    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code


def venv_python() -> str:
    """优先用仓库旁边的稳定 venv，其次退回当前解释器。"""
    env = os.environ.get("WECHAT_MCP_PYTHON")
    if env and Path(env).is_file():
        return env
    cand = data_dir() / "venv" / "Scripts" / "python.exe"
    if cand.is_file():
        return str(cand)
    return sys.executable


# ------------------------------------------------------------------ 单实例锁


@contextmanager
def instance_lock(timeout: float = 120.0):
    lock_path = data_dir() / "wechat.lock"
    fd = os.open(str(lock_path), os.O_CREAT | os.O_RDWR)
    deadline = time.time() + timeout
    got = False
    try:
        import msvcrt

        while time.time() < deadline:
            try:
                msvcrt.locking(fd, msvcrt.LK_NBLCK, 1)
                got = True
                break
            except OSError:
                time.sleep(0.5)
        if not got:
            raise BridgeError("busy", "另一个微信操作仍在进行，请稍后重试（%s）" % lock_path)
        os.lseek(fd, 0, 0)
        os.write(fd, str(os.getpid()).encode())
        yield
    finally:
        if got:
            try:
                import msvcrt

                os.lseek(fd, 0, 0)
                msvcrt.locking(fd, msvcrt.LK_UNLCK, 1)
            except Exception:
                pass
        os.close(fd)


# ------------------------------------------------------------------ 审计日志


def audit(entry: dict) -> None:
    try:
        p = data_dir() / "logs" / "audit.jsonl"
        with p.open("a", encoding="utf-8") as f:
            f.write(json.dumps({"ts": time.strftime("%Y-%m-%d %H:%M:%S"), **entry}, ensure_ascii=False) + "\n")
    except Exception:
        pass


# ------------------------------------------------------------------ 调用


def call(cmd: str, timeout: float | None = None, **params) -> dict:
    cfg = load_config()
    payload = {"cmd": cmd, **params, "_max_file_mb": cfg.get("max_file_mb")}
    if timeout is None:
        timeout = float(cfg.get("timeout_sec") or 180)

    py = venv_python()
    work = data_dir() / "work"
    env = dict(os.environ)
    env.update({"PYTHONIOENCODING": "utf-8", "PYTHONUTF8": "1"})

    t0 = time.time()
    try:
        proc = subprocess.run(
            [py, str(WORKER)],
            input=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
            capture_output=True,
            cwd=str(work),
            env=env,
            timeout=timeout,
        )
    except subprocess.TimeoutExpired:
        raise BridgeError("timeout", "操作超过 %d 秒未返回（微信窗口是否被最小化或被占用？）" % timeout)

    out = proc.stdout.decode("utf-8", "replace").strip()
    err = proc.stderr.decode("utf-8", "replace").strip()
    line = ""
    for ln in reversed(out.splitlines()):
        if ln.strip().startswith("{"):
            line = ln.strip()
            break
    if not line:
        tail = (err or out or "").strip().splitlines()[-6:]
        raise BridgeError("worker_crashed", "worker 没有返回结果：" + " | ".join(tail))

    try:
        result = json.loads(line)
    except Exception as e:
        raise BridgeError("bad_worker_output", "worker 输出无法解析：%r" % (e,))

    result["elapsed_ms"] = int((time.time() - t0) * 1000)
    if cmd.startswith("send_"):
        v = ((result.get("data") or {}).get("verify") or {}) if isinstance(result.get("data"), dict) else {}
        summary = {"verified": v.get("verified")}
        if v.get("reason"):
            summary["reason"] = v["reason"]
        audit(
            {
                "cmd": cmd,
                "ok": bool(result.get("ok")),
                "to": params.get("to"),
                "text": (params.get("text") or "")[:200],
                "path": params.get("path"),
                "verify": summary,
                "elapsed_ms": result["elapsed_ms"],
            }
        )
    return result


def run(cmd: str, timeout: float | None = None, **params) -> dict:
    """带锁执行；返回 worker 的结构化结果，失败时抛 BridgeError。"""
    with instance_lock():
        result = call(cmd, timeout=timeout, **params)
    if not result.get("ok"):
        err = result.get("error") or {}
        raise BridgeError(err.get("code", "worker_error"), err.get("message", "未知错误"))
    return result