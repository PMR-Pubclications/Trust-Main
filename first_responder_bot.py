#!/usr/bin/env python3
"""Annon-Responder: keeps the fire, police and EMS scripts correct and connected.

  python3 first_responder_bot.py audit      static + wiring checks (exit 1 on findings)
  python3 first_responder_bot.py fix        apply safe fixes, then audit
  python3 first_responder_bot.py selftest   run the services against a live daemon, the EMS medication gate and the voice parser

Safe fixes: missing stdlib imports, stray [span_N] markers, committed __pycache__, filenames with stray characters,
the shared requirements file. Everything else (endpoint or socket mismatches, failing services) is reported, not guessed.
Scope: Trust-Main modules (ems, fire, police, firstResponder, lifeguard) and the Annon dispatcher / agency bridge.
"""
from __future__ import annotations

import ast
import hashlib
import json
import os
import re
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from typing import List

try:
    import bot_learning
except ImportError:  # repositories that don't carry the learning module yet keep working unchanged
    bot_learning = None

BOT_NAME = "Annon-Responder"
ROOT = Path(__file__).resolve().parent
MODULE_DIRS = ["modules/ems", "modules/fire", "modules/police", "modules/firstResponder", "modules/lifeguard", "modules/dot", "modules/modules"]
IDENTICAL_OK = {"standardizedTimecardHeader.json", ".gitkeep"}
BRIDGE_DIRS = ["modules/Annon/dispatcher", "modules/Annon/scripts/integration", "modules/Annon/scripts/deploy", "modules/Annon/scripts/utils"]
SERVICES = {"ems": "ems_service.py", "fire": "fire_service.py", "police": "police_service.py"}
REQUIREMENTS = ROOT / "modules" / "requirements-responders.txt"
STDLIB = {"os", "sys", "json", "time", "re", "math", "socket", "struct", "hashlib", "subprocess", "logging", "sqlite3"}
THIRD_PARTY = {"numpy": "numpy", "requests": "requests", "yaml": "PyYAML", "cv2": "opencv-python-headless"}
SPAN = re.compile(r"\[span_\d+\]\(start_span\)\[span_\d+\]\(end_span\)")
STRAY_NAME = re.compile(r"[()\s]")
TEXT_EXT = {".py", ".js", ".md", ".sh", ".json", ".yaml", ".yml"}


def git(*args: str) -> subprocess.CompletedProcess:
    return subprocess.run(["git", *args], cwd=ROOT, capture_output=True, text=True)


def files(exts=None) -> List[Path]:
    out = []
    for d in MODULE_DIRS + BRIDGE_DIRS:
        base = ROOT / d
        if base.exists():
            for p in base.rglob("*"):
                if p.is_file() and "__pycache__" not in p.parts and (exts is None or p.suffix in exts):
                    out.append(p)
    return sorted(set(out))


def rel(p: Path) -> str:
    return str(p.relative_to(ROOT))


def missing_imports(path: Path) -> List[str]:
    try:
        tree = ast.parse(path.read_text(encoding="utf-8"))
    except (SyntaxError, UnicodeDecodeError):
        return []
    have, used = set(), set()
    for n in ast.walk(tree):
        if isinstance(n, ast.Import):
            have |= {(a.asname or a.name).split(".")[0] for a in n.names}
        elif isinstance(n, ast.ImportFrom):
            have |= {a.asname or a.name for a in n.names}
        elif isinstance(n, (ast.FunctionDef, ast.ClassDef)):
            have.add(n.name)
        elif isinstance(n, ast.Name):
            (used if isinstance(n.ctx, ast.Load) else have).add(n.id)
        elif isinstance(n, ast.arg):
            have.add(n.arg)
    return sorted((used & STDLIB) - have)


def add_import(path: Path, name: str) -> None:
    lines = path.read_text(encoding="utf-8").splitlines(keepends=True)
    idx = 0
    for i, line in enumerate(lines):
        if re.match(r"(import|from) \w", line):
            idx = i
            break
        if line.startswith("#!") or line.startswith("#") or not line.strip():
            continue
        if line.lstrip().startswith(('"""', "'''")):
            continue
    lines.insert(idx, f"import {name}\n")
    path.write_text("".join(lines), encoding="utf-8")


def socket_paths() -> dict:
    out = {}
    for p in files({".py"}):
        m = re.search(r'^SOCKET_PATH\s*=\s*["\']([^"\']+)["\']', p.read_text(encoding="utf-8"), re.M)
        if m:
            out[rel(p)] = m.group(1)
    return out


def bridge_endpoints() -> dict:
    p = ROOT / "modules/Annon/scripts/integration/agency_bridge.py"
    if not p.exists():
        return {}
    return {k: v for k, v in re.findall(r'"([A-Z]+)":\s*"(http[^"]+)"', p.read_text(encoding="utf-8"))}


def config_endpoints() -> dict:
    p = ROOT / "modules/Annon/config/config.yaml"
    if not p.exists():
        return {}
    out, name = {}, None
    for line in p.read_text(encoding="utf-8").splitlines():
        m = re.match(r"^  (\w+):\s*$", line)
        if m:
            name = m.group(1).upper()
        e = re.match(r'^\s+endpoint:\s*"([^"]+)"', line)
        if e and name:
            out[name] = e.group(1)
    return out


def structure(fix: bool) -> List[str]:
    """Redundant, misplaced and unreferenced files inside the responder directories."""
    out: List[str] = []
    seen: dict = {}
    for p in files():
        if p.name in IDENTICAL_OK or p.stat().st_size == 0:
            continue
        h = hashlib.sha256(p.read_bytes()).hexdigest()
        if h in seen:
            out.append(f"[DUPLICATE] {rel(p)} is identical to {rel(seen[h])}; keep one")
        else:
            seen[h] = p
    for d in MODULE_DIRS:
        base = ROOT / d
        for sub in (base.rglob("*") if base.exists() else []):
            if sub.is_dir() and "__pycache__" not in sub.parts:
                if sub.name == sub.parent.name:
                    out.append(f"[NESTED] {rel(sub)} repeats its parent's name; move its contents up")
                if sub.name == "modules":
                    out.append(f"[NESTED] {rel(sub)} is a 'modules' folder inside modules/")
                kids = [k for k in sub.iterdir() if k.name != "__pycache__"]
                if all(k.name == ".gitkeep" for k in kids):
                    if fix and kids:
                        git("rm", "-q", "-f", rel(kids[0]))
                    elif sub.name not in ("data", "build", "vendor"):
                        out.append(f"[EMPTY] {rel(sub)} holds no files")
    fr = ROOT / "modules/firstResponder"
    cmake = fr / "CMakeLists.txt"
    if cmake.exists():
        for src in re.findall(r"^\s+(src/[\w./]+)", cmake.read_text(encoding="utf-8"), re.M):
            if not (fr / src).exists():
                out.append(f"[BUILD] CMakeLists.txt lists {src} but it does not exist")
        for cpp in (fr / "src").glob("*.cpp") if (fr / "src").exists() else []:
            for inc in re.findall(r'#include\s+"([^"]+)"', cpp.read_text(encoding="utf-8")):
                if not any((d / inc).exists() for d in (fr / "include", cpp.parent)) and "/" not in inc:
                    out.append(f"[BUILD] {rel(cpp)} includes {inc} which is not in include/")
    for sh in files({".sh"}):
        if subprocess.run(["bash", "-n", str(sh)], capture_output=True).returncode != 0:
            out.append(f"[SHELL] {rel(sh)} has a syntax error")
        text = sh.read_text(encoding="utf-8")
        for ref in set(re.findall(r"python3 \"?(?:\$\w+/)?([\w/]+\.py)", text)):
            guarded = f'-f "{ref}"' in text
            if not guarded and not any((b / ref).exists() for b in (sh.parent, sh.parent.parent, ROOT)):
                out.append(f"[SHELL] {rel(sh)} runs {ref} which does not exist")
        if sh.name == "build.sh" and "BASH_SOURCE" not in text:
            out.append(f"[SHELL] {rel(sh)} does not cd to its own directory")
    for d in ("ems", "fire", "police"):
        if not (ROOT / "modules" / d / "build.sh").exists():
            out.append(f"[BUILD] modules/{d}/build.sh is missing")
    return out


def audit(fix: bool = False) -> List[str]:
    problems: List[str] = []
    pending_git: List[List[str]] = []

    for p in files():
        if STRAY_NAME.search(p.name):
            new = re.sub(r"[()\s]+", "", p.name)
            if fix and not (p.parent / new).exists():
                pending_git.append(["mv", rel(p), rel(p.parent / new)])
                continue
            problems.append(f"[NAME] {rel(p)} has stray characters in its name (expected {new})")

    for p in files():
        if STRAY_NAME.search(p.name):
            continue
        if p.suffix in TEXT_EXT:
            try:
                text = p.read_text(encoding="utf-8")
            except UnicodeDecodeError:
                continue
            if SPAN.search(text):
                if fix:
                    p.write_text(SPAN.sub("", text), encoding="utf-8")
                else:
                    problems.append(f"[JUNK] {rel(p)} contains [span_N] markers")
        if p.suffix == ".py":
            src = p.read_text(encoding="utf-8")
            try:
                compile(src, str(p), "exec")
            except SyntaxError as e:
                problems.append(f"[SYNTAX] {rel(p)}:{e.lineno}: {e.msg}")
                continue
            for name in missing_imports(p):
                if fix:
                    add_import(p, name)
                else:
                    problems.append(f"[IMPORT] {rel(p)} uses '{name}' without importing it")

    tracked = git("ls-files", *MODULE_DIRS).stdout.splitlines()
    for t in tracked:
        if "__pycache__" in t or t.endswith(".pyc"):
            if fix:
                git("rm", "-q", "--cached", t)
                (ROOT / t).unlink(missing_ok=True)
            else:
                problems.append(f"[CACHE] {t} is committed")

    used = {m for p in files({".py"}) for m in re.findall(r"^\s*(?:import|from)\s+(\w+)", p.read_text(encoding="utf-8"), re.M)}
    needed = sorted(THIRD_PARTY[m] for m in THIRD_PARTY if m in used)
    declared = REQUIREMENTS.read_text(encoding="utf-8").split() if REQUIREMENTS.exists() else []
    absent = [n for n in needed if n not in declared]
    if absent:
        if fix:
            REQUIREMENTS.write_text("\n".join(sorted(set(declared) | set(needed))) + "\n", encoding="utf-8")
        else:
            problems.append(f"[DEPS] {rel(REQUIREMENTS)} is missing: {', '.join(absent)}")

    for args in pending_git:
        if git(*args).returncode != 0:
            os.rename(ROOT / args[1], ROOT / args[2])

    problems += structure(fix)

    socks = socket_paths()
    if len(set(socks.values())) > 1:
        problems.append("[LINK] SOCKET_PATH differs between scripts: " + ", ".join(f"{k}={v}" for k, v in socks.items()))
    if not any("first_responder_daemon" in k for k in socks):
        problems.append("[LINK] the firstResponder daemon does not define SOCKET_PATH, so services cannot connect")

    bridge, cfg = bridge_endpoints(), config_endpoints()
    for agency, url in bridge.items():
        base = cfg.get(agency if agency != "HOSPITAL" else "HOSPITAL")
        if base is None:
            problems.append(f"[LINK] agency_bridge has {agency} but config.yaml has no such agency")
        elif not url.startswith(base.rstrip("/") + "/"):
            problems.append(f"[LINK] {agency}: bridge uses {url} but config.yaml says {base}")
    for agency in cfg:
        if agency not in bridge:
            problems.append(f"[LINK] config.yaml agency {agency} is not routable through agency_bridge")

    if not (ROOT / "modules/Annon/dispatcher/listen_and_execute.sh").exists():
        problems.append("[LINK] dispatcher/listen_and_execute.sh is missing, so listener.py cannot dispatch")
    for svc, script in SERVICES.items():
        for d in (f"modules/{svc}",):
            if not (ROOT / d / script).exists():
                problems.append(f"[LINK] {d}/{script} is missing")
    return problems


def selftest() -> List[str]:
    problems: List[str] = []
    for svc, script in SERVICES.items():
        for dep in ("numpy", "cv2"):
            try:
                __import__(dep)
            except ImportError:
                return [f"[SELFTEST] {dep} not installed; run pip install -r {rel(REQUIREMENTS)}"]

    sock = next(iter(socket_paths().values()), "/tmp/trust_first_responder.sock")
    daemon = None
    if os.path.exists(sock):
        import socket as _s
        probe = _s.socket(_s.AF_UNIX, _s.SOCK_STREAM)
        try:
            probe.connect(sock)
        except OSError:
            os.remove(sock)
        finally:
            probe.close()
    if os.path.exists(sock):
        problems.append(f"[SELFTEST] {sock} already exists (a real daemon?); skipping daemon test")
    else:
        daemon = subprocess.Popen([sys.executable, "first_responder_daemon.py"], cwd=ROOT / "modules/firstResponder/src",
                                  stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        for _ in range(50):
            if os.path.exists(sock):
                break
            time.sleep(0.1)
    try:
        for svc, script in SERVICES.items():
            r = subprocess.run([sys.executable, script], cwd=ROOT / "modules" / svc, capture_output=True, text=True, timeout=120)
            if r.returncode != 0:
                problems.append(f"[SELFTEST] {svc}/{script} failed: {(r.stderr.strip().splitlines() or ['?'])[-1]}")
                continue
            try:
                status = json.loads(r.stdout).get("status")
            except ValueError:
                problems.append(f"[SELFTEST] {svc}/{script} did not print JSON")
                continue
            if daemon and status != "ONLINE":
                problems.append(f"[SELFTEST] {svc} could not reach the daemon (status {status})")
    except subprocess.TimeoutExpired as e:
        problems.append(f"[SELFTEST] {e.cmd[-1]} timed out")
    finally:
        if daemon:
            daemon.terminate()
            daemon.wait()

    code = r'''
import sys, json
sys.path.insert(0, "modules/ems")
sys.path.insert(0, "modules/Annon/scripts/utils")
import ems_medication_checker as g
g._speak = lambda p: None
from ems_voice_parser import EMSVoiceParser
cases = [("nitroglycerin", ["Viagra"], False), ("morphine", ["Xanax"], False), ("epinephrine", ["Lisinopril"], True)]
bad = [c for c in cases if g.verify_and_authorize_medication(c[0], {"active_medications": c[1]}) != c[2]]
recs = EMSVoiceParser().parse_transcript("Pushed 1 mg epinephrine IV.")
if not recs or recs[0].entity.lower() != "epinephrine":
    bad.append("voice parser")
print(json.dumps(bad))
'''
    with tempfile.TemporaryDirectory() as td:
        env = {**os.environ, "LIBRARIAN_MED_FLAGS": str(Path(td) / "flags.jsonl")}
        r = subprocess.run([sys.executable, "-c", code], cwd=ROOT, capture_output=True, text=True, env=env, timeout=60)
    if r.returncode != 0:
        problems.append(f"[SELFTEST] medication gate crashed: {(r.stderr.strip().splitlines() or ['?'])[-1]}")
    else:
        bad = json.loads(r.stdout.strip().splitlines()[-1])
        if bad:
            problems.append(f"[SELFTEST] EMS gate / voice parser wrong for: {bad}")
    return problems


def main() -> None:
    cmd = sys.argv[1] if len(sys.argv) > 1 else "audit"
    if cmd not in ("audit", "fix", "selftest"):
        sys.exit(__doc__)
    if cmd == "selftest":
        problems = selftest()
    else:
        if cmd == "fix":
            if bot_learning and not bot_learning.fix_allowed(BOT_NAME, "auto-fix"):
                print(f"{BOT_NAME}: auto-fix keeps failing and is disabled until a human runs: python3 bot_learning.py reset-fix {BOT_NAME} auto-fix")
            else:
                before = len(audit())
                audit(fix=True)
                if bot_learning:
                    bot_learning.record_fix(BOT_NAME, "auto-fix", len(audit()) <= before)
                print(f"{BOT_NAME}: safe fixes applied.")
        problems = audit()
        problems = bot_learning.learn(BOT_NAME, problems) if bot_learning else problems
    print(f"{BOT_NAME} {cmd}: " + ("OK" if not problems else f"{len(problems)} item(s)"))
    for p in problems:
        print(f" - {p}")
    sys.exit(1 if problems else 0)


if __name__ == "__main__":
    main()
