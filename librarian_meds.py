#!/usr/bin/env python3
"""The Librarian: medication conflict library. Used through librarian.py (meds ...)."""
from __future__ import annotations

import hashlib
import json
import os
import re
import urllib.parse
import urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

ROOT = Path(__file__).resolve().parent
MED_DIR = Path(os.environ.get("LIBRARIAN_MED_DIR", ROOT / "med_library"))
DATA = MED_DIR / "interactions.json"
STATE = MED_DIR / "state.json"
SNAPS = MED_DIR / "snapshots"
FLAG_LOG = Path(os.environ.get("LIBRARIAN_MED_FLAGS", ROOT / "var" / "lib" / "trust" / "meds" / "med_flags.jsonl"))
MAX_AGE_DAYS = 30
DISCLAIMER = "Decision support only. Follow local protocol and medical direction."
LABEL_FIELDS = ("drug_interactions", "contraindications", "boxed_warning", "warnings")
_ORDER = {"CRITICAL": 0, "HIGH": 1, "MEDIUM": 2, "LOW": 3}


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _stamp() -> str:
    return _now().strftime("%Y-%m-%dT%H:%M:%SZ")


def _read(path: Path, default: Any) -> Any:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return default


def load() -> Dict[str, Any]:
    return _read(DATA, {"classes": {}, "aliases": {}, "allergy_groups": {}, "interactions": []})


def resolve(text: str, lib: Dict[str, Any]) -> List[str]:
    """Maps free text ('Sildenafil 50mg', 'Xanax') to canonical generic names; unknown words are ignored."""
    known = {d for ds in lib["classes"].values() for d in ds}
    known |= {x for i in lib["interactions"] for x in (i["a"], i["b"]) if not x.startswith("@")}
    known |= set(lib["aliases"].values())
    found = []
    for w in re.findall(r"[a-z]+", text.lower()):
        name = lib["aliases"].get(w, w)
        if name in known and name not in found:
            found.append(name)
    return found


def _members(token: str, lib: Dict[str, Any]) -> List[str]:
    return lib["classes"].get(token[1:], []) if token.startswith("@") else [token]


def _conflict(rule: Dict[str, Any], kind: str, drug: str, other: str, needs_review: bool, lib_reviewed: bool) -> Dict[str, Any]:
    return {
        "id": rule["id"], "kind": kind, "severity": rule["severity"], "blocks": rule.get("blocks", False),
        "drug": drug, "with": other, "effect": rule["effect"], "ems": rule["ems"], "patient": rule["patient"],
        "unreviewed": needs_review or not lib_reviewed,
    }


def check(drug: str, patient: Dict[str, Any], lib: Optional[Dict[str, Any]] = None, state: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    lib = lib or load()
    state = state if state is not None else _read(STATE, {})
    names = resolve(drug, lib)
    result: Dict[str, Any] = {"drug": drug, "resolved": names, "conflicts": [], "unchecked": not names, "disclaimer": DISCLAIMER}
    if not names:
        return result
    lib_reviewed = bool(lib.get("reviewed"))
    active = {n: m for m in patient.get("active_medications", []) for n in resolve(m, lib)}
    for allergy in patient.get("allergies", []):
        a = allergy.lower()
        hit = set(resolve(a, lib))
        for group, members in lib.get("allergy_groups", {}).items():
            if group in re.findall(r"[a-z]+", a):
                hit |= set(members)
        if hit & set(names):
            msg = f"Documented allergy: {allergy}."
            result["conflicts"].append({
                "id": f"allergy-{allergy.lower()}", "kind": "ALLERGY", "severity": "CRITICAL", "blocks": True,
                "drug": drug, "with": allergy, "effect": msg, "ems": f"Do not give {drug}. {msg}",
                "patient": f"You told us you are allergic to {allergy}. Tell the paramedic before taking {drug}.",
                "unreviewed": False,
            })
    for rule in lib["interactions"]:
        for mine, theirs in ((rule["a"], rule["b"]), (rule["b"], rule["a"])):
            if set(names) & set(_members(mine, lib)):
                for other in _members(theirs, lib):
                    if other in active and other not in names:
                        flagged = any(state.get("drugs", {}).get(x, {}).get("needs_review") for x in (*names, other))
                        result["conflicts"].append(_conflict(rule, "INTERACTION", drug, other, flagged, lib_reviewed))
    seen, uniq = set(), []
    for c in result["conflicts"]:
        k = (c["id"], c["with"])
        if k not in seen:
            seen.add(k)
            uniq.append(c)
    result["conflicts"] = sorted(uniq, key=lambda c: _ORDER.get(c["severity"], 9))
    return result


def check_patient(patient: Dict[str, Any], lib: Optional[Dict[str, Any]] = None) -> List[Dict[str, Any]]:
    """Conflicts among the patient's own active medications, for the patient and the receiving crew."""
    lib = lib or load()
    out = []
    meds = patient.get("active_medications", [])
    for m in meds:
        rest = {**patient, "active_medications": [x for x in meds if x is not m]}
        out += check(m, rest, lib)["conflicts"]
    seen, uniq = set(), []
    for c in out:
        k = frozenset((c["drug"].lower(), c["with"].lower(), c["id"]))
        if k not in seen:
            seen.add(k)
            uniq.append(c)
    return uniq


def blocking(result: Dict[str, Any]) -> bool:
    return any(c["blocks"] for c in result["conflicts"])


def log_flags(result: Dict[str, Any], patient_id: str = "") -> None:
    if not result["conflicts"]:
        return
    FLAG_LOG.parent.mkdir(parents=True, exist_ok=True)
    with FLAG_LOG.open("a", encoding="utf-8") as f:
        f.write(json.dumps({"ts": _stamp(), "patient_id": patient_id, "drug": result["drug"],
                            "conflicts": [{k: c[k] for k in ("id", "kind", "severity", "blocks", "with", "unreviewed")} for c in result["conflicts"]]}) + "\n")


def format_result(result: Dict[str, Any]) -> str:
    if result["unchecked"]:
        return f"UNCHECKED: '{result['drug']}' is not in the medication library. Verify manually."
    if not result["conflicts"]:
        return f"No library conflicts for {result['drug']}. {DISCLAIMER}"
    lines = []
    for c in result["conflicts"]:
        tag = " [UNREVIEWED]" if c["unreviewed"] else ""
        lines.append(f"{c['severity']}{tag} {c['drug']} + {c['with']} ({c['kind']})\n   EMS: {c['ems']}\n   PATIENT: {c['patient']}")
    return "\n".join(lines) + f"\n{DISCLAIMER}"


def _label_text(name: str, lib: Dict[str, Any]) -> str:
    url = lib["label_source"].replace("{name}", urllib.parse.quote(name))
    req = urllib.request.Request(url, headers={"User-Agent": "TheLibrarian/1.0 (medication library)"})
    with urllib.request.urlopen(req, timeout=30) as r:
        data = json.loads(r.read(5_000_000))
    res = (data.get("results") or [{}])[0]
    return "\n".join(f"## {k}\n" + " ".join(res.get(k, [])) for k in LABEL_FIELDS if res.get(k))


def refresh(approve: Optional[str] = None, approve_all: bool = False) -> List[str]:
    """Re-fetches FDA label text for every drug in the library; a change marks it needs_review."""
    lib = load()
    state = _read(STATE, {"drugs": {}})
    drugs = state.setdefault("drugs", {})
    names = sorted({n for i in lib["interactions"] for t in (i["a"], i["b"]) for n in _members(t, lib)})
    problems: List[str] = []
    for n in names:
        st = drugs.setdefault(n, {})
        if approve_all or approve == n:
            st["needs_review"] = False
            continue
        try:
            text = _label_text(n, lib)
            if len(text) < 100:
                raise ValueError("no interaction text in label")
        except Exception as e:
            st["status"] = "UNREACHABLE"
            problems.append(f"[MED] {n}: label unreachable: {e}")
        else:
            digest = hashlib.sha256(text.encode()).hexdigest()
            if st.get("sha256") and st["sha256"] != digest:
                st.update(status="CHANGED", needs_review=True, last_changed=_stamp())
                problems.append(f"[MED] {n}: FDA label text CHANGED; rules involving it need pharmacist review")
            elif not st.get("sha256"):
                st.update(status="BASELINED", last_changed=_stamp())
            else:
                st["status"] = "UNCHANGED"
            if st.get("sha256") != digest:
                SNAPS.mkdir(parents=True, exist_ok=True)
                (SNAPS / f"{n}.txt").write_text(text + "\n", encoding="utf-8")
            st.update(sha256=digest, last_ok=_stamp())
        ok = st.get("last_ok")
        fresh = ok and _now() - datetime.strptime(ok, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc) <= timedelta(days=MAX_AGE_DAYS)
        if not fresh and st.get("status") != "UNREACHABLE":
            problems.append(f"[MED] {n}: no successful label check in {MAX_AGE_DAYS} days")
        elif st.get("status") == "UNREACHABLE" and not fresh:
            problems[-1] += f"; STALE, last verified {ok or 'never'}"
        if st.get("needs_review") and st.get("status") != "CHANGED":
            problems.append(f"[MED] {n}: still awaiting review after a label change")
    state["updated_utc"] = _stamp()
    STATE.write_text(json.dumps(state, indent=2) + "\n", encoding="utf-8")
    if approve_all or approve:
        return []
    if not lib.get("reviewed"):
        problems.append("[MED] library is an unreviewed draft; clinician/pharmacist sign-off required (set \"reviewed\": true after review)")
    return problems


def validate() -> List[str]:
    """Structural checks for the library file itself."""
    lib = load()
    problems, ids = [], set()
    known = set(lib["classes"])
    for i in lib["interactions"]:
        for field in ("id", "a", "b", "severity", "effect", "ems", "patient"):
            if not i.get(field):
                problems.append(f"[MED] rule {i.get('id', '?')} missing '{field}'")
        if i.get("severity") not in _ORDER:
            problems.append(f"[MED] rule {i.get('id')} has invalid severity")
        if i.get("id") in ids:
            problems.append(f"[MED] duplicate rule id {i.get('id')}")
        ids.add(i.get("id"))
        for t in (i.get("a", ""), i.get("b", "")):
            if t.startswith("@") and t[1:] not in known:
                problems.append(f"[MED] rule {i.get('id')} uses unknown class {t}")
    return problems


def run(args: List[str]) -> int:
    """Handles: meds [--approve [drug]] | meds check <drug> [--patient file.json] [--json]"""
    if args and args[0] == "check":
        rest = args[1:]
        pf = rest[rest.index("--patient") + 1] if "--patient" in rest else None
        pos = [a for a in rest if not a.startswith("--") and a != pf]
        if not pos:
            print("usage: librarian.py meds check <drug> [--patient file.json] [--json]")
            return 2
        patient = _read(Path(pf), {}) if pf else {}
        res = check(" ".join(pos), patient)
        log_flags(res, str(patient.get("patient_id", "")))
        print(json.dumps(res, indent=2) if "--json" in rest else format_result(res))
        return 1 if blocking(res) or res["unchecked"] else 0
    if "--approve" in args:
        i = args.index("--approve")
        target = args[i + 1].lower() if i + 1 < len(args) else None
        refresh(approve=target, approve_all=target is None)
        print(f"Approved {'all medications' if target is None else target}.")
        return 0
    problems = validate() + refresh()
    print("MEDICATIONS: " + ("OK" if not problems else f"{len(problems)} item(s)"))
    for p in problems:
        print(f" - {p}")
    return 1 if problems else 0
