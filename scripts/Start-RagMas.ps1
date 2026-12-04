param([switch]$NoOpen, [ValidateRange(1024, 65535)][int]$Port = 8770)
# RAG + 多角色流水线（离线确定性提供方）一键启动。
# 用法：scripts\Start-RagMas.ps1            # 默认端口 8770
#       scripts\Start-RagMas.ps1 -Port 8772 -NoOpen
$ErrorActionPreference = 'Stop'
& (Join-Path $PSScriptRoot 'Start-Demo.ps1') -Mode offline -Port $Port -NoOpen:$NoOpen
