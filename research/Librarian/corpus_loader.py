import importlib.util
import json
from pathlib import Path
import sys
from typing import Any, Dict, Iterable, List, Optional


def _load_copyright_guard():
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


REQUIRED_FIELDS = {"title", "language", "creation_year", "raw_text"}


class PrimaryCorpusLoader:
    """
    Validates, loads, and appends primary-source records for:
      - Trust-Main/research/data/tier1_primary_manuscripts.jsonl
      - Trust-Main/research/data/tier2_critical_editions.jsonl
      - Trust-Main/research/data/tier3_modern_derivatives.jsonl
    """

    def __init__(self, data_dir: Optional[Path] = None) -> None:
        self.data_dir = Path(data_dir) if data_dir else Path(__file__).resolve().parent / "data"

    def validate_row(self, row: Dict[str, Any], line_num: int = 0) -> None:
        missing = REQUIRED_FIELDS - set(row.keys())
        if missing:
            raise ValueError(f"Line {line_num}: missing required fields {sorted(missing)}")
        if not isinstance(row["creation_year"], int):
            raise TypeError(f"Line {line_num}: 'creation_year' must be an integer (use negative for BCE).")
        if not str(row["raw_text"]).strip():
            raise ValueError(f"Line {line_num}: 'raw_text' cannot be empty.")

    def load_jsonl(self, filename: str = "tier1_primary_manuscripts.jsonl", default_tier: int = 1) -> List[SourceWork]:
        target_path = self.data_dir / filename
        if not target_path.exists():
            return []

        works: List[SourceWork] = []
        with target_path.open("r", encoding="utf-8") as fh:
            for idx, line in enumerate(fh, start=1):
                stripped = line.strip()
                if not stripped:
                    continue
                row = json.loads(stripped)
                self.validate_row(row, line_num=idx)
                works.append(
                    SourceWork(
                        title=row["title"],
                        reference=row.get("reference", ""),
                        language=row["language"],
                        creation_year=int(row["creation_year"]),
                        is_original_source=bool(row.get("is_original_source", default_tier in (1, 2))),
                        raw_text=row["raw_text"],
                        has_copyright_claim=bool(row.get("has_copyright_claim", default_tier == 3)),
                        archive_id=row.get("archive_id", target_path.stem),
                        metadata=row.get("metadata", {}),
                    )
                )
        return works

    def append_records(
        self,
        records: Iterable[Dict[str, Any]],
        filename: str = "tier1_primary_manuscripts.jsonl",
    ) -> int:
        """Appends validated, deduplicated JSONL entries to the target corpus file."""
        self.data_dir.mkdir(parents=True, exist_ok=True)
        target_path = self.data_dir / filename

        existing = {
            (w.title.strip().lower(), w.reference.strip().lower(), w.creation_year)
            for w in self.load_jsonl(filename=filename)
        }

        added = 0
        with target_path.open("a", encoding="utf-8") as fh:
            for idx, row in enumerate(records, start=1):
                self.validate_row(row, line_num=idx)
                dedup_key = (
                    row["title"].strip().lower(),
                    row.get("reference", "").strip().lower(),
                    int(row["creation_year"]),
                )
                if dedup_key in existing:
                    continue
                fh.write(json.dumps(row, ensure_ascii=False) + "\n")
                existing.add(dedup_key)
                added += 1

        return added


if __name__ == "__main__":
    loader = PrimaryCorpusLoader()
    loaded_works = loader.load_jsonl("tier1_primary_manuscripts.jsonl")
    print(f"Loaded {len(loaded_works)} Tier 1 primary records from {loader.data_dir}")
