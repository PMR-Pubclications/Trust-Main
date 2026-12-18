# Security Policy

## Reporting a Vulnerability

Report vulnerabilities privately through this repository's Security tab
(Security > Report a vulnerability). Do not open public issues for security problems.

## Credentials

Never commit credentials. Use GitHub Actions secrets or environment variables.

# Bot Self-Defense Baseline (Lightweight Stub)
- **Canonical Spec:** `https://github.com/PMR-Pubclications/Trust-Main/blob/main/shared-bot-instructions.md`
- **Local Bot Role:** `<e.g., Gatekeeper | File-Picker | Cross-Repo Helper>`

## Mandatory Local Guardrails
1. **Least Privilege:** Scope tokens, target repos, paths, and API actions strictly to the task; fail closed on out-of-scope targets.
2. **Untrusted Input:** Sanitize and validate all external payloads, filenames, and cross-repo inputs before acting or assisting AI.
3. **Execution & Loop Limits:** Enforce step budgets, path/command allowlists, and circuit breakers across automated/AI runs.
4. **Integrity & Audit:** Verify pinned/hashed policy rules before sensitive actions and emit structured JSON security logs.
