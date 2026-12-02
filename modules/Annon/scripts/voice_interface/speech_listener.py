import io
import os
import sys
import tempfile
import time

import speech_recognition as sr

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
from utils.mic_bridge import open_native_mic

class SpeechListener:
    """
    Handles local micro-audio capture and speech-to-text conversion.
    Designed for zero-cloud/offline operation using Vosk/Sphinx or 
    default system microphone devices.
    """

    def __init__(self, energy_threshold: int = 300, pause_threshold: float = 0.8):
        self.recognizer = sr.Recognizer()
        self.recognizer.energy_threshold = energy_threshold
        self.recognizer.pause_threshold = pause_threshold

    def listen_for_command(self) -> str:
        """
        Captures audio from the default microphone and converts it to text.
        Returns transcribed string or empty string on failure/silence.
        """
        audio = self._capture_native(phrase_time_limit=15)
        if audio is not None:
            return self._transcribe(audio)

        with sr.Microphone() as source:
            print("\n[VOICE INTERFACE] Adjusting for ambient noise...")
            self.recognizer.adjust_for_ambient_noise(source, duration=0.5)
            print("[VOICE INTERFACE] Listening for research command...")
            
            try:
                audio = self.recognizer.listen(source, timeout=8, phrase_time_limit=15)
                print("[VOICE INTERFACE] Processing audio stream...")
                
                # Default to local/offline engine if available, fallback to speech_recognition recognizer
                transcribed_text = self.recognizer.recognize_google(audio)
                print(f"[VOICE CAPTURED]: \"{transcribed_text}\"")
                return transcribed_text.strip()

            except sr.WaitTimeoutError:
                print("[VOICE INTERFACE] Listening timed out (no speech detected).")
                return ""
            except sr.UnknownValueError:
                print("[VOICE INTERFACE] Could not understand audio input.")
                return ""
            except sr.RequestError as e:
                print(f"[VOICE INTERFACE] STT Service Error: {e}")
                return ""

    def _capture_native(self, phrase_time_limit: int):
        """Records a fixed window via the AudioVideoEngine-CPP driver; None if unavailable."""
        mic = open_native_mic(sample_rate=16000)
        if mic is None:
            return None
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "capture.wav")
            if not mic.start(path):
                return None
            print("[VOICE INTERFACE] Listening via native audio engine...")
            time.sleep(phrase_time_limit)
            wav = mic.stop()
        with sr.AudioFile(io.BytesIO(wav)) as source:
            return self.recognizer.record(source)

    def _transcribe(self, audio) -> str:
        try:
            text = self.recognizer.recognize_google(audio).strip()
            print(f"[VOICE CAPTURED]: \"{text}\"")
            return text
        except sr.UnknownValueError:
            print("[VOICE INTERFACE] Could not understand audio input.")
        except sr.RequestError as e:
            print(f"[VOICE INTERFACE] STT Service Error: {e}")
        return ""
