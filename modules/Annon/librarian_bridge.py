import importlib.util
from pathlib import Path
import sys
from typing import Any, Callable, Dict, Optional


def _load_file_module(module_name: str, file_path: Path):
    """Dynamically loads a standalone .py file without requiring nested Python packages."""
    target = Path(file_path).resolve()
    if not target.exists():
        raise FileNotFoundError(f"Bridge target not found: {target}")
    if module_name in sys.modules:
        return sys.modules[module_name]
    spec = importlib.util.spec_from_file_location(module_name, str(target))
    if spec is None or spec.loader is None:
        raise ImportError(f"Could not create module spec for {target}")
    mod = importlib.util.module_from_spec(spec)
    sys.modules[module_name] = mod
    spec.loader.exec_module(mod)
    return mod


class AnnonLibrarianBridge:
    """
    Self-contained bridge connecting:
      Trust-Main/modules/Annon  --->  Trust-Main/research/Librarian

    Responsibilities:
      1. Resolves Trust-Main/research/Librarian modules dynamically.
      2. Connects Annon's local LLM / Whisper / Piper voice pipeline to Librarian's
         Bottom-to-Top primary-source search and copyright-guard pipeline.
      3. Routes voice or text commands ("research ...", "accept source ...", "reject source ...")
         into Librarian and returns clean spoken/text responses for Annon.
    """

    def __init__(
        self,
        drive_credentials: Any,
        local_model_caller: Optional[Callable[[str, str], str]] = None,
        ollama_model: str = "qwen2.5:14b",
        ollama_url: str = "http://127.0.0.1:11434/api/chat",
        repo_root: Optional[Path] = None,
    ) -> None:
        # Resolve Trust-Main root from Trust-Main/modules/Annon/librarian_bridge.py
        self.repo_root = (
            Path(repo_root).resolve()
            if repo_root
            else Path(__file__).resolve().parents[2]
        )
        self.annon_dir = self.repo_root / "modules" / "Annon"
        self.librarian_dir = self.repo_root / "research" / "Librarian"
        self.data_dir = self.librarian_dir / "data"

        # Load Librarian directory modules dynamically
        self._drive_mod = _load_file_module(
            "librarian_drive_storage", self.librarian_dir / "drive_storage.py"
        )
        self._b2t_mod = _load_file_module(
            "librarian_bottom_to_top", self.librarian_dir / "bottom_to_top.py"
        )
        self._dt_mod = _load_file_module(
            "librarian_direct_translator", self.librarian_dir / "direct_translator.py"
        )
        self._lib_mod = _load_file_module(
            "librarian_core", self.librarian_dir / "librarian.py"
        )

        # Wire Google Drive storage (/trust-settings and /research)
        self.drive_storage = self._drive_mod.GoogleDriveResearchStorage(
            credentials=drive_credentials
        )

        # Wire default Bottom-to-Top primary-source search
        self.b2t_search = self._b2t_mod.build_default_bottom_to_top_search(
            local_data_dir=self.data_dir
        )

        # Wire direct source-to-target translator (uses Annon's local model caller if provided)
        self.direct_translate = self._dt_mod.create_librarian_direct_translator(
            model_name=ollama_model,
            endpoint_url=ollama_url,
            custom_caller=local_model_caller,
        )

        # Instantiate Librarian
        self.bot = self._lib_mod.Librarian(
            drive_adapter=self.drive_storage,
            bottom_to_top_search_fn=self.b2t_search,
            direct_translate_fn=self.direct_translate,
        )
        self._last_result: Optional[Dict[str, Any]] = None

    def query(
        self,
        prompt: str,
        target_language: str = "en",
        save_to_drive: bool = True,
    ) -> Dict[str, Any]:
        """Executes a primary-source research query from Annon through Librarian."""
        result = self.bot.research(
            query=prompt,
            target_language=target_language,
            save_to_drive=save_to_drive,
        )
        self._last_result = result
        return result

    def feedback(
        self,
        accepted: bool,
        source_title: Optional[str] = None,
        witness_key: Optional[str] = None,
        witness_value: Optional[str] = None,
    ) -> Dict[str, Any]:
        """
        Passes explicit user approval/rejection back to Librarian so
        trust-settings/librarian_settings.json updates dynamically.
        Defaults to the most recently returned source if source_title is omitted.
        """
        target_title = source_title or (
            self._last_result.get("selected_title") if self._last_result else None
        )
        if not target_title:
            raise ValueError("No source_title provided and no prior query result exists.")

        self.bot.record_user_feedback(
            source_title=target_title,
            accepted=accepted,
            preferred_witness_key=witness_key,
            preferred_witness_value=witness_value,
        )
        return {
            "source_title": target_title,
            "accepted": accepted,
            "updated_trust_score": self.bot.settings.source_trust_scores.get(target_title),
        }

    def handle_annon_utterance(
        self,
        text: str,
        target_language: str = "en",
    ) -> str:
        """
        Voice-friendly entrypoint for Annon (Whisper STT -> Bridge -> Piper TTS).
        Parses natural spoken commands and returns plain text ready for TTS playback.
        """
        cleaned = (text or "").strip()
        lower = cleaned.lower()

        if lower in ("approve source", "accept source", "good source", "trust this source"):
            fb = self.feedback(accepted=True)
            return (
                f"Recorded approval for {fb['source_title']}. "
                f"Trust score updated to {fb['updated_trust_score']}."
            )

        if lower in ("reject source", "bad source", "distrust this source"):
            fb = self.feedback(accepted=False)
            return (
                f"Recorded rejection for {fb['source_title']}. "
                f"Trust score updated to {fb['updated_trust_score']}."
            )

        # Strip common wake/command prefixes from Annon voice transcripts
        for prefix in ("annon research ", "research ", "look up ", "find primary source for "):
            if lower.startswith(prefix):
                cleaned = cleaned[len(prefix) :].strip()
                break

        res = self.query(prompt=cleaned, target_language=target_language, save_to_drive=True)
        return (
            f"Primary witness: {res['selected_title']} ({res['creation_year']}), "
            f"original language {res['original_language']}. "
            f"{res['resolved_text']}"
        )
