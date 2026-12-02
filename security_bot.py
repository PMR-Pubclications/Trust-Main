"""Annon-Setinel - cross-repository security bot.

Commands:
  scan [owner]            audit every repo (hardening, secrets, misplaced/fragmented files, camera/mic off events, drift)
  fix [owner] [--no-push] apply safe fixes and restore drifted protected files
  approve [owner]         record the current state of every repo as the approved baseline
"""
import fnmatch
import hashlib
import json
import re
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Any, Dict, List, Optional

try:
    import bot_learning
except ImportError:  # repositories that don't carry the learning module yet keep working unchanged
    bot_learning = None

ROOT_DIR = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT_DIR))
POLICY_FILE = ROOT_DIR / "security_policy.json"
BASELINE_DIR = ROOT_DIR / "security_baselines"
BOT_NAME = "Annon-Setinel"
BOT_EMAIL = "annon-setinel@users.noreply.github.com"

SECURITY_MD = """# Security Policy

## Reporting a Vulnerability

Report vulnerabilities privately through this repository's Security tab
(Security > Report a vulnerability). Do not open public issues for security problems.

## Credentials

Never commit credentials. Use GitHub Actions secrets or environment variables.
"""

DEPENDABOT_YML = """version: 2
updates:
  - package-ecosystem: github-actions
    directory: /
    schedule:
      interval: weekly
"""

GITIGNORE_ENTRIES = [".env", "*.pem", "*.key", "*.p12", "*.pfx", "id_rsa", "id_ed25519"]

SECRET_PATTERNS = {
    "private key block": re.compile(r"-----BEGIN (?:RSA |EC |DSA |OPENSSH |PGP )?PRIVATE KEY-----"),
    "GitHub token": re.compile(r"\b(?:gh[pousr]_[A-Za-z0-9]{30,}|github_pat_[A-Za-z0-9_]{40,})\b"),
    "AWS access key": re.compile(r"\bAKIA[0-9A-Z]{16}\b"),
    "hardcoded credential": re.compile(
        r"""(?i)\b(?:password|passwd|secret|api_?key|token)\b\s*[:=]\s*(?:"|')([^"'\s]{8,})(?:"|')"""
    ),
}
PLACEHOLDER = re.compile(r"(?i)your_|example|changeme|placeholder|xxx|<.*>|\$\{|%s|os\.environ|getenv|process\.env")
SKIP_DIRS = {".git", "node_modules", "vendor", "__pycache__"}
SKIP_SUFFIXES = {".lock", ".png", ".jpg", ".jpeg", ".gif", ".pdf", ".zip", ".gz", ".jar", ".so", ".bin", ".ico", ".woff", ".woff2"}
SKIP_NAMES = {"package-lock.json", "security_bot.py", "engineering_bot.py"}


def load_policy() -> Dict[str, Any]:
    return json.loads(POLICY_FILE.read_text(encoding="utf-8"))


def run(*args: str, check: bool = False) -> subprocess.CompletedProcess:
    return subprocess.run(list(args), capture_output=True, text=True, check=check)


def git(repo: Path, *args: str) -> subprocess.CompletedProcess:
    return run("git", "-C", str(repo), *args)


def gh_json(*args: str) -> Any:
    out = run("gh", *args, check=True).stdout
    return json.loads(out) if out.strip() else []


def list_repos(owner: str) -> List[Dict[str, Any]]:
    return gh_json("repo", "list", owner, "-L", "200", "--no-archived", "--json", "name,defaultBranchRef")


def clone(owner: str, name: str, dest: Path) -> bool:
    run("gh", "repo", "clone", f"{owner}/{name}", str(dest), "--", "--no-checkout", "-q")
    if not dest.exists():
        return False
    git(dest, "checkout", "-q", "HEAD", "--", ".")
    return True


def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def tracked_files(repo: Path) -> List[str]:
    out = git(repo, "ls-files", "-z").stdout
    return [p for p in out.split("\0") if p and "\n" not in p]


def matches(path: str, patterns: List[str]) -> bool:
    return any(fnmatch.fnmatch(path, pat) or fnmatch.fnmatch(path.split("/")[-1], pat) for pat in patterns)


def tracked_security_files(repo: Path, policy: Dict[str, Any]) -> Dict[str, str]:
    patterns = policy["protected_paths"] + policy["watched_paths"]
    return {p: sha256(repo / p) for p in tracked_files(repo) if matches(p, patterns) and (repo / p).is_file()}


def scan_secrets(repo: Path) -> List[str]:
    found: List[str] = []
    for rel in tracked_files(repo):
        path = repo / rel
        if (
            set(Path(rel).parts) & SKIP_DIRS
            or path.suffix.lower() in SKIP_SUFFIXES
            or path.name in SKIP_NAMES
            or not path.is_file()
            or path.stat().st_size > 1_000_000
        ):
            continue
        try:
            text = path.read_text(encoding="utf-8")
        except (UnicodeDecodeError, OSError):
            continue
        for lineno, line in enumerate(text.splitlines(), 1):
            for label, pat in SECRET_PATTERNS.items():
                m = pat.search(line)
                if m and not PLACEHOLDER.search(line):
                    found.append(f"[SECRET] {label} in {rel}:{lineno}")
                    break
    return found


def scan_hardening(repo: Path) -> List[str]:
    issues: List[str] = []
    files = set(tracked_files(repo))
    if "SECURITY.md" not in files:
        issues.append("[HARDENING] SECURITY.md missing")
    if ".github/dependabot.yml" not in files and ".github/dependabot.yaml" not in files:
        issues.append("[HARDENING] .github/dependabot.yml missing")
    gi = repo / ".gitignore"
    existing = set(gi.read_text(encoding="utf-8", errors="replace").splitlines()) if gi.exists() else set()
    missing = [e for e in GITIGNORE_ENTRIES if e not in existing]
    if missing:
        issues.append(f"[HARDENING] .gitignore lacks secret patterns: {', '.join(missing)}")
    for rel in sorted(files):
        if rel.startswith(".github/workflows/") and rel.endswith((".yml", ".yaml")):
            text = (repo / rel).read_text(encoding="utf-8", errors="replace")
            if not re.search(r"(?m)^permissions:", text):
                issues.append(f"[HARDENING] {rel} has no top-level 'permissions:' block (defaults may be too broad)")
            if re.search(r"run:[^\n]*\$\{\{\s*github\.event\.(?:inputs|issue|pull_request|comment|head_commit)", text):
                issues.append(f"[INJECTION] {rel} interpolates untrusted event data directly into a run: command")
    return issues


BAD_NAME = re.compile(r"[\s\)\]\},;]+$|^[\s\(\[\{,;]+")
FRAGMENT_MARKER = re.compile(r"(?m)^(?:#|//)\s*(?:Addition to|Snippet for|Patch for|Append to)\b.*$")
SENSITIVE_TRACKED = re.compile(r"(?i)(^|/)(\.env(\.[^/]*)?|id_rsa|id_ed25519|[^/]*\.(pem|key|p12|pfx))$")


def clean_name(rel: str) -> str:
    parts = rel.split("/")
    if parts[0] == ".GitHub":
        parts[0] = ".github"
    cleaned = BAD_NAME.sub("", parts[-1])
    if not re.search(r"\s", cleaned):
        parts[-1] = cleaned
    if any(part != part.strip() for part in parts):
        return rel
    return "/".join(parts)


def scan_layout(repo: Path) -> List[str]:
    issues: List[str] = []
    files = tracked_files(repo)
    existing = set(files)
    seen: Dict[str, str] = {}
    for rel in files:
        fixed = clean_name(rel)
        if fixed != rel:
            note = "collides with existing file" if fixed in existing else f"should be '{fixed}'"
            issues.append(f"[MISPLACED] malformed filename '{rel}' ({note})")
        if SENSITIVE_TRACKED.search(rel) and not rel.endswith((".example", ".sample")):
            issues.append(f"[MISPLACED] sensitive-looking file tracked in git: {rel}")
        path = repo / rel
        if path.is_file() and path.stat().st_size < 1_000_000 and path.suffix in {".py", ".js", ".java", ".php", ".sh", ".md"}:
            try:
                text = path.read_text(encoding="utf-8")
            except (UnicodeDecodeError, OSError):
                continue
            if FRAGMENT_MARKER.search(text):
                issues.append(f"[FRAGMENT] {rel} contains a pasted patch/snippet marker; merge it into its target file")
            if path.stat().st_size > 0:
                digest = hashlib.sha256(text.encode()).hexdigest()
                if digest in seen:
                    issues.append(f"[MISPLACED] {rel} is an exact duplicate of {seen[digest]}")
                else:
                    seen[digest] = rel
    dirs = {str(Path(f).parent) for f in files}
    for d in sorted(dirs):
        segs = d.split("/")
        if len(segs) >= 2 and any(segs[i] == segs[i + 1] for i in range(len(segs) - 1)):
            issues.append(f"[MISPLACED] nested duplicate directory '{d}'")
    return issues


def load_baseline(name: str) -> Optional[Dict[str, Any]]:
    f = BASELINE_DIR / f"{name}.json"
    return json.loads(f.read_text(encoding="utf-8")) if f.exists() else None


def scan_drift(repo: Path, name: str, policy: Dict[str, Any]) -> List[str]:
    base = load_baseline(name)
    if base is None:
        return [f"[DRIFT] no approved baseline for {name} (run 'security_bot.py approve')"]
    current = tracked_security_files(repo, policy)
    issues: List[str] = []
    for rel, digest in base["files"].items():
        if rel not in current:
            issues.append(f"[DRIFT] {rel} deleted since approved baseline")
        elif current[rel] != digest:
            kind = "protected" if matches(rel, policy["protected_paths"]) else "watched"
            issues.append(f"[DRIFT] {kind} file {rel} modified since approved baseline")
    for rel in current:
        if rel not in base["files"]:
            issues.append(f"[DRIFT] new security file {rel} not in approved baseline")
    return issues


SENSOR_LOG_REL = "var/lib/trust/security/sensor_events.jsonl"
ENGINE_REPO = "AudioVideoEngine-CPP"


def scan_sensors(repo: Path, name: str) -> List[str]:
    """Flag every camera/microphone off interval the audio/video engine logged."""
    from sensor_status import off_intervals, read_events

    issues: List[str] = []
    if name == ENGINE_REPO and not (repo / "include" / "SensorMonitor.h").exists():
        issues.append("[SENSOR] engine has no SensorMonitor; camera/microphone state is not being logged")
    log = repo / SENSOR_LOG_REL
    if log.exists():
        for i in off_intervals(read_events(log)):
            state = "STILL OFF" if i["still_off"] else f"off for {i['duration_seconds']}s"
            issues.append(
                f"[SENSOR] {i['sensor']} {i['device']} turned off at {i['off_at']} ({state}, reason: {i['reason']})"
            )
    return issues


def scan_repo(repo: Path, name: str, policy: Dict[str, Any]) -> List[str]:
    return scan_hardening(repo) + scan_secrets(repo) + scan_layout(repo) + scan_sensors(repo, name) + scan_drift(repo, name, policy)


def commit(repo: Path, message: str) -> subprocess.CompletedProcess:
    return git(repo, "-c", f"user.name={BOT_NAME}", "-c", f"user.email={BOT_EMAIL}",
               "-c", "commit.gpgsign=false", "commit", "-q", "-m", message)


def restore_drift(repo: Path, name: str, policy: Dict[str, Any]) -> List[str]:
    base = load_baseline(name)
    if base is None:
        return []
    fixed: List[str] = []
    git(repo, "fetch", "-q", "origin", base["commit"])
    for rel, digest in base["files"].items():
        if not matches(rel, policy["protected_paths"]):
            continue
        path = repo / rel
        if path.is_file() and sha256(path) == digest:
            continue
        res = git(repo, "checkout", base["commit"], "--", rel)
        if res.returncode == 0 and path.is_file() and sha256(path) == digest:
            fixed.append(f"restored {rel} to approved baseline")
    return fixed


def fix_layout(repo: Path) -> List[str]:
    fixed: List[str] = []
    existing = set(tracked_files(repo))
    for rel in sorted(existing):
        new = clean_name(rel)
        if new == rel or not new.split("/")[-1]:
            continue
        if new in existing:
            if (repo / rel).is_file() and (repo / rel).stat().st_size == 0 and (repo / new).stat().st_size == 0:
                git(repo, "rm", "-q", "-f", rel)
                fixed.append(f"removed empty duplicate '{rel}' (kept '{new}')")
        elif git(repo, "mv", rel, new).returncode == 0:
            existing.add(new)
            fixed.append(f"renamed malformed filename '{rel}' -> '{new}'")
    return fixed


def harden(repo: Path) -> List[str]:
    fixed: List[str] = []
    files = set(tracked_files(repo))
    if "SECURITY.md" not in files:
        (repo / "SECURITY.md").write_text(SECURITY_MD, encoding="utf-8")
        fixed.append("added SECURITY.md")
    if ".github/dependabot.yml" not in files and ".github/dependabot.yaml" not in files:
        (repo / ".github").mkdir(exist_ok=True)
        (repo / ".github" / "dependabot.yml").write_text(DEPENDABOT_YML, encoding="utf-8")
        git(repo, "add", "-f", ".github/dependabot.yml")
        fixed.append("added .github/dependabot.yml")
    gi = repo / ".gitignore"
    text = gi.read_text(encoding="utf-8", errors="replace") if gi.exists() else ""
    existing = set(text.splitlines())
    missing = [e for e in GITIGNORE_ENTRIES if e not in existing]
    if missing:
        if text and not text.endswith("\n"):
            text += "\n"
        gi.write_text(text + "\n".join(missing) + "\n", encoding="utf-8")
        fixed.append(f"added secret patterns to .gitignore ({', '.join(missing)})")
    return fixed


def for_each_repo(owner: str):
    subprocess.run(["gh", "auth", "setup-git"], capture_output=True)
    with tempfile.TemporaryDirectory() as tmp:
        for r in list_repos(owner):
            dest = Path(tmp) / r["name"]
            yield r, dest, clone(owner, r["name"], dest)


def cmd_scan(owner: str, policy: Dict[str, Any]) -> int:
    problems: List[str] = []
    for r, dest, ok in for_each_repo(owner):
        if not ok:
            problems.append(f"[{owner}/{r['name']}] [CLONE FAILED]")
            continue
        problems += [f"[{owner}/{r['name']}] {i}" for i in scan_repo(dest, r["name"], policy)]
    problems = bot_learning.learn(BOT_NAME, problems) if bot_learning else problems
    if not problems:
        print(f"SECURITY CLEAN for {owner}.")
        return 0
    print(f"FOUND {len(problems)} SECURITY PROBLEM(S) ACROSS {owner}:")
    print("\n".join(f" - {p}" for p in problems))
    return 1


def cmd_fix(owner: str, policy: Dict[str, Any], push: bool) -> int:
    failed = False
    for r, dest, ok in for_each_repo(owner):
        full = f"{owner}/{r['name']}"
        if not ok:
            print(f"[{full}] clone failed")
            failed = True
            continue
        fixes = restore_drift(dest, r["name"], policy) + fix_layout(dest) + harden(dest)
        if not fixes:
            continue
        git(dest, "add", "-A")
        if commit(dest, f"{BOT_NAME}: security fixes\n\n" + "\n".join(fixes)).returncode != 0:
            print(f"[{full}] commit failed")
            failed = True
            continue
        branch = (r.get("defaultBranchRef") or {}).get("name", "main")
        status = "committed"
        if push:
            res = git(dest, "push", "-q", "origin", f"HEAD:{branch}")
            status = "pushed" if res.returncode == 0 else f"push FAILED ({res.stderr.strip()[-150:]})"
            failed = failed or res.returncode != 0
        print(f"[{full}] {status}: " + "; ".join(fixes))
    return 1 if failed else 0


def cmd_approve(owner: str, policy: Dict[str, Any]) -> int:
    BASELINE_DIR.mkdir(exist_ok=True)
    for r, dest, ok in for_each_repo(owner):
        if not ok:
            print(f"[{r['name']}] clone failed, baseline not written")
            continue
        head = git(dest, "rev-parse", "HEAD").stdout.strip()
        files = tracked_security_files(dest, policy)
        (BASELINE_DIR / f"{r['name']}.json").write_text(
            json.dumps({"commit": head, "files": dict(sorted(files.items()))}, indent=2) + "\n", encoding="utf-8")
        print(f"[{r['name']}] baseline recorded: {len(files)} files @ {head[:8]}")
    return 0


def main() -> None:
    if len(sys.argv) < 2 or sys.argv[1] not in {"scan", "fix", "approve"}:
        print(__doc__)
        sys.exit(1)
    policy = load_policy()
    args = [a for a in sys.argv[2:] if not a.startswith("--")]
    owner = args[0] if args else policy.get("owner", "PMR-Pubclications")
    cmd = sys.argv[1]
    if cmd == "scan":
        sys.exit(cmd_scan(owner, policy))
    if cmd == "fix":
        sys.exit(cmd_fix(owner, policy, "--no-push" not in sys.argv))
    sys.exit(cmd_approve(owner, policy))


if __name__ == "__main__":
    main()
