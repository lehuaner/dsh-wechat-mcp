# -*- coding: utf-8 -*-
"""离线单测：不需要微信在运行。

运行：  python -m unittest discover -s tests -v
"""
from __future__ import annotations

import asyncio
import sys
import unittest
from pathlib import Path

SRC = Path(__file__).resolve().parents[1] / "src"
sys.path.insert(0, str(SRC))

from wechat_mcp import bridge  # noqa: E402
from wechat_mcp.config import DEFAULT_CONFIG, is_allowed, normalize_target  # noqa: E402
from wechat_mcp.messages import normalize_message  # noqa: E402


class FakeMsg:
    def __init__(self, content="", type="text", is_self=True, sender="我", create_time="1797274104", **kw):
        self.content = content
        self.type = type
        self.is_self = is_self
        self.sender = sender
        self.sender_remark = sender
        self.create_time = create_time
        self.id = kw.get("id", "1")


class TestWhitelist(unittest.TestCase):
    def test_default_allows_filehelper_only(self):
        cfg = dict(DEFAULT_CONFIG)
        self.assertTrue(is_allowed("文件传输助手", cfg))
        self.assertFalse(is_allowed("某个好友", cfg))
        self.assertFalse(is_allowed("", cfg))

    def test_trim_and_case(self):
        self.assertEqual(normalize_target("  文件传输助手 "), "文件传输助手")
        cfg = dict(DEFAULT_CONFIG)
        self.assertTrue(is_allowed("  文件传输助手  ", cfg))

    def test_allow_any_switch(self):
        cfg = dict(DEFAULT_CONFIG, allow_any=True)
        self.assertTrue(is_allowed("任何人", cfg))

    def test_custom_allowlist(self):
        cfg = dict(DEFAULT_CONFIG, allowlist=["张三", "项目群"])
        self.assertTrue(is_allowed("项目群", cfg))
        self.assertFalse(is_allowed("文件传输助手", cfg))


class TestNormalize(unittest.TestCase):
    def test_text(self):
        nm = normalize_message(FakeMsg("你好\n世界"))
        self.assertEqual(nm["type"], "text")
        self.assertEqual(nm["text"], "你好 世界")
        self.assertTrue(nm["is_self"])
        self.assertTrue(nm["time"])

    def test_image_placeholder(self):
        nm = normalize_message(FakeMsg('<?xml version="1.0"?><msg><img length="1"/></msg>', type="image"))
        self.assertEqual(nm["type"], "image")
        self.assertEqual(nm["text"], "[图片]")

    def test_file_card(self):
        raw = '<?xml version="1.0"?>\n<msg>\n\t<appmsg>\n\t\t<title>报告.pdf</title>\n\t</appmsg>\n</msg>'
        nm = normalize_message(FakeMsg(raw, type="other"))
        self.assertEqual(nm["type"], "file")
        self.assertEqual(nm["text"], "报告.pdf")

    def test_link_card(self):
        raw = '<?xml version="1.0"?><msg><appmsg><title>某篇文章标题</title></appmsg></msg>'
        nm = normalize_message(FakeMsg(raw, type="other"))
        self.assertEqual(nm["type"], "link")

    def test_unknown_xml(self):
        nm = normalize_message(FakeMsg('<?xml version="1.0"?><msg><x/></msg>', type="other"))
        self.assertEqual(nm["type"], "other")

    def test_bad_time_does_not_raise(self):
        nm = normalize_message(FakeMsg("x", create_time="abc"))
        self.assertEqual(nm["ts"], 0)
        self.assertEqual(nm["time"], "")


class TestRuntime(unittest.TestCase):
    def test_worker_file_exists(self):
        self.assertTrue(bridge.WORKER.is_file(), bridge.WORKER)

    def test_python_resolvable(self):
        self.assertTrue(Path(bridge.venv_python()).is_file())

    def test_wrapper_script_exists(self):
        self.assertTrue((bridge.REPO_ROOT / "run_server.py").is_file())


class TestMcpSurface(unittest.TestCase):
    def test_tools_registered(self):
        from wechat_mcp.server import mcp

        tools = asyncio.run(mcp.list_tools())
        names = {t.name for t in tools}
        expected = {
            "wechat_status",
            "wechat_list_sessions",
            "wechat_get_messages",
            "wechat_send_text",
            "wechat_send_file",
            "wechat_send_image",
        }
        self.assertTrue(expected.issubset(names), names)

    def test_blocked_target_rejected_before_touching_wechat(self):
        from wechat_mcp.server import wechat_send_text

        out = wechat_send_text("绝不在白名单里的会话", "hi")
        self.assertIn("blocked_target", out)


if __name__ == "__main__":
    unittest.main(verbosity=2)