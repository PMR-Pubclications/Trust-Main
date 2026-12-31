from dataclasses import dataclass, field
import importlib.util
from pathlib import Path
import sys
from typing import Any, Callable, Dict, List, Protocol


def _load_copyright_guard():
    """Loads sibling copyright-guard.py or copyright_guard.py in Trust-Main/research."""
    base_dir = Path(__file__).resolve().parent
    for stem in ("copyright-guard", "copyright_guard"):
        candidate = base_dir / f"{stem}.py"
        if candidate.exists():
            mod_name = stem.replace("-", "_")
            spec = importlib.util.spec_from_file_location(mod_name, str(candidate))
            if spec and spec.loader:
                mod = importlib.util.module_from_spec(spec)
                sys.modules[mod_name] = mod
                spec.loader.exec_module(mod)
                return mod
    raise FileNotFoundError(f"Could not find copyright-guard.py or copyright_guard.py in {base_dir}")


_cg = _load_copyright_guard()
SourceWork = _cg.SourceWork


class ArchiveConnector(Protocol):
    """Protocol for pluggable local corpora, SQLite/LanceDB stores, or archive APIs."""
    name: str
    tier: int  # 1 = Raw Primary Manuscript/First Print, 2 = Critical Original-Language Text, 3 = Modern Derivative

    def query(self, search_term: str, context: Dict[str, Any]) -> List[SourceWork]:
        ...


@dataclass
class LocalCorpusConnector:
    """
    Searches local JSON/JSONL archival indexes (e.g., offline manuscript dumps,
    statute archives, or local primary-text repositories) before touching any network source.
    """
    name: str
    tier: int
    records: List[SourceWork] = field(default_factory=list)

    @classmethod
    def from_jsonl(cls, name: str, tier: int, jsonl_path: Path) -> "LocalCorpusConnector":
        works: List[SourceWork] = []
        fallback_json = jsonl_path.with_suffix(".json")
        source_path = jsonl_path if jsonl_path.exists() else fallback_json
        if source_path.exists():
            import json
            with source_path.open("r", encoding="utf-8") as fh:
                for line in fh:
                    line = line.strip()
                    if not line:
                        continue
                    row = json.loads(line)
                    works.append(
                        SourceWork(
                            title=row["title"],
                            reference=row.get("reference", ""),
                            language=row["language"],
                            creation_year=int(row["creation_year"]),
                            is_original_source=bool(row.get("is_original_source", tier in (1, 2))),
                            raw_text=row.get("raw_text", ""),
                            has_copyright_claim=bool(row.get("has_copyright_claim", tier == 3)),
                            archive_id=row.get("archive_id", name),
                            metadata=row.get("metadata", {}),
                        )
                    )
        return cls(name=name, tier=tier, records=works)

    def query(self, search_term: str, context: Dict[str, Any]) -> List[SourceWork]:
        needle = search_term.lower().strip()
        tokens = [t for t in needle.split() if len(t) > 2]
        matches: List[SourceWork] = []

        for work in self.records:
            haystack = f"{work.title} {work.reference} {work.raw_text or ''}".lower()
            if needle in haystack or (tokens and all(tok in haystack for tok in tokens)):
                matches.append(work)
        return matches


class BottomToTopSearchEngine:
    """
    Default search engine for Librarian (Trust-Main/research).

    Bottom-to-Top Traversal Order:
      - Step 1 (Bottom / Foundation): Query Tier 1 raw primary witnesses & earliest extant manuscripts.
      - Step 2 (Critical Original Layer): Query Tier 2 diplomatic/critical editions in the original language.
      - Step 3 (Surface / Derivative Layer): Query Tier 3 modern editions only if needed for
        cross-referencing or if no Tier 1/2 witness was returned.
      - Step 4 (Chronological & Preference Scoring): Sort oldest-first while applying Librarian's
        dynamically learned source trust scores, preferred witnesses, and topic weights.
    """

    def __init__(
        self,
        connectors: List[ArchiveConnector],
        stop_at_tier_1_if_found: bool = False,
    ) -> None:
        # Always order connectors from foundational Tier 1 upward to Tier 3
        self.connectors = sorted(connectors, key=lambda c: c.tier)
        self.stop_at_tier_1_if_found = stop_at_tier_1_if_found

    def register_connector(self, connector: ArchiveConnector) -> None:
        self.connectors.append(connector)
        self.connectors.sort(key=lambda c: c.tier)

    def _score_candidate(self, work: SourceWork, tier: int, context: Dict[str, Any]) -> float:
        preferred_langs: List[str] = [l.lower() for l in context.get("preferred_languages", [])]
        preferred_witnesses: Dict[str, str] = context.get("preferred_witnesses", {})
        trust_scores: Dict[str, float] = context.get("source_trust_scores", {})
        topic_weights: Dict[str, float] = context.get("topic_weights", {})

        # Base foundational score: Tier 1 > Tier 2 > Tier 3
        score = {1: 100.0, 2: 70.0, 3: 10.0}.get(tier, 25.0)

        if work.is_original_source:
            score += 40.0

        # Apply Librarian's dynamically learned trust score
        score += trust_scores.get(work.archive_id or work.title, 0.5) * 20.0

        # Boost if language matches user's preferred primary languages
        if work.language.lower() in preferred_langs:
            score += 15.0

        # Boost if witness matches user's explicit witness preference
        for witness_val in preferred_witnesses.values():
            if witness_val.lower() in work.title.lower() or witness_val.lower() in work.archive_id.lower():
                score += 25.0

        # Boost using learned topic keyword weights
        title_lower = work.title.lower()
        for token, weight in topic_weights.items():
            if token in title_lower:
                score += min(weight * 5.0, 15.0)

        return score

    def search(self, query: str, context: Dict[str, Any]) -> List[SourceWork]:
        """
        Callable signature expected by Librarian(bottom_to_top_search_fn=engine.search).
        """
        collected: List[tuple[int, float, SourceWork]] = []
        seen_keys: set[tuple[str, int, str]] = set()
        found_tier_1 = False

        for connector in self.connectors:
            if connector.tier > 1 and found_tier_1 and self.stop_at_tier_1_if_found:
                break

            hits = connector.query(query, context)
            for work in hits:
                dedup_key = (work.title.strip().lower(), work.creation_year, work.language.lower())
                if dedup_key in seen_keys:
                    continue
                seen_keys.add(dedup_key)

                if connector.tier == 1 and work.is_original_source:
                    found_tier_1 = True

                score = self._score_candidate(work, connector.tier, context)
                collected.append((connector.tier, score, work))

        # Primary sort: earliest creation_year first (so pre-copyright originals always lead).
        # Secondary sort: highest Bottom-to-Top foundational & learned preference score.
        collected.sort(key=lambda item: (item[2].creation_year, -item[1]))
        return [item[2] for item in collected]


def build_default_bottom_to_top_search(
    local_data_dir: Path,
    extra_connectors: List[ArchiveConnector] | None = None,
) -> Callable[[str, Dict[str, Any]], List[SourceWork]]:
    """
    Factory helper for Trust-Shell and Librarian:
    Mounts local JSONL primary-source indexes in Trust-Main/research/data/
    and returns the bound search callable.
    """
    connectors: List[ArchiveConnector] = [
        LocalCorpusConnector.from_jsonl(
            name="tier1_primary_manuscripts",
            tier=1,
            jsonl_path=local_data_dir / "tier1_primary_manuscripts.jsonl",
        ),
        LocalCorpusConnector.from_jsonl(
            name="tier2_critical_editions",
            tier=2,
            jsonl_path=local_data_dir / "tier2_critical_editions.jsonl",
        ),
        LocalCorpusConnector.from_jsonl(
            name="tier3_modern_derivatives",
            tier=3,
            jsonl_path=local_data_dir / "tier3_modern_derivatives.jsonl",
        ),
    ]
    if extra_connectors:
        connectors.extend(extra_connectors)

    engine = BottomToTopSearchEngine(connectors=connectors, stop_at_tier_1_if_found=False)
    return engine.search
