# 一键安装：创建稳定 venv 并安装依赖
# 用法：  pwsh -File scripts\setup.ps1
#         pwsh -File scripts\setup.ps1 -Python "C:\Python312\python.exe"
param(
    [string]$Python = "python",
    [string]$DataDir = (Join-Path $env:LOCALAPPDATA "dsh-wechat")
)

$ErrorActionPreference = "Stop"
$repo = Split-Path -Parent $PSScriptRoot

Write-Host "[1/4] 数据目录: $DataDir"
New-Item -ItemType Directory -Force -Path $DataDir, "$DataDir\logs", "$DataDir\work" | Out-Null

$venv = Join-Path $DataDir "venv"
if (-not (Test-Path (Join-Path $venv "Scripts\python.exe"))) {
    Write-Host "[2/4] 创建 venv"
    & $Python -m venv $venv
} else {
    Write-Host "[2/4] venv 已存在，跳过"
}

$py = Join-Path $venv "Scripts\python.exe"
Write-Host "[3/4] 安装依赖"
& $py -m pip install -q --upgrade pip
& $py -m pip install -r (Join-Path $repo "requirements.txt")

Write-Host "[4/4] 生成默认配置"
$cfgDir = Join-Path $env:USERPROFILE ".dsh\wechat-automation"
$cfg = Join-Path $cfgDir "config.json"
if (-not (Test-Path $cfg)) {
    New-Item -ItemType Directory -Force -Path $cfgDir | Out-Null
    @'
{
  "allow_any": false,
  "allowlist": ["文件传输助手"],
  "verify_by_default": true,
  "timeout_sec": 180,
  "max_text_chars": 2000,
  "max_file_mb": 100,
  "default_session_limit": 20,
  "default_message_limit": 20
}
'@ | Set-Content -Path $cfg -Encoding UTF8
    Write-Host "      已写入 $cfg"
} else {
    Write-Host "      已存在，保留原配置：$cfg"
}

Write-Host ""
Write-Host "完成。自检："
Write-Host "  & '$py' '$repo\run_cli.py' status"
Write-Host "  & '$py' '$repo\scripts\mcp_smoke.py'"
Write-Host ""
Write-Host "MCP 客户端配置片段（~/.dsh/mcp.json 的 mcpServers 下）："
Write-Host (@"
    "wechat": {
      "command": "$($py -replace '\\','\\\\')",
      "args": ["$((Join-Path $repo 'run_server.py') -replace '\\','\\\\')"]
    }
"@)