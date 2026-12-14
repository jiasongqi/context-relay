$ErrorActionPreference = 'Stop'
Set-Location -LiteralPath $PSScriptRoot
if ((Test-Path -LiteralPath ./dashboard.local.json) -and ($args -notcontains "--antigravity")) {
    $workspace = (Get-Content -Raw ./dashboard.local.json | ConvertFrom-Json).antigravity
    & .venv/Scripts/python.exe main.py web --antigravity $workspace @args
} else {
    & .venv/Scripts/python.exe main.py web @args
}
