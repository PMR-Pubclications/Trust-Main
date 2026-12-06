from direct_translator import create_librarian_direct_translator
from librarian import Librarian

direct_translate_fn = create_librarian_direct_translator(
    model_name="qwen2.5:14b",
    endpoint_url="http://127.0.0.1:11434/api/chat",
)

bot = Librarian(
    drive_adapter=drive_storage,
    bottom_to_top_search_fn=b2t_search,
    direct_translate_fn=direct_translate_fn,
)





from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
import importlib.util
import json
from pathlib import Path
import sys
from typing import Any, Callable, Dict, List, Optional


def _load_sibling_module(stem_names: List[str]):
    """Loads a sibling Python file in Trust-Main/research even if named with a hyphen."""
    base_dir = Path(__file__).resolve().parent
    for stem in stem_names:
        candidate = base_dir / f"{stem}.py"
        if candidate.exists():
            module_name = stem.replace("-", "_")
            spec = importlib.util.spec_from_file_location(module_name, str(candidate))
            if spec and spec.loader:
                mod = importlib.util.module_from_spec(spec)
                sys.modules[module_name] = mod
                spec.loader.exec_module(mod)
                return mod
    raise FileNotFoundError(f"Could not locate any of {stem_names} in {base_dir}")


# Load copyright-guard.py (supports both copyright-guard.py and copyright_guard.py)
_cg = _load_sibling_module(["copyright-guard", "copyright_guard"])
ProvenanceGuard = _cg.ProvenanceGuard
PrimaryOriginPipeline = _cg.PrimaryOriginPipeline
RetrievalRequest = _cg.RetrievalRequest
SourceWork = _cg.SourceWork


@dataclass
class LibrarianSettings:
    """User-tailored configuration stored in Google Drive: trust-settings/librarian_settings.json"""
    user_id: str = "default_user"
    search_strategy: str = "bottom_to_top"          # Default enforced per Trust-Main/research spec
    predates_copyright_year: int = 1710            # Looks past modern copyright for pre-copyright originals
    forbid_derivative_shortcut: bool = True
    preferred_languages: List[str] = field(default_factory=list)
    preferred_witnesses: Dict[str, str] = field(default_factory=dict)   # e.g., {"OT": "Masoretic", "NT": "SBLGNT"}
    topic_weights: Dict[str, float] = field(default_factory=dict)       # Dynamically learned interest weights
    source_trust_scores: Dict[str, float] = field(default_factory=dict) # Dynamically learned archive reliability
    interaction_history_count: int = 0
    last_updated_utc: str = ""

    def to_json(self) -> str:
        return json.dumps(asdict(self), indent=2, ensure_ascii=False)

    @classmethod
    def from_json(cls, raw: str) -> "LibrarianSettings":
        data = json.loads(raw)
        return cls(**{k: v for k, v in data.items() if k in cls.__dataclass_fields__})


class Librarian:
    """
    AI Research Bot for Trust-Main/research.
    - Defaults to Bottom-to-Top primary-source searching.
    - Enforces copyright-guard.py so pre-copyright originals override modern copyrighted editions.
    - Dynamically learns user research preferences and syncs state to Google Drive:
        * Settings -> Google Drive /trust-settings/librarian_settings.json
        * Outputs  -> Google Drive /research/<timestamp>_<slug>.json
    """

    SETTINGS_FOLDER = "trust-settings"
    SETTINGS_FILENAME = "librarian_settings.json"
    RESEARCH_FOLDER = "research"

    def __init__(
        self,
        drive_adapter: Any,
        bottom_to_top_search_fn: Callable[[str, Dict[str, Any]], List[SourceWork]],
        direct_translate_fn: Callable[[str, str, str], str],
    ) -> None:
        self.drive = drive_adapter
        self.bottom_to_top_search = bottom_to_top_search_fn
        self.translate_direct = direct_translate_fn

        # Load user settings from Google Drive trust-settings/ (provisioned by Trust-Shell onboarding)
        self.settings = self._load_settings_from_drive()

        # Initialize copyright-guard pipeline
        self.guard = ProvenanceGuard(statutory_cutoff_year=self.settings.predates_copyright_year)
        self.pipeline = PrimaryOriginPipeline(
            discover_sources=self._discover_with_bottom_to_top,
            translate_direct=self.translate_direct,
            guard=self.guard,
        )

    # --- Google Drive Persistence (trust-settings/ & research/) ---

    def _load_settings_from_drive(self) -> LibrarianSettings:
        raw = self.drive.read_text_file(
            folder_name=self.SETTINGS_FOLDER,
            file_name=self.SETTINGS_FILENAME,
        )
        if raw:
            return LibrarianSettings.from_json(raw)

        # First-run initialization if Trust-Shell created the folder without the file yet
        default_settings = LibrarianSettings(
            last_updated_utc=datetime.now(timezone.utc).isoformat()
        )
        self._save_settings_to_drive(default_settings)
        return default_settings

    def _save_settings_to_drive(self, settings: Optional[LibrarianSettings] = None) -> None:
        target = settings or self.settings
        target.last_updated_utc = datetime.now(timezone.utc).isoformat()
        self.drive.write_text_file(
            folder_name=self.SETTINGS_FOLDER,
            file_name=self.SETTINGS_FILENAME,
            content=target.to_json(),
            mime_type="application/json",
        )

    def _save_research_artifact(self, query: str, result: Dict[str, Any]) -> str:
        stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
        slug = "".join(c if c.isalnum() else "_" for c in query.lower()).strip("_")[:48]
        filename = f"{stamp}_{slug or 'research'}.json"
        self.drive.write_text_file(
            folder_name=self.RESEARCH_FOLDER,
            file_name=filename,
            content=json.dumps(result, indent=2, ensure_ascii=False),
            mime_type="application/json",
        )
        return f"{self.RESEARCH_FOLDER}/{filename}"

    # --- Bottom-to-Top Search + Provenance Guard ---

    def _discover_with_bottom_to_top(self, query: str) -> List[SourceWork]:
        context = {
            "strategy": self.settings.search_strategy,  # "bottom_to_top"
            "preferred_languages": self.settings.preferred_languages,
            "preferred_witnesses": self.settings.preferred_witnesses,
            "source_trust_scores": self.settings.source_trust_scores,
            "topic_weights": self.settings.topic_weights,
        }
        candidates = self.bottom_to_top_search(query, context)

        # Re-rank candidates using dynamically learned source trust scores while preserving chronology
        return sorted(
            candidates,
            key=lambda w: (
                w.creation_year,
                -self.settings.source_trust_scores.get(w.archive_id or w.title, 0.0),
            ),
        )

    def research(
        self,
        query: str,
        target_language: str = "en",
        save_to_drive: bool = True,
    ) -> Dict[str, Any]:
        req = RetrievalRequest(
            query=query,
            target_language=target_language,
            predates_copyright_year=self.settings.predates_copyright_year,
            forbid_derivative_shortcut=self.settings.forbid_derivative_shortcut,
        )
        resolved = self.pipeline.resolve(req)

        # Update dynamic learning metrics after successful primary-source resolution
        self._learn_from_query(query=query, resolved=resolved)

        if save_to_drive:
            drive_path = self._save_research_artifact(query=query, result=resolved)
            resolved["saved_to_drive"] = drive_path

        return resolved

    # --- Dynamic Preference Learning ---

    def _learn_from_query(self, query: str, resolved: Dict[str, Any]) -> None:
        self.settings.interaction_history_count += 1

        # Reinforce language preference when the user repeatedly researches a source language
        orig_lang = str(resolved.get("original_language", "")).strip()
        if orig_lang and orig_lang not in self.settings.preferred_languages:
            self.settings.preferred_languages.append(orig_lang)

        # Reinforce trust score for the selected primary witness
        title = str(resolved.get("selected_title", "")).strip()
        if title:
            current = self.settings.source_trust_scores.get(title, 0.5)
            self.settings.source_trust_scores[title] = round(min(1.0, current + 0.05), 4)

        # Track keyword weights for future Bottom-to-Top prioritization
        for token in [t.lower() for t in query.split() if len(t) > 3]:
            w = self.settings.topic_weights.get(token, 0.0)
            self.settings.topic_weights[token] = round(w + 0.1, 4)

        self._save_settings_to_drive()

    def record_user_feedback(
        self,
        source_title: str,
        accepted: bool,
        preferred_witness_key: Optional[str] = None,
        preferred_witness_value: Optional[str] = None,
    ) -> None:
        """Explicit feedback hook for Trust-Shell UI buttons (Approve / Reject source)."""
        delta = 0.15 if accepted else -0.25
        current = self.settings.source_trust_scores.get(source_title, 0.5)
        self.settings.source_trust_scores[source_title] = round(
            max(0.0, min(1.0, current + delta)), 4
        )
        if preferred_witness_key and preferred_witness_value:
            self.settings.preferred_witnesses[preferred_witness_key] = preferred_witness_value

        self._save_settings_to_drive()
