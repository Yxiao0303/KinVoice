param(
    [string]$BaseUrl = 'http://127.0.0.1:11434/v1',
    [string]$Model = 'qwen2.5:14b-instruct',
    [switch]$NoOpen,
    [ValidateRange(1024, 65535)][int]$Port = 8771
)
# 本地模型（Ollama / vLLM / LM Studio）：OpenAI 兼容端点，数据不出本机、无需外部同意。
# 用法：
#   scripts\Start-Local.ps1 -Model qwen2.5:14b-instruct
#   scripts\Start-Local.ps1 -BaseUrl http://127.0.0.1:8000/v1 -Model Qwen2.5-14B-Instruct -Port 8773
# 首次先确认本机端点可用：
#   curl http://127.0.0.1:11434/v1/models
$ErrorActionPreference = 'Stop'
$env:KINVOICE_MODE = 'local'
$env:KINVOICE_API_BASE = $BaseUrl
$env:KINVOICE_MODEL = $Model
$env:KINVOICE_PROVIDER_LABEL = 'Local model'
$env:KINVOICE_PROVIDER_KIND = 'compatible'
$env:KINVOICE_API_KEY = ''
& (Join-Path $PSScriptRoot 'Start-Demo.ps1') -Mode local -Port $Port -NoOpen:$NoOpen
