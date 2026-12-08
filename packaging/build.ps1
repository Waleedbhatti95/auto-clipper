# Builds dist\Clipper\Clipper.exe and dist\Clipper-windows.zip
# Usage (from the project folder):  powershell -ExecutionPolicy Bypass -File packaging\build.ps1
$ErrorActionPreference = "Stop"
Set-Location (Split-Path $PSScriptRoot -Parent)

if (-not (Test-Path .build-venv)) {
  if ($env:CI) { python -m venv .build-venv } else { py -3.12 -m venv .build-venv }
}
$py = ".build-venv\Scripts\python.exe"
& $py -m pip install --upgrade pip
& $py -m pip install -r requirements.txt pyinstaller

& $py packaging\make_icon.py
& $py -m PyInstaller --noconfirm --clean --distpath dist --workpath build packaging\clipper.spec

Copy-Item packaging\README-windows.txt dist\Clipper\README.txt
if (Test-Path dist\Clipper-windows.zip) { Remove-Item dist\Clipper-windows.zip }
# tar.exe (built into Windows 10+) writes standard zips; Compress-Archive in PowerShell 5 uses backslash paths
tar.exe -a -c -f dist\Clipper-windows.zip -C dist Clipper
Write-Host "Built dist\Clipper-windows.zip"
