#!/usr/bin/env python3
"""Annon-Warden: guards Trust-Shell against tampering, deletion and unwanted network exposure.

  python3 shell_warden.py audit    [--repo PATH]        integrity + code + wiring checks (exit 1 on findings)
  python3 shell_warden.py seal     [--repo PATH]        record a signed manifest of every tracked file (.warden/manifest.json)
  python3 shell_warden.py verify   [--repo PATH]        report modified / deleted / added files against the manifest
  python3 shell_warden.py restore  [--repo PATH]        put modified or deleted files back from the sealed commit
  python3 shell_warden.py guard    [--repo PATH] [--interval S] [--once]   watch and self-heal; logs every event
  python3 shell_warden.py lock|unlock [--repo PATH]     OS immutable flags so other apps cannot delete or edit the files
  python3 shell_warden.py firewall [--platform linux|macos|windows] [--apply --yes]   default-deny ruleset from policy
  python3 shell_warden.py selftest

Set WARDEN_KEY (an Actions secret / host environment variable) to HMAC-sign the manifest; without it the manifest is
only a checksum list and anyone who can write the repo can reseal it. With a key, a tampered manifest is refused.
This raises the cost of an attack; it is not, and no software can honestly be, "impenetrable". Keep branch protection,
2FA and host patching in place as well.
"""
from __future__ import annotations

import fnmatch
import hashlib
import hmac
import json
import os
import platform
import re
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from typing import Any, Dict, List, Optional

try:
    import bot_learning
except ImportError:  # repositories that don't carry the learning module yet keep working unchanged
    bot_learning = None

BOT_NAME = "Annon-Warden"
TESTING = False
ROOT = Path(__file__).resolve().parent
POLICY = ROOT / "shell_guard" / "policy.json"
EVENT_LOG = Path(os.environ.get("WARDEN_EVENT_LOG", ROOT / "var" / "lib" / "trust" / "security" / "warden_events.jsonl"))
MANIFEST_REL = ".warden/manifest.json"
SCAN_EXT = {".js", ".ts", ".py", ".sh", ".java", ".kt", ".gradle", ".yml", ".yaml", ".json", ".xml"}


def policy() -> Dict[str, Any]:
    return json.loads(POLICY.read_text(encoding="utf-8"))


def git(repo: Path, *args: str) -> subprocess.CompletedProcess:
    return subprocess.run(["git", "-C", str(repo), *args], capture_output=True, text=True)


def tracked(repo: Path) -> List[str]:
    out = git(repo, "ls-files", "-z").stdout
    pol = policy()["mutable"]
    return sorted(f for f in out.split("\0") if f and not any(fnmatch.fnmatch(f, g) for g in pol))


def sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def canonical(files: Dict[str, Any]) -> bytes:
    return json.dumps(files, sort_keys=True, separators=(",", ":")).encode()


def sign(files: Dict[str, Any]) -> Optional[str]:
    key = os.environ.get("WARDEN_KEY")
    return hmac.new(key.encode(), canonical(files), hashlib.sha256).hexdigest() if key else None


def event(kind: str, detail: str) -> None:
    EVENT_LOG.parent.mkdir(parents=True, exist_ok=True)
    with EVENT_LOG.open("a", encoding="utf-8") as f:
        f.write(json.dumps({"ts": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), "kind": kind, "detail": detail}) + "\n")


def seal(repo: Path) -> Path:
    files = {f: {"sha256": sha(repo / f)} for f in tracked(repo) if (repo / f).is_file()}
    head = git(repo, "rev-parse", "--verify", "HEAD").stdout.strip()
    if not head:
        raise SystemExit("Refusing to seal: the repository has no commits to restore from.")
    dirty = [f for f in git(repo, "diff", "--name-only").stdout.split() if f in files]
    if dirty:
        raise SystemExit(f"Refusing to seal: uncommitted changes in {', '.join(dirty)}. Commit them first.")
    m = {"version": 1, "commit": head, "files": files, "sig": sign(files)}
    path = repo / MANIFEST_REL
    path.parent.mkdir(exist_ok=True)
    path.write_text(json.dumps(m, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    return path


def verify(repo: Path) -> Dict[str, Any]:
    res: Dict[str, Any] = {"modified": [], "deleted": [], "added": [], "manifest": "ok"}
    path = repo / MANIFEST_REL
    if not path.exists():
        res["manifest"] = "missing"
        return res
    try:
        m = json.loads(path.read_text(encoding="utf-8"))
        files = m["files"]
    except (ValueError, KeyError):
        res["manifest"] = "corrupt"
        return res
    key = os.environ.get("WARDEN_KEY")
    if key and not hmac.compare_digest(m.get("sig") or "", sign(files) or ""):
        res["manifest"] = "tampered"
        return res
    if not key:
        res["manifest"] = "unsigned"
    for f, meta in files.items():
        p = repo / f
        if not p.is_file():
            res["deleted"].append(f)
        elif sha(p) != meta["sha256"]:
            res["modified"].append(f)
    sealed = set(files)
    res["added"] = [f for f in tracked(repo) if f not in sealed]
    res["commit"] = m.get("commit")
    return res


def restore(repo: Path, res: Optional[Dict[str, Any]] = None) -> List[str]:
    res = res or verify(repo)
    if res["manifest"] in ("tampered", "corrupt", "missing"):
        return []
    done = []
    for f in res["deleted"] + res["modified"]:
        r = git(repo, "checkout", res["commit"], "--", f)
        if r.returncode == 0:
            done.append(f)
            event("RESTORED", f)
        else:
            event("RESTORE_FAILED", f"{f}: {r.stderr.strip()}")
    return done


def lock(repo: Path, on: bool) -> List[str]:
    notes = []
    for f in tracked(repo):
        p = str(repo / f)
        system = platform.system()
        if system == "Linux":
            cmd = ["chattr", "+i" if on else "-i", p]
        elif system == "Darwin":
            cmd = ["chflags", "uchg" if on else "nouchg", p]
        else:
            cmd = ["icacls", p, "/deny" if on else "/remove:d", "*S-1-1-0:(DE,WD)"] if on else ["icacls", p, "/remove:d", "*S-1-1-0"]
        r = subprocess.run(cmd, capture_output=True, text=True)
        if r.returncode != 0:
            notes.append(f"{f}: {(r.stderr or r.stdout).strip()[:80]} (needs administrator rights or a supporting filesystem)")
            break
    return notes


def guard(repo: Path, interval: float, once: bool) -> int:
    while True:
        res = verify(repo)
        if res["manifest"] in ("tampered", "corrupt", "missing"):
            event("MANIFEST_" + res["manifest"].upper(), str(repo))
            print(f"[{BOT_NAME}] manifest {res['manifest']}: refusing to auto-restore")
            if once:
                return 1
        elif res["deleted"] or res["modified"]:
            for f in res["deleted"]:
                event("DELETED", f)
            for f in res["modified"]:
                event("MODIFIED", f)
            if bot_learning and not TESTING and not bot_learning.fix_allowed(BOT_NAME, "restore"):
                print(f"[{BOT_NAME}] restore keeps failing and is disabled until a human runs: python3 bot_learning.py reset-fix {BOT_NAME} restore")
                return 1
            done = restore(repo, res)
            print(f"[{BOT_NAME}] restored {len(done)} file(s): {', '.join(done)}")
            if bot_learning and not TESTING:
                total = len(res["deleted"]) + len(res["modified"])
                bot_learning.record_fix(BOT_NAME, "restore", len(done) == total)
                seen = [f"[TAMPER] {f} was deleted and had to be restored" for f in res["deleted"]]
                seen += [f"[TAMPER] {f} was modified and had to be restored" for f in res["modified"]]
                bot_learning.learn(f"{BOT_NAME} tamper", seen)
            if once:
                return 0 if len(done) == len(res["deleted"]) + len(res["modified"]) else 1
        if once:
            return 0
        time.sleep(interval)


# ----------------------------------------------------------------------------- code and wiring checks
def scan_code(repo: Path) -> List[str]:
    pol = policy()
    out: List[str] = []
    for f in tracked(repo):
        p = repo / f
        if p.suffix not in SCAN_EXT or not p.is_file() or p.stat().st_size > 2_000_000:
            continue
        text = p.read_text(encoding="utf-8", errors="replace")
        for rule in pol["forbidden"]:
            if re.search(rule["regex"], text):
                if rule.get("unless") and re.search(rule["unless"], text):
                    continue
                doc = repo / "SECURITY.md"
                if rule.get("unless_doc") and doc.is_file() and rule["unless_doc"] in doc.read_text(errors="replace"):
                    continue
                out.append(f"[{rule['severity']}] {f}: {rule['why']} ({rule['id']})")
        if p.suffix == ".js" and re.search(r"(?m)^(import \w[\w.]* *$|def \w+\(|if __name__ ==)", text):
            out.append(f"[MEDIUM] {f}: contains Python inside a JavaScript file (fragment from another script); split it into its own file")
        if p.suffix == ".js" and shutil.which("node"):
            r = subprocess.run(["node", "--check", str(p)], capture_output=True, text=True)
            if r.returncode != 0:
                out.append(f"[MEDIUM] {f}: does not parse as JavaScript: {next((l for l in r.stderr.splitlines() if 'Error' in l), '?')[:90]}")
        if p.suffix == ".py":
            try:
                compile(text, f, "exec")
            except SyntaxError as e:
                out.append(f"[MEDIUM] {f}:{e.lineno}: {e.msg}")
        if p.suffix == ".js":
            for m in re.finditer(r"path\.join\(__dirname,\s*'([^']+)'\)", text):
                target = (p.parent / m.group(1)).resolve()
                if not target.exists() and not str(target).startswith(str(ROOT.parent)):
                    out.append(f"[MEDIUM] {f}: references {m.group(1)}, which is not part of this checkout")
            for m in re.finditer(r"'--config',\s*'([^']+)'", text):
                if not (p.parent / m.group(1)).exists():
                    out.append(f"[MEDIUM] {f}: references config {m.group(1)}, which does not exist")
    names: Dict[str, str] = {}
    for f in tracked(repo):
        h = sha(repo / f) if (repo / f).is_file() and (repo / f).stat().st_size else None
        if h and h in names:
            out.append(f"[LOW] {f} is identical to {names[h]}")
        elif h:
            names[h] = f
        if re.search(r"[\s()]", Path(f).name):
            out.append(f"[LOW] {f} has stray characters in its name")
    for rel in ("SECURITY.md", ".github/CODEOWNERS"):
        if not (repo / rel).exists():
            out.append(f"[MEDIUM] {rel} is missing (CODEOWNERS makes reviews mandatory on protected branches)")
    return out


def audit(repo: Path) -> List[str]:
    out: List[str] = []
    res = verify(repo)
    if res["manifest"] == "missing":
        out.append("[HIGH] no integrity manifest: run `shell_warden.py seal` and commit .warden/manifest.json")
    elif res["manifest"] in ("tampered", "corrupt"):
        out.append(f"[HIGH] integrity manifest is {res['manifest']}")
    else:
        if res["manifest"] == "unsigned":
            out.append("[MEDIUM] manifest is unsigned; set WARDEN_KEY so only the key holder can reseal")
        out += [f"[HIGH] sealed file deleted: {f}" for f in res["deleted"]]
        out += [f"[HIGH] sealed file modified: {f}" for f in res["modified"]]
        out += [f"[LOW] file not in manifest: {f} (reseal after review)" for f in res["added"]]
    return out + scan_code(repo)


# ----------------------------------------------------------------------------- firewall
def ruleset(kind: str) -> str:
    fw = policy()["firewall"]
    inb, lo, otcp, oudp, rate = fw["inbound_tcp"], fw["loopback_only_tcp"], fw["outbound_tcp"], fw["outbound_udp"], fw["inbound_rate_per_second"]
    if kind == "linux":
        lines = ["table inet trust_warden {", "  chain input {", "    type filter hook input priority 0; policy drop;",
                 "    iif lo accept", "    ct state invalid drop", "    ct state established,related accept",
                 "    ip protocol icmp limit rate 5/second accept", "    ip6 nexthdr ipv6-icmp limit rate 5/second accept"]
        if inb:
            lines.append(f"    tcp dport {{ {', '.join(map(str, inb))} }} ct state new limit rate {rate}/second accept")
        lines += ["  }", "  chain forward { type filter hook forward priority 0; policy drop; }", "  chain output {",
                  "    type filter hook output priority 0; policy drop;", "    oif lo accept", "    ct state established,related accept"]
        if otcp:
            lines.append(f"    tcp dport {{ {', '.join(map(str, otcp))} }} accept")
        if oudp:
            lines.append(f"    udp dport {{ {', '.join(map(str, oudp))} }} accept")
        lines += ["  }", "}"]
        return "\n".join(lines) + "\n"
    if kind == "macos":
        t = ", ".join(map(str, otcp))
        u = ", ".join(map(str, oudp))
        i = f"pass in proto tcp to port {{ {', '.join(map(str, inb))} }} keep state\n" if inb else ""
        return ("set skip on lo0\nblock drop all\n" + i + f"pass out proto tcp to port {{ {t} }} keep state\n"
                + f"pass out proto udp to port {{ {u} }} keep state\n")
    cmds = ["netsh advfirewall set allprofiles state on", "netsh advfirewall set allprofiles firewallpolicy blockinbound,blockoutbound",
            f'netsh advfirewall firewall add rule name="trust_warden_out_tcp" dir=out action=allow protocol=TCP remoteport={",".join(map(str, otcp))}',
            f'netsh advfirewall firewall add rule name="trust_warden_out_udp" dir=out action=allow protocol=UDP remoteport={",".join(map(str, oudp))}']
    if inb:
        cmds.append(f'netsh advfirewall firewall add rule name="trust_warden_in" dir=in action=allow protocol=TCP localport={",".join(map(str, inb))}')
    return "\n".join(cmds) + "\n"


def firewall(kind: Optional[str], apply: bool, yes: bool) -> int:
    kind = kind or {"Linux": "linux", "Darwin": "macos", "Windows": "windows"}.get(platform.system(), "linux")
    text = ruleset(kind)
    print(text)
    if kind == "linux" and shutil.which("nft"):
        with tempfile.NamedTemporaryFile("w", suffix=".nft", delete=False) as t:
            t.write(text)
        r = subprocess.run(["nft", "-c", "-f", t.name], capture_output=True, text=True)
        os.unlink(t.name)
        print("syntax check: " + ("OK" if r.returncode == 0 else f"could not verify ({r.stderr.strip()[:100]})"))
    if not apply:
        print("Dry run. Add --apply --yes to load it (needs administrator rights). Outbound is allow-listed, so check the ports in shell_guard/policy.json first.")
        return 0
    if not yes:
        print("Refusing to apply without --yes.")
        return 2
    if kind == "linux":
        subprocess.run(["nft", "delete", "table", "inet", "trust_warden"], capture_output=True)
        return subprocess.run(["nft", "-f", "-"], input=text, text=True).returncode
    if kind == "macos":
        return subprocess.run(["pfctl", "-f", "-", "-e"], input=text, text=True).returncode
    return max((subprocess.run(c, shell=True).returncode for c in text.splitlines()), default=0)


# ----------------------------------------------------------------------------- selftest
def selftest() -> List[str]:
    global TESTING
    TESTING = True
    problems: List[str] = []
    env_key = os.environ.get("WARDEN_KEY")
    os.environ["WARDEN_KEY"] = "selftest-key"
    with tempfile.TemporaryDirectory() as td:
        os.environ["WARDEN_EVENT_LOG"] = str(Path(td) / "ev.jsonl")
        global EVENT_LOG
        EVENT_LOG = Path(td) / "ev.jsonl"
        repo = Path(td) / "r"
        repo.mkdir()
        for a in (["init", "-q"], ["config", "user.email", "t@t"], ["config", "user.name", "t"], ["config", "commit.gpgsign", "false"]):
            git(repo, *a)
        (repo / "a.js").write_text("console.log(1)\n")
        (repo / "b.txt").write_text("keep\n")
        git(repo, "add", "-A")
        git(repo, "-c", "commit.gpgsign=false", "commit", "-qm", "init")
        seal(repo)
        if verify(repo)["manifest"] != "ok" or verify(repo)["deleted"]:
            problems.append("fresh seal did not verify")
        (repo / "a.js").unlink()
        (repo / "b.txt").write_text("evil\n")
        guard(repo, 0, True)
        if (repo / "a.js").read_text() != "console.log(1)\n" or (repo / "b.txt").read_text() != "keep\n":
            problems.append("guard did not restore deleted/modified files")
        if not EVENT_LOG.exists() or "DELETED" not in EVENT_LOG.read_text():
            problems.append("guard did not log the deletion")
        m = json.loads((repo / MANIFEST_REL).read_text())
        m["files"]["b.txt"]["sha256"] = hashlib.sha256(b"evil\n").hexdigest()
        (repo / MANIFEST_REL).write_text(json.dumps(m))
        (repo / "b.txt").write_text("evil\n")
        if verify(repo)["manifest"] != "tampered" or restore(repo):
            problems.append("a forged manifest was trusted")
        (repo / "x.js").write_text("spawn('m',[],{detached: true, stdio: 'ignore'})\nconst h = '0.0.0.0'\n")
        git(repo, "add", "x.js")
        found = scan_code(repo)
        if not any("hidden-process" in f for f in found) or not any("wildcard-bind" in f for f in found):
            problems.append("forbidden patterns were not detected")
    if env_key is None:
        os.environ.pop("WARDEN_KEY", None)
    else:
        os.environ["WARDEN_KEY"] = env_key
    return problems


def resolve_repo(args: List[str]) -> Path:
    if "--repo" in args:
        return Path(args[args.index("--repo") + 1]).resolve()
    sibling = ROOT.parent / policy()["repo"]
    if sibling.exists():
        return sibling
    dest = Path(tempfile.mkdtemp()) / policy()["repo"]
    r = subprocess.run(["gh", "repo", "clone", f"PMR-Pubclications/{policy()['repo']}", str(dest), "--", "-q"], capture_output=True, text=True)
    if r.returncode != 0:
        sys.exit(f"Could not find or clone {policy()['repo']}: {r.stderr.strip()}")
    return dest


def report(title: str, problems: List[str]) -> int:
    if title == "audit" and bot_learning:
        problems = bot_learning.learn(BOT_NAME, problems)
    print(f"{BOT_NAME} {title}: " + ("OK" if not problems else f"{len(problems)} item(s)"))
    for p in problems:
        print(f" - {p}")
    return 1 if problems else 0


def main() -> None:
    a = sys.argv[1:]
    if not a or a[0] in ("-h", "--help"):
        sys.exit(__doc__)
    cmd, rest = a[0], a[1:]
    if cmd == "selftest":
        sys.exit(report("selftest", selftest()))
    if cmd == "firewall":
        plat = rest[rest.index("--platform") + 1] if "--platform" in rest else None
        sys.exit(firewall(plat, "--apply" in rest, "--yes" in rest))
    repo = resolve_repo(rest)
    if cmd == "audit":
        sys.exit(report("audit", audit(repo)))
    elif cmd == "seal":
        print(f"Sealed {seal(repo)} ({'signed' if os.environ.get('WARDEN_KEY') else 'UNSIGNED: set WARDEN_KEY'})")
    elif cmd == "verify":
        r = verify(repo)
        print(json.dumps(r, indent=2))
        sys.exit(1 if r["manifest"] in ("missing", "tampered", "corrupt") or r["modified"] or r["deleted"] else 0)
    elif cmd == "restore":
        done = restore(repo)
        print(f"Restored {len(done)} file(s).")
    elif cmd == "guard":
        iv = float(rest[rest.index("--interval") + 1]) if "--interval" in rest else 2.0
        sys.exit(guard(repo, iv, "--once" in rest))
    elif cmd in ("lock", "unlock"):
        notes = lock(repo, cmd == "lock")
        sys.exit(report(cmd, notes))
    else:
        sys.exit(__doc__)


if __name__ == "__main__":
    main()
