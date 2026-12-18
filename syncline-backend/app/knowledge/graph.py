"""Provenance-aware Neo4j storage for Syncline product knowledge."""
from __future__ import annotations

import hashlib
import os
import time
from dataclasses import dataclass
from itertools import islice
from typing import Any, Iterable

WRITE_BATCH_SIZE = 250
GRAPH_SCHEMA_VERSION = "3"

def _key(*parts: str) -> str:
    return hashlib.sha256("\0".join(parts).encode("utf-8")).hexdigest()


@dataclass(frozen=True)
class SourceManifest:
    workspace_id: str
    product_id: str
    repo: str
    commit: str
    source_kind: str  # product_code | product_docs | vendor_docs
    country: str = "shared"
    complete: bool = True
    scope: str = "all"
    scope_group: str = "default"
    content_scope: str = "all"


class KnowledgeGraph:
    """Small storage contract; callers provide parsed source records, never model-generated facts."""

    def __init__(self, uri: str | None = None, username: str | None = None, password: str | None = None):
        self.uri = uri if uri is not None else os.environ.get("NEO4J_URI", "").strip()
        self.username = username if username is not None else os.environ.get("NEO4J_USERNAME", "").strip()
        self.password = password if password is not None else os.environ.get("NEO4J_PASSWORD", "").strip()
        self._driver = None
        self._schema_ready = False

    @property
    def configured(self) -> bool:
        return bool(self.uri and self.username and self.password)

    def write_snapshot(self, manifest: SourceManifest, records: Iterable[dict[str, Any]]) -> dict[str, Any]:
        """Idempotently replace one complete repository snapshot, retaining commit-level provenance."""
        if not manifest.complete:
            return {"status": "incomplete", "records": 0}
        if not self.configured:
            return {"status": "not_configured", "records": 0}
        try:
            from neo4j import GraphDatabase
        except ImportError as exc:
            raise RuntimeError("Install the Neo4j Python driver to enable the knowledge graph.") from exc

        if self._driver is None:
            self._driver = GraphDatabase.driver(self.uri, auth=(self.username, self.password))
        driver = self._driver
        snapshot_id = _key(manifest.workspace_id, manifest.product_id, manifest.repo, manifest.commit,
                           manifest.source_kind, manifest.country, manifest.scope_group, manifest.scope,
                           GRAPH_SCHEMA_VERSION)
        try:
            if not self._schema_ready:
                driver.verify_connectivity()
            with driver.session() as session:
                if not self._schema_ready:
                    session.run("CREATE CONSTRAINT syncline_source_key IF NOT EXISTS FOR (n:SynclineSource) REQUIRE n.key IS UNIQUE")
                    session.run("CREATE CONSTRAINT syncline_product_key IF NOT EXISTS FOR (n:SynclineProduct) REQUIRE n.key IS UNIQUE")
                    session.run("CREATE CONSTRAINT syncline_snapshot_key IF NOT EXISTS FOR (n:SynclineSnapshot) REQUIRE n.key IS UNIQUE")
                    session.run("CREATE CONSTRAINT syncline_concept_key IF NOT EXISTS FOR (n:SynclineConcept) REQUIRE n.key IS UNIQUE")
                    session.run("CREATE INDEX syncline_concept_name IF NOT EXISTS FOR (n:SynclineConcept) ON (n.workspaceId, n.productId, n.nameLower)")
                    session.run("CREATE INDEX syncline_source_lookup IF NOT EXISTS FOR (n:SynclineSource) ON (n.workspaceId, n.productId, n.repo, n.path, n.kind)")
                    session.run("CREATE INDEX syncline_source_scope IF NOT EXISTS FOR (n:SynclineSource) ON (n.workspaceId, n.productId, n.kind)")
                    session.run("CREATE INDEX syncline_snapshot_scope IF NOT EXISTS FOR (n:SynclineSnapshot) ON (n.workspaceId, n.productId, n.repo, n.sourceKind, n.country, n.scopeGroup, n.scope)")
                    self._schema_ready = True
                existing = session.run("MATCH (s:SynclineSnapshot {key:$snapshot, status:'complete'}) RETURN s.key AS key, s.coverageIssues AS issues LIMIT 1",
                                       snapshot=snapshot_id).single()
                if existing:
                    return {"status": "written", "snapshotId": snapshot_id, "records": 0, "reused": True,
                            "coverageIssues": list(existing["issues"] or [])}
                base = {"product_key": _key(manifest.workspace_id, manifest.product_id), "snapshot": snapshot_id,
                        "workspace": manifest.workspace_id, "product": manifest.product_id, "repo": manifest.repo,
                        "commit": manifest.commit, "kind": manifest.source_kind, "country": manifest.country,
                        "scope": manifest.scope, "scope_group": manifest.scope_group,
                        "content_scope": manifest.content_scope}
                session.run("""
                    MERGE (p:SynclineProduct {key:$product_key}) SET p.workspaceId=$workspace, p.productId=$product
                    MERGE (s:SynclineSnapshot {key:$snapshot}) SET s.workspaceId=$workspace, s.productId=$product,
                      s.repo=$repo, s.commit=$commit, s.sourceKind=$kind, s.country=$country,
                      s.scope=$scope, s.scopeGroup=$scope_group, s.contentScope=$content_scope,
                      s.status='building', s.indexedAt=$indexed_at
                    MERGE (p)-[:HAS_SNAPSHOT]->(s)
                """, **base, indexed_at=time.time_ns() // 1_000_000)
                # Bound each transaction so large monorepos do not exceed Neo4j transaction memory.
                record_count = 0
                coverage_issues: set[str] = set()
                records_iter = iter(records)
                while batch := list(islice(records_iter, WRITE_BATCH_SIZE)):
                    session.run("""
                        MATCH (s:SynclineSnapshot {key:$snapshot})
                        UNWIND $records AS row
                        MERGE (n:SynclineSource {key:row.key})
                        SET n += row.props, n.snapshotKey=$snapshot
                        MERGE (s)-[:CONTAINS]->(n)
                        FOREACH (fileLink IN CASE WHEN row.props.fileKey IS NULL THEN [] ELSE [1] END |
                          MERGE (f:SynclineSource {key:row.props.fileKey})
                          MERGE (f)-[:DECLARES]->(n))
                        FOREACH (pageLink IN CASE WHEN row.props.pageKey IS NULL THEN [] ELSE [1] END |
                          MERGE (p:SynclineSource {key:row.props.pageKey})
                          MERGE (p)-[:HAS_BLOCK]->(n))
                        FOREACH (conceptLink IN CASE WHEN row.props.conceptKey IS NULL THEN [] ELSE [1] END |
                          MERGE (c:SynclineConcept {key:row.props.conceptKey})
                          SET c.name=row.props.name, c.nameLower=toLower(row.props.name), c.workspaceId=row.props.workspaceId, c.productId=row.props.productId
                          MERGE (n)-[:DEFINES]->(c))
                        FOREACH (link IN coalesce(row.links, []) |
                          MERGE (target:SynclineSource {key:link.key})
                          MERGE (n)-[edge:RELATED {kind:link.kind}]->(target))
                    """, snapshot=snapshot_id, records=batch)
                    record_count += len(batch)
                    for row in batch:
                        coverage_issues.update(row.get("props", {}).get("coverageIssues", []))
                # Publish the new complete snapshot before garbage-collecting the previous one.
                # If cleanup fails, readers still have a complete current snapshot and a retry can
                # safely remove the stale one.
                session.run("""
                    MATCH (s:SynclineSnapshot {key:$snapshot})
                    SET s.coverageIssues=$issues,
                      s.coverageStatus=CASE WHEN size($issues)=0 THEN 'complete' ELSE 'partial' END,
                      s.status='complete'
                """, snapshot=snapshot_id, issues=sorted(coverage_issues))
                # Keep the graph as the current product knowledge base instead of accumulating a full
                # duplicate of every repository for every merged commit. Snapshot commit remains the provenance anchor.
                session.run("""
                    MATCH (old:SynclineSnapshot {workspaceId:$workspace, productId:$product,
                      repo:$repo, sourceKind:$kind, country:$country, scopeGroup:$scope_group, scope:$scope})
                    WHERE old.key <> $snapshot
                    WITH collect(old.key) AS oldKeys
                    UNWIND oldKeys AS oldKey
                    MATCH (n:SynclineSource {snapshotKey:oldKey})
                    DETACH DELETE n
                """, **base)
                session.run("""
                    MATCH (old:SynclineSnapshot {workspaceId:$workspace, productId:$product,
                      repo:$repo, sourceKind:$kind, country:$country, scopeGroup:$scope_group, scope:$scope})
                    WHERE old.key <> $snapshot
                    DETACH DELETE old
                """, **base)
                session.run("""
                    MATCH (c:SynclineConcept {workspaceId:$workspace, productId:$product})
                    WHERE NOT (c)<-[:DEFINES]-(:SynclineSource)
                      AND NOT (c)<-[:MENTIONS]-(:SynclineSource)
                    DETACH DELETE c
                """, workspace=manifest.workspace_id, product=manifest.product_id)
                # Rebuild exact identifier-to-doc links across every current repo in the product.
                session.run("""
                    MATCH (d:SynclineSource {workspaceId:$workspace, productId:$product})-[r:MENTIONS]->(:SynclineConcept)
                    DELETE r
                """, workspace=manifest.workspace_id, product=manifest.product_id)
                session.run("""
                    MATCH (d:SynclineSource {workspaceId:$workspace, productId:$product})
                    WHERE d.kind IN ['doc_page', 'doc_block']
                    UNWIND d.terms AS term
                    MATCH (c:SynclineConcept {workspaceId:$workspace, productId:$product, nameLower:term})
                    MERGE (d)-[:MENTIONS]->(c)
                """, workspace=manifest.workspace_id, product=manifest.product_id)
            return {"status": "written", "snapshotId": snapshot_id, "records": record_count,
                    "coverageIssues": sorted(coverage_issues)}
        except Exception:
            raise

    def context_for_changes(self, workspace_id: str, product_id: str, repo: str, paths: list[str], limit: int = 40) -> str:
        """Return graph evidence pointers for changed files; absent/partial graph data returns no context."""
        if not self.configured or not paths:
            return ""
        try:
            from neo4j import GraphDatabase
        except ImportError as exc:
            raise RuntimeError("Install the Neo4j Python driver to enable the knowledge graph.") from exc
        if self._driver is None:
            self._driver = GraphDatabase.driver(self.uri, auth=(self.username, self.password))
        with self._driver.session() as session:
            result = session.run("""
                UNWIND $paths AS changedPath
                MATCH (source:SynclineSource {workspaceId:$workspace, productId:$product,
                  repo:$repo, path:changedPath, kind:'code_file'})
                MATCH (sourceSnapshot:SynclineSnapshot {key:source.snapshotKey, status:'complete'})
                OPTIONAL MATCH (source)-[:DECLARES]->(symbol:SynclineSource)
                OPTIONAL MATCH (symbol)-[:DEFINES]->(concept:SynclineConcept)
                OPTIONAL MATCH (block:SynclineSource {workspaceId:$workspace, productId:$product, kind:'doc_block'})-[:MENTIONS]->(concept)
                OPTIONAL MATCH (blockSnapshot:SynclineSnapshot {key:block.snapshotKey, status:'complete'})
                RETURN changedPath AS path, collect(DISTINCT symbol.name)[..15] AS symbols,
                  collect(DISTINCT CASE WHEN blockSnapshot IS NOT NULL THEN block.country + ':' + block.path + '#L' + toString(block.lineStart) + '@' + block.lineHash ELSE NULL END)[..20] AS doc_evidence
                LIMIT $limit
            """, workspace=workspace_id, product=product_id, repo=repo, paths=list(dict.fromkeys(paths))[:100], limit=limit)
            rows = list(result)
        lines = []
        for row in rows:
            symbols = [x for x in (row["symbols"] or []) if x]
            docs = [x for x in (row["doc_evidence"] or []) if x]
            if symbols or docs:
                lines.append(f"- {row['path']}: symbols [{', '.join(symbols)}]; linked docs [{', '.join(docs)}]")
        return "\n".join(lines)[:8000]

    def prune_scopes(self, workspace_id: str, product_id: str, repo: str, source_kind: str,
                     scope_group: str, active: list[dict[str, str]]) -> None:
        """Remove old regional/source scopes only after their replacements were fully written."""
        if not self.configured:
            return
        if self._driver is None:
            from neo4j import GraphDatabase
            self._driver = GraphDatabase.driver(self.uri, auth=(self.username, self.password))
        params = {"workspace": workspace_id, "product": product_id, "repo": repo,
                  "kind": source_kind, "scope_group": scope_group, "active": active}
        with self._driver.session() as session:
            session.run("""
                MATCH (old:SynclineSnapshot {workspaceId:$workspace, productId:$product,
                  repo:$repo, sourceKind:$kind, scopeGroup:$scope_group})
                WHERE NOT any(x IN $active WHERE x.country=old.country AND x.scope=old.scope)
                WITH collect(old.key) AS oldKeys
                UNWIND oldKeys AS oldKey
                MATCH (n:SynclineSource {snapshotKey:oldKey}) DETACH DELETE n
            """, **params)
            session.run("""
                MATCH (old:SynclineSnapshot {workspaceId:$workspace, productId:$product,
                  repo:$repo, sourceKind:$kind, scopeGroup:$scope_group})
                WHERE NOT any(x IN $active WHERE x.country=old.country AND x.scope=old.scope)
                DETACH DELETE old
            """, **params)
            session.run("""
                MATCH (c:SynclineConcept {workspaceId:$workspace, productId:$product})
                WHERE NOT (c)<-[:DEFINES]-(:SynclineSource)
                  AND NOT (c)<-[:MENTIONS]-(:SynclineSource)
                DETACH DELETE c
            """, workspace=workspace_id, product=product_id)
            session.run("""
                MATCH (d:SynclineSource {workspaceId:$workspace, productId:$product})-[r:MENTIONS]->(:SynclineConcept)
                DELETE r
            """, workspace=workspace_id, product=product_id)
            session.run("""
                MATCH (d:SynclineSource {workspaceId:$workspace, productId:$product})
                WHERE d.kind IN ['doc_page', 'doc_block']
                UNWIND d.terms AS term
                MATCH (c:SynclineConcept {workspaceId:$workspace, productId:$product, nameLower:term})
                MERGE (d)-[:MENTIONS]->(c)
            """, workspace=workspace_id, product=product_id)

    def close(self) -> None:
        if self._driver is not None:
            self._driver.close()
            self._driver = None
            self._schema_ready = False
