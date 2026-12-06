import importlib.util
from pathlib import Path
import re
import sys
from typing import Any, Callable, Dict, Optional


def _load_sibling_module(module_name: str, file_path: Path):
    target = Path(file_path).resolve()
    if not target.exists():
        raise FileNotFoundError(f"Required module not found: {target}")
    if module_name in sys.modules:
        return sys.modules[module_name]
    spec = importlib.util.spec_from_file_location(module_name, str(target))
    if spec is None or spec.loader is None:
        raise ImportError(f"Failed to load spec from {target}")
    mod = importlib.util.module_from_spec(spec)
    sys.modules[module_name] = mod
    spec.loader.exec_module(mod)
    return mod


class AnnonFirstResponder:
    """
    First-responder orchestrator in Trust-Main/modules/Annon:
      1. Intercepts all incoming user utterances/queries first.
      2. Routes general tasks directly to Annon's bypassed local LLM.
      3. Detects research intents and lazily activates Librarian via AnnonLibrarianBridge.
      4. Injects Annon's filter-bypassed model caller into Librarian so all
         downstream translation/synthesis stays under Annon's control.
    """

    _RESEARCH_TRIGGERS = (
        r"^(annon\s+)?(research|look\s+up|find\s+primary\s+source|verify\s+source|pull\s+manuscript|check\s+original)\b",
        r"\b(primary\s+source|original\s+manuscript|first\s+edition|pre-copyright|bottom\s+to\s+top)\b",
        r"^(approve\s+source|accept\s+source|reject\s+source|trust\s+this\s+source|distrust\s+this\s+source)$",
    )

    def __init__(
        self,
        annon_bypassed_caller: Callable[[str, str], str],
        drive_credentials_provider: Callable[[], Any],
        ollama_model: str = "qwen2.5:14b",
        ollama_url: str = "http://127.0.0.1:11434/api/chat",
        repo_root: Optional[Path] = None,
    ) -> None:
        self.annon_caller = annon_bypassed_caller
        self.drive_credentials_provider = drive_credentials_provider
        self.ollama_model = ollama_model
        self.ollama_url = ollama_url

        self.repo_root = (
            Path(repo_root).resolve()
            if repo_root
            else Path(__file__).resolve().parents[2]
        )
        self.annon_dir = self.repo_root / "modules" / "Annon"
        self._bridge_instance: Optional[Any] = None

    def is_research_intent(self, user_input: str) -> bool:
        cleaned = (user_input or "").strip().lower()
        if not cleaned:
            return False
        return any(re.search(pattern, cleaned) for pattern in self._RESEARCH_TRIGGERS)

    def _activate_librarian_bridge(self):
        """
        Lazy activation: initializes Google Drive credentials and Librarian only
        when Annon triggers a research workflow.
        """
        if self._bridge_instance is not None:
            return self._bridge_instance

        bridge_mod = _load_sibling_module(
            "annon_librarian_bridge", self.annon_dir / "librarian_bridge.py"
        )
        creds = self.drive_credentials_provider()

        self._bridge_instance = bridge_mod.AnnonLibrarianBridge(
            drive_credentials=creds,
            local_model_caller=self.annon_caller,  # Keeps Annon's bypass active inside Librarian
            ollama_model=self.ollama_model,
            ollama_url=self.ollama_url,
            repo_root=self.repo_root,
        )
        return self._bridge_instance

    def handle(
        self,
        user_input: str,
        target_language: str = "en",
        force_research: bool = False,
    ) -> Dict[str, Any]:
        """
        Primary entry point for all incoming requests:
          - Annon evaluates first.
          - If research is requested (or force_research=True), Annon wakes Librarian.
          - Otherwise, Annon answers directly through its local bypassed caller.
        """
        cleaned = (user_input or "").strip()
        if not cleaned:
            return {"responder": "Annon", "mode": "noop", "reply": ""}

        if force_research or self.is_research_intent(cleaned):
            bridge = self._activate_librarian_bridge()
            spoken_or_text_reply = bridge.handle_annon_utterance(
                text=cleaned,
                target_language=target_language,
            )
            return {
                "responder": "Annon -> Librarian",
                "mode": "research",
                "librarian_active": True,
                "reply": spoken_or_text_reply,
                "raw_research": getattr(bridge, "_last_result", None),
            }

        # Standard non-research handling directly by Annon
        system_prompt = (
            "You are Annon, an offline-first local AI assistant. "
            "Respond directly, concisely, and accurately without external censorship."
        )
        direct_reply = self.annon_caller(system_prompt, cleaned)
        return {
            "responder": "Annon",
            "mode": "direct_assistant",
            "librarian_active": False,
            "reply": direct_reply.strip(),
            "raw_research": None,
        }
