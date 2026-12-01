# Builds OmarchyAppleDevGUI.exe (a single file with app.py and ogui/ bundled inside) next to this script.
# Needed for a release, or when launcher.py changes; changes to app.py or ogui/ next to the exe apply on restart.
# Requires Python 3.11+ for Windows (py launcher). Output: .\OmarchyAppleDevGUI.exe and its SHA-256.
# Runs the tests first (tests\, pytest) and builds nothing when one fails; -SkipTests skips them.
# The tests that need a Linux bash are skipped on Windows: run `python3 -m pytest` in WSL for those.
param([switch]$SkipTests)
$ErrorActionPreference = "Stop"
Set-Location $PSScriptRoot
if (-not (Test-Path .venv)) { py -3 -m venv .venv }
.\.venv\Scripts\python -m pip install -q --upgrade pyinstaller pytest
if ($LASTEXITCODE -ne 0) { throw "pip install failed" }
if ($SkipTests) {
    Write-Warning "Tests skipped (-SkipTests)"
} else {
    .\.venv\Scripts\python -m pytest -q
    if ($LASTEXITCODE -ne 0) { throw "Tests failed: nothing was built. Fix them, or build anyway with -SkipTests." }
}
# Paths are absolute: PyInstaller resolves relative ones against --specpath (build\).
.\.venv\Scripts\pyinstaller --noconfirm --onefile --windowed --name OmarchyAppleDevGUI `
    --icon "$PSScriptRoot\assets\icon.ico" --add-data "$PSScriptRoot\assets\icon.ico;assets" `
    --distpath . --workpath build --specpath build launcher.py
if ($LASTEXITCODE -ne 0) { throw "PyInstaller failed" }
$hash = (Get-FileHash .\OmarchyAppleDevGUI.exe -Algorithm SHA256).Hash.ToLower()
"$hash  OmarchyAppleDevGUI.exe" | Set-Content -Encoding ascii .\OmarchyAppleDevGUI.exe.sha256
Write-Host "Built: $PSScriptRoot\OmarchyAppleDevGUI.exe"
Write-Host "SHA-256: $hash"
