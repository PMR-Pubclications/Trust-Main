#!/usr/bin/env bash
# Installs text-to-speech, OCR and screen-capture tools for Annon-Voice on Linux.
set -euo pipefail
SUDO=""; [ "$(id -u)" -ne 0 ] && SUDO="sudo"
if command -v apt-get >/dev/null; then
  $SUDO apt-get update -qq
  $SUDO apt-get install -y -qq espeak-ng speech-dispatcher tesseract-ocr scrot xclip portaudio19-dev python3-pip
elif command -v dnf >/dev/null; then
  $SUDO dnf install -y espeak-ng speech-dispatcher tesseract scrot xclip portaudio-devel python3-pip
elif command -v pacman >/dev/null; then
  $SUDO pacman -S --noconfirm espeak-ng speech-dispatcher tesseract tesseract-data-eng scrot xclip portaudio python-pip
else
  echo "Unsupported package manager; install espeak-ng, tesseract, scrot and xclip manually." >&2; exit 1
fi
python3 -m pip install --user --break-system-packages -r "$(dirname "$0")/requirements.txt" 2>/dev/null \
  || python3 -m pip install --user -r "$(dirname "$0")/requirements.txt"
