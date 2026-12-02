#!/usr/bin/env python3
"""Annon-Voice: keeps the spoken interface universal across every repository.

  python3 voice_bot.py audit [owner]            vocabulary, router and audio/camera health for all repos
  python3 voice_bot.py fix [owner] [--no-push]  sync the universal vocabulary + resolver, dedupe phrases
  python3 voice_bot.py selftest                 every phrase must resolve to its own intent

Hardware faults (a camera or microphone that is off) are reported, never silently "fixed".
"""
import hashlib
import json
import shutil
import sys
import tempfile
from pathlib import Path
from typing import Any, Dict, List

try:
    import bot_learning
except ImportError:  # repositories that don't carry the learning module yet keep working unchanged
    bot_learning = None

from security_bot import clone, git, list_repos, run

BOT_NAME = "Annon-Voice"
BOT_EMAIL = "annon-voice@users.noreply.github.com"
ROOT_DIR = Path(__file__).resolve().parent
UNIVERSAL_FILES = ["voice_universal.py", "voice_vocabulary.json", "sensor_status.py", "voice_reader.py", "bot_learning.py"]
ENGINE_REPO = "AudioVideoEngine-CPP"
ENGINE_COMPONENTS = {
    "microphone input": "src/audio_input_driver.hpp",
    "acoustics (LMS adaptive filter)": "src/lmsAdaptiveFilter.cpp",
    "camera interface": "include/CameraInterface.h",
    "camera/microphone state monitor": "include/SensorMonitor.h",
}
ROUTER_NAMES = {"voice_command_router.py", "voice_commands.py"}
REQUIRED_INTENT_KEYS = {"id", "domain", "phrases", "action"}


def sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def load_vocab() -> Dict[str, Any]:
    return json.loads((ROOT_DIR / "voice_vocabulary.json").read_text(encoding="utf-8"))


def vocabulary_problems(vocab: Dict[str, Any], root: Path = ROOT_DIR) -> List[str]:
    problems: List[str] = []
    seen: Dict[str, str] = {}
    ids = set()
    for intent in vocab.get("intents", []):
        missing = REQUIRED_INTENT_KEYS - set(intent)
        if missing:
            problems.append(f"[VOCAB] intent {intent.get('id', '?')} missing {sorted(missing)}")
            continue
        if intent["id"] in ids:
            problems.append(f"[VOCAB] duplicate intent id {intent['id']}")
        ids.add(intent["id"])
        for p in intent["phrases"]:
            key = " ".join(p.lower().split())
            if key in seen and seen[key] != intent["id"]:
                problems.append(f"[VOCAB] phrase '{p}' is ambiguous: {seen[key]} and {intent['id']}")
            seen.setdefault(key, intent["id"])
        if intent["action"] == "command":
            argv = intent.get("argv") or []
            if len(argv) < 2 or not (root / argv[1]).exists():
                problems.append(f"[VOCAB] {intent['id']} runs missing file {argv[1] if len(argv) > 1 else '(no argv)'}")
    return problems


def reader_problems() -> List[str]:
    """The reader needs OCR and a speech engine; report what is missing."""
    out = []
    if not shutil.which("tesseract"):
        out.append("[READER] tesseract not installed: on-screen text cannot be recognised (apt install tesseract-ocr)")
    if not any(shutil.which(t) for t in ("espeak-ng", "espeak", "spd-say", "say")) and sys.platform != "win32":
        out.append("[READER] no speech engine installed (apt install espeak-ng)")
    return out


def selftest() -> List[str]:
    sys.path.insert(0, str(ROOT_DIR))
    import voice_universal as vu

    vocab = vu.load_vocab()
    failures = []
    for intent in vocab["intents"]:
        for phrase in intent["phrases"]:
            for spoken in (phrase, "hey annon " + phrase):
                got, _ = vu.resolve(spoken, vocab)
                if not got or got["id"] != intent["id"]:
                    failures.append(f"[SELFTEST] '{spoken}' resolved to {got['id'] if got else 'nothing'}, expected {intent['id']}")
    return failures


def scan_repo(repo: Path, name: str) -> List[str]:
    problems: List[str] = []
    for f in UNIVERSAL_FILES:
        target = repo / f
        if not target.exists():
            problems.append(f"[UNIVERSAL] {f} missing")
        elif sha(target) != sha(ROOT_DIR / f):
            problems.append(f"[UNIVERSAL] {f} differs from the canonical Trust-Main copy")
    for f in repo.rglob("*"):
        if f.name in ROUTER_NAMES and f.is_file() and ".git" not in f.parts:
            if "voice_universal" not in f.read_text(errors="ignore"):
                problems.append(f"[ROUTER] {f.relative_to(repo)} does not fall back to the universal vocabulary")
    if name == ENGINE_REPO:
        for label, rel in ENGINE_COMPONENTS.items():
            if not (repo / rel).exists():
                problems.append(f"[ENGINE] {label} missing ({rel})")
        if not (repo / "tests").is_dir() or not any((repo / "tests").iterdir()):
            problems.append("[ENGINE] no tests to verify audio/camera functions")
        sys.path.insert(0, str(ROOT_DIR))
        from sensor_status import off_intervals, read_events

        log = repo / "var" / "lib" / "trust" / "security" / "sensor_events.jsonl"
        if log.exists():
            for i in off_intervals(read_events(log)):
                problems.append(f"[SENSOR] {i['sensor']} {i['device']} off at {i['off_at']}" + (" and STILL OFF" if i["still_off"] else ""))
    return problems


def commit(repo: Path, message: str):
    return git(repo, "-c", f"user.name={BOT_NAME}", "-c", f"user.email={BOT_EMAIL}",
               "-c", "commit.gpgsign=false", "commit", "-q", "-m", message)


def dedupe_vocabulary() -> List[str]:
    """Keeps the first owner of an ambiguous phrase, rewriting the canonical vocabulary."""
    path = ROOT_DIR / "voice_vocabulary.json"
    vocab = load_vocab()
    seen, fixes = set(), []
    for intent in vocab["intents"]:
        kept = []
        for p in intent["phrases"]:
            key = " ".join(p.lower().split())
            if key in seen:
                fixes.append(f"removed duplicate phrase '{p}' from {intent['id']}")
            else:
                seen.add(key)
                kept.append(p)
        intent["phrases"] = kept
    if fixes:
        path.write_text(json.dumps(vocab, indent=2) + "\n", encoding="utf-8")
    return fixes


def for_each_repo(owner: str):
    run("gh", "auth", "setup-git")
    with tempfile.TemporaryDirectory() as tmp:
        for r in list_repos(owner):
            dest = Path(tmp) / r["name"]
            yield r, dest, clone(owner, r["name"], dest)


def cmd_audit(owner: str) -> int:
    problems = vocabulary_problems(load_vocab()) + selftest() + reader_problems()
    problems = [f"[Trust-Main] {p}" for p in problems]
    for r, dest, ok in for_each_repo(owner):
        if not ok:
            problems.append(f"[{r['name']}] could not be cloned")
            continue
        problems += [f"[{r['name']}] {p}" for p in scan_repo(dest, r["name"])]
    problems = bot_learning.learn(BOT_NAME, problems) if bot_learning else problems
    if not problems:
        print(f"VOICE INTERFACE UNIVERSAL AND HEALTHY across {owner}.")
        return 0
    print(f"{len(problems)} VOICE PROBLEM(S):")
    print("\n".join(f" - {p}" for p in problems))
    return 1


def cmd_fix(owner: str, push: bool) -> int:
    for fx in dedupe_vocabulary():
        print(f"[Trust-Main] {fx}")
    remaining = vocabulary_problems(load_vocab()) + selftest()
    if remaining:
        print("Vocabulary still invalid, refusing to sync:\n" + "\n".join(remaining))
        return 1
    failed = False
    for r, dest, ok in for_each_repo(owner):
        name = r["name"]
        if not ok:
            print(f"[{name}] clone failed")
            failed = True
            continue
        if name == "Trust-Main":
            continue
        changed = []
        for f in UNIVERSAL_FILES:
            t = dest / f
            if not t.exists() or sha(t) != sha(ROOT_DIR / f):
                shutil.copy2(ROOT_DIR / f, t)
                changed.append(f)
        if not changed:
            print(f"[{name}] already universal")
            continue
        git(dest, "add", "-f", *changed)
        commit(dest, "Sync universal voice vocabulary and resolver (Annon-Voice)")
        if push:
            res = git(dest, "push", "-q", "origin", "HEAD")
            failed |= res.returncode != 0
            print(f"[{name}] synced {changed}" + ("" if res.returncode == 0 else f" PUSH FAILED: {res.stderr.strip()}"))
        else:
            print(f"[{name}] would sync {changed} (--no-push)")
    return 1 if failed else 0


def main() -> None:
    if len(sys.argv) < 2 or sys.argv[1] not in ("audit", "fix", "selftest"):
        sys.exit(__doc__)
    args = [a for a in sys.argv[2:] if not a.startswith("--")]
    owner = args[0] if args else json.loads((ROOT_DIR / "bot_context.json").read_text()).get("owner", "PMR-Pubclications")
    if sys.argv[1] == "selftest":
        f = selftest() + vocabulary_problems(load_vocab())
        print("\n".join(f) if f else "SELFTEST PASSED")
        sys.exit(1 if f else 0)
    elif sys.argv[1] == "audit":
        sys.exit(cmd_audit(owner))
    sys.exit(cmd_fix(owner, "--no-push" not in sys.argv))


if __name__ == "__main__":
    main()
