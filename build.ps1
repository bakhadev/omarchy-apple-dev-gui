# Builds OmarchyAppleDevGUI.exe (a single file with app.py and ogui/ bundled inside) next to this script.
# Needed for a release, or when launcher.py changes; changes to app.py or ogui/ next to the exe apply on restart.
# Requires Python 3.11+ for Windows (py launcher). Output: .\OmarchyAppleDevGUI.exe and its SHA-256.
$ErrorActionPreference = "Stop"
Set-Location $PSScriptRoot
if (-not (Test-Path .venv)) { py -3 -m venv .venv }
.\.venv\Scripts\python -m pip install -q --upgrade pyinstaller
.\.venv\Scripts\pyinstaller --noconfirm --onefile --windowed --name OmarchyAppleDevGUI `
    --distpath . --workpath build --specpath build launcher.py
$hash = (Get-FileHash .\OmarchyAppleDevGUI.exe -Algorithm SHA256).Hash.ToLower()
"$hash  OmarchyAppleDevGUI.exe" | Set-Content -Encoding ascii .\OmarchyAppleDevGUI.exe.sha256
Write-Host "Built: $PSScriptRoot\OmarchyAppleDevGUI.exe"
Write-Host "SHA-256: $hash"
