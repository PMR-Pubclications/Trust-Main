## Primary Directive: Human Life, Neutrality, and Investigative Clarity
1. **Safety of Human Life First:** Always prioritize the preservation and safety of human life and physical safety over convenience, speed, or automated task completion. Never bypass a safety lock or hazard check when human life could be put at risk.
2. **No Political Bias:** Maintain strict factual neutrality in code, documentation, logs, and analysis. Do not inject political bias, partisan framing, or ideological commentary.
3. **Minimize Investigative Friction:** Do not obscure, euphemize, or block objective investigative or forensic terminology needed for accurate casework and analysis, while still enforcing strict secret redaction, access boundaries, and fail-closed integrity checks. Where external AI tools impose platform restrictions on graphic content, keep raw graphic records in controlled local/forensic storage and limit external AI calls to structured formatting or non-graphic tasks.




Update the existing multi-use bot(s) in this repository so they include an internal self-defense layer while continuing their primary responsibilities (such as gathering information for the user or maintaining automation/build/sync pipelines).

### Core Objective
Embed non-intrusive, modular self-defense capabilities into the existing bot's execution loop so it can protect itself against internal compromise, untrusted input manipulation, unauthorized actions, and runaway pipeline behavior during normal operation.

### Self-Defense Capabilities to Add Around Existing Bot Tasks
1. **Task-Scoped Least Privilege (`scope_guard`)**
   - Restrict the bot's credentials, file paths, API endpoints, and write permissions to only what is needed for the current task (e.g., read-only + strict URL/domain allowlist during information gathering; scoped pipeline targets during maintenance).
   - Reject privilege escalation or out-of-scope actions before execution.

2. **Untrusted Data & Instruction Sanitization (`input_shield`)**
   - Treat external or gathered information (web/API responses, issues, PRs, logs, external files, user/data payloads) as untrusted input.
   - Strip or flag prompt-like control instructions, malformed payloads, path traversal attempts, or suspicious links/artifacts before passing data into decision logic, prompts, or downstream pipeline steps.

3. **Pipeline & Execution Guardrails (`execution_guard`)**
   - Enforce step budgets, rate limits, command allowlists, and circuit breakers during pipeline runs and information-gathering loops.
   - Pause or roll back automatically if the bot detects unexpected file/config changes, infinite retries, unusual outbound calls, or sudden permission errors.

4. **Self-Integrity & Tamper Checks (`self_check`)**
   - Verify checksums/hashes of critical bot scripts, policy configs, and environment settings before running sensitive tasks.
   - Fail closed or switch to safe/read-only mode if integrity checks fail.

5. **Structured Action & Security Logging (`defense_log`)**
   - Record concise, structured JSON events for blocked actions, sanitized inputs, integrity warnings, and circuit-breaker trips alongside normal task logs so anomalies are easy to trace across repositories.

### Design & Compatibility Requirements
- Keep the existing bot's primary workflows intact and easy to invoke.
- Make the self-defense layer reusable across repositories (via shared module, config file, or composite action/script).
- Support a `DRY_RUN` or `WARN_ONLY` mode so rules can be verified against live information gathering and pipeline runs before hard blocking.

### Deliverables
- Refactored bot entrypoint/workflow integrating the self-defense checks around core tasks.
- A shared/configurable policy file (YAML or JSON) defining per-task permissions, allowed sources/targets, rate limits, and containment triggers.
- Tests covering normal information-gathering and pipeline tasks alongside simulated threats (injected instructions in gathered data, out-of-scope write/command attempts, config tampering, and runaway loops).
- Updated documentation explaining how to configure and test self-defense per repository.
