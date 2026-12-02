# scripts/models/legal_gate.py
from dataclasses import dataclass, asdict
from typing import List, Dict, Any


@dataclass
class LegalConflictFlag:
    rule_id: str
    source_ref: str
    severity: str
    summary: str
    matched_terms: List[str]


def evaluate_legal_library(
    action: str,
    module: str,
    content: str,
    subject_filter: str | None,
    spatial_3d: Dict[str, Any],
    legal_mode: str = "RESTRICT",
    legal_rules: List[Dict[str, Any]] | None = None,
) -> Dict[str, Any]:
    mode = (legal_mode or "RESTRICT").upper()
    if mode not in {"RESTRICT", "GO_AHEAD"}:
        mode = "RESTRICT"

    rules = legal_rules or []
    haystack = " ".join([
        action or "",
        module or "",
        content or "",
        subject_filter or "",
        str(spatial_3d.get("prompt", "")),
    ]).lower()

    conflicts: List[LegalConflictFlag] = []
    for rule in rules:
        applies_to = [m.lower() for m in rule.get("modules", [])]
        if applies_to and module.lower() not in applies_to and "all" not in applies_to:
            continue

        keywords = [k.lower() for k in rule.get("keywords", []) if k]
        matched = [kw for kw in keywords if kw in haystack]
        if matched:
            conflicts.append(
                LegalConflictFlag(
                    rule_id=rule.get("rule_id", "LEGAL-RULE"),
                    source_ref=rule.get("source_ref", "Trust-Main/legal"),
                    severity=rule.get("severity", "HIGH"),
                    summary=rule.get("summary", "Potential legal conflict flagged by Trust-Main/legal."),
                    matched_terms=matched,
                )
            )

    has_conflicts = len(conflicts) > 0
    blocked = has_conflicts and mode == "RESTRICT"

    return {
        "legal_mode": mode,
        "has_conflicts": has_conflicts,
        "blocked": blocked,
        "proceed": not blocked,
        "conflicts": [asdict(c) for c in conflicts],
    }
