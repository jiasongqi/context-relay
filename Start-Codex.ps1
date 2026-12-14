$ErrorActionPreference = 'Stop'
Set-Location -LiteralPath $PSScriptRoot
$python = Join-Path $PSScriptRoot '.venv/Scripts/python.exe'
$config = & $python main.py config --agent Codex
if ($LASTEXITCODE -ne 0) { throw 'Could not generate Codex config' }
codex -c ("mcp_servers.context-relay." + $config[1]) -c ("mcp_servers.context-relay." + $config[2]) @args
