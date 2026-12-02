#!/usr/bin/env bash

set -e
set -o pipefail

# Locate absolute script directory
SCRIPT_DIR="$( cd "$( dirname "${BASH_SOURCE[0]}" )" && pwd )"
cd "$SCRIPT_DIR"

echo "[INFO] Building firstResponder module at: $SCRIPT_DIR"

# 1. Ensure vendor directory and AudioVideoEngine-CPP are present
mkdir -p vendor
VENDOR_ENGINE="$SCRIPT_DIR/vendor/AudioVideoEngine-CPP"

if [ ! -f "$VENDOR_ENGINE/CMakeLists.txt" ]; then
    echo "[INFO] Cloning AudioVideoEngine-CPP into $VENDOR_ENGINE..."
    rm -rf "$VENDOR_ENGINE"
    git clone https://github.com/PMR-Pubclications/AudioVideoEngine-CPP.git "$VENDOR_ENGINE"
fi

# 2. Configure CMake inside modules/firstResponder/build
BUILD_DIR="$SCRIPT_DIR/build"
PYTHON_DIR="$SCRIPT_DIR/python"

mkdir -p "$BUILD_DIR"
mkdir -p "$PYTHON_DIR"

cd "$BUILD_DIR"

echo "[INFO] Running CMake build configuration..."
cmake -DCMAKE_BUILD_TYPE=Release ..

NPROC=$(nproc 2>/dev/null || echo 4)
make -j"$NPROC"

# 3. Copy compiled pyboson shared library into modules/firstResponder/python/
PYBOSON_LIB=$(find "$BUILD_DIR" -type f \( -name "pyboson*.so" -o -name "pyboson*.dylib" -o -name "pyboson*.pyd" \) | head -n 1)

if [ -n "$PYBOSON_LIB" ]; then
    cp "$PYBOSON_LIB" "$PYTHON_DIR/"
    echo "[SUCCESS] Shared library copied: $(basename "$PYBOSON_LIB") -> modules/firstResponder/python/"
else
    echo "[ERROR] Compilation finished but pyboson binary missing in build folder."
    exit 1
fi

# Start firstResponder hardware service independently
python3 modules/firstResponder/src/first_responder_daemon.py &

# Start EMS AI service independently
python3 modules/ems/ems_service.py &

# Start Fire service independently
python3 modules/fire/fire_service.py &

# Start Police service independently
python3 modules/police/police_service.py &


mkdir -p modules/Annon/data/Raw/images modules/Annon/data/Raw/texts 
modules/Annon/data/Raw/csv Annon/data/Processed/train
modules/Annon/data/Processed/val 
modules/Annon/data/Processed/test
modules/Annon/data/Annotations/labels modules/Annon/data/Annotations/masks modules/Annon/config 
modules/Annon/scripts/preprocessing modules/Annon/scripts/models
modules/Annon/scripts/training
modules/Annon/scripts/utils
modules/Annon/scripts/deploy
modules/Annon/notebooks Annon/models/saved_models Annon/models/checkpoints Annon/models/export/onnx Annon/logs/training_logs
modules/Annon/logs/results/plots Annon/logs/results/reports
