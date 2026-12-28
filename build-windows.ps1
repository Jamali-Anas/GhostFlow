$ErrorActionPreference = "Stop"
Set-Location $PSScriptRoot
py -3 -m venv .venv
& .\.venv\Scripts\python.exe -m pip install -r requirements-build.txt
& .\.venv\Scripts\python.exe portable.py --self-test
& .\.venv\Scripts\python.exe build.py
Write-Host "GhostFlow.exe: dist\GhostFlow\GhostFlow.exe (keep the entire folder)"
