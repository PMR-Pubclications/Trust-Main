from __future__ import annotations

import base64
import fnmatch
import json
import re
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass
from typing import Any, Callable

from engineer_defense import EngineerDefenseGuard


class RepositoryAuditError(RuntimeError):
    pass


class GitHubApiError(RepositoryAuditError):
    def __init__(self, status: int, message: str) -> None:
        super().__init__(message)
        self.status = status


class _NoRedirectHandler(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, request, fp, code, message, headers, new_url):
        return None


def _open_without_redirects(
    request: urllib.request.Request,
    *,
    timeout: int,
) -> Any:
    opener = urllib.request.build_opener(_NoRedirectHandler())
    return opener.open(request, timeout=timeout)


@dataclass(frozen=True)
class RepositoryTarget:
    owner: str
    name: str
    default_branch: str

    @property
    def full_name(self) -> str:
        return f"{self.owner}/{self.name}"


class GitHubApiClient:
    API_ROOT = "https://api.github.com"
    IDENTIFIER = re.compile(r"^[A-Za-z0-9_.-]+$")

    def __init__(
        self,
        token: str,
        repositories: list[RepositoryTarget],
        guard: EngineerDefenseGuard,
        *,
        max_requests: int,
        max_response_bytes: int,
        timeout_seconds: int,
        opener: Callable[..., Any] | None = None,
    ) -> None:
        if not token.strip():
            raise RepositoryAuditError("ENGINEER_GITHUB_TOKEN is required for cross-repository scans.")
        self._token = token.strip()
        self._allowlist = {repo.full_name for repo in repositories}
        self._guard = guard
        self._max_requests = max_requests
        self._max_response_bytes = max_response_bytes
        self._timeout_seconds = timeout_seconds
        self._opener = opener or _open_without_redirects
        self.requests_used = 0

    def request(
        self,
        repository: str,
        resource: str,
        *,
        method: str = "GET",
        payload: dict[str, Any] | None = None,
    ) -> Any:
        if repository not in self._allowlist:
            raise PermissionError(f"Repository is not allowlisted: {repository}")
        parsed_resource = urllib.parse.urlsplit(resource)
        decoded_api_path = urllib.parse.unquote(parsed_resource.path)
        if (
            parsed_resource.scheme
            or parsed_resource.netloc
            or parsed_resource.fragment
            or "\\" in resource
            or any(ord(char) < 32 for char in resource)
            or not decoded_api_path.startswith(f"/repos/{repository}/")
            or "\\" in decoded_api_path
            or ".." in decoded_api_path.split("/")
        ):
            raise PermissionError("GitHub API resource is outside the repository allowlist.")
        if method not in {"GET", "POST"}:
            raise PermissionError(f"HTTP method is not allowlisted: {method}")
        if method == "POST" and not resource.endswith("/issues"):
            raise PermissionError("Engineer may only create repository issues.")

        self.requests_used += 1
        if self.requests_used > self._max_requests:
            self._guard.audit.record("execution_budget", "deny", "GitHub API request budget exceeded")
            raise RepositoryAuditError("GitHub API request budget exceeded.")

        url = f"{self.API_ROOT}{resource}"
        if self._guard.validate_host(url) != "api.github.com":
            raise PermissionError("GitHub API host validation failed.")
        headers = {
            "Accept": "application/vnd.github+json",
            "Authorization": f"Bearer {self._token}",
            "User-Agent": "Trust-Main-Engineer",
            "X-GitHub-Api-Version": "2022-11-28",
        }
        body = None
        if payload is not None:
            body = json.dumps(payload, separators=(",", ":")).encode("utf-8")
            if len(body) > 65_536:
                raise RepositoryAuditError("GitHub API request payload exceeds the configured cap.")
            headers["Content-Type"] = "application/vnd.github+json"
        request = urllib.request.Request(url, data=body, headers=headers, method=method)

        try:
            with self._opener(request, timeout=self._timeout_seconds) as response:
                raw = response.read(self._max_response_bytes + 1)
        except urllib.error.HTTPError as exc:
            raise GitHubApiError(exc.code, f"GitHub API returned HTTP {exc.code}.") from exc
        except urllib.error.URLError as exc:
            raise RepositoryAuditError(f"GitHub API request failed: {exc.reason}") from exc

        if len(raw) > self._max_response_bytes:
            raise RepositoryAuditError("GitHub API response exceeded the configured cap.")
        if method == "POST" and not raw:
            return {}
        try:
            return json.loads(raw.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise RepositoryAuditError("GitHub API returned an invalid JSON response.") from exc


def path_is_safe(path: str) -> bool:
    if (
        not isinstance(path, str)
        or not path
        or path.startswith("/")
        or "\\" in path
        or any(ord(c) < 32 for c in path)
    ):
        return False
    return all(part not in {"", ".", ".."} for part in path.split("/"))


def is_protected_path(path: str, patterns: list[str], exclusions: list[str]) -> bool:
    return (
        any(fnmatch.fnmatchcase(path, pattern) for pattern in patterns)
        and not any(fnmatch.fnmatchcase(path, pattern) for pattern in exclusions)
    )


def compare_protected_files(
    expected: dict[str, str],
    current: dict[str, str],
    repository: str,
    current_commit: str,
) -> list[dict[str, str]]:
    findings: list[dict[str, str]] = []
    for path in sorted(expected.keys() | current.keys()):
        before = expected.get(path)
        after = current.get(path)
        if before == after:
            continue
        if before is None:
            change = "added"
        elif after is None:
            change = "deleted"
        else:
            change = "modified"
        findings.append(
            {
                "repository": repository,
                "category": "drift",
                "severity": "high",
                "title": f"[Engineer] Protected file drift: {path}",
                "path": path,
                "details": (
                    f"Protected file {change} relative to the reviewed baseline. "
                    f"Baseline Git blob: {before or 'absent'}; observed Git blob: {after or 'absent'}. "
                    f"Observed at commit {current_commit[:12]}."
                ),
            }
        )
    return findings


class RepositoryAuditor:
    def __init__(
        self,
        policy: dict[str, Any],
        baseline: dict[str, Any],
        api: GitHubApiClient,
        guard: EngineerDefenseGuard,
    ) -> None:
        self.policy = policy
        self.baseline = baseline.get("repositories", {})
        self.api = api
        self.guard = guard
        self.coverage_warnings: list[dict[str, str]] = []
        self._signatures = [
            (rule["id"], rule["severity"], re.compile(rule["pattern"]))
            for rule in policy["malware_signatures"]
        ]

    def scan(self, *, dry_run: bool = False) -> dict[str, Any]:
        targets = [
            RepositoryTarget(**item) for item in self.policy["repositories"]
        ]
        if len(targets) > self.policy["scan_limits"]["max_repositories"]:
            raise RepositoryAuditError("Configured repository count exceeds the policy limit.")

        findings: list[dict[str, str]] = []
        scanned: list[dict[str, str]] = []
        for target in targets:
            repo_findings, commit_sha = self._scan_repository(target)
            findings.extend(repo_findings)
            scanned.append({"repository": target.full_name, "commit": commit_sha})

        issue_findings = findings + [
            self._finding(
                warning["repository"],
                "coverage",
                "medium",
                f"[Engineer] Scan coverage incomplete: {warning['category']}",
                "",
                warning["detail"],
            )
            for warning in self.coverage_warnings
        ]
        issue_events = self._publish_findings(issue_findings, dry_run=dry_run)
        return {
            "status": "incomplete" if self.coverage_warnings else "complete",
            "repositories_scanned": scanned,
            "findings": findings,
            "coverage_warnings": self.coverage_warnings,
            "issue_events": issue_events,
            "api_requests": self.api.requests_used,
            "defense_audit": json.loads(self.guard.export_audit_json()),
        }

    def _scan_repository(
        self,
        target: RepositoryTarget,
    ) -> tuple[list[dict[str, str]], str]:
        repo = target.full_name
        findings: list[dict[str, str]] = []
        try:
            commit = self.api.request(
                repo,
                f"/repos/{repo}/commits/{urllib.parse.quote(target.default_branch, safe='')}",
            )
            commit_sha = str(commit["sha"])
            tree_sha = str(commit["commit"]["tree"]["sha"])
            if not re.fullmatch(r"[0-9a-f]{40,64}", commit_sha) or not re.fullmatch(
                r"[0-9a-f]{40,64}", tree_sha
            ):
                raise RepositoryAuditError("GitHub returned an invalid commit or tree identifier.")
            tree = self.api.request(
                repo,
                f"/repos/{repo}/git/trees/{tree_sha}?recursive=1",
            )
        except (GitHubApiError, RepositoryAuditError, KeyError, TypeError) as exc:
            self._coverage_warning(repo, "repository tree unavailable", str(exc))
            return findings, "unavailable"

        if not isinstance(tree, dict):
            self._coverage_warning(repo, "repository tree invalid", "Tree response was not an object.")
            return findings, commit_sha

        limits = self.policy["scan_limits"]
        entries = tree.get("tree", [])
        if not isinstance(entries, list):
            self._coverage_warning(repo, "repository tree invalid", "Tree response did not contain an entry list.")
            return findings, commit_sha
        if tree.get("truncated") or len(entries) > limits["max_tree_entries"]:
            self._coverage_warning(repo, "repository tree truncated", "Tree scan limit reached.")
            entries = entries[: limits["max_tree_entries"]]

        expected_entry = self.baseline.get(repo)
        if not isinstance(expected_entry, dict) or not isinstance(
            expected_entry.get("protected_files"), dict
        ):
            self._coverage_warning(repo, "baseline missing", "No reviewed baseline exists for this repository.")
            expected_protected: dict[str, str] = {}
        else:
            expected_protected = expected_entry.get("protected_files", {})
            if any(
                not isinstance(path, str)
                or not path_is_safe(path)
                or not isinstance(blob, str)
                or not re.fullmatch(r"[0-9a-f]{40,64}", blob)
                for path, blob in expected_protected.items()
            ):
                self._coverage_warning(repo, "baseline invalid", "Protected file hashes are malformed.")
                expected_protected = {}

        current_protected: dict[str, str] = {}
        source_entries: list[dict[str, Any]] = []
        for entry in entries:
            if not isinstance(entry, dict):
                self._coverage_warning(repo, "invalid tree entry", "Non-object entry skipped.")
                continue
            path = entry.get("path", "")
            if not isinstance(path, str) or not path_is_safe(path):
                findings.append(
                    self._finding(
                        repo,
                        "path",
                        "high",
                        "[Engineer] Unsafe repository path detected",
                        "",
                        "Repository tree contains a path with traversal or control characters; the path was omitted.",
                    )
                )
                continue
            if entry.get("type") != "blob":
                continue
            blob_sha = str(entry.get("sha", ""))
            if not re.fullmatch(r"[0-9a-f]{40,64}", blob_sha):
                self._coverage_warning(repo, "invalid blob identifier", path)
                continue
            if is_protected_path(
                path,
                self.policy["protected_globs"],
                self.policy["protected_exclusions"],
            ):
                current_protected[path] = blob_sha
            if entry.get("mode") == "120000":
                self._coverage_warning(repo, "symlink skipped", path)
                continue
            if self._is_source(path):
                source_entries.append(entry)

        findings.extend(
            compare_protected_files(expected_protected, current_protected, repo, commit_sha)
        )

        if len(source_entries) > limits["max_source_files_per_repo"]:
            self._coverage_warning(repo, "source file cap reached", str(len(source_entries)))
            source_entries = source_entries[: limits["max_source_files_per_repo"]]

        total_bytes = 0
        for entry in source_entries:
            size = entry.get("size", 0)
            if not isinstance(size, int) or isinstance(size, bool) or size < 0:
                self._coverage_warning(repo, "invalid source file size", entry["path"])
                continue
            if size > limits["max_file_bytes"]:
                self._coverage_warning(repo, "oversized source skipped", entry["path"])
                continue
            total_bytes += size
            if total_bytes > limits["max_total_source_bytes_per_repo"]:
                self._coverage_warning(repo, "repository byte cap reached", entry["path"])
                break
            try:
                blob = self.api.request(repo, f"/repos/{repo}/git/blobs/{entry['sha']}")
                if (
                    not isinstance(blob, dict)
                    or blob.get("encoding") != "base64"
                    or not isinstance(blob.get("content"), str)
                ):
                    raise RepositoryAuditError("GitHub blob response was not base64 encoded.")
                compact_content = "".join(blob["content"].split()).encode("ascii")
                content = base64.b64decode(compact_content, validate=True)
            except (GitHubApiError, RepositoryAuditError, KeyError, TypeError, ValueError) as exc:
                self._coverage_warning(repo, "source file unavailable", f"{entry['path']}: {exc}")
                continue
            if len(content) > limits["max_file_bytes"] or b"\x00" in content:
                self._coverage_warning(repo, "non-text or oversized source skipped", entry["path"])
                continue
            text = content.decode("utf-8", errors="replace")
            findings.extend(self._scan_source(repo, entry["path"], text))

        findings.extend(self._scan_github_alerts(target))
        return findings, commit_sha

    def _is_source(self, path: str) -> bool:
        suffix = "." + path.rsplit(".", 1)[-1].lower() if "." in path.rsplit("/", 1)[-1] else ""
        return suffix in set(self.policy["source_extensions"])

    def _scan_source(self, repo: str, path: str, text: str) -> list[dict[str, str]]:
        findings = []
        for rule_id, severity, pattern in self._signatures:
            match = pattern.search(text)
            if match:
                line = text.count("\n", 0, match.start()) + 1
                safe_path = self.guard.scrub_text(path).replace("`", "\\`")[:180]
                findings.append(
                    self._finding(
                        repo,
                        "malware_heuristic",
                        severity,
                        f"[Engineer] Malware heuristic {rule_id}: {safe_path}",
                        path,
                        f"Static heuristic {rule_id} matched at line {line}; source was not executed.",
                    )
                )
        return findings

    def _scan_github_alerts(self, target: RepositoryTarget) -> list[dict[str, str]]:
        findings = []
        repo = target.full_name
        for endpoint in self.policy["github_alert_endpoints"]:
            try:
                alerts = self.api.request(
                    repo,
                    f"/repos/{repo}/{endpoint['path']}",
                )
            except GitHubApiError as exc:
                if exc.status in {403, 404}:
                    self._coverage_warning(
                        repo,
                        f"{endpoint['id']} alerts unavailable",
                        f"GitHub API returned HTTP {exc.status}; verify feature and token permissions.",
                    )
                    continue
                self._coverage_warning(repo, f"{endpoint['id']} alert query failed", str(exc))
                continue
            except RepositoryAuditError as exc:
                self._coverage_warning(repo, f"{endpoint['id']} alert query failed", str(exc))
                continue

            if not isinstance(alerts, list):
                self._coverage_warning(repo, f"{endpoint['id']} alert response invalid", "Expected a JSON list.")
                continue
            if len(alerts) >= 100:
                self._coverage_warning(repo, f"{endpoint['id']} alert list capped", "Only first 100 alerts were read.")

            for alert in alerts:
                if not isinstance(alert, dict):
                    self._coverage_warning(repo, f"{endpoint['id']} alert invalid", "Non-object alert skipped.")
                    continue
                number = str(alert.get("number", "unknown"))
                if endpoint["id"] == "code-scanning":
                    rule = alert.get("rule") or {}
                    instance = alert.get("most_recent_instance") or {}
                    if not isinstance(rule, dict) or not isinstance(instance, dict):
                        self._coverage_warning(repo, "code-scanning alert invalid", "Malformed rule or instance.")
                        continue
                    location = instance.get("location") or {}
                    if not isinstance(location, dict):
                        self._coverage_warning(repo, "code-scanning alert invalid", "Malformed source location.")
                        continue
                    path = str(location.get("path", "unknown"))
                    severity = str(rule.get("security_severity_level") or rule.get("severity") or "medium")
                    if severity.lower() not in {"critical", "high", "medium", "low", "warning", "error", "note"}:
                        severity = "medium"
                    title = f"[Engineer] Code scanning alert #{number}"
                    details = f"GitHub code scanning reports an open alert at {path}."
                else:
                    secret_type = str(alert.get("secret_type", "credential"))
                    title = f"[Engineer] Secret scanning alert #{number}"
                    path = ""
                    severity = "high"
                    details = f"GitHub secret scanning reports an open {secret_type} alert. Secret value omitted."
                findings.append(
                    self._finding(repo, endpoint["id"], severity, title, path, details)
                )
        return findings

    @staticmethod
    def _finding(
        repo: str,
        category: str,
        severity: str,
        title: str,
        path: str,
        details: str,
    ) -> dict[str, str]:
        return {
            "repository": repo,
            "category": category,
            "severity": severity,
            "title": title,
            "path": path,
            "details": details,
        }

    def _coverage_warning(self, repo: str, category: str, detail: str) -> None:
        self.coverage_warnings.append(
            {"repository": repo, "category": category, "detail": self.guard.scrub_text(detail)[:500]}
        )
        self.guard.audit.record("scan_coverage", "incomplete", f"{repo}: {category}")

    def _publish_findings(
        self,
        findings: list[dict[str, str]],
        *,
        dry_run: bool,
    ) -> list[dict[str, str]]:
        by_repository: dict[str, list[dict[str, str]]] = {}
        for finding in findings:
            by_repository.setdefault(finding["repository"], []).append(finding)

        events: list[dict[str, str]] = []
        issue_limit = self.policy["scan_limits"]["max_issues_created"]
        open_issue_limit = self.policy["scan_limits"]["max_open_issues_read"]
        for repository, repo_findings in by_repository.items():
            if dry_run:
                events.extend(
                    {"repository": repository, "title": item["title"], "action": "dry_run"}
                    for item in repo_findings[:issue_limit]
                )
                continue

            try:
                open_issues = self.api.request(
                    repository,
                    f"/repos/{repository}/issues?state=open&per_page={open_issue_limit}",
                )
            except (GitHubApiError, RepositoryAuditError) as exc:
                self._coverage_warning(repository, "issue list unavailable", str(exc))
                continue
            if not isinstance(open_issues, list) or len(open_issues) >= open_issue_limit:
                self._coverage_warning(
                    repository,
                    "issue deduplication incomplete",
                    "Open issue list is invalid or reached its page limit; no issues created.",
                )
                continue
            known_titles = {
                str(issue.get("title", ""))
                for issue in open_issues
                if "pull_request" not in issue
            }
            for item in repo_findings:
                if len(events) >= issue_limit:
                    self._coverage_warning(repository, "issue creation cap reached", str(issue_limit))
                    break
                if item["title"] in known_titles:
                    events.append(
                        {"repository": repository, "title": item["title"], "action": "already_open"}
                    )
                    continue
                body = self._issue_body(item)
                try:
                    self.api.request(
                        repository,
                        f"/repos/{repository}/issues",
                        method="POST",
                        payload={"title": item["title"], "body": body},
                    )
                except (GitHubApiError, RepositoryAuditError) as exc:
                    self._coverage_warning(repository, "issue creation failed", str(exc))
                    continue
                known_titles.add(item["title"])
                events.append({"repository": repository, "title": item["title"], "action": "created"})
        return events

    def _issue_body(self, finding: dict[str, str]) -> str:
        lines = [
            "Engineer found a repository security or integrity issue. This scanner is read-only; it did not execute repository content or modify files.",
            "",
            f"- Repository: `{finding['repository']}`",
            f"- Category: `{finding['category']}`",
            f"- Severity: `{finding['severity']}`",
        ]
        if finding["path"]:
            safe_path = self.guard.scrub_text(finding["path"]).replace("`", "\\`")[:240]
            lines.append(f"- Path: `{safe_path}`")
        lines.extend(["", self.guard.scrub_text(finding["details"])[:1200]])
        return "\n".join(lines)
