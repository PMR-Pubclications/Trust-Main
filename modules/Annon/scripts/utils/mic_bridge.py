"""Microphone bridge: uses the AudioVideoEngine-CPP native ALSA driver when its
Python module (AudioVideoEngineCPP) is importable, otherwise reports unavailable
so callers can fall back to PyAudio.

Build the module from the Trust-Main root:
cmake -S . -B build -DBUILD_PYTHON_BINDINGS=ON
and put the resulting .so on PYTHONPATH or set AUDIO_ENGINE_PATH to its directory.
"""

from __future__ import annotations

import os
import sys
from typing import Optional

_engine_path = os.environ.get("AUDIO_ENGINE_PATH")
if _engine_path and _engine_path not in sys.path:
    sys.path.insert(0, _engine_path)

try:
    import AudioVideoEngineCPP as _engine  # type: ignore
except ImportError:
    _engine = None


class NativeMic:
    def __init__(self, device: str = "default", sample_rate: int = 16000):
        if _engine is None:
            raise RuntimeError("AudioVideoEngineCPP module not found")
        self._driver = _engine.AudioInputDriver(device, sample_rate)

    def available(self) -> bool:
        return self._driver.is_available()

    def start(self, wav_path: str) -> bool:
        return self._driver.start_recording(wav_path)

    def stop(self) -> bytes:
        """Stops capture, writes the WAV file and returns the WAV bytes."""
        return self._driver.stop_recording()

    def last_error(self) -> str:
        return self._driver.last_error()


def native_mic_available() -> bool:
    return _engine is not None


def open_native_mic(device: str = "default", sample_rate: int = 16000) -> Optional[NativeMic]:
    """Returns a ready NativeMic, or None if the module or a capture device is missing."""
    if _engine is None:
        return None
    mic = NativeMic(device, sample_rate)
    return mic if mic.available() else None
