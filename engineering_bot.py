import ast
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Any, Dict, List

try:
    import bot_learning
except ImportError:  # repositories that don't carry the learning module yet keep working unchanged
    bot_learning = None

ROOT_DIR = Path(__file__).resolve().parent
CONTEXT_FILE = ROOT_DIR / "bot_context.json"


def load_context() -> Dict[str, Any]:
    if not CONTEXT_FILE.exists():
        raise FileNotFoundError(f"Missing persistent context file at {CONTEXT_FILE}")
    with CONTEXT_FILE.open("r", encoding="utf-8") as f:
        return json.load(f)


def is_vendored(path: Path, root: Path) -> bool:
    """tts/vendor holds git-ignored third-party packages rebuilt by tts/update.py."""
    try:
        return path.relative_to(root).parts[:2] == ("tts", "vendor")
    except ValueError:
        return False


def scan_folder_rules(context: Dict[str, Any], root: Path = ROOT_DIR) -> List[str]:
    issues: List[str] = []
    rules = context.get("architecture_rules", {})
    max_depth = rules.get("max_folder_depth", 2)
    forbidden = set(rules.get("forbidden_folders", []))

    for dirpath, dirnames, _ in os.walk(root):
        rel = Path(dirpath).relative_to(root)
        parts = [p for p in rel.parts if not p.startswith(".")]

        # Skip hidden git/github internals when checking project depth
        dirnames[:] = [d for d in dirnames if not d.startswith(".") and not is_vendored(Path(dirpath) / d, root)]

        for part in parts:
            if part in forbidden:
                issues.append(f"[RULE CONFLICT] Forbidden directory '{part}' found at '{rel}'.")

        if len(parts) > max_depth:
            issues.append(
                f"[DEPTH CONFLICT] Directory '{rel}' is {len(parts)} levels deep (max allowed: {max_depth})."
            )

    return issues


def scan_code_conflicts(context: Dict[str, Any], root: Path = ROOT_DIR, check_core: bool = True) -> List[str]:
    issues: List[str] = []
    root_decoder = root / context.get("architecture_rules", {}).get("root_descrambler", "descrambler.py")

    if check_core and not root_decoder.exists():
        issues.append(f"[MISSING CORE] Root descrambler '{root_decoder.name}' not found at repository root.")

    for py_file in root.rglob("*.py"):
        if py_file.name in {"engineering_bot.py", "descrambler.py"}:
            continue

        rel_path = py_file.relative_to(root)
        source = py_file.read_text(encoding="utf-8", errors="replace")

        # 1. Syntax check so broken merges are caught immediately
        try:
            tree = ast.parse(source, filename=str(rel_path))
        except SyntaxError as e:
            issues.append(f"[SYNTAX CONFLICT] {rel_path} line {e.lineno}: {e.msg}")
            continue

        # 2. Check for unquoted [NOTICE: ...] literals accidentally pasted into Python code
        if re.search(r"descramble\(\s*\[NOTICE:", source):
            issues.append(
                f"[CALL CONFLICT] {rel_path}: '[NOTICE: ...]' passed without quotes inside descramble()."
            )

        # 3. Verify files calling descramble() also import it and resolve ROOT_DIR properly
        calls_descramble = any(
            isinstance(node, ast.Call)
            and isinstance(node.func, ast.Name)
            and node.func.id == "descramble"
            for node in ast.walk(tree)
        )
        imports_descramble = "from descrambler import" in source or "import descrambler" in source

        if calls_descramble and not imports_descramble:
            issues.append(
                f"[IMPORT CONFLICT] {rel_path} calls descramble() without importing from root descrambler."
            )

        if imports_descramble and "Path" in source and "from pathlib import Path" not in source:
            issues.append(
                f"[IMPORT CONFLICT] {rel_path} references Path without 'from pathlib import Path'."
            )

    return issues


def check_workflows(context: Dict[str, Any]) -> List[str]:
    report: List[str] = []
    for wf in context.get("active_workflows", []):
        name = wf.get("name", "Unnamed Workflow")
        required = wf.get("required_files", [])
        missing = [f for f in required if not (ROOT_DIR / f).exists()]
        wired = []

        for f in required:
            target = ROOT_DIR / f
            if target.exists() and f != "descrambler.py":
                text = target.read_text(encoding="utf-8", errors="replace")
                if "descrambler" in text or "descramble" in text:
                    wired.append(f)

        report.append(f"Workflow: {name}")
        report.append(f"  - Present files: {len(required) - len(missing)}/{len(required)}")
        report.append(f"  - Wired to root descrambler: {len(wired)}/{max(len(required) - 1, 0)}")
        if missing:
            report.append(f"  - Missing files: {', '.join(missing)}")

    return report


def build_assistant_brief(context: Dict[str, Any], question: str) -> str:
    conflicts = scan_folder_rules(context) + scan_code_conflicts(context)
    wf_lines = check_workflows(context)

    lines = [
        "=== ANNON ENGINEER 1 - TRUST-MAIN CONTEXT ===",
        f"Repository: {context.get('repository')}",
        "Standing Decisions:",
    ]
    for decision in context.get("standing_decisions", []):
        lines.append(f"  * {decision}")

    lines.append("\nOngoing Workflow Status:")
    lines.extend(f"  {line}" for line in wf_lines)

    lines.append("\nActive Code Conflicts:")
    if conflicts:
        lines.extend(f"  ! {c}" for c in conflicts)
    else:
        lines.append("  None detected.")

    lines.append(f"\nCurrent Engineering Query:\n  {question}")
    return "\n".join(lines)


def gh_json(*args: str) -> Any:
    out = subprocess.run(["gh", *args], capture_output=True, text=True, check=True).stdout
    return json.loads(out) if out.strip() else []


def audit_all_repos(context: Dict[str, Any], owner: str) -> List[str]:
    problems: List[str] = []
    repos = gh_json("repo", "list", owner, "-L", "200", "--no-archived", "--json", "name,defaultBranchRef")
    with tempfile.TemporaryDirectory() as tmp:
        for repo in repos:
            name = repo["name"]
            full = f"{owner}/{name}"
            dest = Path(tmp) / name
            clone = subprocess.run(
                ["gh", "repo", "clone", full, str(dest), "--", "--depth", "1", "-q"],
                capture_output=True, text=True,
            )
            if clone.returncode != 0:
                problems.append(f"[{full}] [CLONE FAILED] {clone.stderr.strip()[-200:]}")
                continue

            is_main = name == ROOT_DIR.name or name == context.get("repository")
            found = scan_folder_rules(context, dest) + scan_code_conflicts(context, dest, check_core=is_main)
            problems.extend(f"[{full}] {c}" for c in found)

            branch = (repo.get("defaultBranchRef") or {}).get("name")
            if branch:
                try:
                    runs = gh_json(
                        "api", f"repos/{full}/actions/runs?branch={branch}&per_page=20",
                        "--jq", "[.workflow_runs[] | {name, conclusion, html_url}]",
                    )
                except subprocess.CalledProcessError:
                    runs = []
                seen = set()
                for run in runs:
                    if run["name"] in seen:
                        continue
                    seen.add(run["name"])
                    if run["conclusion"] == "failure":
                        problems.append(f"[{full}] [CI FAILING] '{run['name']}' on {branch}: {run['html_url']}")
    return problems


def fix_python_source(source: str, name: str = "<src>") -> tuple:
    """Iteratively repair common mechanical syntax breakage. Returns (new_source, notes)."""
    notes: List[str] = []
    for _ in range(50):
        try:
            ast.parse(source, filename=name)
            return source, notes
        except SyntaxError as e:
            lines = source.split("\n")
            n = (e.lineno or 1) - 1
            changed = False
            line = lines[n] if 0 <= n < len(lines) else ""

            m = re.match(r"^(\s*def\s+\w+)\(\((.*)$", line)
            if m:
                rest = m.group(2)
                fixed = m.group(1) + ("(self" + rest if rest.startswith(")") else "(" + rest)
                lines[n] = fixed
                notes.append(f"line {n + 1}: repaired doubled '((' in def")
                changed = True
            elif "unterminated string literal" in e.msg and n + 1 < len(lines):
                lines[n] = line + lines[n + 1].lstrip()
                del lines[n + 1]
                notes.append(f"line {n + 1}: rejoined string literal broken across lines")
                changed = True
            elif "expected an indented block" in e.msg:
                prev = n - 1
                while prev >= 0 and not lines[prev].strip():
                    prev -= 1
                indent = re.match(r"\s*", lines[prev]).group(0) + "    "
                lines.insert(prev + 1, indent + "pass")
                notes.append(f"line {prev + 2}: inserted 'pass' for empty block")
                changed = True
            elif "unexpected indent" in e.msg:
                end = n
                while end < len(lines) and (not lines[end].strip() or lines[end][:1].isspace()):
                    end += 1
                for i in range(n, end):
                    if lines[i].strip():
                        lines[i] = "# " + lines[i]
                notes.append(f"lines {n + 1}-{end}: commented out stray indented fragment")
                changed = True

            if not changed:
                return source, notes
            source = "\n".join(lines)
    return source, notes


def git(repo: Path, *args: str) -> subprocess.CompletedProcess:
    return subprocess.run(["git", "-C", str(repo), *args], capture_output=True, text=True)


def commit(repo: Path, message: str) -> subprocess.CompletedProcess:
    return git(repo, "-c", "user.name=Annon Engineer 1", "-c", "user.email=annon-engineer-1@users.noreply.github.com",
               "-c", "commit.gpgsign=false", "commit", "-q", "-m", message)


def fix_repo(context: Dict[str, Any], repo: Path, full: str) -> List[str]:
    """Apply safe fixes in a cloned repo, commit them. Returns list of fix descriptions."""
    done: List[str] = []
    shell = context.get("architecture_rules", {}).get("shell_folder", "sh")

    for bad in context.get("architecture_rules", {}).get("forbidden_folders", []):
        src = repo / bad
        if src.is_dir() and bad == "bin":
            dest = repo / shell
            for f in sorted(p for p in src.rglob("*") if p.is_file()):
                target = dest / f.relative_to(src)
                target.parent.mkdir(parents=True, exist_ok=True)
                if target.exists():
                    git(repo, "rm", "-q", "-f", str(f.relative_to(repo)))
                else:
                    git(repo, "mv", str(f.relative_to(repo)), str(target.relative_to(repo)))
            done.append(f"moved forbidden '{bad}/' into '{shell}/'")

    for py_file in repo.rglob("*.py"):
        if ".git" in py_file.parts or is_vendored(py_file, root) or py_file.name in {"engineering_bot.py", "descrambler.py"}:
            continue
        source = py_file.read_text(encoding="utf-8", errors="replace")
        new, notes = fix_python_source(source, str(py_file))
        try:
            ast.parse(new)
        except SyntaxError:
            continue
        if new != source:
            py_file.write_text(new, encoding="utf-8")
            rel = py_file.relative_to(repo)
            done.extend(f"{rel}: {n}" for n in notes)

    if done:
        git(repo, "add", "-A")
    return done


def fix_unusable_paths(repo: Path) -> List[str]:
    """Rename tracked paths containing newlines or that exceed filesystem limits (index-only, no checkout)."""
    done: List[str] = []
    out = git(repo, "ls-tree", "-r", "-z", "HEAD").stdout
    existing = set()
    entries = []
    for rec in out.split("\0"):
        if not rec:
            continue
        meta, path = rec.split("\t", 1)
        existing.add(path)
        entries.append((meta.split(), path))
    for (mode, _typ, sha), path in entries:
        if "\n" in path or any(len(part) > 200 for part in path.split("/")):
            clean = path.split("\n", 1)[0].strip()
            git(repo, "update-index", "--force-remove", "--", path)
            if clean and clean not in existing:
                git(repo, "update-index", "--add", "--cacheinfo", f"{mode},{sha},{clean}")
            done.append(f"renamed unusable path -> '{clean}'")
    if done:
        commit(repo, "Annon Engineer 1: fix unusable file path")
    return done


def fix_all_repos(context: Dict[str, Any], owner: str, push: bool = True) -> List[str]:
    log: List[str] = []
    subprocess.run(["gh", "auth", "setup-git"], capture_output=True)
    repos = gh_json("repo", "list", owner, "-L", "200", "--no-archived", "--json", "name,defaultBranchRef")
    with tempfile.TemporaryDirectory() as tmp:
        for r in repos:
            name = r["name"]
            full = f"{owner}/{name}"
            dest = Path(tmp) / name
            subprocess.run(["gh", "repo", "clone", full, str(dest), "--", "--depth", "1", "-q", "--no-checkout"],
                           capture_output=True, text=True)
            if not dest.exists():
                log.append(f"[{full}] clone failed")
                continue
            fixes = fix_unusable_paths(dest)
            git(dest, "checkout", "-q", "HEAD", "--", ".")
            fixes += fix_repo(context, dest, full)
            if not fixes:
                continue
            if commit(dest, "Annon Engineer 1: auto-fix\n\n" + "\n".join(fixes)).returncode not in (0, 1):
                log.append(f"[{full}] commit failed")
                continue
            branch = (r.get("defaultBranchRef") or {}).get("name", "main")
            status = "committed"
            if push:
                res = git(dest, "push", "-q", "origin", f"HEAD:{branch}")
                status = "pushed" if res.returncode == 0 else f"push FAILED ({res.stderr.strip()[-150:]})"
            log.append(f"[{full}] {status}: " + "; ".join(fixes))
    return log


def check_ballistics() -> list:
    """Verifies the ballistics module builds, tests pass and the jar name matches deploy files."""
    mod = ROOT_DIR / "asset" / "java" / "ballisticVideoAnalysis"
    problems = []
    if not (mod / "pom.xml").exists():
        return ["BALLISTICS: pom.xml missing"]
    for name in ("Dockerfile", "deploy.sh", "ballistics.service", "README.md"):
        f = mod / name
        if f.exists() and "ballistic-video-analysis.jar" not in f.read_text(errors="ignore"):
            problems.append(f"BALLISTICS: {name} does not reference ballistic-video-analysis.jar")
    if shutil.which("mvn") is None:
        return problems + ["BALLISTICS: mvn not installed, cannot build"]
    r = subprocess.run(["mvn", "-B", "-q", "clean", "package"], cwd=mod, capture_output=True, text=True)
    if r.returncode != 0:
        problems.append("BALLISTICS: mvn clean package failed:\n" + (r.stdout + r.stderr)[-1500:])
    elif not (mod / "target" / "ballistic-video-analysis.jar").exists():
        problems.append("BALLISTICS: expected target/ballistic-video-analysis.jar not produced")
    return problems


def main() -> None:
    if len(sys.argv) < 2:
        print("Usage: python3 engineering_bot.py [audit | audit-all [owner] | ballistics | fix-all [owner] [--no-push] | status | ask '<question>']")
        sys.exit(1)

    command = sys.argv[1].lower()
    context = load_context()

    if command == "audit":
        conflicts = scan_folder_rules(context) + scan_code_conflicts(context)
        conflicts = bot_learning.learn("Annon-Engineer", conflicts) if bot_learning else conflicts
        if not conflicts:
            print("AUDIT PASSED: No structural or code conflicts detected.")
            sys.exit(0)
        print(f"AUDIT FOUND {len(conflicts)} CONFLICT(S):")
        for item in conflicts:
            print(f" - {item}")
        sys.exit(1)

    elif command == "audit-all":
        owner = sys.argv[2] if len(sys.argv) > 2 else context.get("owner", "PMR-Pubclications")
        problems = audit_all_repos(context, owner)
        if not problems:
            print(f"ALL REPOSITORIES CLEAN for {owner}.")
            sys.exit(0)
        print(f"FOUND {len(problems)} PROBLEM(S) ACROSS {owner} REPOSITORIES:")
        for item in problems:
            print(f" - {item}")
        sys.exit(1)

    elif command == "fix-all":
        args = [a for a in sys.argv[2:] if not a.startswith("--")]
        owner = args[0] if args else context.get("owner", "PMR-Pubclications")
        push = "--no-push" not in sys.argv
        results = fix_all_repos(context, owner, push)
        print("\n".join(results) if results else "Nothing to fix.")
        sys.exit(1 if any("FAILED" in r or "failed" in r for r in results) else 0)

    elif command == "ballistics":
        problems = check_ballistics()
        if not problems:
            print("BALLISTICS OK: build, tests and deploy files consistent.")
            sys.exit(0)
        print("\n".join(problems))
        sys.exit(1)

    elif command == "status":
        for line in check_workflows(context):
            print(line)

    elif command == "ask":
        query = " ".join(sys.argv[2:]).strip() or "Review current repository state."
        print(build_assistant_brief(context, query))

    else:
        print(f"Unknown command: {command}")
        sys.exit(1)


if __name__ == "__main__":
    main()
