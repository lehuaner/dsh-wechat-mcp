# -*- coding: utf-8 -*-
"""消息归一化：不依赖 wechatauto，方便单测。

worker 与测试共用这一份逻辑，保证"读出来的结构"和"断言的结构"一致。
"""
from __future__ import annotations

import re
import time

APPMSG_TITLE = re.compile(r"<title>(.*?)</title>", re.S)
FILE_NAME = re.compile(r"\.\w{2,5}$")

TYPE_LABEL = {
    "text": "文本",
    "image": "图片",
    "voice": "语音",
    "video": "视频",
    "file": "文件",
    "link": "链接",
    "quote": "引用",
    "system": "系统消息",
    "other": "其他",
}
PLACEHOLDER = {"image": "[图片]", "voice": "[语音]", "video": "[视频]", "quote": "[引用]"}


def clean(text: str, limit: int = 400) -> str:
    if not text:
        return ""
    text = re.sub(r"\s+", " ", str(text)).strip()
    return text[:limit]


def fmt_time(ts_num: int) -> str:
    return time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(ts_num)) if ts_num else ""


def to_int(v) -> int:
    try:
        return int(float(v))
    except Exception:
        return 0


def normalize_message(m) -> dict:
    """把 wechatauto 的消息对象压成稳定结构。"""
    raw = str(getattr(m, "content", "") or "")
    mtype = str(getattr(m, "type", "") or "other")
    is_self = bool(getattr(m, "is_self", False))
    sender = str(getattr(m, "sender_remark", "") or getattr(m, "sender", "") or "")
    ts_num = to_int(getattr(m, "create_time", "") or "")

    stripped = raw.lstrip("\ufeff \r\n\t")
    title_m = APPMSG_TITLE.search(raw)
    title = clean(title_m.group(1), 200) if title_m else ""

    if mtype == "text":
        kind, text = "text", clean(raw, 1000)
    elif mtype in PLACEHOLDER:
        kind, text = mtype, PLACEHOLDER[mtype] + (" " + title if title else "")
    elif title:
        # appmsg 卡片：带扩展名的标题视为文件，其余视为链接/卡片
        kind = "file" if FILE_NAME.search(title) else "link"
        text = title
    elif stripped.startswith("<?xml"):
        kind, text = "other", "（未识别卡片）"
    else:
        kind, text = mtype, clean(raw, 200)

    return {
        "type": kind,
        "type_label": TYPE_LABEL.get(kind, kind),
        "text": text,
        "sender": sender,
        "is_self": is_self,
        "time": fmt_time(ts_num),
        "ts": ts_num,
        "id": str(getattr(m, "id", "") or ""),
    }