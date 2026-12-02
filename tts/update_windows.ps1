# Updates the speech/OCR packages to the latest versions, installed inside the repo (tts\vendor).
$ErrorActionPreference = "Stop"
python "$PSScriptRoot\update.py" @args
exit $LASTEXITCODE
