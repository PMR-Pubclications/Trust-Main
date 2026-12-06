#!/usr/bin/env python3
"""
Dynamic White Paper Generator
Pulls live metadata, README/spec excerpts, releases, branches, and recent commits
across configured Git repositories (local clones and/or GitHub API) so technical
white papers remain continuously aligned with the current state of each repository.
"""

import argparse
import datetime
import json
import os
import subprocess
import sys
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any, Dict, List, Optional


def load_config(config_path: Path) -> Dict[str, Any]:
    with config_path.open("r", encoding="utf-8") as f:
        return json.load(f)


def github_api_get(url: str, token: Optional[str] = None) -> Optional[Any]:
    headers = {
        "Accept": "application/vnd.github+json",
        "User-Agent": "Dynamic-WhitePaper-Generator/1.0",
    }
    if token:
        headers["Authorization"] = f"Bearer {token}"

    req = urllib.request.Request(url, headers=headers)
    try:
        with urllib.request.urlopen(req, timeout=20) as resp:
            payload = resp.read().decode("utf-8")
            return json.loads(payload)
    except urllib.error.HTTPError as exc:
        print(f"[WARN] GitHub API HTTP {exc.code} for {url}", file=sys.stderr)
        return None
    except urllib.error.URLError as exc:
        print(f"[WARN] GitHub API network error for {url}: {exc.reason}", file=sys.stderr)
        return None


def inspect_local_repo(local_dir: Path) -> Dict[str, Any]:
    info: Dict[str, Any] = {
        "local_path": str(local_dir),
        "exists": local_dir.exists(),
        "head_commit": None,
        "branch": None,
        "recent_commits": [],
        "readme_excerpt": None,
    }
    if not local_dir.exists():
        return info

    try:
        head = subprocess.check_output(
            ["git", "-C", str(local_dir), "rev-parse", "--short", "HEAD"],
            text=True,
            stderr=subprocess.DEVNULL,
        ).strip()
        branch = subprocess.check_output(
            ["git", "-C", str(local_dir), "rev-parse", "--abbrev-ref", "HEAD"],
            text=True,
            stderr=subprocess.DEVNULL,
        ).strip()
        log_raw = subprocess.check_output(
            ["git", "-C", str(local_dir), "log", "-n", "5", "--pretty=format:%h|%ad|%s", "--date=short"],
            text=True,
            stderr=subprocess.DEVNULL,
        ).strip()
        commits = []
        for line in log_raw.splitlines():
            parts = line.split("|", 2)
            if len(parts) == 3:
                commits.append({"sha": parts[0], "date": parts[1], "message": parts[2]})
        info["head_commit"] = head
        info["branch"] = branch
        info["recent_commits"] = commits
    except subprocess.CalledProcessError:
        pass

    for candidate in ["README.md", "README.rst", "README.txt", "README"]:
        readme_file = local_dir / candidate
        if readme_file.exists() and readme_file.is_file():
            content = readme_file.read_text(encoding="utf-8", errors="replace")
            info["readme_excerpt"] = content[:1500].strip()
            break

    return info


def collect_repository_state(
    repo_cfg: Dict[str, Any],
    token: Optional[str] = None,
    local_root: Optional[Path] = None,
) -> Dict[str, Any]:
    owner = repo_cfg["owner"]
    repo = repo_cfg["repo"]
    full_name = f"{owner}/{repo}"

    meta = github_api_get(f"https://api.github.com/repos/{owner}/{repo}", token=token) or {}
    commits_api = github_api_get(f"https://api.github.com/repos/{owner}/{repo}/commits?per_page=5", token=token) or []
    releases_api = github_api_get(f"https://api.github.com/repos/{owner}/{repo}/releases?per_page=3", token=token) or []

    recent_commits: List[Dict[str, str]] = []
    if isinstance(commits_api, list):
        for item in commits_api:
            commit_obj = item.get("commit", {})
            author_obj = commit_obj.get("author", {})
            recent_commits.append(
                {
                    "sha": (item.get("sha") or "")[:7],
                    "date": (author_obj.get("date") or "")[:10],
                    "message": (commit_obj.get("message") or "").splitlines()[0] if commit_obj.get("message") else "",
                }
            )

    releases: List[Dict[str, str]] = []
    if isinstance(releases_api, list):
        for rel in releases_api:
            releases.append(
                {
                    "tag": rel.get("tag_name") or "untagged",
                    "name": rel.get("name") or rel.get("tag_name") or "Release",
                    "published_at": (rel.get("published_at") or "")[:10],
                }
            )

    local_info: Dict[str, Any] = {}
    if local_root:
        candidate_path = local_root / repo
        if not candidate_path.exists():
            candidate_path = local_root / owner / repo
        local_info = inspect_local_repo(candidate_path)
        if not recent_commits and local_info.get("recent_commits"):
            recent_commits = local_info["recent_commits"]

    return {
        "full_name": full_name,
        "owner": owner,
        "repo": repo,
        "domain": repo_cfg.get("domain", "General"),
        "notes": repo_cfg.get("notes", ""),
        "size_cap_gb": repo_cfg.get("size_cap_gb"),
        "description": meta.get("description") or repo_cfg.get("notes", ""),
        "default_branch": meta.get("default_branch") or local_info.get("branch") or "main",
        "pushed_at": (meta.get("pushed_at") or "")[:10],
        "language": meta.get("language") or "Multi-language",
        "open_issues": meta.get("open_issues_count", 0),
        "stars": meta.get("stargazers_count", 0),
        "html_url": meta.get("html_url") or f"https://github.com/{owner}/{repo}",
        "recent_commits": recent_commits,
        "releases": releases,
        "local": local_info,
    }


def render_markdown(config: Dict[str, Any], states: List[Dict[str, Any]], generated_at: str) -> str:
    author = config.get("author", "Anthony Antolic")
    lines: List[str] = []

    lines.append("# Living Technical White Paper: Multi-Repository Architecture & Current State")
    lines.append("")
    lines.append(f"**Author:** {author}  ")
    lines.append(f"**Generated (UTC):** {generated_at}  ")
    lines.append(f"**Tracked Repositories:** {len(states)}  ")
    lines.append("")
    lines.append("## 1. Purpose and Drift Prevention Model")
    lines.append("")
    lines.append(
        "Static technical white papers drift out of date as soon as new commits land, branches evolve, "
        "or module specifications change across repositories. This generator pulls live metadata, recent "
        "commit history, release markers, and local repository state on every run so documentation "
        "reflects the active codebase rather than stale memory."
    )
    lines.append("")
    lines.append("## 2. Repository Inventory Snapshot")
    lines.append("")
    lines.append("| Repository | Domain | Default Branch | Primary Language | Last Push | Size Cap |")
    lines.append("| :--- | :--- | :--- | :--- | :--- | :--- |")

    for s in states:
        cap_str = f"{s['size_cap_gb']} GB" if s.get("size_cap_gb") is not None else "Standard"
        last_push = s.get("pushed_at") or (s["recent_commits"][0]["date"] if s.get("recent_commits") else "Pending sync")
        lines.append(
            f"| `{s['full_name']}` | {s['domain']} | `{s['default_branch']}` | "
            f"{s['language']} | {last_push} | {cap_str} |"
        )

    lines.append("")
    lines.append("## 3. Detailed Module & Repository Breakdown")
    lines.append("")

    for s in states:
        lines.append(f"### {s['full_name']}")
        lines.append("")
        lines.append(f"- **Domain:** {s['domain']}")
        lines.append(f"- **Repository URL:** {s['html_url']}")
        lines.append(f"- **Summary:** {s['description']}")
        if s.get("size_cap_gb") is not None:
            lines.append(f"- **Configured Storage Cap:** {s['size_cap_gb']} GB")
        if s.get("releases"):
            latest_rel = s["releases"][0]
            lines.append(f"- **Latest Release:** `{latest_rel['tag']}` ({latest_rel['published_at'] or 'unscheduled'})")

        lines.append("")
        lines.append("**Recent Commits:**")
        if s.get("recent_commits"):
            for c in s["recent_commits"]:
                lines.append(f"- `{c['sha']}` ({c['date']}): {c['message']}")
        else:
            lines.append("- No commit records retrieved yet (connect `GITHUB_TOKEN` or point `--local-root` to local clones).")

        local_readme = (s.get("local") or {}).get("readme_excerpt")
        if local_readme:
            lines.append("")
            lines.append("**Local README Excerpt:**")
            lines.append("")
            lines.append("```text")
            lines.append(local_readme)
            lines.append("```")

        lines.append("")

    lines.append("## 4. Automated Refresh Cadence")
    lines.append("")
    lines.append(
        "Run this script inside a scheduled CI workflow (such as GitHub Actions on push, daily cron, "
        "or release tag) to regenerate `LATEST_WHITEPAPER.md` and `LATEST_WHITEPAPER.html` automatically "
        "whenever any repository advances."
    )
    lines.append("")
    return "\n".join(lines)


def render_html(markdown_text: str, title: str = "Living Technical White Paper") -> str:
    escaped = (
        markdown_text.replace("&", "&amp;")
        .replace("<", "&lt;")
        .replace(">", "&gt;")
    )
    return f"""<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="utf-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1.0" />
  <title>{title}</title>
  <style>
    body {{
      font-family: system-ui, -apple-system, Segoe UI, Roboto, sans-serif;
      max-width: 920px;
      margin: 2rem auto;
      padding: 0 1.25rem;
      line-height: 1.6;
      color: #182026;
      background: #fafbfc;
    }}
    pre {{
      background: #eef2f6;
      padding: 1rem;
      border-radius: 8px;
      overflow-x: auto;
      white-space: pre-wrap;
    }}
  </style>
</head>
<body>
  <pre>{escaped}</pre>
</body>
</html>
"""


def main() -> int:
    parser = argparse.ArgumentParser(description="Generate a live white paper across repositories.")
    parser.add_argument("--config", default="repos_config.json", help="Path to repository configuration JSON.")
    parser.add_argument("--local-root", default=None, help="Optional root directory containing local git clones.")
    args = parser.parse_args()

    config_path = Path(args.config)
    if not config_path.exists():
        print(f"[ERROR] Config file not found: {config_path}", file=sys.stderr)
        return 1

    config = load_config(config_path)
    token = os.environ.get("GITHUB_TOKEN")
    local_root = Path(args.local_root) if args.local_root else None
    generated_at = datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC")

    states = [
        collect_repository_state(repo_cfg, token=token, local_root=local_root)
        for repo_cfg in config.get("repositories", [])
    ]

    out_cfg = config.get("output", {})
    md_path = Path(out_cfg.get("markdown_path", "dist/LATEST_WHITEPAPER.md"))
    html_path = Path(out_cfg.get("html_path", "dist/LATEST_WHITEPAPER.html"))
    manifest_path = Path(out_cfg.get("manifest_path", "dist/repo_snapshot.json"))

    for p in [md_path, html_path, manifest_path]:
        p.parent.mkdir(parents=True, exist_ok=True)

    md_content = render_markdown(config, states, generated_at)
    html_content = render_html(md_content)

    md_path.write_text(md_content, encoding="utf-8")
    html_path.write_text(html_content, encoding="utf-8")
    manifest_path.write_text(
        json.dumps({"generated_at": generated_at, "repositories": states}, indent=2),
        encoding="utf-8",
    )

    print(f"Generated: {md_path}")
    print(f"Generated: {html_path}")
    print(f"Generated: {manifest_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
