"""Deterministic OpenAPI entities for the product knowledge graph.

This extracts structure and provenance only. It never decides that an operation is public: absent
an explicit reviewed policy, operations remain review_required. Local split-spec references are
resolved without network access; external and broken references are represented as unresolved.
"""
from __future__ import annotations

import hashlib
import json
import posixpath
import re
from typing import Any, Iterator

import yaml

HTTP_METHODS = {"get", "put", "post", "delete", "options", "head", "patch", "trace"}
MAX_SPEC_FILES = 2000
MAX_SPEC_BYTES = 2_000_000
MAX_SPEC_TOTAL_BYTES = 80_000_000


def _key(*parts: str) -> str:
    return hashlib.sha256("\0".join(parts).encode("utf-8")).hexdigest()


def _unresolved_record(namespace: tuple[str, ...], workspace_id: str, product_id: str, repo: str,
                       commit: str, path: str, ref: str) -> dict[str, Any]:
    ref_hash = hashlib.sha256(ref.encode("utf-8")).hexdigest()
    return {"key": _key(*namespace, "unresolved-ref", ref_hash),
            "props": {"kind": "unresolved_ref", "workspaceId": workspace_id, "productId": product_id,
                      "repo": repo, "commit": commit, "path": path, "refHash": ref_hash,
                      "coverageIssues": ["unresolved_openapi_ref"]}}


def _safe_string(value: Any, limit: int = 200) -> str:
    if value is None or isinstance(value, (dict, list)):
        return ""
    return str(value).strip()[:limit]


def _refs(value: Any, seen: set[int] | None = None) -> Iterator[str]:
    seen = seen or set()
    if isinstance(value, (dict, list)):
        marker = id(value)
        if marker in seen:
            return
        seen.add(marker)
    if isinstance(value, dict):
        ref = value.get("$ref")
        if isinstance(ref, str):
            yield ref
        for child in value.values():
            yield from _refs(child, seen)
    elif isinstance(value, list):
        for child in value:
            yield from _refs(child, seen)


def _pointer(document: Any, pointer: str) -> Any:
    if pointer in ("", "#"):
        return document
    if not pointer.startswith("#/"):
        return None
    value = document
    for part in pointer[2:].split("/"):
        part = part.replace("~1", "/").replace("~0", "~")
        if isinstance(value, list):
            if not part.isdigit() or int(part) >= len(value):
                return None
            value = value[int(part)]
        elif isinstance(value, dict):
            if part not in value:
                return None
            value = value[part]
        else:
            return None
    return value


def _resolve_ref(ref: str, origin: str, documents: dict[str, dict]) -> tuple[str, Any] | None:
    """Resolve an internal or already-indexed relative file ref; never fetch remote ref URLs."""
    if "://" in ref or ref.startswith(("urn:", "data:")):
        return None
    file_part, _, pointer = ref.partition("#")
    target_path = posixpath.normpath(posixpath.join(posixpath.dirname(origin), file_part)) if file_part else origin
    if target_path.startswith("../") or target_path == ".." or target_path.startswith("/"):
        return None
    document = documents.get(target_path)
    if document is None:
        return None
    return target_path, _pointer(document, "#" + pointer if pointer else "")


def _schema_refs(value: Any, origin: str, docs: dict[str, dict], namespace: tuple[str, ...]) -> tuple[list[str], list[str]]:
    targets, unresolved = set(), set()
    for ref in _refs(value):
        found = _resolve_ref(ref, origin, docs)
        if found is None or found[1] is None:
            unresolved.add(hashlib.sha256(ref.encode()).hexdigest())
            continue
        file_path, target = found
        if "/schemas/" in ref or "/definitions/" in ref:
            tail = ref.split("#", 1)[-1].split("/")[-1].replace("~1", "/").replace("~0", "~")
            targets.add(_key(*namespace, "schema", file_path, tail))
    return sorted(targets), sorted(unresolved)


def records_from_snapshot(snapshot, *, workspace_id: str, product_id: str, repo: str, commit: str) -> Iterator[dict[str, Any]]:
    """Yield bounded OpenAPI graph records from JSON/YAML files in a complete repository snapshot."""
    docs: dict[str, dict] = {}
    parse_failures: list[tuple[str, str]] = []
    all_candidates = [p for p in snapshot.files if p.lower().endswith((".yaml", ".yml", ".json"))]
    all_candidates.sort(key=lambda p: (not bool(re.search(r"openapi|swagger", posixpath.basename(p), re.I)), p))
    truncated = len(all_candidates) > MAX_SPEC_FILES
    candidates = all_candidates[:MAX_SPEC_FILES]
    bytes_seen = 0
    for path in candidates:
        text = snapshot.read(path)
        if not text:
            continue
        size = len(text)
        if size > MAX_SPEC_BYTES:
            if re.search(r"(?m)^\s*(openapi|swagger)\s*:|['\"](?:openapi|swagger)['\"]\s*:", text[:5000]):
                parse_failures.append((path, "SpecTooLarge"))
            continue
        if bytes_seen + size > MAX_SPEC_TOTAL_BYTES:
            truncated = True
            break
        bytes_seen += size
        try:
            parsed = yaml.safe_load(text)
        except Exception as exc:
            if re.search(r"(?m)^\s*(openapi|swagger)\s*:|['\"](?:openapi|swagger)['\"]\s*:", text[:5000]):
                parse_failures.append((path, type(exc).__name__))
            continue
        if isinstance(parsed, dict):
            docs[path] = parsed
    if truncated:
        yield {"key": _key(workspace_id, product_id, repo, commit, "openapi-scan-limit"),
               "props": {"kind": "openapi_scan_limit", "workspaceId": workspace_id, "productId": product_id,
                         "repo": repo, "commit": commit, "candidateFiles": len(all_candidates), "limit": MAX_SPEC_FILES,
                         "coverageIssues": ["openapi_scan_limit"]}}

    roots = [(path, doc) for path, doc in docs.items()
             if isinstance(doc.get("openapi"), str) or doc.get("swagger") == "2.0"]
    namespace = (workspace_id, product_id, repo, commit)
    for path, error_type in parse_failures:
        yield {"key": _key(workspace_id, product_id, repo, commit, "openapi-parse-error", path),
               "props": {"kind": "openapi_parse_error", "workspaceId": workspace_id, "productId": product_id,
                         "repo": repo, "commit": commit, "path": path, "errorType": error_type,
                         "coverageIssues": ["openapi_parse_error"]}}

    for root_path, root in roots:
        spec_key = _key(workspace_id, product_id, repo, commit, "openapi-spec", root_path)
        version = _safe_string(root.get("openapi") or root.get("swagger"), 40)
        yield {"key": spec_key, "props": {"kind": "openapi_spec", "workspaceId": workspace_id,
                "productId": product_id, "repo": repo, "commit": commit, "path": root_path,
                "version": version, "visibility": "review_required"}}

        # Build explicit schema entities first; file and pointer identity keeps split files distinct.
        for schema_path, schema_doc in docs.items():
            components = schema_doc.get("components") if isinstance(schema_doc.get("components"), dict) else {}
            schemas = components.get("schemas") or schema_doc.get("definitions") or {}
            if not isinstance(schemas, dict):
                continue
            for schema_name, schema in schemas.items():
                if not isinstance(schema, dict):
                    continue
                schema_key = _key(*namespace, "schema", schema_path, str(schema_name))
                props = {"kind": "api_schema", "workspaceId": workspace_id, "productId": product_id,
                         "repo": repo, "commit": commit, "path": schema_path, "name": _safe_string(schema_name),
                         "type": _safe_string(schema.get("type"), 40), "format": _safe_string(schema.get("format"), 40),
                         "requiredFields": sorted(str(x)[:100] for x in (schema.get("required") if isinstance(schema.get("required"), list) else []) if isinstance(x, str))[:300],
                         "fields": sorted(str(x)[:100] for x in (schema.get("properties") or {}) if isinstance(x, str))[:300],
                         "deprecated": bool(schema.get("deprecated")), "visibility": "review_required"}
                target_keys, unresolved = _schema_refs(schema, schema_path, docs, namespace)
                links = [{"kind": "USES_SCHEMA", "key": target} for target in target_keys]
                links.extend({"kind": "HAS_UNRESOLVED_REF", "key": _key(*namespace, "unresolved-ref", x)} for x in unresolved)
                for ref_hash in unresolved:
                    yield {"key": _key(*namespace, "unresolved-ref", ref_hash), "props": {"kind": "unresolved_ref",
                            "workspaceId": workspace_id, "productId": product_id, "repo": repo, "commit": commit,
                            "path": schema_path, "refHash": ref_hash,
                            "coverageIssues": ["unresolved_openapi_ref"]}}
                yield {"key": schema_key, "props": props, "links": links}
                yield {"key": spec_key, "props": {"kind": "openapi_spec", "workspaceId": workspace_id,
                        "productId": product_id, "repo": repo, "commit": commit, "path": root_path,
                        "version": version, "visibility": "review_required"},
                       "links": [{"kind": "DECLARES_SCHEMA", "key": schema_key}]}

        root_components = root.get("components") if isinstance(root.get("components"), dict) else {}
        security_schemes = root_components.get("securitySchemes") or root.get("securityDefinitions") or {}
        if isinstance(security_schemes, dict):
            for scheme_name, scheme in security_schemes.items():
                if not isinstance(scheme, dict):
                    continue
                scheme_key = _key(workspace_id, product_id, repo, commit, "api-security", root_path, str(scheme_name))
                yield {"key": scheme_key, "props": {"kind": "api_security_scheme", "workspaceId": workspace_id,
                        "productId": product_id, "repo": repo, "commit": commit, "path": root_path,
                        "name": _safe_string(scheme_name), "schemeType": _safe_string(scheme.get("type"), 50),
                        "location": _safe_string(scheme.get("in"), 40), "httpScheme": _safe_string(scheme.get("scheme"), 40),
                        "visibility": "review_required"},
                       "links": [{"kind": "DECLARES_SECURITY_SCHEME", "key": spec_key}]}

        paths = root.get("paths") or {}
        if isinstance(paths, dict):
            for path_item, raw_item in paths.items():
                if not isinstance(path_item, str) or not isinstance(raw_item, dict):
                    continue
                resolved = raw_item
                if raw_item.get("$ref"):
                    raw_ref = _safe_string(raw_item.get("$ref"))
                    path_ref = _resolve_ref(raw_ref, root_path, docs)
                    resolved = path_ref[1] if path_ref else None
                if not isinstance(resolved, dict):
                    if raw_item.get("$ref"):
                        yield _unresolved_record(namespace, workspace_id, product_id, repo, commit, root_path, raw_ref)
                    continue
                for method, raw_operation in resolved.items():
                    method = str(method).lower()
                    if method not in HTTP_METHODS or not isinstance(raw_operation, dict):
                        continue
                    op = raw_operation
                    if op.get("$ref"):
                        raw_ref = _safe_string(op.get("$ref"))
                        operation_ref = _resolve_ref(raw_ref, root_path, docs)
                        op = operation_ref[1] if operation_ref and isinstance(operation_ref[1], dict) else {}
                    if not op:
                        if raw_operation.get("$ref"):
                            yield _unresolved_record(namespace, workspace_id, product_id, repo, commit, root_path, raw_ref)
                        continue
                    op_key = _key(workspace_id, product_id, repo, commit, "operation", root_path, path_item, method)
                    tags = sorted({str(x)[:100] for x in (op.get("tags") or []) if isinstance(x, str)})[:50]
                    hidden = bool(op.get("x-internal") is True or op.get("x-public") is False)
                    props = {"kind": "api_operation", "workspaceId": workspace_id, "productId": product_id,
                             "repo": repo, "commit": commit, "path": root_path, "httpPath": path_item,
                             "method": method.upper(), "operationId": _safe_string(op.get("operationId")),
                             "summaryHash": hashlib.sha256(_safe_string(op.get("summary"), 1000).encode()).hexdigest()
                             if op.get("summary") else "", "tags": tags, "deprecated": bool(op.get("deprecated")),
                             "visibility": "excluded_by_spec" if hidden else "review_required"}
                    links = [{"kind": "SPECIFIES", "key": spec_key}]
                    for tag in tags:
                        tag_key = _key(workspace_id, product_id, repo, commit, "api-tag", root_path, tag)
                        links.append({"kind": "TAGGED", "key": tag_key})
                        yield {"key": tag_key, "props": {"kind": "api_tag", "workspaceId": workspace_id,
                                "productId": product_id, "repo": repo, "commit": commit, "path": root_path, "name": tag}}
                    target_keys, unresolved = _schema_refs(op, root_path, docs, namespace)
                    links.extend({"kind": "USES_SCHEMA", "key": target} for target in target_keys)
                    security = op.get("security", root.get("security", []))
                    if isinstance(security, list):
                        security_names = sorted({name for item in security if isinstance(item, dict) for name in item})
                        props["securitySchemes"] = security_names[:100]
                        for security_name in security_names:
                            security_key = _key(workspace_id, product_id, repo, commit, "api-security", root_path, security_name)
                            links.append({"kind": "SECURED_BY", "key": security_key})
                    for ref_hash in unresolved:
                        ref_key = _key(*namespace, "unresolved-ref", ref_hash)
                        links.append({"kind": "HAS_UNRESOLVED_REF", "key": ref_key})
                        yield {"key": ref_key, "props": {"kind": "unresolved_ref", "workspaceId": workspace_id,
                                "productId": product_id, "repo": repo, "commit": commit,
                                "path": root_path, "refHash": ref_hash,
                                "coverageIssues": ["unresolved_openapi_ref"]}}
                    yield {"key": op_key, "props": props, "links": links}
                    yield {"key": spec_key, "props": {"kind": "openapi_spec", "workspaceId": workspace_id,
                            "productId": product_id, "repo": repo, "commit": commit, "path": root_path,
                            "version": version, "visibility": "review_required"},
                           "links": [{"kind": "DECLARES_OPERATION", "key": op_key}]}
                    path_parameters = resolved.get("parameters") if isinstance(resolved.get("parameters"), list) else []
                    operation_parameters = op.get("parameters") if isinstance(op.get("parameters"), list) else []
                    parameters = list(path_parameters) + list(operation_parameters)
                    for index, parameter in enumerate(parameters[:300]):
                        parameter = parameter if isinstance(parameter, dict) else {}
                        if parameter.get("$ref"):
                            parameter_ref = _resolve_ref(_safe_string(parameter.get("$ref")), root_path, docs)
                            parameter = parameter_ref[1] if parameter_ref and isinstance(parameter_ref[1], dict) else {}
                        parameter_key = _key(op_key, "parameter", str(index), _safe_string(parameter.get("name")))
                        parameter_schema = parameter.get("schema") if isinstance(parameter.get("schema"), dict) else {}
                        parameter_props = {"kind": "api_parameter", "workspaceId": workspace_id, "productId": product_id,
                                           "repo": repo, "commit": commit, "path": root_path,
                                           "name": _safe_string(parameter.get("name")), "location": _safe_string(parameter.get("in"), 40),
                                           "required": bool(parameter.get("required")),
                                           "type": _safe_string(parameter_schema.get("type"), 40)}
                        yield {"key": parameter_key, "props": parameter_props,
                               "links": [{"kind": "HAS_PARAMETER", "key": op_key}]}
                    responses = op.get("responses") or {}
                    if isinstance(responses, dict):
                        for status, response in list(responses.items())[:100]:
                            response = response if isinstance(response, dict) else {}
                            response_key = _key(op_key, "response", str(status))
                            schema_keys, _unresolved = _schema_refs(response, root_path, docs, namespace)
                            yield {"key": response_key, "props": {"kind": "api_response", "workspaceId": workspace_id,
                                    "productId": product_id, "repo": repo, "commit": commit, "path": root_path,
                                    "statusCode": str(status)[:40]},
                                   "links": [{"kind": "HAS_RESPONSE", "key": op_key},
                                             *({"kind": "RETURNS_SCHEMA", "key": x} for x in schema_keys)]}
