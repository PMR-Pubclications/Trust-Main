# Dynamic White Paper Generator

Automatically pulls metadata, commit histories, release tags, and optional local README excerpts across your repositories so your technical white papers stay current instead of going stale.

## Files Included

- `repos_config.json` — List of repositories, domains, notes, size caps, and output paths.
- `generate_whitepaper.py` — Python generator script that queries repository data and outputs `dist/LATEST_WHITEPAPER.md`, `dist/LATEST_WHITEPAPER.html`, and `dist/repo_snapshot.json`.
- `.github/workflows/refresh-whitepaper.yml` — Scheduled and event-driven workflow to keep generated white papers updated automatically.

## Quick Usage

```bash
export GITHUB_TOKEN="your_token_here"
python3 generate_whitepaper.py --config repos_config.json
```

If you also keep local clones on disk, pass `--local-root`:

```bash
python3 generate_whitepaper.py --config repos_config.json --local-root /path/to/repos
```
