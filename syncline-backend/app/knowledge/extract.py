"""Deterministic code, docs, and scope extraction for the product knowledge graph."""
from __future__ import annotations

import hashlib
import json
import posixpath
import re
from typing import Any, Iterator

from .graph import SourceManifest, _key

MAX_DOC_BLOCKS_PER_PAGE = 500
MAX_DOC_BLOCK_CHARS = 8000
MAX_DOC_PAGE_ANALYSIS_CHARS = 1_000_000
MAX_DOC_GRAPH_PAGES = 5000
MAX_DOC_GRAPH_BYTES = 80_000_000
SEMANTIC_SOURCE_EXTENSIONS = {"py", "pyi", "js", "mjs", "cjs", "jsx", "ts", "mts", "cts", "tsx", "go",
                             "rs", "java", "kt", "rb", "php", "cs", "swift", "c", "h", "cpp", "scala",
                             "ex", "sol", "proto", "graphql"}

def records_from_snapshot(snapshot, manifest: SourceManifest, path_prefix: str = "", exclude_prefixes: tuple[str, ...] = (),
                          include_prefixes: tuple[str, ...] = ()) -> Iterator[dict[str, Any]]:
    """Convert the existing exact-code index and Markdown corpus into graph records with source evidence."""
    is_code = manifest.source_kind == "product_code"
    paths = snapshot.files if is_code else sorted(snapshot.docs)
    docs_seen = 0
    docs_bytes = 0
    for file_index, path in enumerate(paths):
        if not is_code and re.search(r"(^|/)(changelog|changes|history|license|licence|code_of_conduct|contributing|security|authors|notice)[^/]*$|(^|/)\.github/", path, re.I):
            continue
        if path_prefix and not path.startswith(path_prefix.rstrip("/") + "/"):
            continue
        if any(path.startswith(prefix.rstrip("/") + "/") for prefix in exclude_prefixes if prefix):
            continue
        if include_prefixes and not any(path == prefix or path.startswith(prefix.rstrip("/") + "/") for prefix in include_prefixes):
            continue
        text = snapshot.read(path) if is_code else snapshot.docs.get(path)
        if text is None:
            continue
        if not is_code:
            docs_seen += 1
            docs_bytes += len(text.encode("utf-8"))
            if docs_seen > MAX_DOC_GRAPH_PAGES or docs_bytes > MAX_DOC_GRAPH_BYTES:
                raise ValueError("Repository docs exceed the graph ingestion limit; the previous complete snapshot was retained")
        parsed = snapshot.symbols.file(path) if is_code else None
        suffix = path.rsplit(".", 1)[-1].lower() if "." in path else ""
        coverage_issues = ["semantic_parser_unavailable"] if is_code and suffix in SEMANTIC_SOURCE_EXTENSIONS and parsed is None else []
        if not is_code and len(text) > MAX_DOC_PAGE_ANALYSIS_CHARS:
            coverage_issues.append("markdown_page_text_limit")
        analyzed_text = text if is_code or len(text) <= MAX_DOC_PAGE_ANALYSIS_CHARS else text[:MAX_DOC_PAGE_ANALYSIS_CHARS]
        file_key = _key(manifest.workspace_id, manifest.product_id, manifest.repo,
                        manifest.commit, manifest.source_kind, manifest.country, manifest.scope, path)
        yield {"key": file_key, "props": {
            "kind": "code_file" if is_code else "doc_page", "workspaceId": manifest.workspace_id,
            "productId": manifest.product_id, "repo": manifest.repo, "commit": manifest.commit,
            "sourceKind": manifest.source_kind, "country": manifest.country, "contentScope": manifest.content_scope, "path": path,
            "contentHash": hashlib.sha256(text.encode("utf-8")).hexdigest(),
            "coverageIssues": coverage_issues,
            "parserMode": "tree_sitter" if parsed is not None else "lexical" if is_code else "markdown_blocks",
            "terms": sorted({word.lower() for word in re.findall(r"[A-Za-z_$][A-Za-z0-9_$]*", analyzed_text) if len(word) > 3})[:5000]
                     if not is_code else [],
        }}
        if not is_code:
            yield from _doc_block_rows(file_key, manifest, path, analyzed_text)
        if is_code:
            symbols: list[dict[str, Any]] = []
            if parsed is not None:
                for name, funcs in parsed.funcs.items():
                    for func in funcs:
                        params = [{"name": p.name, "required": p.required, "kind": p.kind, "type": p.type}
                                  for p in func.params]
                        symbols.append({"name": name, "symbolKind": "function", "line": func.line + 1,
                                        "owner": func.owner, "signature": json.dumps(params, separators=(",", ":"))})
                for name, types in parsed.types.items():
                    for typ in types:
                        symbols.append({"name": name, "symbolKind": "type", "line": typ.line + 1,
                                        "bases": json.dumps(typ.bases[:40], separators=(",", ":")),
                                        "members": json.dumps(sorted(typ.fields)[:200], separators=(",", ":"))})
                        for method in typ.methods.values():
                            params = [{"name": p.name, "required": p.required, "kind": p.kind, "type": p.type}
                                      for p in method.params]
                            symbols.append({"name": method.name, "symbolKind": "method", "line": method.line + 1,
                                            "owner": name, "signature": json.dumps(params, separators=(",", ":"))})
                for name, values in parsed.values.items():
                    for line, _value in values:
                        symbols.append({"name": name, "symbolKind": "value", "line": line + 1})
            else:
                for name, indexes in snapshot.defined.items():
                    if file_index in indexes:
                        symbols.append({"name": name, "symbolKind": "identifier"})
            for symbol in symbols:
                name = symbol["name"]
                symbol_key = _key(file_key, symbol["symbolKind"], name, str(symbol.get("line", "")), str(symbol.get("owner", "")))
                yield {"key": symbol_key, "props": {
                    "kind": "symbol", "name": name, "workspaceId": manifest.workspace_id,
                    "productId": manifest.product_id, "repo": manifest.repo, "commit": manifest.commit,
                    "sourceKind": manifest.source_kind, "country": manifest.country, "contentScope": manifest.content_scope, "path": path,
                    "fileKey": file_key,
                    "conceptKey": _key(manifest.workspace_id, manifest.product_id, name.lower()),
                    "exported": name in (parsed.exports if parsed else set()),
                    **{key: value for key, value in symbol.items() if key != "name"},
                }}
    if manifest.source_kind == "product_code":
        from .openapi import records_from_snapshot as openapi_records
        yield from openapi_records(snapshot, workspace_id=manifest.workspace_id, product_id=manifest.product_id,
                                   repo=manifest.repo, commit=manifest.commit)


def records_from_pages(pages: dict[str, str], manifest: SourceManifest) -> Iterator[dict[str, Any]]:
    """Use the same page entities for published docs sources; no crawled text is retained."""
    if len(pages) > MAX_DOC_GRAPH_PAGES or sum(len(text.encode("utf-8")) for text in pages.values()) > MAX_DOC_GRAPH_BYTES:
        raise ValueError("Published docs exceed the graph ingestion limit")
    for path, text in sorted(pages.items()):
        key = _key(manifest.workspace_id, manifest.product_id, manifest.repo, manifest.commit,
                   manifest.source_kind, manifest.country, manifest.scope, path)
        yield {"key": key, "props": {"kind": "doc_page", "workspaceId": manifest.workspace_id,
                "productId": manifest.product_id, "repo": manifest.repo, "commit": manifest.commit,
                "sourceKind": manifest.source_kind, "country": manifest.country, "contentScope": manifest.content_scope, "path": path,
                "contentHash": hashlib.sha256(text.encode("utf-8")).hexdigest(),
                "terms": sorted({word.lower() for word in re.findall(r"[A-Za-z_$][A-Za-z0-9_$]*", text) if len(word) > 3})[:5000]}}
        yield from _doc_block_rows(key, manifest, path, text)


def _doc_block_rows(page_key: str, manifest: SourceManifest, path: str, text: str) -> Iterator[dict[str, Any]]:
    """Yield bounded, line-addressable Markdown blocks; retain hashes/terms, never source prose."""
    lines = text.splitlines()
    blocks: list[tuple[str, int, int, str, str]] = []
    section = ""
    body: list[str] = []
    body_start = 1
    body_kind = "prose"
    fenced = False
    frontmatter = False
    blocks_truncated = False

    def flush(end_line: int) -> None:
        nonlocal body, blocks_truncated
        value = "\n".join(body).strip()
        if value:
            if len(blocks) < MAX_DOC_BLOCKS_PER_PAGE:
                blocks.append((body_kind, body_start, max(body_start, end_line), section, value))
            else:
                blocks_truncated = True
        body = []

    for line_no, line in enumerate(lines, 1):
        stripped = line.strip()
        if line_no == 1 and stripped == "---":
            flush(line_no - 1)
            body_kind, frontmatter = "frontmatter", True
            body_start = line_no
            body = [line]
            continue
        if frontmatter:
            body.append(line)
            if stripped == "---":
                flush(line_no)
                frontmatter = False
                body_kind, body_start = "prose", line_no + 1
            continue
        if stripped.startswith(("```", "~~~")):
            if not fenced:
                flush(line_no - 1)
                body_kind, body_start, fenced = "code_example", line_no, True
                body = [line]
            else:
                body.append(line)
                flush(line_no)
                fenced = False
                body_kind, body_start = "prose", line_no + 1
            continue
        if fenced:
            body.append(line)
            continue
        if re.match(r"^#{1,6}\s+", stripped):
            flush(line_no - 1)
            section = re.sub(r"^#{1,6}\s+", "", stripped)[:200]
            body_kind, body_start = "prose", line_no
            continue
        if stripped.startswith("|"):
            if body and body_kind != "table":
                flush(line_no - 1)
            if not body:
                body_kind, body_start = "table", line_no
            body.append(line)
            continue
        if not stripped:
            flush(line_no - 1)
            body_kind, body_start = "prose", line_no + 1
            continue
        if body and body_kind == "table":
            flush(line_no - 1)
            body_kind, body_start = "prose", line_no
        if not body:
            body_kind, body_start = "prose", line_no
        body.append(line)
    flush(len(lines))

    for kind, start, end, heading, value in blocks:
        for offset in range(0, len(value), MAX_DOC_BLOCK_CHARS):
            part = value[offset:offset + MAX_DOC_BLOCK_CHARS]
            line_start = start + value[:offset].count("\n")
            line_end = min(end, line_start + part.count("\n"))
            digest = hashlib.sha256(part.encode("utf-8")).hexdigest()
            key = _key(page_key, "doc_block", kind, str(line_start), digest)
            yield {"key": key, "props": {"kind": "doc_block", "workspaceId": manifest.workspace_id,
                    "productId": manifest.product_id, "repo": manifest.repo, "commit": manifest.commit,
                    "sourceKind": manifest.source_kind, "country": manifest.country,
                    "contentScope": manifest.content_scope, "path": path, "pageKey": page_key,
                    "lineStart": line_start, "lineEnd": line_end, "blockType": kind,
                    "section": heading, "contentHash": digest,
                    "lineHash": hashlib.sha256(lines[line_start - 1].encode("utf-8")).hexdigest() if 0 < line_start <= len(lines) else "",
                    "terms": sorted({word.lower() for word in re.findall(r"[A-Za-z_$][A-Za-z0-9_$]*", part) if len(word) > 3})[:150]}}
    if blocks_truncated:
        key = _key(page_key, "doc_block_limit", str(MAX_DOC_BLOCKS_PER_PAGE))
        yield {"key": key, "props": {"kind": "doc_block_limit", "workspaceId": manifest.workspace_id,
                "productId": manifest.product_id, "repo": manifest.repo, "commit": manifest.commit,
                "sourceKind": manifest.source_kind, "country": manifest.country, "path": path,
                "limit": MAX_DOC_BLOCKS_PER_PAGE, "coverageIssues": ["markdown_block_limit"]}}


def site_scope(surface: dict, site: dict, surfaces: list[dict]) -> tuple[str, str, tuple[str, ...], tuple[str, ...]]:
    """Return the scoped repo path, stable scope id and exclusions for one docs surface."""
    site_path = str(site.get("path") or "").strip("/")
    regional = [posixpath.join(site_path, str(s.get("pathPrefix") or "").strip("/"))
                for s in surfaces if s.get("country") != "shared" and s.get("pathPrefix")]
    surface_prefix = str(surface.get("pathPrefix") or "").strip("/")
    full_prefix = posixpath.join(site_path, surface_prefix) if surface_prefix else site_path
    excluded = tuple(regional) if surface.get("country") == "shared" and not surface_prefix else ()
    content_prefixes = tuple(posixpath.join(full_prefix, str(x).strip("/")) if full_prefix else str(x).strip("/")
                             for x in surface.get("contentPaths", []) if x)
    scope = (surface_prefix or "all") + ":" + str(surface.get("contentScope") or "all")
    if content_prefixes:
        scope += ":paths:" + hashlib.sha256("\0".join(sorted(content_prefixes)).encode()).hexdigest()[:16]
    if excluded:
        scope += ":excluding:" + hashlib.sha256("\0".join(sorted(excluded)).encode()).hexdigest()[:16]
    return full_prefix, scope, excluded, content_prefixes
