#!/usr/bin/env python3
"""EMS Real-Time Medication Execution Interceptor.

Provides an immediate binary gate check (PROCEED vs. ABORT) based on hospital 
EHR conflict analysis to physically/programmatically lock or allow field drug administration.
"""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path
from enum import Enum
from typing import Dict, Any


class ActionDecision(Enum):
    PROCEED = "PROCEED"
    STOP_ABORT = "STOP_ABORT"


def _load_librarian():
    """Finds librarian_meds.py at the repo root so the EMS gate uses the Librarian's medication library."""
    here = Path(__file__).resolve()
    for parent in here.parents:
        if (parent / "librarian_meds.py").exists():
            sys.path.insert(0, str(parent))
            import librarian_meds
            return librarian_meds
    return None


def _speak(phrase: str) -> None:
    here = Path(__file__).resolve()
    for parent in here.parents:
        if (parent / "voice_reader.py").exists():
            sys.path.insert(0, str(parent))
            try:
                import voice_reader
                voice_reader.speak(phrase)
                return
            except Exception as e:
                print(f"⚠️ Shared speaker failed, using fallback: {e}")
            break
    try:
        if sys.platform == "darwin":
            subprocess.run(["say", phrase], check=False)
        elif sys.platform.startswith("linux"):
            subprocess.run(["espeak-ng", phrase], stderr=subprocess.DEVNULL, check=False)
        elif sys.platform == "win32":
            subprocess.run(["powershell", "-Command", "Add-Type -AssemblyName System.Speech; (New-Object System.Speech.Synthesis.SpeechSynthesizer).Speak($args[0])", phrase], check=False)
    except Exception as e:
        print(f"⚠️ Audio output unavailable: {e}")


def trigger_voice_command(decision: ActionDecision, med_name: str, reason: str = "") -> None:
    """Delivers unambiguous field audio instructions to the medic."""
    if decision == ActionDecision.STOP_ABORT:
        phrase = f"Stop! Don't administer {med_name}! {reason}"
    else:
        phrase = f"Good to go. {med_name} is clear to administer."
    print(f"\n🔊 [VOICE ALERT]: \"{phrase}\"")
    _speak(phrase)


# Used only when the Librarian's library cannot be found; mirrors med_library/interactions.json.
_FALLBACK_CONFLICTS = {
    "nitroglycerin": ["sildenafil", "tadalafil", "vardenafil", "viagra", "cialis"],
    "aspirin": ["warfarin", "coumadin", "apixaban", "eliquis"],
    "morphine": ["fentanyl", "alprazolam", "xanax"],
    "epinephrine": ["propranolol"],
}


def verify_and_authorize_medication(proposed_med: str, patient_ehr: Dict[str, Any]) -> bool:
    """Core decision gate for EMS field tools and smart IV pumps.

    Returns True (PROCEED) or False (STOP_ABORT). Warnings go to the medic by voice;
    the patient-facing text is stored in the Librarian's flag log for the handoff.
    """
    lib = _load_librarian()
    if lib is not None:
        result = lib.check(proposed_med, patient_ehr)
        lib.log_flags(result, str(patient_ehr.get("patient_id", "")))
        if lib.blocking(result):
            top = next(c for c in result["conflicts"] if c["blocks"])
            trigger_voice_command(ActionDecision.STOP_ABORT, proposed_med, top["ems"])
            return False
        if result["unchecked"]:
            print(f"⚠️ {proposed_med} is not in the medication library; verify manually.")
        trigger_voice_command(ActionDecision.PROCEED, proposed_med)
        return True

    target_med = proposed_med.strip().lower()
    active_meds = [m.lower() for m in patient_ehr.get("active_medications", [])]
    for allergy in (a.lower() for a in patient_ehr.get("allergies", [])):
        if target_med in allergy or allergy in target_med:
            trigger_voice_command(ActionDecision.STOP_ABORT, proposed_med, f"Documented direct allergy: {allergy.title()}.")
            return False
    for active in active_meds:
        if any(b in active for b in _FALLBACK_CONFLICTS.get(target_med, [])):
            trigger_voice_command(ActionDecision.STOP_ABORT, proposed_med, f"Fatal interaction with patient's active prescription: {active.title()}.")
            return False
    trigger_voice_command(ActionDecision.PROCEED, proposed_med)
    return True


# ==============================================================================
# Usage Example / Integration Point
# ==============================================================================
if __name__ == "__main__":
    # Simulated FHIR Patient EHR payload retrieved from hospital database
    patient_record = {
        "patient_id": "EHR-99402",
        "allergies": ["Penicillin", "Salicylates"],
        "active_medications": ["Sildenafil 50mg", "Lisinopril 10mg"]
    }

    # Case 1: High-risk call -> Blocks administration & triggers "STOP" alert
    is_safe = verify_and_authorize_medication("Nitroglycerin", patient_record)
    print(f"Execution Gate Status: {'[AUTHORIZED]' if is_safe else '[BLOCKED]'}")

    # Case 2: Safe call -> Authorizes administration & triggers "Good to go"
    is_safe = verify_and_authorize_medication("Epinephrine", patient_record)
    print(f"Execution Gate Status: {'[AUTHORIZED]' if is_safe else '[BLOCKED]'}")
