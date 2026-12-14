# dsh-wechat-mcp

把**本机已登录的微信桌面客户端**暴露成 agent 可调用的 MCP 工具：读会话、读消息、发文本 / 图片 / 文件。

适用于 Windows + 微信 4.x（本项目在 **微信 4.2.1.11** 上实测通过）。不依赖任何网页协议、不注入 DLL，全部在本机通过「本地数据库解密读取 + UI Automation / OCR 混合操作」完成。

---

## 为什么不是普通的 UI 自动化

微信 4.x 把界面换成了 Qt Quick 自绘，对 UI Automation 只暴露一个空壳窗口（`Qt51514QWindowIcon` + 两个空 Pane），所以老 wxauto 那套"遍历控件树点按钮"在 4.x 上直接失效。实测本机微信的 UIA 树只有 3 个节点。

因此本项目的能力来自两条互补的路径：

| 能力 | 实现 |
| --- | --- |
| 读会话、读消息 | 解密 `xwechat_files/.../db_storage/` 下的 SQLCipher 数据库 |
| 发消息、发文件 | 热激活 Qt 无障碍门后走 UIA，失败降级到坐标 + OCR |

底层库是 [`wechatauto-replica`](https://pypi.org/project/wechatauto-replica/)（v1.3.0.9，官方声明验证过 4.1.12 ~ 4.2.1.52）。

---

## 架构

```
MCP 客户端 (DSH)
      │ stdio (JSON-RPC)
      ▼
run_server.py → wechat_mcp/server.py        ← 工具定义 + 白名单 + 审计
      │ 每次调用起一个进程
      ▼
wechat_mcp/bridge.py                        ← 单实例锁 / 超时 / 错误归一
      │ subprocess + stdin JSON
      ▼
wechat_mcp/worker.py                        ← 真正调 wechatauto
      │ stdout 只回一行 JSON
      ▼
微信客户端 + 本地数据库
```

三个刻意的设计决定：

1. **一次操作一个进程。** UIA 句柄、当前会话、剪贴板都是全局状态，长驻进程里残留最容易"发错人"。每次重开进程代价约 1.3s，换来状态干净。
2. **worker 启动时先把 fd 1 抢下来存着，再把 stdout 重定向到 stderr。** wechatauto / uiautomation 会往 stdout 打日志，直接接 MCP 会污染协议流导致客户端解析失败。
3. **发送前用 `ChatInfo()` 校验会话名。** 只有确认"当前打开的就是目标会话"才发，否则报 `会话校验失败` 并中止。

---

## 安装

```powershell
pwsh -File scripts\setup.ps1
```

脚本会做四件事：建 `%LOCALAPPDATA%\dsh-wechat\venv`、装依赖、建 `logs/` 与 `work/`、写默认配置。

前置条件：Windows 10/11、Python 3.10+、微信桌面客户端已登录。

## 接入 DSH

在 `~/.dsh/mcp.json` 的 `mcpServers` 下加一段（路径按实际填写）：

```json
{
  "mcpServers": {
    "wechat": {
      "command": "C:\\Users\\<你>\\AppData\\Local\\dsh-wechat\\venv\\Scripts\\python.exe",
      "args": ["D:\\Code\\Project\\未知\\dsh-plugins\\dsh-wechat-mcp\\run_server.py"]
    }
  }
}
```

改完需要重启 DSH 才会加载。任何兼容 MCP 的客户端（Claude Desktop、Cherry Studio 等）都可以用同样这段配置。

---

## 工具

| 工具 | 参数 | 说明 |
| --- | --- | --- |
| `wechat_status` | — | 账号、昵称、客户端版本、当前窗口、白名单。排查问题先调它 |
| `wechat_list_sessions` | `limit=20` | 最近会话：名称、摘要、未读数、最后消息时间 |
| `wechat_get_messages` | `chat`, `limit=20` | 读消息，按时间正序；XML 卡片会被压成「文件 / 链接」+ 标题 |
| `wechat_send_text` | `to`, `text`, `verify` | 发文本 |
| `wechat_send_file` | `to`, `path`, `verify` | 发任意文件 |
| `wechat_send_image` | `to`, `path`, `verify` | 发图片 |

`verify` 默认取配置里的 `verify_by_default`（true）：发送后回读数据库，确认消息真的落到了会话里。返回值里 `verify.verified` 才是"送达"的可靠依据 —— 发送接口返回 `accepted: true` 只代表 UI 操作完成。

## 命令行

不接 MCP 也能直接用，输出纯 JSON：

```powershell
python run_cli.py status
python run_cli.py sessions --limit 10
python run_cli.py messages --chat 文件传输助手 --limit 10
python run_cli.py send-text --to 文件传输助手 --text "hello"
python run_cli.py send-file --to 文件传输助手 --path D:\tmp\a.pdf
python run_cli.py send-image --to 文件传输助手 --path D:\tmp\a.png
```

## 配置

`%USERPROFILE%\.dsh\wechat-automation\config.json`

| 字段 | 默认 | 说明 |
| --- | --- | --- |
| `allow_any` | `false` | 是否允许发给白名单外的会话 |
| `allowlist` | `["文件传输助手"]` | 允许发送的会话名（与微信显示名一致，去首尾空格后比对） |
| `verify_by_default` | `true` | 发送后是否回读校验 |
| `timeout_sec` | `180` | 单次操作超时 |
| `max_text_chars` | `2000` | 单条文本上限 |
| `max_file_mb` | `100` | 单文件体积上限 |

白名单是**服务端强制**的：即使 agent 传了别的会话名，也会在进入 worker 之前被拒（`blocked_target`），不会唤起任何界面操作。

---

## 安全设计

- **白名单前置拦截。** 未列入 `allowlist` 的目标直接拒绝，不触碰微信。
- **会话名二次校验。** 切窗口后比对 `ChatInfo().chat_name`，不一致就中止，不会"发到上次打开的窗口"。
- **单实例锁。** `%LOCALAPPDATA%\dsh-wechat\wechat.lock` 保证同一时刻只有一个操作占用窗口和剪贴板。
- **审计日志。** 每次发送追加一行到 `%LOCALAPPDATA%\dsh-wechat\logs\audit.jsonl`：时间、命令、目标、文本前 200 字、路径、回读结果、耗时。
- **不注入、不 Hook。** 全程只做本机 UI 操作与本地数据库读取，不改微信进程内存、不改协议。

## 已知限制

- **会抢占前台窗口和剪贴板。** 图片/文件走剪贴板粘贴，执行期间不要操作键盘鼠标；微信窗口最小化会失败。
- **一次只能跑一个操作。** 并发请求会被锁挡住，返回 `busy`。
- **耗时。** 读消息约 1.5–7s（首次要解数据库），带校验的发送约 13–26s。
- **微信小版本升级可能失效。** UIA 无障碍门的 RVA、OCR 布局常量都绑版本，升级后需要等 wechatauto-replica 适配或重新校准。升级后先跑 `run_cli.py status` 和一次文本发送验证。
- **数据库读取要求微信在运行且已登录。**
- 本项目只适合操作**本人账号、本人设备**；批量营销、陌生人触达这类用法既违反微信条款也容易触发风控。

## 测试

```powershell
$py = "$env:LOCALAPPDATA\dsh-wechat\venv\Scripts\python.exe"
& $py -m unittest discover -s tests -v      # 15 项离线单测，不需要微信
& $py scripts\mcp_smoke.py                  # MCP 端到端：列工具 + status（只读）
& $py scripts\mcp_smoke.py --send           # 额外发一条文本给白名单首个目标
```

离线单测覆盖：白名单判定、消息归一化（文本 / 图片 / 文件卡片 / 链接 / 未知 XML / 坏时间戳）、运行时路径、MCP 工具注册、越权目标拦截。

## 目录

```
dsh-wechat-mcp/
├─ run_server.py          # MCP stdio 入口
├─ run_cli.py             # 命令行入口
├─ requirements.txt
├─ scripts/
│  ├─ setup.ps1           # 一键安装
│  └─ mcp_smoke.py        # MCP 端到端冒烟
├─ src/wechat_mcp/
│  ├─ server.py           # 工具定义、白名单、审计
│  ├─ bridge.py           # 锁、超时、错误归一、审计写入
│  ├─ worker.py           # wechatauto 调用方（单次进程）
│  ├─ messages.py         # 消息归一化（纯逻辑，可单测）
│  └─ config.py           # 配置与路径
└─ tests/test_offline.py
```

## License

MIT。底层 `wechatauto-replica` 为其作者版权，遵循其自身许可。