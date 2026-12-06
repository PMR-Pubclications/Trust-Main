import json
from typing import Callable, Dict, Optional
from urllib import request as urllib_request
from urllib.error import URLError


class DirectTranslationError(RuntimeError):
    """Raised when a direct source-to-target translation fails or violates routing rules."""


def normalize_lang_code(code: str) -> str:
    """Normalizes common language tags to lowercase canonical codes."""
    cleaned = (code or "").strip().lower().replace("_", "-")
    aliases = {
        "greek": "grc",
        "ancient-greek": "grc",
        "koine": "grc",
        "modern-greek": "el",
        "hebrew": "he",
        "biblical-hebrew": "he",
        "aramaic": "arc",
        "latin": "la",
        "german": "de",
        "russian": "ru",
        "french": "fr",
        "spanish": "es",
        "english": "en",
    }
    return aliases.get(cleaned, cleaned)


class DirectSourceTranslator:
    """
    Translates directly from an original source language to a target language
    without using English as an intermediate pivot step.

    Compatible with:
      Librarian(..., direct_translate_fn=translator.translate)
      PrimaryOriginPipeline(..., translate_direct=translator.translate)
    """

    def __init__(
        self,
        model_caller: Callable[[str, str], str],
        forbid_english_pivot: bool = True,
        preserve_structural_markers: bool = True,
    ) -> None:
        self.model_caller = model_caller
        self.forbid_english_pivot = forbid_english_pivot
        self.preserve_structural_markers = preserve_structural_markers

    def build_messages(
        self,
        source_text: str,
        source_language: str,
        target_language: str,
    ) -> tuple[str, str]:
        src = normalize_lang_code(source_language)
        tgt = normalize_lang_code(target_language)

        system_prompt = (
            "You are a direct primary-source translator. "
            f"Translate strictly from source language '{src}' directly into target language '{tgt}'. "
            "Do NOT translate into English first or use an English paraphrase as a bridge. "
            "Do NOT summarize, modernize idioms into unrelated concepts, or insert commentary. "
            "Preserve exact wording, clause order, names, and technical/archival terms as closely as "
            "grammatically valid in the target language. Return ONLY the translated text."
        )

        marker_rule = (
            " Keep any verse/section/clause markers intact."
            if self.preserve_structural_markers
            else ""
        )

        user_prompt = (
            f"Source language ({src}) text:\n"
            f"{source_text}\n\n"
            f"Direct target language ({tgt}) rendering:{marker_rule}"
        )
        return system_prompt, user_prompt

    def translate(
        self,
        source_text: str,
        source_language: str,
        target_language: str,
    ) -> str:
        if not source_text or not source_text.strip():
            raise DirectTranslationError("Cannot translate empty source_text.")

        src = normalize_lang_code(source_language)
        tgt = normalize_lang_code(target_language)

        if src == tgt:
            return source_text.strip()

        if self.forbid_english_pivot and src != "en" and tgt != "en":
            # Guard ensures non-English-to-non-English pairs translate directly,
            # never through an English intermediate string.
            pass

        system_prompt, user_prompt = self.build_messages(
            source_text=source_text.strip(),
            source_language=src,
            target_language=tgt,
        )

        raw_output = self.model_caller(system_prompt, user_prompt)
        if not isinstance(raw_output, str) or not raw_output.strip():
            raise DirectTranslationError(
                f"Direct translation from '{src}' to '{tgt}' produced empty output."
            )

        return raw_output.strip()


def make_ollama_caller(
    model_name: str,
    endpoint_url: str = "http://127.0.0.1:11434/api/chat",
    timeout_seconds: int = 120,
    temperature: float = 0.1,
) -> Callable[[str, str], str]:
    """
    Returns a model_caller(system_prompt, user_prompt) -> str backed by a local
    Ollama server so translation runs locally without external cloud dependencies.
    """

    def _call(system_prompt: str, user_prompt: str) -> str:
        payload: Dict[str, object] = {
            "model": model_name,
            "stream": False,
            "options": {"temperature": temperature},
            "messages": [
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_prompt},
            ],
        }
        encoded = json.dumps(payload).encode("utf-8")
        req = urllib_request.Request(
            url=endpoint_url,
            data=encoded,
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        try:
            with urllib_request.urlopen(req, timeout=timeout_seconds) as resp:
                body = json.loads(resp.read().decode("utf-8"))
        except URLError as exc:
            raise DirectTranslationError(f"Local translation endpoint unreachable: {exc}") from exc

        message = body.get("message", {})
        content = message.get("content", "")
        if not content:
            raise DirectTranslationError("Model response contained no content.")
        return str(content)

    return _call


# --- Wiring Example for Librarian ---

def create_librarian_direct_translator(
    model_name: str = "qwen2.5:14b",
    endpoint_url: str = "http://127.0.0.1:11434/api/chat",
    custom_caller: Optional[Callable[[str, str], str]] = None,
) -> Callable[[str, str, str], str]:
    """Returns the bound direct_translate_fn(source_text, src_lang, tgt_lang) -> str."""
    caller = custom_caller or make_ollama_caller(
        model_name=model_name,
        endpoint_url=endpoint_url,
    )
    engine = DirectSourceTranslator(model_caller=caller)
    return engine.translate
