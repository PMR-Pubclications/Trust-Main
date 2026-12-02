#!/usr/bin/env python3
"""The Librarian's ear: identifies the language being spoken and writes a full transcript script.

  python3 librarian_speech.py audio recording.wav     transcribe, identify the language, translate to English
  python3 librarian_speech.py text "Necesito ayuda"   identify the language of text
Add --out DIR to choose where the transcript script goes (default var/lib/trust/language/transcripts).
Audio needs `faster-whisper` (offline speech recognition that detects the language itself; the model downloads
on first use). Without it, SpeechRecognition is tried once per installed language pack.
Each transcript records the audio hash, language, confidence, timestamped segments, the English translation,
and flags (NON_ENGLISH_SPEECH, LANGUAGE_PACK_MISSING) for the outgoing incident package.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

HERE = Path(__file__).resolve().parent
LOCALES_DIR = HERE / "lib" / "LanguageLibrary" / "locales"
DEFAULT_OUT = Path(os.environ.get("LIBRARIAN_TRANSCRIPTS", HERE / "var" / "lib" / "trust" / "language" / "transcripts"))
VENDOR_PY = HERE / "tts" / "vendor" / "python"
if VENDOR_PY.is_dir() and str(VENDOR_PY) not in sys.path:
    sys.path.insert(0, str(VENDOR_PY))

LANGUAGE_NAMES = {
    "en": "English", "es": "Spanish", "fr": "French", "de": "German", "it": "Italian", "pt": "Portuguese",
    "ru": "Russian", "uk": "Ukrainian", "pl": "Polish", "nl": "Dutch", "sv": "Swedish", "no": "Norwegian",
    "da": "Danish", "fi": "Finnish", "cs": "Czech", "ro": "Romanian", "hu": "Hungarian", "el": "Greek",
    "tr": "Turkish", "ar": "Arabic", "he": "Hebrew", "fa": "Persian", "ur": "Urdu", "hi": "Hindi",
    "bn": "Bengali", "pa": "Punjabi", "ta": "Tamil", "te": "Telugu", "zh": "Chinese", "zh-cn": "Chinese (Simplified)",
    "zh-tw": "Chinese (Traditional)", "ja": "Japanese", "ko": "Korean", "vi": "Vietnamese", "th": "Thai",
    "id": "Indonesian", "tl": "Tagalog", "sw": "Swahili", "so": "Somali", "am": "Amharic", "ne": "Nepali",
}


class SpeechError(RuntimeError):
    pass


def language_name(code: str) -> str:
    return LANGUAGE_NAMES.get(code.lower(), LANGUAGE_NAMES.get(code.lower().split("-")[0], code))


def installed_packs() -> List[str]:
    return sorted(p.stem for p in LOCALES_DIR.glob("*.json")) if LOCALES_DIR.is_dir() else []


def has_pack(code: str) -> bool:
    packs = {p.lower() for p in installed_packs()}
    return code.lower() in packs or code.lower().split("-")[0] in {p.split("-")[0] for p in packs}


def identify_text(text: str) -> List[Dict[str, Any]]:
    """Returns candidate languages, most likely first."""
    try:
        from langdetect import DetectorFactory, detect_langs
    except ImportError:
        raise SpeechError("langdetect is not installed (python3 tts/update.py installs it).")
    DetectorFactory.seed = 0
    if not text.strip():
        raise SpeechError("There is no text to identify.")
    return [{"code": str(c.lang), "name": language_name(str(c.lang)), "confidence": round(c.prob, 4)}
            for c in detect_langs(text)]


def flags_for(code: str) -> List[str]:
    flags = []
    if code.split("-")[0] != "en":
        flags.append("NON_ENGLISH_SPEECH")
    if not has_pack(code):
        flags.append("LANGUAGE_PACK_MISSING")
    return flags


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


def transcribe_whisper(path: Path, model: str) -> Optional[Dict[str, Any]]:
    try:
        from faster_whisper import WhisperModel
    except ImportError:
        return None
    m = WhisperModel(model, compute_type="int8")
    segs, info = m.transcribe(str(path))
    segments = [{"start": round(s.start, 2), "end": round(s.end, 2), "text": s.text.strip()} for s in segs]
    translation = ""
    if info.language != "en":
        tsegs, _ = m.transcribe(str(path), task="translate", language=info.language)
        translation = " ".join(s.text.strip() for s in tsegs)
    return {"backend": f"faster-whisper:{model}", "language": info.language, "confidence": round(info.language_probability, 4),
            "segments": segments, "english_translation": translation}


def transcribe_speech_recognition(path: Path) -> Optional[Dict[str, Any]]:
    """Fallback: tries every installed language pack and keeps the most confident reading."""
    try:
        import speech_recognition as sr
    except ImportError:
        return None
    rec = sr.Recognizer()
    with sr.AudioFile(str(path)) as src:
        audio = rec.record(src)
    best: Optional[Dict[str, Any]] = None
    for code in installed_packs():
        try:
            res = rec.recognize_google(audio, language=code, show_all=True)
        except Exception:
            continue
        alts = res.get("alternative", []) if isinstance(res, dict) else []
        if not alts:
            continue
        conf = float(alts[0].get("confidence", 0.0))
        if not best or conf > best["confidence"]:
            best = {"backend": "speech_recognition:google", "language": code, "confidence": round(conf, 4),
                    "segments": [{"start": None, "end": None, "text": alts[0]["transcript"]}], "english_translation": ""}
    return best


def transcribe(audio: str, model: str = "base", out_dir: Path = DEFAULT_OUT) -> Dict[str, Any]:
    path = Path(audio)
    if not path.is_file():
        raise SpeechError(f"Audio file not found: {audio}")
    result = transcribe_whisper(path, model) or transcribe_speech_recognition(path)
    if not result:
        raise SpeechError("No speech recogniser available. Install faster-whisper (pip install faster-whisper).")
    full = " ".join(s["text"] for s in result["segments"]).strip()
    code = result["language"]
    script = {
        "audio_file": path.name,
        "audio_sha256": sha256_file(path),
        "generated_utc": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "language_code": code,
        "language": language_name(code),
        "confidence": result["confidence"],
        "backend": result["backend"],
        "segments": result["segments"],
        "full_text": full,
        "english_translation": result["english_translation"] or (full if code.split("-")[0] == "en" else ""),
        "flags": flags_for(code),
    }
    out_dir.mkdir(parents=True, exist_ok=True)
    target = out_dir / f"{script['audio_sha256'][:12]}.json"
    target.write_text(json.dumps(script, indent=2, ensure_ascii=False), encoding="utf-8")
    script["script_file"] = str(target)
    return script


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("kind", choices=["audio", "text"])
    p.add_argument("value", nargs="+")
    p.add_argument("--model", default="base")
    p.add_argument("--out", default=str(DEFAULT_OUT))
    a = p.parse_args()
    try:
        if a.kind == "text":
            for c in identify_text(" ".join(a.value)):
                print(f"{c['name']} ({c['code']}): {c['confidence']:.0%}")
        else:
            s = transcribe(a.value[0], a.model, Path(a.out))
            print(f"Language: {s['language']} ({s['confidence']:.0%})  flags: {', '.join(s['flags']) or 'none'}")
            print(f"Transcript: {s['full_text']}")
            if s["english_translation"] and s["language_code"] != "en":
                print(f"English: {s['english_translation']}")
            print(f"Script saved: {s['script_file']}")
    except SpeechError as e:
        sys.exit(str(e))


if __name__ == "__main__":
    main()
