import ast
import json
import os
import re
import sys
from pathlib import Path
from typing import Any, Dict, List

ROOT_DIR = Path(__file__).resolve().parent
CONTEXT_FILE = ROOT_DIR / "bot_context.json"


def load_context() -> Dict[str, Any]:
    if not CONTEXT_FILE.exists():
        raise FileNotFoundError(f"Missing persistent context file at {CONTEXT_FILE}")
    with CONTEXT_FILE.open("r", encoding="utf-8") as f:
        return json.load(f)


def scan_folder_rules(context: Dict[str, Any]) -> List[str]:
    issues: List[str] = []
    rules = context.get("architecture_rules", {})
    max_depth = rules.get("max_folder_depth", 2)
    forbidden = set(rules.get("forbidden_folders", []))
    exempt = set(rules.get("depth_exempt_folders", []))

    for dirpath, dirnames, _ in os.walk(ROOT_DIR):
        rel = Path(dirpath).relative_to(ROOT_DIR)
        parts = [p for p in rel.parts if not p.startswith(".")]

        # Skip hidden git/github internals when checking project depth
        dirnames[:] = [d for d in dirnames if not d.startswith(".")]

        for part in parts:
            if part in forbidden:
                issues.append(f"[RULE CONFLICT] Forbidden directory '{part}' found at '{rel}'.")

        if parts and parts[0] in exempt:
            continue

        if len(parts) > max_depth:
            issues.append(
                f"[DEPTH CONFLICT] Directory '{rel}' is {len(parts)} levels deep (max allowed: {max_depth})."
            )

    return issues


def scan_code_conflicts(context: Dict[str, Any]) -> List[str]:
    issues: List[str] = []
    root_decoder = ROOT_DIR / context.get("architecture_rules", {}).get("root_descrambler", "descrambler.py")

    if not root_decoder.exists():
        issues.append(f"[MISSING CORE] Root descrambler '{root_decoder.name}' not found at repository root.")

    for py_file in ROOT_DIR.rglob("*.py"):
        if py_file.name in {"engineering_bot.py", "descrambler.py"}:
            continue

        rel_path = py_file.relative_to(ROOT_DIR)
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
        "=== TRUST-MAIN ENGINEERING ASSISTANT CONTEXT ===",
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


def main() -> None:
    if len(sys.argv) < 2:
        print("Usage: python3 engineering_bot.py [audit | status | ask '<question>']")
        sys.exit(1)

    command = sys.argv[1].lower()
    context = load_context()

    if command == "audit":
        conflicts = scan_folder_rules(context) + scan_code_conflicts(context)
        if not conflicts:
            print("AUDIT PASSED: No structural or code conflicts detected.")
            sys.exit(0)
        print(f"AUDIT FOUND {len(conflicts)} CONFLICT(S):")
        for item in conflicts:
            print(f" - {item}")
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
