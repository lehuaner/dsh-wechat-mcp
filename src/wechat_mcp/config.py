# -*- coding: utf-8 -*-
"""配置与路径解析。

配置文件：%USERPROFILE%\\.dsh\\wechat-automation\\config.json
运行数据：%LOCALAPPDATA%\\dsh-wechat\\{logs,work}
"""
from __future__ import annotations

import json
import os
from pathlib import Path

DEFAULT_CONFIG: dict = {
    # 是否允许给白名单外的会话发送。默认 False：只允许 allowlist 里的目标。
    "allow_any": False,
    # 允许发送的目标会话名（与微信里显示的会话名完全一致，去掉首尾空格后比较）。
    "allowlist": ["文件传输助手"],
    # 发送后是否回读数据库确认落地。默认开启。
    "verify_by_default": True,
    # 单次操作超时（秒）。图片/文件首次发送较慢，留足余量。
    "timeout_sec": 180,
    # 单条文本最大字符数。
    "max_text_chars": 2000,
    # 单个文件最大体积（MB）。
    "max_file_mb": 100,
    # 获取会话列表时默认条数。
    "default_session_limit": 20,
    # 获取消息时默认条数。
    "default_message_limit": 20,
}

CONFIG_HINT = "配置文件位于 %USERPROFILE%\\.dsh\\wechat-automation\\config.json"


def data_dir() -> Path:
    base = Path(os.environ.get("LOCALAPPDATA") or Path.home() / "AppData" / "Local")
    d = base / "dsh-wechat"
    (d / "logs").mkdir(parents=True, exist_ok=True)
    (d / "work").mkdir(parents=True, exist_ok=True)
    return d


def config_path() -> Path:
    return Path(os.environ.get("USERPROFILE") or Path.home()) / ".dsh" / "wechat-automation" / "config.json"


def load_config(create: bool = True) -> dict:
    p = config_path()
    cfg = dict(DEFAULT_CONFIG)
    if p.exists():
        try:
            raw = json.loads(p.read_text(encoding="utf-8-sig"))
            if isinstance(raw, dict):
                cfg.update(raw)
        except Exception:
            # 配置损坏时不阻断服务，退回默认值（保守：白名单仍生效）
            pass
    elif create:
        try:
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text(json.dumps(DEFAULT_CONFIG, ensure_ascii=False, indent=2), encoding="utf-8")
        except Exception:
            pass
    return cfg


def normalize_target(name: str) -> str:
    return (name or "").strip()


def is_allowed(target: str, cfg: dict) -> bool:
    if cfg.get("allow_any"):
        return True
    t = normalize_target(target)
    allow = {normalize_target(x) for x in (cfg.get("allowlist") or [])}
    return bool(t) and t in allow