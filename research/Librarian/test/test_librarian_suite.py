import importlib.util
import json
from pathlib import Path
import sys
from typing import Any, Dict, List, Optional

import pytest


def _load_module(module_name: str, file_path: Path):
    spec = importlib.util.spec_from_file_location(module_name, str(file_path))
    assert spec is not None and spec.loader is not None, f"Could not load spec from {file_path}"
    mod = importlib.util.module_from_spec(spec)
    sys.modules[module_name] = mod
    spec.loader.exec_module(mod)
    return mod


RESEARCH_DIR = Path(__file__).resolve().parent.parent


def _load_copyright_guard():
    for stem in ("copyright-guard", "copyright_guard"):
        candidate = RESEARCH_DIR / f"{stem}.py"
        if candidate.exists():
            return _load_module(stem.replace("-", "_"), candidate)
    raise FileNotFoundError(f"Missing copyright-guard.py or copyright_guard.py in {RESEARCH_DIR}")


_cg_mod = _load_copyright_guard()
ProvenanceGuard = _cg_mod.ProvenanceGuard
RetrievalRequest = _cg_mod.RetrievalRequest
ShortcutViolationError = _cg_mod.ShortcutViolationError
SourceWork = _cg_mod.SourceWork

_dt_mod = _load_module("direct_translator", RESEARCH_DIR / "direct_translator.py")
DirectSourceTranslator = _dt_mod.DirectSourceTranslator
DirectTranslationError = _dt_mod.DirectTranslationError
normalize_lang_code = _dt_mod.normalize_lang_code

_lib_mod = _load_module("librarian", RESEARCH_DIR / "librarian.py")
Librarian = _lib_mod.Librarian
LibrarianSettings = _lib_mod.LibrarianSettings


class InMemoryDriveAdapter:
    """Offline stand-in for GoogleDriveResearchStorage that records folder/file operations."""

    def __init__(self) -> None:
        self.folders: set[str] = set()
        self.files: Dict[tuple[str, str], str] = {}

    def ensure_folder(self, folder_name: str) -> str:
        self.folders.add(folder_name)
        return f"folder_{folder_name}"

    def read_text_file(self, folder_name: str, file_name: str) -> Optional[str]:
        return self.files.get((folder_name, file_name))

    def write_text_file(
        self,
        folder_name: str,
        file_name: str,
        content: str,
        mime_type: str = "application/json",
    ) -> str:
        self.ensure_folder(folder_name)
        self.files[(folder_name, file_name)] = content
        return f"file_{folder_name}_{file_name}"


# --- 1. ProvenanceGuard Tests ---


def test_provenance_guard_selects_pre_copyright_original_over_modern_edition():
    guard = ProvenanceGuard(statutory_cutoff_year=1710)
    req = RetrievalRequest(query="Harmonices Mundi", target_language="en", predates_copyright_year=1710)

    modern = SourceWork(
        title="Modern Annotated English Edition (2022)",
        reference="Harmonices Mundi",
        language="en",
        creation_year=2022,
        is_original_source=False,
        has_copyright_claim=True,
        raw_text="Modern copyrighted text.",
    )
    original = SourceWork(
        title="Linz First Edition (1619)",
        reference="Harmonices Mundi",
        language="la",
        creation_year=1619,
        is_original_source=True,
        has_copyright_claim=False,
        raw_text="Proportio quae est inter binorum quorumcunque Planetarum...",
    )

    selected = guard.select_primary_source([modern, original], req)
    assert selected.title == "Linz First Edition (1619)"
    assert selected.creation_year == 1619
    assert guard.is_older_than_copyright(selected, req.predates_copyright_year) is True


def test_provenance_guard_blocks_shortcut_when_only_modern_derivatives_exist():
    guard = ProvenanceGuard(statutory_cutoff_year=1710)
    req = RetrievalRequest(
        query="Recent Commentary",
        target_language="en",
        predates_copyright_year=1710,
        forbid_derivative_shortcut=True,
    )
    derivative_only = [
        SourceWork(
            title="2020 Derivative Summary",
            reference="Recent Commentary",
            language="en",
            creation_year=2020,
            is_original_source=False,
            has_copyright_claim=True,
            raw_text="Derivative text.",
        )
    ]

    with pytest.raises(ShortcutViolationError):
        guard.select_primary_source(derivative_only, req)


def test_provenance_guard_detects_mismatched_source_payload():
    guard = ProvenanceGuard(statutory_cutoff_year=1710)
    original = SourceWork(
        title="Original German Source",
        reference="Doc 1",
        language="de",
        creation_year=1650,
        is_original_source=True,
        raw_text="Originaler Text in Deutsch.",
    )

    with pytest.raises(ShortcutViolationError):
        guard.verify_no_intermediate_translation(
            selected=original,
            retrieved_text="Tampered or pre-translated English string",
            target_language="en",
        )


# --- 2. DirectSourceTranslator Tests ---


def test_direct_translator_passes_explicit_source_and_target_without_english_pivot():
    captured: Dict[str, str] = {}

    def fake_model_caller(system_prompt: str, user_prompt: str) -> str:
        captured["system"] = system_prompt
        captured["user"] = user_prompt
        return "Прямой перевод с латыни на русский."

    translator = DirectSourceTranslator(model_caller=fake_model_caller)
    output = translator.translate(
        source_text="Corpus omne perseverare in statu suo.",
        source_language="latin",
        target_language="russian",
    )

    assert output == "Прямой перевод с латыни на русский."
    assert normalize_lang_code("latin") == "la"
    assert normalize_lang_code("russian") == "ru"
    assert "Do NOT translate into English first" in captured["system"]
    assert "Source language (la) text:" in captured["user"]
    assert "Direct target language (ru) rendering:" in captured["user"]


def test_direct_translator_returns_verbatim_when_source_equals_target():
    called = False

    def should_not_be_called(system_prompt: str, user_prompt: str) -> str:
        nonlocal called
        called = True
        return "should not run"

    translator = DirectSourceTranslator(model_caller=should_not_be_called)
    text = "Unchanged primary text."
    result = translator.translate(text, source_language="en", target_language="en")

    assert result == text
    assert called is False


def test_direct_translator_rejects_empty_source_text():
    translator = DirectSourceTranslator(model_caller=lambda s, u: "unused")
    with pytest.raises(DirectTranslationError):
        translator.translate("   ", source_language="grc", target_language="en")


# --- 3. Librarian Tests ---


def test_librarian_uses_bottom_to_top_persists_settings_and_saves_research():
    drive = InMemoryDriveAdapter()
    seen_contexts: List[Dict[str, Any]] = []

    def fake_b2t_search(query: str, context: Dict[str, Any]) -> List[SourceWork]:
        seen_contexts.append(context)
        return [
            SourceWork(
                title="Modern Derivative (2024)",
                reference=query,
                language="en",
                creation_year=2024,
                is_original_source=False,
                has_copyright_claim=True,
                raw_text="Modern derivative.",
            ),
            SourceWork(
                title="Early Charter Witness (1215)",
                reference=query,
                language="la",
                creation_year=1215,
                is_original_source=True,
                has_copyright_claim=False,
                raw_text="Lex terrae.",
            ),
        ]

    def fake_direct_translate(src_text: str, src_lang: str, tgt_lang: str) -> str:
        return f"[{src_lang}->{tgt_lang}] {src_text}"

    bot = Librarian(
        drive_adapter=drive,
        bottom_to_top_search_fn=fake_b2t_search,
        direct_translate_fn=fake_direct_translate,
    )

    assert ("trust-settings", "librarian_settings.json") in drive.files

    result = bot.research("charter rights", target_language="en", save_to_drive=True)
    assert seen_contexts[0]["strategy"] == "bottom_to_top"
    assert result["selected_title"] == "Early Charter Witness (1215)"
    assert result["predates_copyright_law"] is True
    assert result["resolved_text"] == "[la->en] Lex terrae."
    assert result["saved_to_drive"].startswith("research/")

    saved_settings = json.loads(drive.files[("trust-settings", "librarian_settings.json")])
    assert saved_settings["interaction_history_count"] == 1
    assert "la" in saved_settings["preferred_languages"]
    assert saved_settings["source_trust_scores"]["Early Charter Witness (1215)"] > 0.5


def test_librarian_records_feedback_and_updates_trust_score():
    drive = InMemoryDriveAdapter()
    bot = Librarian(
        drive_adapter=drive,
        bottom_to_top_search_fn=lambda q, ctx: [],
        direct_translate_fn=lambda t, s, d: t,
    )

    bot.record_user_feedback(
        source_title="Early Charter Witness (1215)",
        accepted=True,
        preferred_witness_key="legal",
        preferred_witness_value="Early Charter Witness",
    )

    assert bot.settings.source_trust_scores["Early Charter Witness (1215)"] == pytest.approx(0.65)
    assert bot.settings.preferred_witnesses["legal"] == "Early Charter Witness"

    bot.record_user_feedback(source_title="Early Charter Witness (1215)", accepted=False)
    assert bot.settings.source_trust_scores["Early Charter Witness (1215)"] == pytest.approx(0.40)
