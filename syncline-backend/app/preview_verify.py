"""Deterministic verification for rendered documentation preview artifacts.

This module deliberately does not execute repository code or invoke arbitrary commands. A future
Doc Console adapter supplies a pinned render result and its emitted files; Syncline validates that
evidence and reports PASS, FAIL, or BLOCKED. Rendering itself remains owned by Doc Console.
"""
from __future__ import annotations

import hashlib
import json
import re
from typing import Any

import yaml

PASS = "pass"
FAIL = "fail"
BLOCKED = "blocked"

MAX_ARTIFACTS = 500
MAX_ARTIFACT_BYTES = 2_000_000
MAX_BUNDLE_BYTES = 20_000_000
MAX_CHECKS = 100
_SHA_RE = re.compile(r"^(?:[0-9a-f]{40}|[0-9a-f]{64})$", re.I)
_METHODS = {"get", "put", "post", "delete", "options", "head", "patch", "trace"}


def verify_preview(candidate: Any, baseline: Any = None) -> dict[str, Any]:
    """Verify a Doc Console preview envelope without executing its contents.

    Required adapter envelope::

        {
          "provenance": {"productId": ..., "sourceSha": ..., "docsSha": ..., "policyRevision": ...,
                         "docConsoleRevision": ..., "surface": ..., "country": ...},
          "render": {"status": "complete" | "failed", "revision": ...},
          "artifacts": [{"path": "...", "content": "...", "contentType": "..."}],
          "checks": [{"id": "...", "status": "pass" | "fail", "detail": "..."}]
        }

    A baseline uses the same envelope. Candidate failures already present in the baseline become
    BLOCKED (pre-existing); newly introduced failures are FAIL. Missing/incomplete evidence is
    always BLOCKED and can never be reported as a pass.
    """
    issues: list[str] = []
    checks: list[dict[str, str]] = []
    candidate = candidate if isinstance(candidate, dict) else {}
    provenance = candidate.get("provenance") if isinstance(candidate.get("provenance"), dict) else {}

    provenance_ok = _valid_provenance(provenance)
    checks.append(_check("provenance", PASS if provenance_ok else BLOCKED,
                         "Preview inputs are pinned." if provenance_ok else "Pinned source, docs, policy, surface, country, or Doc Console revision is missing."))

    render = candidate.get("render") if isinstance(candidate.get("render"), dict) else {}
    render_status = render.get("status")
    render_ok = render_status == "complete" and _nonempty(render.get("revision"))
    checks.append(_check("render", PASS if render_ok else FAIL if render_status == "failed" else BLOCKED,
                         "Doc Console completed this render." if render_ok else "Doc Console render failed." if render_status == "failed" else "A completed, revision-pinned Doc Console render is unavailable."))

    artifact_status, artifact_messages, artifact_fingerprint = _verify_artifacts(candidate.get("artifacts"))
    checks.append(_check("artifacts", artifact_status, "; ".join(artifact_messages) or "Preview artifacts passed structural validation."))

    supplied_checks, supplied_status, supplied_messages = _normalize_checks(candidate.get("checks"))
    checks.extend(supplied_checks)
    if supplied_status != PASS:
        issues.extend(supplied_messages)

    baseline_by_id, baseline_complete = _baseline_checks(baseline)
    if baseline_complete:
        baseline_provenance = baseline["provenance"]
        if any(baseline_provenance.get(key) != provenance.get(key) for key in (
            "productId", "surface", "country", "docsSha", "policyRevision", "docConsoleRevision"
        )):
            baseline_by_id, baseline_complete = {}, False
            issues.append("baseline_scope_mismatch")
    normalized: list[dict[str, str]] = []
    introduced_failure = False
    preexisting_failure = False
    blocked = not provenance_ok or not render_ok or artifact_status == BLOCKED or supplied_status == BLOCKED
    for check in checks:
        status = check["status"]
        if status == FAIL:
            if check["id"] in baseline_by_id and baseline_by_id[check["id"]] == FAIL:
                status = BLOCKED
                preexisting_failure = True
                check = {**check, "detail": check["detail"] + " Failure is also present in the baseline."}
            elif check["id"] in baseline_by_id and baseline_by_id[check["id"]] == PASS:
                introduced_failure = True
            else:
                status = BLOCKED
                blocked = True
                check = {**check, "detail": check["detail"] + " Baseline evidence is unavailable, so regression status cannot be established."}
        if status == BLOCKED:
            blocked = True
        normalized.append({**check, "status": status})

    # A baseline is required to attribute failures. Passing candidate checks may still be reported
    # when baseline data is absent, but the release gate remains BLOCKED until comparison is possible.
    if baseline is None:
        blocked = True
        issues.append("baseline_preview_unavailable")
    elif not baseline_complete:
        blocked = True
        issues.append("baseline_checks_incomplete")

    status = FAIL if introduced_failure else BLOCKED if blocked or preexisting_failure else PASS
    return {
        "status": status,
        "checks": normalized[:MAX_CHECKS],
        "issues": sorted(set(issues))[:100],
        "provenance": {key: provenance.get(key) for key in (
            "productId", "sourceSha", "docsSha", "policyRevision", "docConsoleRevision", "surface", "country"
        ) if isinstance(provenance.get(key), str)},
        "artifactFingerprint": artifact_fingerprint,
        "baselineCompared": baseline is not None and baseline_complete,
    }


def verify_and_record(run_ref: Any, candidate: Any, baseline: Any = None) -> dict[str, Any]:
    """Verify trusted Doc Console evidence and attach it to its existing Syncline run.

    Call only from the authenticated server-side Doc Console adapter after it has resolved the
    correct workspace/run. The verifier itself has no GitHub, Firestore, or network access.
    """
    result = verify_preview(candidate, baseline)
    stage = "partial" if result["status"] == BLOCKED else "complete"
    render_ok = any(check["id"] == "render" and check["status"] == PASS for check in result["checks"])
    run_ref.update({"previewVerification": result, "stages.previewVerification": stage,
                    "stages.docConsole": "complete" if render_ok else "partial"})
    return result


def _valid_provenance(value: dict[str, Any]) -> bool:
    return bool(
        isinstance(value.get("sourceSha"), str) and _SHA_RE.fullmatch(value["sourceSha"])
        and isinstance(value.get("docsSha"), str) and _SHA_RE.fullmatch(value["docsSha"])
        and _nonempty(value.get("productId"))
        and _nonempty(value.get("policyRevision"))
        and _nonempty(value.get("docConsoleRevision"))
        and _nonempty(value.get("surface"))
        and _nonempty(value.get("country"))
    )


def _verify_artifacts(raw: Any) -> tuple[str, list[str], str | None]:
    if not isinstance(raw, list) or not raw:
        return BLOCKED, ["preview_artifacts_missing"], None
    if len(raw) > MAX_ARTIFACTS:
        return BLOCKED, ["preview_artifact_count_limit"], None
    seen: set[str] = set()
    chunks: list[tuple[str, bytes]] = []
    issues: list[str] = []
    failures: list[str] = []
    total = 0
    for item in raw:
        if not isinstance(item, dict):
            issues.append("preview_artifact_invalid")
            continue
        path, content = item.get("path"), item.get("content")
        if not _safe_path(path):
            issues.append("preview_artifact_unsafe_path")
            continue
        if path in seen:
            issues.append("preview_artifact_duplicate_path")
            continue
        seen.add(path)
        if not isinstance(content, str) or "\x00" in content:
            issues.append("preview_artifact_invalid_content")
            continue
        try:
            data = content.encode("utf-8")
        except UnicodeEncodeError:
            issues.append("preview_artifact_invalid_content")
            continue
        if len(data) > MAX_ARTIFACT_BYTES:
            issues.append("preview_artifact_size_limit")
            continue
        total += len(data)
        if total > MAX_BUNDLE_BYTES:
            return BLOCKED, sorted(set(issues + ["preview_bundle_size_limit"])), None
        chunks.append((path, data))
        content_type = str(item.get("contentType") or "").lower()
        if _looks_like_openapi(path, content_type, content):
            result = _validate_openapi(content)
            if result:
                failures.extend(f"{path}:{reason}" for reason in result)
    if issues:
        return BLOCKED, sorted(set(issues)), None
    fingerprint_hash = hashlib.sha256()
    for path, data in sorted(chunks, key=lambda item: item[0]):
        fingerprint_hash.update(path.encode("utf-8") + b"\0" + data + b"\0")
    fingerprint = fingerprint_hash.hexdigest()
    if failures:
        return FAIL, sorted(set(failures))[:100], fingerprint
    return PASS, [], fingerprint


def _validate_openapi(content: str) -> list[str]:
    try:
        parsed = json.loads(content) if content.lstrip().startswith(("{", "[")) else yaml.safe_load(content)
    except (json.JSONDecodeError, yaml.YAMLError, UnicodeError, RecursionError):
        return ["invalid_openapi_syntax"]
    if not isinstance(parsed, dict) or not (isinstance(parsed.get("openapi"), str) or parsed.get("swagger") == "2.0"):
        return ["invalid_openapi_document"]
    paths = parsed.get("paths")
    if not isinstance(paths, dict):
        return ["openapi_paths_missing"]
    failures: list[str] = []
    seen_ids: set[str] = set()
    for path, path_item in paths.items():
        if not isinstance(path, str) or not isinstance(path_item, dict):
            failures.append("openapi_path_item_invalid")
            continue
        for method, operation in path_item.items():
            if str(method).lower() not in _METHODS:
                continue
            if not isinstance(operation, dict):
                failures.append("openapi_operation_invalid")
                continue
            operation_id = operation.get("operationId")
            if isinstance(operation_id, str):
                if operation_id in seen_ids:
                    failures.append("openapi_duplicate_operation_id")
                seen_ids.add(operation_id)
    return sorted(set(failures))


def _looks_like_openapi(path: str, content_type: str, content: str) -> bool:
    return (
        "openapi" in path.lower() or "swagger" in path.lower()
        or "openapi" in content_type or "swagger" in content_type
        or bool(re.search(r"(?m)^\s*(?:openapi|swagger)\s*:", content[:5000]))
    )


def _normalize_checks(raw: Any) -> tuple[list[dict[str, str]], str, list[str]]:
    if not isinstance(raw, list) or not raw:
        return [], BLOCKED, ["verification_checks_missing"]
    if len(raw) > MAX_CHECKS:
        return [], BLOCKED, ["verification_check_count_limit"]
    results: list[dict[str, str]] = []
    seen: set[str] = {"provenance", "render", "artifacts"}
    issues: list[str] = []
    for item in raw:
        if not isinstance(item, dict):
            issues.append("verification_check_invalid")
            continue
        check_id, status = item.get("id"), item.get("status")
        if (not _nonempty(check_id) or len(check_id) > 120 or check_id in seen
                or not isinstance(status, str) or status not in {PASS, FAIL, BLOCKED}):
            issues.append("verification_check_invalid")
            continue
        seen.add(check_id)
        detail = item.get("detail") if isinstance(item.get("detail"), str) else ""
        results.append(_check(check_id, status, detail[:1000]))
    if issues or not results:
        return results, BLOCKED, sorted(set(issues or ["verification_checks_missing"]))
    return results, FAIL if any(row["status"] == FAIL for row in results) else BLOCKED if any(row["status"] == BLOCKED for row in results) else PASS, []


def _baseline_checks(baseline: Any) -> tuple[dict[str, str], bool]:
    if not isinstance(baseline, dict):
        return {}, False
    provenance = baseline.get("provenance")
    render = baseline.get("render")
    artifact_status, _, _ = _verify_artifacts(baseline.get("artifacts"))
    if (not isinstance(provenance, dict) or not _valid_provenance(provenance)
            or not isinstance(render, dict) or render.get("status") != "complete"
            or not _nonempty(render.get("revision")) or artifact_status == BLOCKED):
        return {}, False
    raw = baseline.get("checks")
    if not isinstance(raw, list) or not raw or len(raw) > MAX_CHECKS:
        return {}, False
    result: dict[str, str] = {
        "provenance": PASS,
        "render": PASS,
        "artifacts": artifact_status,
    }
    for item in raw:
        if (not isinstance(item, dict) or not _nonempty(item.get("id"))
                or not isinstance(item.get("status"), str) or item.get("status") not in {PASS, FAIL}):
            return {}, False
        if item["id"] in result:
            return {}, False
        result[item["id"]] = item["status"]
    return result, bool(result)


def _safe_path(value: Any) -> bool:
    if not isinstance(value, str) or not value or len(value) > 500 or "\\" in value or "\x00" in value:
        return False
    try:
        value.encode("utf-8")
    except UnicodeEncodeError:
        return False
    parts = value.split("/")
    return not value.startswith("/") and all(part not in {"", ".", ".."} for part in parts)


def _nonempty(value: Any) -> bool:
    if not isinstance(value, str) or not value.strip() or len(value) > 500:
        return False
    try:
        value.encode("utf-8")
        return True
    except UnicodeEncodeError:
        return False


def _check(check_id: str, status: str, detail: str) -> dict[str, str]:
    safe_detail = detail.encode("utf-8", "replace").decode("utf-8")
    return {"id": check_id, "status": status, "detail": safe_detail[:1000]}
