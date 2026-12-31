#!/usr/bin/env sh
set -eu

SCRIPT_DIR=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
REPO_ROOT=$(CDPATH= cd -- "$SCRIPT_DIR/.." && pwd)
BUILD_DIR=${AUDIO_ENGINE_BUILD_DIR:-"$REPO_ROOT/build/AudioVideoEngine-CPP"}

cmake -S "$REPO_ROOT" -B "$BUILD_DIR" \
    -DCMAKE_BUILD_TYPE="${CMAKE_BUILD_TYPE:-Release}"
cmake --build "$BUILD_DIR" --parallel
"$BUILD_DIR/vendor/AudioVideoEngine-CPP/audio_video_engine"
