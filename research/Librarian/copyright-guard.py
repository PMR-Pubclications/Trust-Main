from dataclasses import dataclass, field
from datetime import date
import re
from typing import Callable, Dict, List, Optional


class ShortcutViolationError(RuntimeError):
    """Raised when a pipeline attempts to stop at a modern copyrighted derivative
    instead of pulling an available pre-copyright or public-domain original source."""


class SourceVerificationError(ValueError):
    """Raised when the retrieved source fails provenance, language, or age checks."""


@dataclass(frozen=True)
class SourceWork:
    """Represents a specific version/witness of a work in a provenance chain."""
    title: str
    reference: str
    language: str                   # ISO 639-1 / 639-3 code (e.g., 'el', 'grc', 'de', 'la', 'en', 'ru')
    creation_year: int              # Negative values for BCE (e.g., -700), positive for CE (e.g., 1787)
    is_original_source: bool        # True if this is the primary/original text rather than a derivative
    raw_text: Optional[str] = None
    has_copyright_claim: bool = False
    archive_id: str = ""
    metadata: Dict[str, str] = field(default_factory=dict)


@dataclass(frozen=True)
class RetrievalRequest:
    query: str
    target_language: str = "en"
    # Default statutory cutoff (e.g., Statute of Anne 1710, or rolling US/international PD threshold)
    predates_copyright_year: int = 1710
    forbid_derivative_shortcut: bool = True


class ProvenanceGuard:
    """
    Looks past surface copyright claims on modern editions/translations to find
    whether an original source predating copyright law exists, and forces the
    pipeline to pull and translate directly from that primary source.
    """

    def __init__(self, statutory_cutoff_year: int = 1710) -> None:
        self.statutory_cutoff_year = statutory_cutoff_year

    def is_older_than_copyright(self, work: SourceWork, cutoff_year: Optional[int] = None) -> bool:
        threshold = cutoff_year if cutoff_year is not None else self.statutory_cutoff_year
        return work.creation_year < threshold

    def select_primary_source(
        self,
        candidates: List[SourceWork],
        req: RetrievalRequest,
    ) -> SourceWork:
        if not candidates:
            raise SourceVerificationError(f"No source candidates found for '{req.query}'.")

        # Sort oldest first so earliest primary witnesses are evaluated before modern editions
        ordered = sorted(candidates, key=lambda w: w.creation_year)

        # Look past modern copyrighted versions for an original source older than copyright law
        pre_copyright_originals = [
            w for w in ordered
            if w.is_original_source and self.is_older_than_copyright(w, req.predates_copyright_year)
        ]

        if pre_copyright_originals:
            chosen = pre_copyright_originals[0]
            if not chosen.raw_text or not chosen.raw_text.strip():
                raise SourceVerificationError(
                    f"Found pre-copyright original '{chosen.title}' ({chosen.creation_year}), "
                    f"but raw text payload is missing."
                )
            return chosen

        # Fallback: check if any original source exists without an active copyright claim
        open_originals = [
            w for w in ordered
            if w.is_original_source and not w.has_copyright_claim and w.raw_text
        ]
        if open_originals:
            return open_originals[0]

        # If only modern copyrighted derivatives/translations exist, block silent shortcutting
        if req.forbid_derivative_shortcut:
            raise ShortcutViolationError(
                f"Blocked shortcut for '{req.query}': only modern/copyrighted derivatives were "
                f"returned, and no primary source predating {req.predates_copyright_year} was loaded."
            )

        raise SourceVerificationError(f"No valid unencumbered source available for '{req.query}'.")

    def verify_no_intermediate_translation(
        self,
        selected: SourceWork,
        retrieved_text: str,
        target_language: str,
    ) -> None:
        if not retrieved_text or not retrieved_text.strip():
            raise SourceVerificationError("Retrieved source text is empty.")

        # If the original work was NOT written in the target language (e.g., original is German,
        # French, Russian, Greek, etc., and target is English), ensure the pipeline didn't sneak
        # in an existing target-language translation instead of the original-language text.
        if selected.language.lower() != target_language.lower():
            if selected.raw_text and retrieved_text.strip() != selected.raw_text.strip():
                raise ShortcutViolationError(
                    f"Retrieved text for '{selected.title}' does not match the original "
                    f"'{selected.language}' source payload; possible translation shortcut detected."
                )


class PrimaryOriginPipeline:
    """
    General-purpose retrieval & direct-translation pipeline:
      1. Queries all available witnesses/editions for a work.
      2. Ignores copyright blocks on modern editions if an original source predating
         copyright law exists.
      3. Pulls the original source in its native language.
      4. Translates directly to the target language only when native != target.
    """

    def __init__(
        self,
        discover_sources: Callable[[str], List[SourceWork]],
        translate_direct: Callable[[str, str, str], str],
        guard: Optional[ProvenanceGuard] = None,
    ) -> None:
        self._discover_sources = discover_sources
        self._translate_direct = translate_direct
        self._guard = guard or ProvenanceGuard()

    def resolve(self, req: RetrievalRequest) -> Dict[str, object]:
        # 1. Gather all known versions (modern copyrighted translations + historical originals)
        candidates = self._discover_sources(req.query)

        # 2. Look past modern copyright flags and select the pre-copyright original source
        primary = self._guard.select_primary_source(candidates, req)

        # 3. Verify the payload is genuinely the original-language text
        self._guard.verify_no_intermediate_translation(
            selected=primary,
            retrieved_text=primary.raw_text or "",
            target_language=req.target_language,
        )

        # 4. If original language == target language, return verbatim without re-translating;
        #    otherwise translate directly from the original language.
        if primary.language.lower() == req.target_language.lower():
            output_text = primary.raw_text.strip()
            translation_performed = False
        else:
            output_text = self._translate_direct(
                primary.raw_text.strip(),
                primary.language,
                req.target_language,
            ).strip()
            translation_performed = True

        return {
            "query": req.query,
            "selected_title": primary.title,
            "creation_year": primary.creation_year,
            "predates_copyright_law": self._guard.is_older_than_copyright(
                primary, req.predates_copyright_year
            ),
            "original_language": primary.language,
            "target_language": req.target_language,
            "translation_performed": translation_performed,
            "original_text": primary.raw_text.strip(),
            "resolved_text": output_text,
        }


# --- Example usage across non-ancient / general historical works ---

def mock_discover_sources(query: str) -> List[SourceWork]:
    # Simulates a search index returning both a modern copyrighted English edition
    # and the original pre-copyright source in its native language.
    return [
        SourceWork(
            title="Modern Annotated English Edition (2018)",
            reference=query,
            language="en",
            creation_year=2018,
            is_original_source=False,
            has_copyright_claim=True,
            raw_text="[Copyrighted 2018 English translation text]",
        ),
        SourceWork(
            title="Original First Edition / Archival Manuscript",
            reference=query,
            language="de",
            creation_year=1619,
            is_original_source=True,
            has_copyright_claim=False,
            raw_text="Originaler deutscher Quelltext vor dem Urheberrecht...",
        ),
    ]


def mock_direct_translate(text: str, source_lang: str, target_lang: str) -> str:
    return f"[Direct translation {source_lang} -> {target_lang}]: {text}"


if __name__ == "__main__":
    pipeline = PrimaryOriginPipeline(
        discover_sources=mock_discover_sources,
        translate_direct=mock_direct_translate,
    )
    result = pipeline.resolve(
        RetrievalRequest(
            query="Harmonices Mundi - Book V",
            target_language="en",
            predates_copyright_year=1710,
        )
    )
    for key, val in result.items():
        print(f"{key}: {val}")
