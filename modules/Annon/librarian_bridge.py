import importlib.util
from pathlib import Path
import re
import sys
from typing import Any, Callable, Dict, Optional


def _load_module(module_name: str, file_path: Path):
    target = file_path.resolve()
    if not target.exists():
        raise FileNotFoundError(f"Required Librarian module not found: {target}")
    if module_name in sys.modules:
        return sys.modules[module_name]
    spec = importlib.util.spec_from_file_location(module_name, str(target))
    if spec is None or spec.loader is None:
        raise ImportError(f"Could not load {target}")
    mod = importlib.util.module_from_spec(spec)
    sys.modules[module_name] = mod
    spec.loader.exec_module(mod)
    return mod


class AnnonLibrarianBridge:
    """Connects Annon to Librarian, preserving a single direct-source research path."""

    def __init__(
        self,
        drive_credentials: Any,
        local_model_caller: Callable[[str, str], str],
        ollama_model: str = "qwen2.5:14b",
        ollama_url: str = "http://127.0.0.1:11434/api/chat",
        repo_root: Optional[Path] = None,
    ) -> None:
        root = (repo_root or Path(__file__).resolve().parents[2]).resolve()
        librarian_dir = root / "research" / "Librarian"

        drive_mod = _load_module("librarian_drive_storage", librarian_dir / "drive_storage.py")
        bottom_mod = _load_module("librarian_bottom_to_top", librarian_dir / "bottom_to_top.py")
        onion_mod = _load_module("librarian_onion_search", librarian_dir / "onion_search.py")
        translator_mod = _load_module("librarian_direct_translator", librarian_dir / "direct_translator.py")
        librarian_mod = _load_module("librarian", librarian_dir / "librarian.py")

        drive_adapter = drive_mod.GoogleDriveResearchStorage(drive_credentials)
        bottom_search = bottom_mod.build_default_bottom_to_top_search(
            local_data_dir=librarian_dir / "data"
        )
        onion = onion_mod.OnionSearchEngine(base_search_fn=bottom_search, cutoff_year=1710)
        direct_translate = translator_mod.create_librarian_direct_translator(
            model_name=ollama_model,
            endpoint_url=ollama_url,
            custom_caller=local_model_caller,
        )

        self.librarian = librarian_mod.Librarian(
            drive_adapter=drive_adapter,
            bottom_to_top_search_fn=onion.peel_and_search,
            direct_translate_fn=direct_translate,
        )
        self.onion = onion
        self._last_result: Optional[Dict[str, Any]] = None

    def handle_annon_utterance(
        self,
        text: str,
        target_language: str = "en",
    ) -> str:
        cleaned = (text or "").strip()
        feedback = re.match(
            r"^(approve|accept|reject|trust|distrust)\s+(?:this\s+)?source(?:\s+(.+))?$",
            cleaned,
            re.IGNORECASE,
        )
        if feedback:
            verb = feedback.group(1).lower()
            supplied_title = (feedback.group(2) or "").strip()
            source_title = supplied_title
            if not source_title and self._last_result:
                source_title = str(self._last_result.get("selected_title", "")).strip()
            if not source_title:
                source_title = "Unknown source"
            accepted = verb in ("approve", "accept", "trust")
            self.librarian.record_user_feedback(source_title=source_title, accepted=accepted)
            return f"{'Approved' if accepted else 'Rejected'} source: {source_title}"

        research_query = re.sub(
            r"^(?:annon\s+)?(?:research|look\s+up|find\s+primary\s+source|"
            r"verify\s+source|pull\s+manuscript|check\s+original)\b[\s,:-]*",
            "",
            cleaned,
            flags=re.IGNORECASE,
        ).strip()
        if not research_query:
            research_query = cleaned

        result = self.librarian.research(
            query=research_query,
            target_language=target_language,
            save_to_drive=True,
        )
        self._last_result = result

        return (
            f"Primary source: {result['selected_title']} "
            f"({result['creation_year']}).\n"
            f"{result['resolved_text']}"
        )
