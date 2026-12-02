# Annon-Voice text-to-speech packages

Installers for the speech and OCR tools `voice_reader.py` / `voice_universal.py` use.
Run `python3 tts/install.py` (any OS), or the script for your system:

| OS | Script | Speech engine | OCR |
|----|--------|---------------|-----|
| Linux | `install_linux.sh` (apt, dnf, pacman) | espeak-ng, speech-dispatcher | tesseract |
| macOS | `install_macos.sh` (Homebrew) | built-in `say`, plus espeak-ng | tesseract |
| Windows | `install_windows.ps1` (winget) | built-in SAPI, plus eSpeak NG | Tesseract |

`python3 tts/install.py --verify-only` checks what is installed without changing anything.
Python packages are listed in `requirements.txt`. Packages are fetched from the OS package manager, not stored in git.
