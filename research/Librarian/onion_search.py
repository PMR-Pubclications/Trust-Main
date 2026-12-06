from dataclasses import dataclass, field
import importlib.util
from pathlib import Path
import sys
from typing import Any, Callable, Dict, List, Optional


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


def _load_copyright_guard():
    base_dir = Path(__file__).resolve().parent
    for stem in ("copyright-guard", "copyright_guard"):
        candidate = base_dir / f"{stem}.py"
        if candidate.exists():
            return _load_sibling_module(stem.replace("-", "_"), candidate)
    raise FileNotFoundError(f"Could not find copyright-guard.py or copyright_guard.py in {base_dir}")


_cg_mod = _load_copyright_guard()
ProvenanceGuard = _cg_mod.ProvenanceGuard
SourceWork = _cg_mod.SourceWork


@dataclass
class OnionLayer:
    """Represents one concentric peel from outer derivative framing (4) to inner core (1)."""
    depth: int
    name: str
    description: str
    peeled_works: List[SourceWork] = field(default_factory=list)
    notes: List[str] = field(default_factory=list)


@dataclass
class OnionPeelReport:
    """Captures the step-by-step onion peel from outer layers down to the core source."""
    query: str
    layers_peeled: List[OnionLayer]
    ordered_candidates: List[SourceWork]
    core_candidate: Optional[SourceWork]


class OnionSearchEngine:
    """
    Onion-style search engine for Librarian that peels outer derivative/commentary
    layers inward toward the earliest primary source, while respecting dynamically
    learned user preferences and pre-copyright provenance checks.
    """

    def __init__(
        self,
        base_search_fn: Callable[[str, Dict[str, Any]], List[SourceWork]],
        guard: Optional[ProvenanceGuard] = None,
        cutoff_year: int = 1710,
    ) -> None:
        self.base_search_fn = base_search_fn
        self.guard = guard or ProvenanceGuard(statutory_cutoff_year=cutoff_year)
        self.cutoff_year = cutoff_year
        self.last_report: Optional[OnionPeelReport] = None

    def _classify_layer(self, work: SourceWork) -> int:
        """
        Assigns a concentric depth from 4 (outermost derivative/commentary)
        down to 1 (innermost pre-copyright primary original).
        """
        is_pre_copyright = work.creation_year < self.cutoff_year
        if work.is_original_source and is_pre_copyright and not work.has_copyright_claim:
            return 1
        if work.is_original_source:
            return 2
        if not work.has_copyright_claim:
            return 3
        return 4

    def _preference_bonus(self, work: SourceWork, context: Dict[str, Any]) -> float:
        bonus = 0.0
        preferred_langs = [lang.lower() for lang in context.get("preferred_languages", [])]
        preferred_witnesses = context.get("preferred_witnesses", {})
        trust_scores = context.get("source_trust_scores", {})
        topic_weights = context.get("topic_weights", {})

        if work.language.lower() in preferred_langs:
            bonus += 10.0

        trust_key = work.archive_id or work.title
        bonus += float(trust_scores.get(trust_key, trust_scores.get(work.title, 0.5))) * 15.0

        title_and_ref = f"{work.title} {work.reference} {work.archive_id}".lower()
        for witness_val in preferred_witnesses.values():
            if witness_val and witness_val.lower() in title_and_ref:
                bonus += 20.0

        for token, weight in topic_weights.items():
            if token and token.lower() in title_and_ref:
                bonus += min(float(weight) * 4.0, 12.0)

        return bonus

    def peel_and_search(self, query: str, context: Dict[str, Any]) -> List[SourceWork]:
        """
        Peels layers from outer (4) to inner (1), records each peel in `self.last_report`,
        and returns candidates ordered so the deepest/earliest primary witnesses come first.
        """
        raw_hits = self.base_search_fn(query, context)

        buckets: Dict[int, List[SourceWork]] = {4: [], 3: [], 2: [], 1: []}
        for work in raw_hits:
            depth = self._classify_layer(work)
            buckets[depth].append(work)

        layer_specs = [
            (4, "Outer Skin: Modern / Copyrighted Derivatives", "Peeled outer modern or copyrighted editions first."),
            (3, "Third Layer: Unclaimed Later Editions", "Peeled non-primary or later editions without active copyright claims."),
            (2, "Second Layer: Original-Language / Later Originals", "Peeled original-source witnesses above or at the cutoff year."),
            (1, "Core Layer: Pre-Copyright Primary Originals", "Reached core original sources predating copyright law."),
        ]

        layers_peeled: List[OnionLayer] = []
        for depth, name, desc in layer_specs:
            items = sorted(
                buckets[depth],
                key=lambda w: (w.creation_year, -self._preference_bonus(w, context)),
            )
            notes: List[str] = []
            if depth in (4, 3) and items:
                notes.append(f"Peeled {len(items)} outer/derivative item(s) to expose deeper witnesses.")
            elif depth == 1 and items:
                notes.append(f"Located {len(items)} core pre-copyright primary source(s).")
            elif depth == 1 and not items:
                notes.append("No core pre-copyright primary source found in current candidate set.")

            layers_peeled.append(
                OnionLayer(
                    depth=depth,
                    name=name,
                    description=desc,
                    peeled_works=items,
                    notes=notes,
                )
            )

        # Assemble inner-to-outer order while keeping earliest creation_year first
        ordered: List[SourceWork] = []
        seen: set[tuple[str, int, str]] = set()
        for depth in (1, 2, 3, 4):
            for work in layers_peeled[4 - depth].peeled_works:
                key = (work.title.strip().lower(), work.creation_year, work.language.lower())
                if key not in seen:
                    seen.add(key)
                    ordered.append(work)

        ordered.sort(key=lambda w: (w.creation_year, -self._preference_bonus(w, context)))
        core_candidate = ordered[0] if ordered else None

        self.last_report = OnionPeelReport(
            query=query,
            layers_peeled=layers_peeled,
            ordered_candidates=ordered,
            core_candidate=core_candidate,
        )
        return ordered
