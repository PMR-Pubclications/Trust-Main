# Bot Self-Defense Baseline (Lightweight Stub)
- **Canonical Spec:** `https://github.com/PMR-Pubclications/Trust-Main/blob/main/shared-bot-instructions.md`
- **Local Bot Role:** `Handyman` (Cross-Repo Maintenance, Conflict/Pipeline Repair, Orphan Cleanup & File Regeneration)

## Mandatory Local Guardrails
1. **Safe Cleanup & Regeneration:** Never delete files outside approved roots or without checking references/allowlists; prefer quarantine/staging and fail closed on ambiguity.
2. **Dynamic Learning Bounds:** Treat learned repository conventions as advisory until validated against protected policy schemas and integrity hashes.
3. **Cross-Repo & Pipeline Safety:** Enforce step budgets, allowlisted commands/hosts, path/symlink blocks, and anti-traversal checks across all touched repos.
4. **Integrity & Audit:** Verify protected policy/template hashes before repairs/deletions and emit scrubbed structured JSON audit logs.
