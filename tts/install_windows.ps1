# Installs OCR and extra voices for Annon-Voice on Windows (Windows SAPI is the default speech engine).
$ErrorActionPreference = "Stop"
if (-not (Get-Command winget -ErrorAction SilentlyContinue)) { throw "winget is required (Windows 10 1809+ / 11)." }
winget install --id UB-Mannheim.TesseractOCR -e --accept-source-agreements --accept-package-agreements
winget install --id eSpeak-NG.eSpeak-NG -e --accept-source-agreements --accept-package-agreements
python -m pip install -r "$PSScriptRoot\requirements.txt"
# tesseract is not added to PATH by the installer
$tess = "C:\Program Files\Tesseract-OCR"
if ((Test-Path $tess) -and ($env:Path -notlike "*$tess*")) {
  [Environment]::SetEnvironmentVariable("Path", "$env:Path;$tess", "User")
}
