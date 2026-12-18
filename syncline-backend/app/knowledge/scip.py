"""Bounded adapter for SCIP JSON indexes produced by language-specific indexers."""
from __future__ import annotations

import hashlib
import json
import os
import re
from pathlib import Path, PurePosixPath
from typing import Any, Iterator

from .graph import SourceManifest, _key

MAX_INDEX_BYTES = 50_000_000
MAX_DOCUMENTS = 200_000
MAX_OCCURRENCES = 1_000_000
MAX_SYMBOL_CHARS = 2_000
_SHA = re.compile(r"^[0-9a-f]{40,64}$")


def index_path(root: str | None, repo: str, commit: str) -> Path | None:
    """Return the optional immutable CI artifact path for this exact repo commit."""
    if not root or not _SHA.fullmatch(commit):
        return None
    parts = repo.split("/")
    if len(parts) != 2 or any(not re.fullmatch(r"[A-Za-z0-9_.-]+", part) for part in parts):
        return None
    base = Path(root).resolve()
    candidate = (base / parts[0] / parts[1] / f"{commit}.scip.json").resolve()
    return candidate if candidate.is_relative_to(base) else None


def records_from_file(path: Path, manifest: SourceManifest) -> Iterator[dict[str, Any]]:
    """Read bounded `scip print --json` output; reject unsafe paths and stale commit metadata."""
    size = path.stat().st_size
    if size <= 0 or size > MAX_INDEX_BYTES:
        raise ValueError("SCIP JSON index is empty or exceeds the 50 MB limit")
    with path.open("r", encoding="utf-8") as handle:
        index = json.load(handle)
    if not isinstance(index, dict):
        raise ValueError("SCIP JSON root must be an object")
    metadata = index.get("metadata") or {}
    if not isinstance(metadata, dict):
        raise ValueError("SCIP metadata must be an object")
    # Artifacts must be filed under the full commit SHA. If an optional metadata field is
    # present, validate it too; SCIP itself does not require commit metadata.
    if metadata.get("revision") and metadata["revision"] != manifest.commit:
        raise ValueError("SCIP index revision does not match the repository snapshot")
    documents = index.get("documents") or []
    if not isinstance(documents, list) or len(documents) > MAX_DOCUMENTS:
        raise ValueError("SCIP index document count is invalid or exceeds the limit")
    # Validate the entire structure before returning an iterator. That lets Syncline drop a
    # bad optional index while still committing its normal deterministic code snapshot.
    occurrence_count = 0
    for document in documents:
        if not isinstance(document, dict):
            raise ValueError("SCIP document must be an object")
        symbols, occurrences = document.get("symbols") or [], document.get("occurrences") or []
        if not isinstance(symbols, list) or not isinstance(occurrences, list):
            raise ValueError("SCIP symbols and occurrences must be arrays")
        if any(not isinstance(symbol, dict) for symbol in symbols) or any(not isinstance(row, dict) for row in occurrences):
            raise ValueError("SCIP symbols and occurrences must contain objects")
        occurrence_count += len(occurrences)
        if occurrence_count > MAX_OCCURRENCES:
            raise ValueError("SCIP index occurrence count exceeds the limit")

    return _records_from_index(documents, manifest)


def _records_from_index(documents: list[dict[str, Any]], manifest: SourceManifest) -> Iterator[dict[str, Any]]:
    for document in documents:
        relative_path = document.get("relativePath") or document.get("relative_path") or ""
        pure = PurePosixPath(relative_path)
        if not relative_path or pure.is_absolute() or ".." in pure.parts or "\\" in relative_path:
            continue
        path_text = pure.as_posix()
        definitions: dict[str, str] = {}
        symbols = document.get("symbols") or []
        occurrences = document.get("occurrences") or []
        if not isinstance(symbols, list) or not isinstance(occurrences, list):
            continue
        for symbol in symbols:
            symbol_id = str(symbol.get("symbol") or "")[:MAX_SYMBOL_CHARS]
            if symbol_id:
                definitions[symbol_id] = _display_symbol(symbol_id)
        for occurrence in occurrences:
            symbol_id = str(occurrence.get("symbol") or "")[:MAX_SYMBOL_CHARS]
            if not symbol_id:
                continue
            roles = occurrence.get("symbolRoles", occurrence.get("symbol_roles", 0))
            try:
                is_definition = bool(int(roles) & 1)
            except (TypeError, ValueError):
                is_definition = False
            line = _occurrence_line(occurrence.get("range"))
            name = definitions.get(symbol_id, _display_symbol(symbol_id))
            symbol_key = _key(manifest.workspace_id, manifest.product_id, manifest.repo,
                              manifest.commit, "scip_symbol", symbol_id)
            file_key = _key(manifest.workspace_id, manifest.product_id, manifest.repo,
                            manifest.commit, manifest.source_kind, manifest.country, manifest.scope, path_text)
            row_key = symbol_key if is_definition else _key(file_key, "scip", symbol_id, str(line), "reference")
            yield {"key": row_key, "props": {
                "kind": "symbol", "name": name, "symbolKind": "scip_definition" if is_definition else "scip_reference",
                "symbolId": symbol_id, "line": line, "path": path_text, "repo": manifest.repo,
                "workspaceId": manifest.workspace_id, "productId": manifest.product_id,
                "commit": manifest.commit, "sourceKind": manifest.source_kind,
                "country": manifest.country, "contentScope": manifest.content_scope,
                "fileKey": file_key, "conceptKey": _key(manifest.workspace_id, manifest.product_id, name.lower()),
            }, "links": [] if is_definition else [{"kind": "SAME_SYMBOL", "key": symbol_key}]}


def _display_symbol(symbol: str) -> str:
    # SCIP identifiers commonly end with a human-readable descriptor after a space.
    display = symbol.rsplit(" ", 1)[-1].strip().strip("().")
    return display[:200] or symbol[:200]


def _occurrence_line(value: Any) -> int | None:
    if not isinstance(value, list) or not value:
        return None
    try:
        return max(1, int(value[0]) + 1)
    except (TypeError, ValueError):
        return None
