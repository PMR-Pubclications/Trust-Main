# Engineer

Engineer is a standalone, read-only cross-repository monitor. It scans the six
allowlisted repositories in `policy.json` for changes to reviewed security and
workflow files, a small set of high-confidence malware indicators, and open
GitHub code-scanning and secret-scanning alerts. It never checks out or executes
remote code and never edits repository files. When it finds an issue, it may
open a deduplicated GitHub issue in the affected repository.

`PMR-Pubclications/Navigator` is the canonical repository name; the inventory
previously listed it under `Tole1775` before its transfer.

## Running

Run local boundary tests with:

```sh
python3 -m unittest discover -s Engineer/tests -v
```

For a live scan, set `ENGINEER_GITHUB_TOKEN` and `ENGINEER_INTEGRITY_SHA256`,
then run:

```sh
python3 Engineer/engineering_bot.py status
python3 Engineer/engineering_bot.py scan --dry-run
python3 Engineer/engineering_bot.py scan
```

Configure `ENGINEER_GITHUB_TOKEN` as a fine-grained GitHub Actions secret with
access only to the six allowlisted repositories. It needs repository metadata
and contents read access, security-events read access, and issues read/write
access. Do not use a broad organization administrator token. The workflow
scans on the weekly schedule, default-branch pushes, and manual dispatches;
pull requests run tests only and do not receive the cross-repository token.
`ENGINEER_INTEGRITY_SHA256` is pinned in the workflow to the SHA-256 digest of
`integrity.json`. Cross-repository scans run only on `main`, including manual
dispatches, to keep the reviewed baseline aligned with the default branches.

## Guardrails and response

- Repository names and API host are fixed and allowlisted. Requests use HTTPS,
  have bounded response sizes/timeouts, and share a finite request budget.
- Remote trees and source files are treated as untrusted data. Paths are
  validated, symlinks are skipped, files are size-capped, and no source is
  executed.
- Drift checks compare protected Git blob IDs against `baseline.json`. A
  baseline change is a security-policy change: review the reported old/new
  blob IDs and update the baseline only in a reviewed change.
- Malware indicators are static heuristics, not a complete malware detector.
  GitHub security alert API coverage is reported as incomplete when its
  feature or token permission is unavailable; incomplete scans fail closed.
- Findings are scrubbed and deduplicated by issue title. The bot can create
  issues only; it cannot push, modify, or delete repository content.
- To update bot policy or code, regenerate `integrity.json` with
  `python3 Engineer/update_integrity.py`, then update the pinned
  `ENGINEER_INTEGRITY_SHA256` value in `.github/workflows/engineering-bot.yml`.
  Review both changes together.
