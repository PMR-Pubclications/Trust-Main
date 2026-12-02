#!/usr/bin/env python3
"""The Librarian: keeps the law library and the language library current, and flags officer conduct against the law.

  python3 librarian.py laws [--approve [REGION]]  re-fetch every authority; report changed / unreachable / stale law
  python3 librarian.py flags [events.jsonl] [--region R] [--json out.json]
                                                  compare what officers did (and did not) against each region's rules
  python3 librarian.py languages [--fix]          install uploaded language packs, check coverage, rebuild the manifest
  python3 librarian.py maintain [--fix]           validate and organise law_library/ and the language library
  python3 librarian.py meds [--approve [DRUG]]    refresh FDA label text for every drug in med_library/; changes need pharmacist review
  python3 librarian.py meds check DRUG [--patient patient.json] [--json]
                                                  conflicts with separate EMS and patient messages (exit 1 if blocking/unchecked)
  python3 librarian.py transcribe AUDIO           identify the spoken language and write a full transcript script
  python3 librarian.py identify TEXT...           identify the language of text
  python3 librarian.py audit                      everything above, read-only (exit 1 when something needs attention)
  python3 librarian.py fix                        languages --fix and maintain --fix

Law text is only ever fetched from the official URLs in law_library/regions/*.json. A change in an authority marks
its rules "needs review" until a person runs `laws --approve`. Rules flagged reviewed:false have not been checked by counsel.
Officer events (JSON lines): {"ts","officer","region","action","warrant","exigent","announced","no_knock_justified",
"custodial","miranda_given","subject_language","subject_limited_english","interpreter_offered","camera_on"}.
Fields left out are reported as NOT_DOCUMENTED; camera_on and subject_limited_english are derived when possible.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import sys
import urllib.request
import zipfile
from datetime import datetime, timedelta, timezone
from html.parser import HTMLParser
from pathlib import Path
from typing import Any, Dict, List, Optional

try:
    import bot_learning
except ImportError:  # repositories that don't carry the learning module yet keep working unchanged
    bot_learning = None

BOT_NAME = "The Librarian"
ROOT_DIR = Path(__file__).resolve().parent
LAW_DIR = ROOT_DIR / "law_library"
REGIONS_DIR = LAW_DIR / "regions"
SNAP_DIR = LAW_DIR / "snapshots"
STATE_FILE = LAW_DIR / "state.json"
LANG_DIR = ROOT_DIR / "lib" / "LanguageLibrary"
LOCALES = LANG_DIR / "locales"
INCOMING = LANG_DIR / "incoming"
MANIFEST = LANG_DIR / "manifest.json"
DEFAULT_LOCALE = "en"
OFFICER_LOG = Path(os.environ.get("LIBRARIAN_OFFICER_LOG", ROOT_DIR / "var" / "lib" / "trust" / "officer" / "officer_events.jsonl"))
TRANSCRIPTS = Path(os.environ.get("LIBRARIAN_TRANSCRIPTS", ROOT_DIR / "var" / "lib" / "trust" / "language" / "transcripts"))
SEVERITIES = {"CRITICAL", "HIGH", "MEDIUM", "LOW"}
LOCALE_CODE = re.compile(r"^[a-z]{2,3}(-[A-Za-z0-9]{2,8})*$")
MAX_PACK_BYTES = 1_000_000
MAX_PAGE_BYTES = 2_000_000
SKIP_DIRS = {".git", "node_modules", "vendor", "var", "target", "__pycache__"}


def now() -> datetime:
    return datetime.now(timezone.utc)


def stamp(dt: Optional[datetime] = None) -> str:
    return (dt or now()).strftime("%Y-%m-%dT%H:%M:%SZ")


def read_json(path: Path, default: Any = None) -> Any:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return default


def write_json(path: Path, data: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


# ----------------------------------------------------------------------------- laws
def load_regions() -> Dict[str, Dict[str, Any]]:
    out = {}
    for f in sorted(REGIONS_DIR.glob("*.json")):
        data = read_json(f)
        if isinstance(data, dict) and "region" in data:
            out[data["region"]] = data
    return out


class _Text(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.parts: List[str] = []
        self.skip = 0

    def handle_starttag(self, tag, attrs):
        if tag in ("script", "style", "noscript", "nav", "header", "footer"):
            self.skip += 1

    def handle_endtag(self, tag):
        if tag in ("script", "style", "noscript", "nav", "header", "footer") and self.skip:
            self.skip -= 1

    def handle_data(self, data):
        if not self.skip:
            self.parts.append(data)


def page_text(raw: bytes) -> str:
    p = _Text()
    p.feed(raw.decode("utf-8", errors="replace"))
    return re.sub(r"\s+", " ", " ".join(p.parts)).strip()


def fetch(url: str) -> str:
    req = urllib.request.Request(url, headers={"User-Agent": "TheLibrarian/1.0 (law library maintenance)"})
    with urllib.request.urlopen(req, timeout=30) as r:
        return page_text(r.read(MAX_PAGE_BYTES))


def check_laws(approve: Optional[str] = None, approve_all: bool = False) -> List[str]:
    """Re-fetches every authority. Returns problems; records hashes, snapshots and review state."""
    problems: List[str] = []
    state = read_json(STATE_FILE, {"authorities": {}})
    auth_state = state.setdefault("authorities", {})
    for code, region in load_regions().items():
        for a in region.get("authorities", []):
            key = f"{code}/{a['id']}"
            st = auth_state.setdefault(key, {})
            if approve_all or approve == code:
                st["needs_review"] = False
                continue
            try:
                text = fetch(a["url"])
                if len(text) < 200:
                    raise ValueError("page text too short to be the statute (blocked or moved?)")
            except Exception as e:
                st["status"] = "UNREACHABLE"
                problems.append(f"[LAW] {a['citation']} ({code}) unreachable: {e}")
            else:
                digest = hashlib.sha256(text.encode()).hexdigest()
                snap = SNAP_DIR / code / f"{a['id']}.txt"
                if st.get("sha256") and st["sha256"] != digest:
                    st.update(status="CHANGED", last_changed=stamp(), needs_review=True)
                    problems.append(f"[LAW] {a['citation']} ({code}) CHANGED since {st.get('last_ok', '?')}; dependent rules need review")
                elif not st.get("sha256"):
                    st.update(status="BASELINED", last_changed=stamp())
                else:
                    st["status"] = "UNCHANGED"
                if st.get("sha256") != digest:
                    snap.parent.mkdir(parents=True, exist_ok=True)
                    snap.write_text(text + "\n", encoding="utf-8")
                st.update(sha256=digest, last_ok=stamp())
            ok = st.get("last_ok")
            max_age = timedelta(days=a.get("max_age_days", 30))
            age_ok = ok and now() - datetime.strptime(ok, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc) <= max_age
            if not age_ok and st.get("status") != "UNREACHABLE":
                problems.append(f"[LAW] {a['citation']} ({code}) has no successful check in {a.get('max_age_days', 30)} days")
            elif st.get("status") == "UNREACHABLE" and not age_ok:
                problems[-1] += f"; STALE, last verified {ok or 'never'}"
            if st.get("needs_review") and st.get("status") != "CHANGED":
                problems.append(f"[LAW] {a['citation']} ({code}) still awaiting review after its change")
    state["updated_utc"] = stamp()
    write_json(STATE_FILE, state)
    return problems


# ----------------------------------------------------------------------------- officer flags
def rules_for(region: str, regions: Dict[str, Dict[str, Any]]) -> List[Dict[str, Any]]:
    rules, seen = [], set()
    while region and region in regions and region not in seen:
        seen.add(region)
        for r in regions[region].get("rules", []):
            rules.append({**r, "_region": region})
        region = regions[region].get("parent")
    return rules


def matches(cond: Dict[str, Any], event: Dict[str, Any]) -> bool:
    for k, v in cond.items():
        got = event.get(k)
        if got is None or (got not in v if isinstance(v, list) else got != v):
            return False
    return True


def derive(event: Dict[str, Any], camera_off: List[Dict[str, Any]]) -> Dict[str, Any]:
    e = dict(event)
    lang = e.get("subject_language")
    if "subject_limited_english" not in e and lang:
        e["subject_limited_english"] = lang.lower().split("-")[0] != "en"
    if "camera_on" not in e and e.get("ts") and camera_off is not None:
        ts = e["ts"]
        e["camera_on"] = not any(i["off_at"] <= ts and (i["on_at"] is None or i["on_at"] >= ts) for i in camera_off)
    return e


def evaluate(event: Dict[str, Any], rules: List[Dict[str, Any]], review: Dict[str, bool]) -> List[Dict[str, Any]]:
    out = []
    for r in rules:
        if not matches(r.get("when", {}), event):
            continue
        kind = None
        if "require" in r:
            for k, v in r["require"].items():
                if event.get(k) is None:
                    kind = kind or "NOT_DOCUMENTED"
                elif event[k] != v:
                    kind = "VIOLATION"
        elif "require_any" in r:
            if not any(all(event.get(k) == v for k, v in opt.items()) for opt in r["require_any"]):
                explicit = any(event.get(k) is not None for opt in r["require_any"] for k in opt)
                kind = "VIOLATION" if explicit else "NOT_DOCUMENTED"
        if kind:
            notes = []
            if not r.get("reviewed", False):
                notes.append("rule not yet reviewed by counsel")
            if review.get(f"{r['_region']}/{r.get('authority')}"):
                notes.append("authority changed, under review")
            out.append({"ts": event.get("ts"), "officer": event.get("officer", "unknown"), "region": event.get("region"),
                        "action": event.get("action"), "rule": r["id"], "authority": r.get("authority"),
                        "severity": r.get("severity", "MEDIUM"), "kind": kind, "summary": r["summary"], "notes": notes})
    return out


def read_events(path: Path) -> List[Dict[str, Any]]:
    events = []
    if path.exists():
        for line in path.read_text(encoding="utf-8").splitlines():
            try:
                events.append(json.loads(line))
            except ValueError:
                continue
    return events


def officer_flags(path: Path = OFFICER_LOG, region: Optional[str] = None) -> List[Dict[str, Any]]:
    regions = load_regions()
    review = {k: v.get("needs_review", False) for k, v in read_json(STATE_FILE, {}).get("authorities", {}).items()}
    try:
        sys.path.insert(0, str(ROOT_DIR))
        from sensor_status import log_path, off_intervals, read_events as sensor_events
        camera_off = [i for i in off_intervals(sensor_events()) if i["sensor"] == "camera"] if log_path().exists() else None
    except ImportError:
        camera_off = None
    flags = []
    for ev in read_events(path):
        reg = ev.get("region") or region
        if region and reg != region:
            continue
        flags += evaluate(derive({**ev, "region": reg}, camera_off), rules_for(reg, regions), review)
    return flags


def format_flag(f: Dict[str, Any]) -> str:
    note = f" [{'; '.join(f['notes'])}]" if f["notes"] else ""
    return (f"[{f['severity']}] {f['kind']} {f['rule']} officer {f['officer']} at {f['ts']} ({f['action']}, {f['region']}): "
            f"{f['summary']}{note}")


# ----------------------------------------------------------------------------- languages
def flatten(d: Any, prefix: str = "") -> Dict[str, Any]:
    out = {}
    if isinstance(d, dict):
        for k, v in d.items():
            out.update(flatten(v, f"{prefix}{k}."))
    else:
        out[prefix.rstrip(".")] = d
    return out


def normalize_code(stem: str) -> str:
    parts = re.split(r"[_-]", stem)
    return "-".join([parts[0].lower()] + [p.upper() if len(p) == 2 else p.title() for p in parts[1:]])


def validate_pack(data: Any, base: Dict[str, Any]) -> List[str]:
    errors = []
    if not isinstance(data, dict) or not data:
        return ["top level must be a non-empty JSON object"]
    flat = flatten(data)
    for k, v in flat.items():
        if not isinstance(v, str):
            errors.append(f"value at '{k}' is not a string")
        elif re.search(r"<\s*script|javascript:|\$\{|\{\{.*\}\}", v, re.I):
            errors.append(f"value at '{k}' contains executable-looking content")
    if base and not (set(flat) & set(base)):
        errors.append("shares no keys with the default locale, so it would never be used")
    return errors


def install_incoming(fix: bool) -> List[str]:
    notes: List[str] = []
    if not INCOMING.is_dir():
        return notes
    base = flatten(read_json(LOCALES / f"{DEFAULT_LOCALE}.json", {}))
    for f in sorted(p for p in INCOMING.iterdir() if p.is_file() and p.name not in (".gitkeep", "README.md")):
        candidates: Dict[str, bytes] = {}
        reason = None
        if f.stat().st_size > MAX_PACK_BYTES * 5:
            reason = "file too large"
        elif f.suffix == ".json":
            candidates[f.stem] = f.read_bytes()
        elif f.suffix == ".zip":
            try:
                with zipfile.ZipFile(f) as z:
                    for info in z.infolist():
                        name = Path(info.filename)
                        if info.is_dir() or name.suffix != ".json" or name.name == "manifest.json":
                            continue
                        if name.is_absolute() or ".." in name.parts or info.file_size > MAX_PACK_BYTES:
                            reason = f"unsafe or oversized member {info.filename}"
                            break
                        candidates[name.stem] = z.read(info)
            except zipfile.BadZipFile:
                reason = "not a valid zip file"
        else:
            reason = "unsupported file type (use <code>.json or a .zip of them)"
        installed = []
        for stem, raw in candidates.items():
            code = normalize_code(stem)
            if not LOCALE_CODE.match(code):
                reason = f"'{stem}' is not a valid language code (expected e.g. es or pt-BR)"
                break
            try:
                data = json.loads(raw.decode("utf-8"))
            except (ValueError, UnicodeDecodeError):
                reason = f"{stem}: not valid UTF-8 JSON"
                break
            errs = validate_pack(data, base)
            if errs:
                reason = f"{stem}: " + "; ".join(errs)
                break
            installed.append((code, data))
        if not reason and not installed:
            reason = "contains no language JSON files"
        if reason:
            notes.append(f"[LANG] incoming package {f.name} rejected: {reason}")
            if fix:
                rej = INCOMING / "rejected"
                rej.mkdir(exist_ok=True)
                shutil.move(str(f), rej / f.name)
                (rej / f"{f.name}.reason.txt").write_text(reason + "\n", encoding="utf-8")
        elif fix:
            for code, data in installed:
                write_json(LOCALES / f"{code}.json", data)
            f.unlink()
            notes.append(f"[LANG] installed {', '.join(c for c, _ in installed)} from {f.name}")
        else:
            notes.append(f"[LANG] incoming package {f.name} is valid and waiting to be installed ({', '.join(c for c, _ in installed)})")
    return notes


def scan_languages(fix: bool) -> List[str]:
    problems = install_incoming(fix)
    LOCALES.mkdir(parents=True, exist_ok=True)
    base_path = LOCALES / f"{DEFAULT_LOCALE}.json"
    base = read_json(base_path)
    if base is None:
        return problems + [f"[LANG] default locale {DEFAULT_LOCALE}.json is missing or invalid"]
    base_flat = flatten(base)
    manifest: Dict[str, Any] = {"default": DEFAULT_LOCALE, "locales": {}}
    for f in sorted(LOCALES.glob("*.json")):
        code = normalize_code(f.stem)
        if code != f.stem:
            problems.append(f"[LANG] {f.name} should be named {code}.json")
            if fix and not (LOCALES / f"{code}.json").exists():
                f = f.rename(LOCALES / f"{code}.json")
            else:
                continue
        data = read_json(f)
        if data is None:
            problems.append(f"[LANG] {f.name} is not valid JSON")
            continue
        text = json.dumps(data, indent=2, ensure_ascii=False) + "\n"
        if f.read_text(encoding="utf-8") != text:
            problems.append(f"[LANG] {f.name} is not in the standard format")
            if fix:
                f.write_text(text, encoding="utf-8")
        flat = flatten(data)
        missing = sorted(set(base_flat) - set(flat))
        if missing and code != DEFAULT_LOCALE:
            problems.append(f"[LANG] TRANSLATION GAP: {code} is missing {len(missing)} of {len(base_flat)} keys ({', '.join(missing[:3])}{'...' if len(missing) > 3 else ''})")
        manifest["locales"][code] = {
            "keys": len(flat),
            "coverage": round(len(set(flat) & set(base_flat)) / max(1, len(base_flat)), 3),
            "sha256": hashlib.sha256(f.read_bytes()).hexdigest(),
        }
    if read_json(MANIFEST) != manifest:
        problems.append("[LANG] manifest.json is out of date")
        if fix:
            write_json(MANIFEST, manifest)
    for t in sorted(TRANSCRIPTS.glob("*.json")) if TRANSCRIPTS.is_dir() else []:
        s = read_json(t, {})
        if "LANGUAGE_PACK_MISSING" in s.get("flags", []):
            problems.append(f"[LANG] speech in {s.get('language')} ({s.get('language_code')}) was transcribed ({t.name}) but no language pack is installed")
    return problems


# ----------------------------------------------------------------------------- maintenance
def scan_maintenance(fix: bool) -> List[str]:
    problems: List[str] = []
    for d in (REGIONS_DIR, SNAP_DIR, INCOMING):
        if not d.is_dir():
            problems.append(f"[MAINT] missing directory {d.relative_to(ROOT_DIR)}")
            if fix:
                d.mkdir(parents=True, exist_ok=True)
    regions = load_regions()
    for f in sorted(REGIONS_DIR.glob("*.json")):
        data = read_json(f)
        if not isinstance(data, dict) or "region" not in data:
            problems.append(f"[MAINT] {f.name} is not a valid region file")
            continue
        if data["region"] != f.stem:
            problems.append(f"[MAINT] {f.name}: region id '{data['region']}' does not match the file name")
        if data.get("parent") and data["parent"] not in regions:
            problems.append(f"[MAINT] {f.name}: unknown parent region '{data['parent']}'")
        ids = [a.get("id") for a in data.get("authorities", [])]
        if len(ids) != len(set(ids)):
            problems.append(f"[MAINT] {f.name}: duplicate authority ids")
        for a in data.get("authorities", []):
            if not str(a.get("url", "")).startswith("https://"):
                problems.append(f"[MAINT] {f.name}: authority {a.get('id')} needs an https URL")
        for r in data.get("rules", []):
            if r.get("authority") not in set(ids) | {"policy"}:
                problems.append(f"[MAINT] {f.name}: rule {r.get('id')} cites unknown authority {r.get('authority')}")
            if r.get("severity") not in SEVERITIES:
                problems.append(f"[MAINT] {f.name}: rule {r.get('id')} has invalid severity")
            if "when" not in r or not ("require" in r or "require_any" in r):
                problems.append(f"[MAINT] {f.name}: rule {r.get('id')} needs 'when' and 'require' or 'require_any'")
    wanted = {f"{c}/{a['id']}" for c, r in regions.items() for a in r.get("authorities", [])}
    state = read_json(STATE_FILE, {"authorities": {}})
    for key in sorted(set(state.get("authorities", {})) - wanted):
        problems.append(f"[MAINT] state.json tracks removed authority {key}")
        if fix:
            del state["authorities"][key]
            write_json(STATE_FILE, state)
    official = LOCALES.resolve()
    for p in ROOT_DIR.rglob("*"):
        if not p.is_file() or SKIP_DIRS & set(p.relative_to(ROOT_DIR).parts):
            continue
        rel = p.relative_to(ROOT_DIR)
        stray = p.suffix in (".po", ".xliff", ".xlf", ".arb")
        if p.suffix == ".json" and p.parent.name in ("locales", "translations", "i18n") and p.parent.resolve() != official \
                and LOCALE_CODE.match(normalize_code(p.stem)):
            stray = True
        if stray:
            problems.append(f"[MAINT] misplaced translation file {rel}; belongs in lib/LanguageLibrary/incoming/")
            if fix and p.suffix == ".json":
                INCOMING.mkdir(parents=True, exist_ok=True)
                target = INCOMING / p.name
                if not target.exists():
                    shutil.move(str(p), target)
    if not (LANG_DIR / "um-lang.js").exists():
        problems.append("[MAINT] lib/LanguageLibrary/um-lang.js is missing")
    return problems


# ----------------------------------------------------------------------------- cli
def report(title: str, problems: List[str]) -> int:
    if bot_learning:
        problems = bot_learning.learn(f"{BOT_NAME} {title}", problems)
    print(f"{title}: " + ("OK" if not problems else f"{len(problems)} item(s)"))
    for p in problems:
        print(f" - {p}")
    return 1 if problems else 0


def option(args: List[str], name: str) -> Optional[str]:
    return args[args.index(name) + 1] if name in args and args.index(name) + 1 < len(args) else None


def main() -> None:
    args = sys.argv[1:]
    if not args or args[0] in ("-h", "--help"):
        sys.exit(__doc__)
    cmd, rest = args[0], args[1:]
    if cmd == "laws":
        if "--approve" in rest:
            target = option(rest, "--approve")
            check_laws(approve=target, approve_all=target is None)
            print(f"Approved {'all regions' if target is None else target}.")
            return
        sys.exit(report("LAWS", check_laws()))
    elif cmd == "flags":
        region = option(rest, "--region")
        out = option(rest, "--json")
        pos = [a for a in rest if not a.startswith("--") and a not in (region, out)]
        flags = officer_flags(Path(pos[0]) if pos else OFFICER_LOG, region)
        if out:
            write_json(Path(out), flags)
        sys.exit(report("OFFICER FLAGS", [format_flag(f) for f in flags]))
    elif cmd == "languages":
        sys.exit(report("LANGUAGES", scan_languages("--fix" in rest)))
    elif cmd == "maintain":
        sys.exit(report("MAINTENANCE", scan_maintenance("--fix" in rest)))
    elif cmd == "fix":
        if bot_learning and not bot_learning.fix_allowed(BOT_NAME, "auto-fix"):
            sys.exit(f"{BOT_NAME}: auto-fix keeps failing and is disabled until a human runs: python3 bot_learning.py reset-fix {BOT_NAME} auto-fix")
        before = len(scan_languages(False)) + len(scan_maintenance(False))
        scan_languages(True)
        scan_maintenance(True)
        if bot_learning:
            bot_learning.record_fix(BOT_NAME, "auto-fix", len(scan_languages(False)) + len(scan_maintenance(False)) <= before)
        print("Fixes applied. Remaining:")
        sys.exit(report("LANGUAGES", scan_languages(False)) | report("MAINTENANCE", scan_maintenance(False)))
    elif cmd == "audit":
        status = report("LAWS", check_laws())
        status |= report("OFFICER FLAGS", [format_flag(f) for f in officer_flags()])
        status |= report("LANGUAGES", scan_languages(False))
        status |= report("MAINTENANCE", scan_maintenance(False))
        import librarian_meds
        status |= report("MEDICATIONS", librarian_meds.validate() + librarian_meds.refresh())
        sys.exit(status)
    elif cmd == "meds":
        import librarian_meds
        sys.exit(librarian_meds.run(rest))
    elif cmd in ("transcribe", "identify"):
        import librarian_speech
        sys.argv = ["librarian_speech.py", "audio" if cmd == "transcribe" else "text"] + rest
        librarian_speech.main()
    else:
        sys.exit(f"Unknown command: {cmd}\n\n{__doc__}")


if __name__ == "__main__":
    main()
