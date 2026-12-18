"""Optional, offline semantic OpenAPI diff adapter backed by the oasdiff CLI."""
from __future__ import annotations

import json
import os
import subprocess
import tempfile
from pathlib import Path
from typing import Any

import yaml

MAX_SPEC_BYTES = 5_000_000
MAX_REPORT_BYTES = 2_000_000
MAX_CHANGES = 500


def compare_specs(old_spec: str, new_spec: str, binary: str | None = None, timeout: int = 20) -> dict[str, Any]:
    """Compare two local specs. Never fetch remote refs; failures are explicit, never clean."""
    executable = binary or os.environ.get("OASDIFF_BIN", "").strip()
    if not executable:
        return {"status": "disabled", "changes": [], "reason": "oasdiff_not_configured"}
    if not isinstance(old_spec, str) or not isinstance(new_spec, str):
        return {"status": "error", "changes": [], "reason": "spec_not_text"}
    if max(len(old_spec.encode("utf-8")), len(new_spec.encode("utf-8"))) > MAX_SPEC_BYTES:
        return {"status": "partial", "changes": [], "reason": "spec_size_limit"}
    try:
        with tempfile.TemporaryDirectory(prefix="syncline-oasdiff-") as directory:
            old_path, new_path = Path(directory) / "base.yaml", Path(directory) / "head.yaml"
            old_path.write_text(old_spec, encoding="utf-8")
            new_path.write_text(new_spec, encoding="utf-8")
            output_path = Path(directory) / "report.json"
            with output_path.open("wb") as output:
                completed = subprocess.run(
                    [executable, "changelog", str(old_path), str(new_path), "--format", "json",
                     "--allow-external-refs=false"],
                    stdout=output, stderr=subprocess.DEVNULL, timeout=max(1, min(timeout, 60)),
                    check=False, shell=False, cwd=directory,
                )
            if completed.returncode != 0:
                return {"status": "error", "changes": [], "reason": "oasdiff_failed"}
            if output_path.stat().st_size > MAX_REPORT_BYTES:
                return {"status": "partial", "changes": [], "reason": "report_size_limit"}
            report = json.loads(output_path.read_text(encoding="utf-8"))
        changes, truncated = _normalise_changes(report)
        return {"status": "partial" if truncated else "complete", "changes": changes,
                "reason": "change_limit" if truncated else None}
    except subprocess.TimeoutExpired:
        return {"status": "error", "changes": [], "reason": "oasdiff_timeout"}
    except FileNotFoundError:
        return {"status": "error", "changes": [], "reason": "oasdiff_unavailable"}
    except (OSError, UnicodeError, json.JSONDecodeError, TypeError, ValueError):
        return {"status": "error", "changes": [], "reason": "oasdiff_invalid_output"}


def _normalise_changes(report: Any) -> tuple[list[dict[str, str]], bool]:
    raw = report.get("changes", []) if isinstance(report, dict) else report
    if not isinstance(raw, list):
        raise ValueError("oasdiff report has no changes list")
    rows = []
    for item in raw[:MAX_CHANGES + 1]:
        if not isinstance(item, dict):
            continue
        rows.append({key: str(item.get(key, ""))[:500] for key in ("id", "level", "text", "source") if item.get(key) is not None})
    truncated = len(rows) > MAX_CHANGES or len(raw) > MAX_CHANGES
    return rows[:MAX_CHANGES], truncated


def compare_changed_specs(gh, repo: str, base: str | None, head: str, changed_paths: list[str]) -> dict[str, Any]:
    """Diff only changed, locally stored OpenAPI files from exact immutable commits."""
    binary = os.environ.get("OASDIFF_BIN", "").strip()
    if not binary:
        return {"status": "disabled", "changes": [], "reason": "oasdiff_not_configured", "specs": []}
    candidates = [path for path in changed_paths if Path(path).suffix.lower() in {".yaml", ".yml", ".json"}]
    if not candidates:
        return {"status": "complete", "changes": [], "specs": []}
    if not base:
        return {"status": "partial", "changes": [], "reason": "api_diff_baseline_unavailable", "specs": candidates[:20]}
    all_changes, compared, issue = [], [], None
    if len(candidates) > 20:
        issue = "api_spec_count_limit"
    for path in candidates[:20]:
        try:
            old_text = gh.raw_file(repo, path, base)
            new_text = gh.raw_file(repo, path, head)
            if not old_text or not new_text:
                # Deleted specs and newly added specs need a different operation mode; keep them
                # visible as coverage gaps instead of silently treating them as unchanged.
                issue = "api_spec_added_or_removed"
                continue
            if max(len(old_text.encode("utf-8")), len(new_text.encode("utf-8"))) > MAX_SPEC_BYTES:
                issue = "api_spec_size_limit"
                continue
            old_doc, new_doc = yaml.safe_load(old_text), yaml.safe_load(new_text)
            if not (_is_openapi(old_doc) and _is_openapi(new_doc)):
                continue
            result = compare_specs(old_text, new_text, binary=binary)
            if result["status"] != "complete":
                issue = result.get("reason") or "oasdiff_incomplete"
            compared.append(path)
            for change in result["changes"]:
                all_changes.append({"path": path, **change})
        except Exception as exc:
            # Malformed user-controlled YAML is a coverage issue, not a failed Syncline run.
            issue = "api_spec_invalid" if isinstance(exc, (yaml.YAMLError, UnicodeError)) else "api_spec_fetch_failed"
    status = "partial" if issue else "complete"
    return {"status": status, "changes": all_changes[:MAX_CHANGES], "reason": issue,
            "specs": compared, "truncated": len(all_changes) > MAX_CHANGES}


def _is_openapi(value: Any) -> bool:
    return isinstance(value, dict) and (isinstance(value.get("openapi"), str) or value.get("swagger") == "2.0")


def prompt_context(result: dict[str, Any]) -> str:
    """Compact mechanical hints for the existing Syncline docs review."""
    if not result or result.get("status") in {"disabled", "error"}:
        return ""
    if result.get("status") == "partial" and not result.get("changes"):
        return f"Semantic API diff coverage is partial ({result.get('reason', 'unknown')}); do not infer that no API change occurred."
    rows = [{k: change.get(k, "") for k in ("path", "id", "level", "text", "source")} for change in result.get("changes", [])[:100]]
    return json.dumps({"status": result.get("status"), "changes": rows}, ensure_ascii=True)[:12_000]
