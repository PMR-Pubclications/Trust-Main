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

## Staying up to date, installed in the repo

`tts/update.py` (wrappers: `update_linux.sh`, `update_macos.sh`, `update_windows.ps1`) upgrades the packages listed in
`packages.json` to their latest versions and installs them **inside the checkout** at `tts/vendor/`:

- Linux: `.deb` files (plus missing dependencies) are downloaded with apt and unpacked into `tts/vendor/linux`, no root needed except to refresh apt's index.
- macOS: Homebrew upgrades the formulae and the binaries are linked into `tts/vendor/bin`.
- Windows: winget installs into `tts\vendor\windows`, with `.cmd` shims in `tts\vendor\bin`.
- Python packages go to `tts/vendor/python`.

`voice_reader.py` uses `tts/vendor` automatically when it exists. `tts/vendor` is git-ignored (about 150 MB on Linux);
`vendor/versions.json` lists what is installed. The `Annon-Voice TTS Packages` workflow runs the update weekly on Linux, macOS and Windows.
Run `python3 tts/update.py --verify` to check without changing anything.
