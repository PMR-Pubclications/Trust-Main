#!/usr/bin/env sh
set -eu

SCRIPT_DIR=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
BUILD_DIR=${AUDIO_ENGINE_BUILD_DIR:-"$SCRIPT_DIR/build"}

cmake -S "$SCRIPT_DIR" -B "$BUILD_DIR" -DCMAKE_BUILD_TYPE=Release
cmake --build "$BUILD_DIR" --parallel
"$BUILD_DIR/AudioVideoEngine-CPP/audio_video_engine"
