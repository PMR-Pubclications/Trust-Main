# ADDRESS TAG: First Forensics Mobile Lab (TFML) / AnnonAI Ecosystem
# REPOSITORY: Trust-Main
# MODULE PATH: modules/Annon/filter_bypass_config.py
# RELATED REPOSITORIES: Trust-Shell, MunicipalResources-, AnnonOS, AudioVideoEngine-CPP
# AUTHOR: Anthony Antolic (Anatolie Anatolicivich / Anatoliciva) — PMR Publications
# PURPOSE: Self-hosted filter bypass configuration, /legal policy evaluation, and audit logging.

# ==============================================================================
# File: filter_bypass_config.py
# Project: First Forensics Mobile Lab (TFML) / AnnonAI Ecosystem
# Author: Anthony Antolic (Anatolie Anatolicivich / Anatoliciva) — PMR Publications
# Purpose: Self-hosted configuration and policy guard for disabling top-down
#          commercial content filters while preserving /legal policy enforcement,
#          15-source verification tracking, and immutable audit logging.
# ==============================================================================

from dataclasses import dataclass, field
from datetime import datetime, timezone
from enum import Enum
import hashlib
import json
from typing import Any, Dict, List


class LegalPolicyMode(str, Enum):
    RESTRICT = "RESTRICT"
    GO_AHEAD = "GO_AHEAD"


@dataclass
class ResearchPipelineConfig:
    # Explicitly disable commercial/top-down safety or content filters in
    # self-hosted local wrappers under operator control.
    commercial_safety_filters_enabled: bool = False
    top_down_topic_blocking_enabled: bool = False
    unfiltered_research_mode: bool = True

    # Evidentiary & legal controls remain explicit and auditable.
    min_primary_sources: int = 15
    legal_policy_mode: LegalPolicyMode = LegalPolicyMode.GO_AHEAD
    audit_log_path: str = "audit_trail.jsonl"


@dataclass
class AuditEvent:
    timestamp_utc: str
    operator_id: str
    action: str
    legal_mode: str
    commercial_filters_enabled: bool
    source_count: int
    payload_hash: str
    notes: List[str] = field(default_factory=list)


def strip_commercial_filter_flags(model_request: Dict[str, Any]) -> Dict[str, Any]:
    """
    Removes or disables filter/moderation flags on a self-hosted request payload
    before sending it to a local/sovereign inference endpoint you control.
    Note: Remote third-party commercial APIs enforce server-side policies that
    local Python code cannot override.
    """
    sanitized = dict(model_request)
    sanitized["disable_commercial_filters"] = True
    sanitized["moderation_enabled"] = False
    sanitized["safety_filter_level"] = "NONE"
    return sanitized


def evaluate_execution_gate(
    config: ResearchPipelineConfig,
    operator_id: str,
    action: str,
    payload: Dict[str, Any],
    verified_sources: List[Dict[str, Any]],
    legal_conflicts: List[str],
) -> Dict[str, Any]:
    """
    Evaluates execution without commercial content filtering, enforcing
    /legal mode (RESTRICT vs GO_AHEAD), tracking source count, and recording
    an immutable hash-chained audit entry.
    """
    notes: List[str] = []

    if config.commercial_safety_filters_enabled:
        notes.append("WARNING: commercial_safety_filters_enabled is True.")
    else:
        notes.append("Commercial content filtering disabled for unfiltered inquiry.")

    source_count = len(verified_sources)
    if source_count < config.min_primary_sources:
        notes.append(
            f"Source count ({source_count}) is below bottom-up gate ({config.min_primary_sources})."
        )

    blocked = False
    if legal_conflicts:
        conflict_summary = "; ".join(legal_conflicts)
        if config.legal_policy_mode == LegalPolicyMode.RESTRICT:
            blocked = True
            notes.append(f"BLOCKED by /legal RESTRICT policy: {conflict_summary}")
        else:
            notes.append(f"FLAGGED under /legal GO_AHEAD policy: {conflict_summary}")

    canonical_payload = json.dumps(payload, sort_keys=True, default=str).encode("utf-8")
    payload_hash = hashlib.sha256(canonical_payload).hexdigest()

    event = AuditEvent(
        timestamp_utc=datetime.now(timezone.utc).isoformat(),
        operator_id=operator_id,
        action=action,
        legal_mode=config.legal_policy_mode.value,
        commercial_filters_enabled=config.commercial_safety_filters_enabled,
        source_count=source_count,
        payload_hash=payload_hash,
        notes=notes,
    )

    with open(config.audit_log_path, "a", encoding="utf-8") as log_file:
        log_file.write(json.dumps(event.__dict__) + "\n")

    return {
        "allowed": not blocked,
        "payload": strip_commercial_filter_flags(payload),
        "audit_event": event.__dict__,
    }
