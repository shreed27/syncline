"""The drift check: read what changed in each product repo (or, in an audit, the code as it is), find doc statements
and examples that are now wrong or features with no docs, and record flags with the proof from both sides."""
import base64
import fnmatch
import hashlib
import json
import posixpath
import re
import statistics
import tempfile
import threading
import time
import traceback
import zlib
from datetime import datetime, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

from fastapi import HTTPException

from . import ai
from . import agenttest, facts, integrations, jobs, knowledge, webdocs
from .analyze import analyze
from .audit import Auditor
from .codeindex import CodeIndex, Snapshot
from .core import get_secrets, has, now_ms, plan_limits, recompute_health, ws_ref
from .firebase import db
from .github import Gh
from .settings import env

DOC_EXT = (".md", ".mdx", ".markdown", ".rst")
SKIP_FILE = re.compile(r"(^|/)(node_modules|vendor|dist|build|\.next|coverage)/|(\.lock|lock\.json|lock\.yaml|\.min\.js|\.map|\.svg|\.png|\.jpe?g|\.gif|\.ico|\.woff2?|\.snap)$|(^|/)(package-lock\.json|yarn\.lock|pnpm-lock\.yaml|poetry\.lock|Cargo\.lock|go\.sum)$")
# Markdown that isn't documentation of how the product works.
NOT_DOCS = re.compile(r"(^|/)(changelog|changes|history|license|licence|code_of_conduct|contributing|security|authors|notice)[^/]*$|(^|/)\.github/", re.I)
DOCS_FOLDERS = ("docs", "doc", "documentation", "website/docs", "content/docs", "pages/docs", "src/content/docs")
SOURCE_EXT = (".py", ".ts", ".tsx", ".js", ".jsx", ".mjs", ".go", ".rs", ".java", ".kt", ".rb", ".php", ".cs", ".swift", ".c", ".h", ".cpp",
              ".scala", ".ex", ".sol", ".yaml", ".yml", ".toml", ".proto", ".graphql")
TEST_FILE = re.compile(r"(^|/)(tests?|__tests__|spec|e2e|fixtures?|examples?|\.github|scripts)/|(_test|\.test|\.spec|_spec)\.[a-z]+$", re.I)

MAX_DIFF_CHARS = 400_000  # roughly 100k tokens
MAX_PAGE_CHARS = 120_000
AUDIT_PAGES = int(env("AUDIT_PAGES", "300") or 300)  # most pages per repo the AI compares in one audit: the rest go first in the next one
AUDIT_SAVE_SECONDS = 20  # how often a running audit notes which pages are done, so a restart loses little
AGENT_TESTS_PER_PR = 5  # each is three short AI calls
LINK_SCAN_PAGES = 80  # pages searched for the same wrong text elsewhere
FIRST_CHECK_COMMITS = 30
MAX_GRAPH_DOC_PAGES = 5000
MAX_GRAPH_DOC_BYTES = 80_000_000


def doc_pages(tree: list[dict], prefix: str) -> list[str]:
    """Documentation pages in a repo tree: under `prefix` (or anywhere when empty), skipping vendored and non-docs files."""
    prefix = prefix.strip("/")
    return [t["path"] for t in tree
            if t["type"] == "blob" and t["path"].lower().endswith(DOC_EXT)
            and (not prefix or t["path"].startswith(prefix + "/"))
            and not SKIP_FILE.search(t["path"]) and not NOT_DOCS.search(t["path"])]


def source_files(tree: list[dict]) -> list[str]:
    return [t["path"] for t in tree if t["type"] == "blob" and t["path"].lower().endswith(SOURCE_EXT)
            and not SKIP_FILE.search(t["path"]) and not TEST_FILE.search(t["path"])]


def ignored(path: str, patterns: list[str] | None) -> bool:
    """True when `path` matches one of the workspace's ignore patterns (globs like docs/internal/** or *.generated.ts)."""
    for pat in patterns or []:
        pat = pat.strip().lstrip("/")
        if not pat:
            continue
        if pat.endswith("/"):
            pat += "**"
        if fnmatch.fnmatch(path, pat) or fnmatch.fnmatch(path, pat.replace("**/", "")) or (pat.endswith("/**") and path.startswith(pat[:-2])):
            return True
    return False


def suggest_docs_folder(tree: list[dict]) -> str:
    """The usual docs folder when the repo has one with pages in it, else the whole repo."""
    for folder in DOCS_FOLDERS:
        if doc_pages(tree, folder):
            return folder
    return ""


def _write_docs_knowledge(graph: knowledge.KnowledgeGraph, gh: Gh, ws_id: str, product_id: str,
                          product: dict | None, docs: "Docs") -> list[str]:
    """Write one complete, country-scoped docs-site snapshot; retain old scopes if any read is incomplete."""
    site = docs.site
    surfaces = [s for s in (product or {}).get("docSurfaces", []) if s.get("docsSiteId") == site.get("id")]
    if product and not surfaces:
        raise ValueError(f"Product {product_id} has no configured docs surface for {site.get('id')}")
    if not surfaces:
        surfaces = [{"country": "shared", "contentScope": "all", "pathPrefix": ""}]

    active: list[dict[str, str]] = []
    coverage: list[str] = []
    if site.get("repo"):
        repo_name = site["repo"]
        repo_info = gh.get(f"/repos/{repo_name}")
        if not repo_info:
            raise ValueError(f"Cannot read docs repository {repo_name}")
        branch = site.get("branch") or repo_info.get("default_branch")
        head = gh.get(f"/repos/{repo_name}/commits/{branch}")
        if not head:
            raise ValueError(f"Cannot read docs branch {branch} in {repo_name}")
        snap = _snapshot(gh, repo_name, head["sha"])
        if not snap:
            raise ValueError(f"Cannot download docs snapshot for {repo_name}")
        try:
            if not snap.complete:
                raise ValueError(f"Docs snapshot for {repo_name} was incomplete; previous graph snapshot was retained")
            for surface in surfaces:
                prefix, scope, excluded, includes = knowledge.site_scope(surface, site, surfaces)
                country = str(surface.get("country") or "shared")
                manifest = knowledge.SourceManifest(ws_id, product_id, repo_name, head["sha"], "vendor_docs",
                                                    country=country, complete=True, scope=scope,
                                                    scope_group=str(site.get("id") or repo_name),
                                                    content_scope=str(surface.get("contentScope") or "all"))
                result = graph.write_snapshot(manifest, knowledge.records_from_snapshot(
                    snap, manifest, path_prefix=prefix, exclude_prefixes=excluded, include_prefixes=includes))
                if result.get("status") != "written":
                    raise ValueError(f"Docs scope {country} was not applied to the graph ({result.get('status')})")
                coverage.extend(result.get("coverageIssues", []))
                active.append({"country": country, "scope": scope})
        finally:
            snap.close()
        graph.prune_scopes(ws_id, product_id, repo_name, "vendor_docs", str(site.get("id") or repo_name), active)
        return sorted(set(coverage))

    page_paths = docs.pages()
    if docs.pages_truncated:
        raise ValueError("Published docs discovery hit a page or sitemap limit; previous graph snapshot was retained")
    if len(page_paths) > MAX_GRAPH_DOC_PAGES:
        raise ValueError(f"Published docs site has {len(page_paths)} pages; graph ingestion limit is {MAX_GRAPH_DOC_PAGES}")
    texts: dict[str, str] = {}
    text_bytes = 0
    for page in page_paths:
        text = docs.text(page)
        if text is None:
            raise ValueError(f"Published docs page {page} could not be read; previous graph snapshot was retained")
        text_bytes += len(text.encode("utf-8"))
        if text_bytes > MAX_GRAPH_DOC_BYTES:
            raise ValueError(f"Published docs site exceeds the {MAX_GRAPH_DOC_BYTES // 1_000_000} MB graph-ingestion limit; previous graph snapshot was retained")
        texts[page] = text
    if not texts:
        raise ValueError("Published docs site returned no readable pages")
    fingerprint = hashlib.sha256("\0".join(
        f"{path}:{hashlib.sha256(text.encode('utf-8')).hexdigest()}" for path, text in sorted(texts.items())
    ).encode()).hexdigest()
    repo_name = str(site.get("baseUrl") or docs.label)
    for surface in surfaces:
        prefix, scope, excluded, includes = knowledge.site_scope(surface, {**site, "path": ""}, surfaces)
        scoped = {path: text for path, text in texts.items()
                  if (not prefix or path.startswith(prefix.rstrip("/") + "/"))
                  and not any(path.startswith(x.rstrip("/") + "/") for x in excluded)
                  and (not includes or any(path == x or path.startswith(x.rstrip("/") + "/") for x in includes))}
        if not scoped:
            raise ValueError(f"Published docs scope {surface.get('country', 'shared')} has no pages")
        country = str(surface.get("country") or "shared")
        manifest = knowledge.SourceManifest(ws_id, product_id, repo_name, fingerprint, "vendor_docs",
                                            country=country, scope=scope, scope_group=str(site.get("id") or repo_name),
                                            content_scope=str(surface.get("contentScope") or "all"))
        result = graph.write_snapshot(manifest, knowledge.records_from_pages(scoped, manifest))
        if result.get("status") != "written":
            raise ValueError(f"Published docs scope {country} was not applied to the graph")
        coverage.extend(result.get("coverageIssues", []))
        active.append({"country": country, "scope": scope})
    graph.prune_scopes(ws_id, product_id, repo_name, "vendor_docs", str(site.get("id") or repo_name), active)
    return sorted(set(coverage))


# ---------- Docs sources: a folder in a repo, or a published site ----------

class Docs:
    """The pages of one docs site, from its GitHub repo or its public URL. Page texts are cached for the run."""

    def __init__(self, gh: Gh, site: dict, ignore: list[str] | None = None):
        self.gh, self.site, self.ignore = gh, site, ignore or []
        self.is_url = not site.get("repo")
        self._pages: list[str] | None = None
        self.pages_truncated = False
        self._text: dict[str, str | None] = {}
        self.scan_limit: int | None = LINK_SCAN_PAGES  # pages the rules may read; None once all are loaded

    def use(self, texts: dict[str, str]) -> None:
        """Page texts already in hand, so they aren't fetched one by one."""
        self._text.update({p: t[:MAX_PAGE_CHARS] for p, t in texts.items()})
        self.scan_limit = None

    def load_all(self) -> None:
        """Read a large docs repo in one download, so every page is checked and not just the first 80."""
        pages = self.pages()
        if self.is_url or self.scan_limit is None or len(pages) <= LINK_SCAN_PAGES:
            return
        snap = _snapshot(self.gh, self.site["repo"], self.site["branch"])
        if snap:
            try:
                self.use({p: snap.docs[p] for p in pages if p in snap.docs})
            finally:
                snap.close()

    @property
    def can_pr(self) -> bool:
        return not self.is_url

    @property
    def label(self) -> str:
        return self.site.get("baseUrl", "") if self.is_url else f"{self.site['repo']}/{self.site.get('path') or ''}".rstrip("/")

    def pages(self) -> list[str]:
        if self._pages is None:
            if self.is_url:
                discovered = webdocs.list_pages(self.site["baseUrl"])
                self.pages_truncated = discovered.truncated
                self._pages = [webdocs.page_id(u, self.site["baseUrl"]) for u in discovered]
            else:
                tree = self.gh.get(f"/repos/{self.site['repo']}/git/trees/{self.site['branch']}", recursive=1) or {}
                self._pages = doc_pages(tree.get("tree", []), self.site.get("path", ""))
            self._pages = [p for p in self._pages if not ignored(p, self.ignore)]
        return self._pages

    def text(self, page: str) -> str | None:
        if page not in self._text:
            try:
                t = webdocs.page_text(webdocs.page_url(self.site, page)) if self.is_url else self.gh.raw_file(self.site["repo"], page, self.site["branch"])
            except HTTPException:
                t = None
            self._text[page] = t[:MAX_PAGE_CHARS] if t else None
        return self._text[page]

    def public_url(self, page: str) -> str | None:
        return webdocs.page_url(self.site, page) if self.is_url else _docs_url(self.site, page)

    def source_url(self, page: str, line: int | None) -> str:
        if self.is_url:
            return webdocs.page_url(self.site, page)
        return f"https://github.com/{self.site['repo']}/blob/{self.site['branch']}/{page}" + (f"#L{line}" if line else "")


def _docs_url(site: dict, path: str) -> str | None:
    base = (site.get("baseUrl") or "").rstrip("/")
    if not base:
        return None
    rel = path[len(site.get("path", "").strip("/")):].lstrip("/") if site.get("path") else path
    rel = re.sub(r"(/?index)?\.(mdx?|markdown|rst)$", "", rel)
    return f"{base}/{rel}" if rel else base


# ---------- Background runs ----------

def queue_check(ws_id: str, trigger: str, repo_ids: list[str] | None = None) -> bool:
    """Start a check (trigger "audit" for a full baseline scan) in the background unless one is already running.
    A merge during a check is checked right after it."""
    return jobs.enqueue(f"check-{ws_id}", "check", {"ws": ws_id, "trigger": trigger, "repos": repo_ids},
                        again=trigger == "merge", combine=_one_check)


def _one_check(a: dict, b: dict) -> dict:
    """Two asks for a check become one: merges in several repos are all checked, and "every repo" (None) wins.
    A full audit stays a full audit."""
    repos = None if a.get("repos") is None or b.get("repos") is None else sorted(set(a["repos"]) | set(b["repos"]))
    trigger = "audit" if "audit" in (a.get("trigger"), b.get("trigger")) else a.get("trigger") or b.get("trigger")
    return {**a, "trigger": trigger, "repos": repos}


def _check_job(p: dict, attempt: int) -> None:
    if attempt > 1:
        _close_runs(p["ws"], "The server restarted during this check, so it was started again.")
    run_check(p["ws"], p["trigger"], p.get("repos"))


def _close_runs(ws_id: str, why: str) -> None:
    """Runs a dead process left open would look like they're still going."""
    for d in ws_ref(ws_id).collection("runs").order_by("startedAt", direction="DESCENDING").limit(5).stream():
        if not d.to_dict().get("finishedAt"):
            d.reference.update({"finishedAt": now_ms(), "error": why})


jobs.HANDLERS["check"] = _check_job
jobs.ON_GIVE_UP["check"] = lambda p: _close_runs(p["ws"], "This check was interrupted three times, so it was stopped. Run it again, or contact us if it keeps happening.")


def run_check(ws_id: str, trigger: str, repo_ids: list[str] | None = None) -> None:
    with ai.using_key(ai.stored_conn(get_secrets(ws_id)), ws_id):
        _run_check(ws_id, trigger, repo_ids)


# ---------- Reading code changes ----------

def _diff_text(files: list[dict], total: int, ignore: list[str] | None = None) -> tuple[str, dict[str, str]]:
    chunks, size, patches = [], 0, {}
    for f in files:
        if SKIP_FILE.search(f["filename"]) or not f.get("patch") or ignored(f["filename"], ignore):
            continue
        patches[f["filename"]] = f["patch"]
        chunk = f"--- {f['filename']} ({f['status']})\n{f['patch']}\n"
        if size + len(chunk) > MAX_DIFF_CHARS:
            chunks.append(f"[diff stops here: the rest of this change is larger than one review can hold; {total} files changed in total]\n")
            break
        chunks.append(chunk)
        size += len(chunk)
    return "".join(chunks), patches


def _diff_for(gh: Gh, repo: str, branch: str, last_sha: str | None, lookback_days: int = 14, ignore: list[str] | None = None) -> dict | None:
    """{head, diff, messages, patches, headAt} since the last check, or over the last `lookback_days` on the first check."""
    head = gh.get(f"/repos/{repo}/commits/{branch}")
    if not head:
        return None
    head_sha = head["sha"]
    head_at = _ms(head.get("commit", {}).get("committer", {}).get("date"))
    empty = {"head": head_sha, "base": last_sha, "diff": "", "messages": "", "patches": {}, "headAt": head_at}
    base = last_sha
    if not base:
        since = (datetime.now(timezone.utc) - timedelta(days=lookback_days)).isoformat()
        commits = gh.paginate(f"/repos/{repo}/commits", sha=branch, since=since, limit=200)
        if not commits:  # quiet repo: read its latest commits instead of nothing
            commits = gh.paginate(f"/repos/{repo}/commits", sha=branch, limit=FIRST_CHECK_COMMITS)[:FIRST_CHECK_COMMITS]
        if not commits:
            return empty
        # From the parent of the oldest commit read; a brand-new repo starts at its first commit.
        base = commits[-1]["parents"][0]["sha"] if commits[-1].get("parents") else commits[-1]["sha"]
    if base == head_sha:
        return empty
    cmp = gh.get(f"/repos/{repo}/compare/{base}...{head_sha}")
    if not cmp:
        return empty
    messages = "\n".join(f"- {c['commit']['message'].splitlines()[0]}" for c in cmp.get("commits", [])[-100:])
    diff, patches = _diff_text(cmp.get("files", []), len(cmp.get("files", [])), ignore)
    return {"head": head_sha, "base": base, "diff": diff, "messages": messages, "patches": patches, "headAt": head_at}


def _ms(iso: str | None) -> int | None:
    if not iso:
        return None
    try:
        return int(datetime.fromisoformat(iso.replace("Z", "+00:00")).timestamp() * 1000)
    except ValueError:
        return None


# ---------- Proof ----------

def _lines(quote: str) -> list[str]:
    return [ln.strip() for ln in quote.splitlines() if ln.strip()]


def _quote_in(quote: str, text: str) -> bool:
    ls = _lines(quote)
    return bool(ls) and all(ln in text for ln in ls)


def _line_of(text: str, snippet: str) -> int | None:
    i = text.find(snippet)
    if i < 0:
        ls = _lines(snippet)
        i = text.find(ls[0]) if ls else -1
    return text.count("\n", 0, i) + 1 if i >= 0 else None


def _patch_line(patch: str, quote: str) -> int | None:
    """Line number, in the new version of a file, of `quote` inside a diff patch."""
    want = (_lines(quote) or [""])[0]
    if not want:
        return None
    line = None
    for raw in patch.splitlines():
        m = re.match(r"@@ -\d+(?:,\d+)? \+(\d+)", raw)
        if m:
            line = int(m.group(1))
            continue
        if line is None or raw.startswith("-"):
            continue
        if want in raw[1:]:
            return line
        line += 1
    return None


def _evidence(f: dict, repo: str, sha: str, patches: dict[str, str] | None = None, code: dict[str, str] | None = None) -> dict:
    """Links to the code line that proves a flag, when the AI's quote really is in that code."""
    path, quote = (f.get("codeFile") or "").strip(), (f.get("codeQuote") or "").strip()
    if not path or not quote:
        return {}
    line = None
    if code and path in code and _quote_in(quote, code[path]):
        line = _line_of(code[path], quote)
    elif patches and path in patches and _quote_in(quote, patches[path]):
        line = _patch_line(patches[path], quote)
    else:
        return {}
    return {"codeFile": path, "codeQuote": quote[:500], "codeUrl": f"https://github.com/{repo}/blob/{sha}/{path}" + (f"#L{line}" if line else "")}


def _feedback(ref, repo_id: str) -> list[str]:
    """What the team dismissed for this repo, so the AI stops reporting the same kind of thing."""
    out = []
    for d in ref.collection("flags").where("repoId", "==", repo_id).where("status", "==", "dismissed").limit(60).stream():
        f = d.to_dict()
        why = {"not_wrong": "the docs are actually right", "intentional": "the docs differ on purpose", "internal": "it's internal, not for users"}.get(f.get("dismissReason") or "", "")
        note = f" ({f['dismissNote']})" if f.get("dismissNote") else ""
        out.append(f"{f.get('title')}" + (f" — {why}" if why else "") + note)
    return out[-40:]


def _also_on(docs: Docs, page: str, before: str) -> list[str]:
    """Other pages that repeat the same wrong text, so one fix corrects them all."""
    if len(before.strip()) < 12:
        return []
    out = []
    for p in docs.pages()[:docs.scan_limit]:
        if p != page:
            t = docs.text(p)
            if t and before in t:
                out.append(p)
    return out[:20]


# ---------- The check ----------

def _site_repos(repos: list[dict], docs: dict[str, "Docs"], site: "Docs") -> list[dict]:
    return [r for r in repos if (docs.get(r.get("docsSiteId")) or next(iter(docs.values()))) is site]


def _run_check(ws_id: str, trigger: str, repo_ids: list[str] | None = None) -> None:
    ref = ws_ref(ws_id)
    w = ref.get().to_dict() or {}
    if not w.get("githubInstallationId") or not w.get("docsSites"):
        return
    max_repos, _ = plan_limits(w)
    repos = [(r.id, r.to_dict()) for r in ref.collection("repos").where("enabled", "==", True).stream()]
    repos = sorted(repos, key=lambda x: x[1].get("fullName", ""))[: int(min(max_repos, 1000))]
    all_repos = [r[1] for r in repos]
    if repo_ids:
        repos = [r for r in repos if r[0] in repo_ids]
    sites = {s["id"]: s for s in w["docsSites"]}
    product_for_repo: dict[str, dict] = {}
    for product_doc in ref.collection("products").where("enabled", "==", True).stream():
        product = product_doc.to_dict() or {}
        for product_repo_id in product.get("repoIds", []):
            product_for_repo[str(product_repo_id)] = {**product, "id": product_doc.id}

    run_ref = ref.collection("runs").document()
    graph = knowledge.KnowledgeGraph()
    run_ref.set({"trigger": trigger, "startedAt": now_ms(), "reposChecked": 0, "flagsFound": 0,
                 "stages": {"syncline": "running", "knowledgeGraph": "disabled" if not graph.configured else "queued",
                            "docConsole": "not_configured", "previewVerification": "not_configured"}})
    ai_ready = ai.has_key()

    found: list[dict] = []
    errors: list[str] = []
    graph_errors: list[str] = []
    graph_coverage: list[str] = []
    api_diff_coverage: list[str] = []
    notices = [] if ai_ready else ["No AI key yet. Add your AI key in Settings → AI, then run the check again."]
    pages_total = 0
    s = w.get("settings") or {}
    style = s.get("styleRules", "") if has(w, "styleRules") else ""
    ignore = s.get("ignorePaths") or []
    checked = 0
    graph_docs_done: set[tuple[str, str]] = set()
    index, index_site = None, None
    try:
        with Gh(w["githubInstallationId"]) as gh:
            sync_prs(gh, ref)
            docs = {sid: Docs(gh, site, ignore) for sid, site in sites.items()}
            for d in docs.values():
                try:
                    if not d.pages():
                        errors.append(f"No docs pages found in {d.label}. Check the docs location in setup")
                except HTTPException as e:
                    errors.append(f"{d.label}: {e.detail}")
                    d._pages = []
            pages_total = sum(len(d.pages()) for d in docs.values())
            resolve_fixed(ref, docs, [r[0] for r in repos])
            api_spec = ""
            spec_setting = s.get("apiSpec") or ""
            if has(w, "apiSpecChecks") and ":" in spec_setting:
                spec_repo, spec_path = spec_setting.split(":", 1)
                info = gh.get(f"/repos/{spec_repo}")
                if info:
                    api_spec = (gh.raw_file(spec_repo, spec_path, info["default_branch"]) or "")[:MAX_PAGE_CHARS]

            # Don't report what's already open, has a PR, or the team dismissed.
            seen = {(f.get("docsPath"), f.get("before") or f"undoc:{(f.get('title') or '').lower()}")
                    for f in (d.to_dict() for d in ref.collection("flags").where("status", "in", ["open", "pr_open", "dismissed"]).stream())}
            if trigger == "audit":  # repos that share a docs site are indexed, and audited, together
                repos.sort(key=lambda r: str(r[1].get("docsSiteId")))
            for repo_id, repo in repos:
                d = docs.get(repo.get("docsSiteId")) or next(iter(docs.values()))
                has_docs = bool(d.pages())
                if not has_docs and ai_ready:
                    errors.append(f"{repo['fullName']}: no docs pages found; changes were left unchecked")
                ctx = {"ref": ref, "w": w, "repo_id": repo_id, "repo": repo, "docs": d, "seen": seen, "style": style, "api_spec": api_spec, "ignore": ignore}
                product = product_for_repo.get(repo_id)
                if product:
                    ctx["product"] = product
                try:
                    if ai_ready and has_docs and trigger != "audit":
                        got = _diff_for(gh, repo["fullName"], repo.get("defaultBranch", "main"),
                                       repo.get("lastCheckedSha"), 14, ignore)
                        ctx["diffLoaded"], ctx["diff"] = True, got
                        if got and got.get("patches"):
                            try:
                                api_result = knowledge.api_diff.compare_changed_specs(
                                    gh, repo["fullName"], got.get("base"), got["head"], list(got["patches"])
                                )
                                ctx["api_change_context"] = knowledge.api_diff.prompt_context(api_result)
                                if api_result.get("status") == "partial":
                                    api_diff_coverage.append(f"{repo['fullName']}:{api_result.get('reason', 'api_diff_partial')}")
                            except Exception as api_diff_error:
                                ctx["api_change_context"] = "Semantic API diff unavailable; review the changed specification files directly."
                                api_diff_coverage.append(f"{repo['fullName']}:api_diff_{type(api_diff_error).__name__}")
                        if graph.configured and got and got.get("patches"):
                            product_id = (product or {}).get("id") or f"repo-{repo_id}"
                            try:
                                ctx["knowledge_context"] = graph.context_for_changes(
                                    ws_id, product_id, repo["fullName"], list(got["patches"])
                                )
                            except Exception as graph_read_error:
                                traceback.print_exc()
                                graph_errors.append(f"{repo['fullName']}: knowledge graph lookup {type(graph_read_error).__name__}")
                    if not ai_ready or not has_docs:
                        new = []
                    elif trigger == "audit":
                        if index_site != d.site["id"]:
                            if index:
                                index[0].close()
                            index, index_site = _audit_index(gh, _site_repos(all_repos, docs, d)), d.site["id"]
                        ctx["index"] = index
                        new = _audit_repo(gh, ctx)
                        if ctx.get("stopped"):
                            errors.append(f"{repo['fullName']}: {ctx['stopped']} The next full audit carries on from here")
                    else:
                        new = _diff_repo(gh, ctx)
                    # Persist a deterministic, commit-pinned product snapshot inside this same Syncline
                    # check. It is an auxiliary stage of this run, not a second scan/job.
                    if graph.configured:
                        product_id = (product or {}).get("id") or f"repo-{repo_id}"
                        try:
                            current = gh.get(f"/repos/{repo['fullName']}/commits/{repo.get('defaultBranch', 'main')}")
                            if current:
                                snap = _snapshot(gh, repo["fullName"], current["sha"])
                                if snap:
                                    try:
                                        manifest = knowledge.SourceManifest(ws_id, product_id, repo["fullName"], current["sha"], "product_code", complete=snap.complete)
                                        scip_file = knowledge.scip.index_path(os.environ.get("SCIP_INDEX_ROOT"), repo["fullName"], current["sha"])
                                        code_records = knowledge.records_from_snapshot(snap, manifest)
                                        if scip_file and scip_file.is_file():
                                            try:
                                                from itertools import chain
                                                scip_records = knowledge.scip.records_from_file(scip_file, manifest)
                                                code_records = chain(code_records, scip_records)
                                            except (OSError, UnicodeError, ValueError, TypeError) as scip_error:
                                                graph_coverage.append(f"{repo['fullName']}:scip_index_{type(scip_error).__name__}")
                                        code_result = graph.write_snapshot(manifest, code_records)
                                        docs_manifest = knowledge.SourceManifest(ws_id, product_id, repo["fullName"], current["sha"], "product_docs", complete=snap.complete)
                                        docs_result = graph.write_snapshot(docs_manifest, knowledge.records_from_snapshot(snap, docs_manifest))
                                        for result in (code_result, docs_result):
                                            graph_coverage.extend(f"{repo['fullName']}:{issue}" for issue in result.get("coverageIssues", []))
                                        if code_result["status"] != "written" or docs_result["status"] != "written":
                                            graph_errors.append(f"{repo['fullName']}: incomplete repository snapshot was not applied to the graph")
                                            run_ref.update({"stages.knowledgeGraph": "partial"})
                                        else:
                                            run_ref.update({"stages.knowledgeGraph": "partial" if graph_coverage else "complete",
                                                            "knowledgeGraphUpdatedAt": now_ms()})
                                    finally:
                                        snap.close()
                                else:
                                    graph_errors.append(f"{repo['fullName']}: knowledge graph snapshot could not be downloaded")
                                    run_ref.update({"stages.knowledgeGraph": "partial"})
                            if d.site.get("repo"):
                                doc_scope = (product_id, d.site["id"])
                                if doc_scope not in graph_docs_done:
                                    graph_docs_done.add(doc_scope)
                                    graph_coverage.extend(f"{d.label}:{issue}" for issue in
                                                          _write_docs_knowledge(graph, gh, ws_id, product_id, product, d))
                            elif d.site.get("baseUrl"):
                                doc_scope = (product_id, d.site["id"])
                                if doc_scope not in graph_docs_done:
                                    graph_docs_done.add(doc_scope)
                                    graph_coverage.extend(f"{d.label}:{issue}" for issue in
                                                          _write_docs_knowledge(graph, gh, ws_id, product_id, product, d))
                        except Exception as graph_error:
                            traceback.print_exc()
                            graph_errors.append(f"{repo['fullName']}: knowledge graph {type(graph_error).__name__}")
                            run_ref.update({"stages.knowledgeGraph": "partial"})
                    if ai_ready and has_docs:
                        checked += 1
                    found += new
                except ai.AiError as e:
                    errors.append(f"{repo['fullName']}: {e}")
                except Exception as e:
                    traceback.print_exc()
                    errors.append(f"{repo['fullName']}: {type(e).__name__}")
                run_ref.update({"reposChecked": checked, "flagsFound": len(found)})
            sure = [f for f in found if f.get("confidence") == "high"]  # automatic PRs only for what every check agreed on
            if sure and s.get("autoPr") and has(w, "fixPrs"):
                try:
                    open_prs(w, ws_id, [(f["id"], f) for f in sure], gh=gh)
                except Exception:
                    traceback.print_exc()
    except Exception as e:
        traceback.print_exc()
        errors.append(str(getattr(e, "detail", "")) or type(e).__name__)
    finally:
        if index:
            index[0].close()
        graph.close()

    finish = {"finishedAt": now_ms(), "flagsFound": len(found),
              "stages.syncline": "skipped" if not ai_ready else "complete" if not errors else "partial"}
    if graph.configured:
        finish["stages.knowledgeGraph"] = "partial" if graph_errors or graph_coverage else "complete"
        if graph_coverage:
            finish["knowledgeGraphCoverage"] = sorted(set(graph_coverage))[:100]
    if api_diff_coverage:
        finish["apiDiffCoverage"] = sorted(set(api_diff_coverage))[:100]
    run_errors = errors + graph_errors + notices
    if run_errors:
        finish["error"] = "; ".join(run_errors)[:500]
    run_ref.update(finish)
    upd = {"lastRun": {"at": now_ms(), "reposChecked": checked, "flagsFound": len(found), "trigger": trigger}}
    if trigger == "audit" and not errors:
        upd["auditedAt"] = now_ms()
    ref.update(upd)
    recompute_health(ws_id, pages_total or None)
    if found:
        notify(ws_id, found)


def _save_flag(ctx: dict, f: dict, *, kind: str, sha: str, commit_at: int | None, evidence: dict) -> dict | None:
    """Validate one AI finding against the page and store it. None when it can't be proven or is a repeat."""
    d: Docs = ctx["docs"]
    repo, repo_id = ctx["repo"], ctx["repo_id"]
    page = f.get("docsPath", "")
    surface = _surface_for_page(ctx.get("product"), d.site, page)
    if ctx.get("product") and not surface:
        return None
    after = (f.get("after") or "").strip("\n")
    if kind == "undocumented":
        exists = page in d.pages()
        new_page_ok = d.can_pr and page.lower().endswith((".md", ".mdx")) and ".." not in page and (not (d.site.get("path") or "").strip("/") or page.startswith((d.site.get("path") or "").strip("/") + "/"))
        new_page_ok = new_page_ok and not ignored(page, ctx.get("ignore"))
        if not after.strip() or not (exists or new_page_ok):
            return None
        key = (page, f"undoc:{(f.get('title') or '').lower()}")
        text = d.text(page) if exists else ""
        before, line = "", (text.count("\n") + 1 if text else 1)
    else:
        text = d.text(page)
        before = f.get("before") or ""
        # Only keep what we can prove: the quoted text must be on the page, exactly.
        if not text or not before.strip() or before not in text or before == f.get("after"):
            return None
        key = (page, before)
        line = _line_of(text, before)
    if key in ctx["seen"]:
        return None
    ctx["seen"].add(key)
    w = ctx["w"]
    flag = {
        "kind": kind, "repoId": repo_id, "repo": repo["fullName"], "commitSha": sha[:7],
        "commitUrl": f"https://github.com/{repo['fullName']}/commit/{sha}",
        "docsSiteId": d.site["id"], "docsRepo": d.site.get("repo") or d.site.get("baseUrl", ""), "docsPath": page,
        "title": (f.get("title") or "")[:200], "reason": (f.get("reason") or "")[:1000], "severity": f.get("severity") or "low",
        "before": before, "after": after, "status": "open", "createdAt": now_ms(), "updatedAt": now_ms(),
        "docsSourceUrl": d.source_url(page, line), **evidence,
        # How sure Syncline is, and why: the rules agreed, the fix only uses values from the change, a second review passed.
        "confidence": f.get("confidence") or "medium", "source": f.get("source") or "ai",
        "checks": {"rule": bool(f.get("ruleConfirmed") or f.get("source") == "rule"), "grounded": f.get("grounded"),
                   "verified": f.get("verified")},
    }
    if ctx.get("product"):
        flag["productId"] = ctx["product"]["id"]
        flag["country"] = surface.get("country", "shared")
        flag["contentScope"] = surface.get("contentScope", "all")
    if f.get("reviewNote"):
        flag["reviewNote"] = f["reviewNote"]
    if commit_at:
        flag["commitAt"] = commit_at
    url = d.public_url(page)
    if url:
        flag["docsUrl"] = url
    if kind != "undocumented":
        also = _also_on(d, page, before)
        if also:
            flag["alsoOn"] = also
    if has(w, "ownerRouting") and repo.get("owner"):
        flag["owner"] = repo["owner"]
    doc = ctx["ref"].collection("flags").document()
    doc.set(flag)
    return {**flag, "id": doc.id}


def _surface_for_page(product: dict | None, site: dict, page: str) -> dict | None:
    """Resolve a page into exactly one configured country and content boundary."""
    if not product:
        return None
    surfaces = [s for s in product.get("docSurfaces", []) if s.get("docsSiteId") == site.get("id")]
    if not surfaces:
        return None
    site_path = str(site.get("path") or "").strip("/")

    def beneath(path: str, prefix: str) -> bool:
        return not prefix or path == prefix or path.startswith(prefix.rstrip("/") + "/")

    regional = [posixpath.join(site_path, str(s.get("pathPrefix") or "").strip("/"))
                for s in surfaces if s.get("country") != "shared" and s.get("pathPrefix")]
    matches = []
    for surface in surfaces:
        prefix = posixpath.join(site_path, str(surface.get("pathPrefix") or "").strip("/")) if surface.get("pathPrefix") else site_path
        if not beneath(page, prefix):
            continue
        if surface.get("country") == "shared" and not surface.get("pathPrefix") and any(beneath(page, x) for x in regional):
            continue
        content_paths = [posixpath.join(prefix, str(x).strip("/")) if prefix else str(x).strip("/")
                         for x in surface.get("contentPaths", []) if x]
        if content_paths and not any(beneath(page, x) for x in content_paths):
            continue
        matches.append(surface)
    return matches[0] if len(matches) == 1 else None


PAGE_HEADS_MAX_PAGES = 80


def _page_heads(d: "Docs") -> dict[str, str]:
    """The first few lines of each page (as one line), so the page picker knows what each page covers.
    Skipped on large sites, where reading every page would cost too many requests."""
    pages = d.pages()
    if len(pages) > PAGE_HEADS_MAX_PAGES:
        return {}
    out = {}
    for p in pages:
        t = d.text(p) or ""
        out[p] = " ".join(ln.strip() for ln in t.splitlines() if ln.strip())[:240]
    return out


def _verify_graph_doc_hints(context: str, docs: "Docs") -> str:
    """Keep only graph page/line hints that still exist in the current docs source."""
    current_pages = set(docs.pages())
    verified = []
    for line in context.splitlines():
        match = re.match(r"^(.*?; linked docs \[)(.*)(\])$", line)
        if not match:
            continue
        refs = []
        for ref in match.group(2).split(", "):
            page_match = re.match(r"^[^:]+:(.+?)(?:#L(\d+)@([0-9a-f]{64}))?$", ref)
            if not page_match:
                continue
            page, line_number, line_hash = page_match.groups()
            if page not in current_pages:
                continue
            if line_number:
                text = docs.text(page) or ""
                rows = text.splitlines()
                index = int(line_number) - 1
                if index < 0 or index >= len(rows) or hashlib.sha256(rows[index].encode("utf-8")).hexdigest() != line_hash:
                    continue
            refs.append(ref)
        verified.append(match.group(1) + ", ".join(refs) + match.group(3))
    return "\n".join(verified)[:8000]


def _diff_repo(gh: Gh, ctx: dict) -> list[dict]:
    repo, d = ctx["repo"], ctx["docs"]
    got = ctx.get("diff") if ctx.get("diffLoaded") else _diff_for(gh, repo["fullName"], repo.get("defaultBranch", "main"), repo.get("lastCheckedSha"), 14, ctx.get("ignore"))
    if not got:
        return []
    new: list[dict] = []
    if got["diff"].strip():
        try:
            d.load_all()
        except Exception:
            traceback.print_exc()  # the check still works page by page
        graph_context = _verify_graph_doc_hints(ctx.get("knowledge_context", ""), d)
        res = analyze(repo=repo["fullName"], diff=got["diff"], messages=got["messages"], docs=d, style=ctx["style"],
                      api_spec=ctx["api_spec"], knowledge_context=graph_context,
                      api_change_context=ctx.get("api_change_context", ""),
                      feedback=_feedback(ctx["ref"], ctx["repo_id"]))
        flags, missing = res["flags"], res["missing"]
        for f in flags:
            saved = _save_flag(ctx, f, kind=f.get("kind") or "statement", sha=got["head"], commit_at=got["headAt"],
                               evidence=_evidence(f, repo["fullName"], got["head"], patches=got["patches"]))
            if saved:
                new.append(saved)
        # One change is reported once: skip a "missing" item that cites the same code as a fix already on that page.
        fixed = {(f.get("docsPath"), (f.get("codeFile") or "").strip(), (f.get("codeQuote") or "").strip()) for f in flags}
        for f in missing:
            if (f.get("docsPath"), (f.get("codeFile") or "").strip(), (f.get("codeQuote") or "").strip()) in fixed and (f.get("codeQuote") or "").strip():
                continue
            saved = _save_flag(ctx, f, kind="undocumented", sha=got["head"], commit_at=got["headAt"],
                               evidence=_evidence(f, repo["fullName"], got["head"], patches=got["patches"]))
            if saved:
                new.append(saved)
    ctx["ref"].collection("repos").document(ctx["repo_id"]).update({"lastCheckedSha": got["head"], "lastCheckedAt": now_ms()})
    return new


def _snapshot(gh: Gh, repo: str, ref: str) -> Snapshot | None:
    """One repo at one commit, unpacked and indexed. None when it can't be downloaded."""
    with tempfile.TemporaryDirectory(prefix="syncline-tar-") as tmp:
        dest = Path(tmp) / "repo.tar.gz"
        return Snapshot.from_tarball(repo, dest) if gh.tarball(repo, ref, dest) else None


def _audit_index(gh: Gh, repos: list[dict]) -> tuple[CodeIndex, dict[str, str]]:
    """(index of every watched repo these docs cover, {repo: commit}). A repo that can't be read in full leaves the
    index incomplete, so nothing is called missing from the code on partial evidence."""
    snaps, shas, complete = [], {}, True
    for repo in repos:
        name = repo["fullName"]
        try:
            head = gh.get(f"/repos/{name}/commits/{repo.get('defaultBranch', 'main')}")
            if not head:
                continue  # empty repo: it has no names to miss
            snap = _snapshot(gh, name, head["sha"])
        except Exception:
            traceback.print_exc()
            snap = None
        if snap:
            snaps.append(snap)
            shas[name] = head["sha"]
        else:
            complete = False
    return CodeIndex(snaps, complete), shas


def _audit_repo(gh: Gh, ctx: dict) -> list[dict]:
    """Full audit: every docs page about this repo against its code as it is today (audit.py)."""
    repo, d = ctx["repo"], ctx["docs"]
    index, shas = ctx["index"]
    name = repo["fullName"]
    if name not in index.snaps:
        raise ai.AiError("couldn't download the code, so it wasn't audited")
    sha, snap = shas[name], index.snaps[name]
    if d.site.get("repo") == name:
        d.use({p: snap.docs[p] for p in d.pages() if p in snap.docs})
    else:
        d.load_all()
    new: list[dict] = []
    ref = ctx["ref"].collection("repos").document(ctx["repo_id"])
    memory = ctx["ref"].collection("private").document(f"audit-{ctx['repo_id']}")  # fingerprints and dates, never code or docs
    checked = _unpack((memory.get().to_dict() or {}).get("checked"))
    saved_at = time.monotonic()

    def save(force: bool = False) -> None:
        nonlocal saved_at
        if force or time.monotonic() - saved_at > AUDIT_SAVE_SECONDS:
            saved_at = time.monotonic()
            memory.set({"checked": _pack(checked), "at": now_ms()})
    auditor = Auditor(repo=name, docs=d, index=index, style=ctx["style"], api_spec=ctx["api_spec"], feedback=_feedback(ctx["ref"], ctx["repo_id"]),
                      checked=checked, on_progress=save)
    try:
        for f in auditor.run(AUDIT_PAGES):
            code = {f["codeFile"]: snap.read(f["codeFile"]) or ""} if f.get("codeFile") else {}
            saved = _save_flag(ctx, f, kind=f.get("kind") or "statement", sha=sha, commit_at=None, evidence=_evidence(f, name, sha, code=code))
            if saved:
                new.append(saved)
    except ai.AiError as e:  # keep what was proven so far, and pick up here next time
        ctx["stopped"] = str(e)
        ref.update({"lastAudit": auditor.stats})
        return new
    finally:
        pages = set(d.pages())  # forget pages that no longer exist
        for k in [k for k in checked if k.split(":", 1)[1] not in pages]:
            del checked[k]
        save(force=True)
    ref.update({"lastCheckedSha": sha, "lastCheckedAt": now_ms(), "auditedAt": now_ms(), "lastAudit": auditor.stats})
    return new


def _pack(data: dict) -> bytes:
    return zlib.compress(json.dumps(data, separators=(",", ":")).encode(), 9)


def _unpack(blob: bytes | None) -> dict:
    try:
        return json.loads(zlib.decompress(blob)) if blob else {}
    except (ValueError, zlib.error):
        return {}  # unreadable: every page is checked again


# ---------- Fix pull requests ----------

def _apply(text: str | None, flag: dict, page: str) -> str | None:
    """The page after this flag's fix, or None when the fix no longer applies."""
    if flag.get("kind") == "undocumented":
        if page != flag["docsPath"]:
            return None
        return (text.rstrip("\n") + "\n\n" if text else "") + flag["after"].strip("\n") + "\n"
    if text is None or flag["before"] not in text:
        return None
    return text.replace(flag["before"], flag["after"], 1)


def _pr_body(flags: list[tuple[str, dict]]) -> str:
    out = []
    for _id, f in flags:
        pages = [f["docsPath"]] + (f.get("alsoOn") or [])
        out.append(f"### {f['title']}\n{f['reason']}\n\n" + "**Pages:** " + ", ".join(f"`{p}`" for p in pages)
                   + (f"\n**Code:** [{f['codeFile']}]({f['codeUrl']})" if f.get("codeUrl") else "")
                   + (f"\n**Change:** {f['commitUrl']}" if f.get("commitUrl") else "")
                   + ("\n\n_New section, written from the code change._" if f.get("kind") == "undocumented"
                      else f"\n\n```diff\n- {f['before']}\n+ {f['after']}\n```"))
    return "\n\n".join(out) + "\n\n_Opened by Syncline. Review it like any other pull request._"


def open_prs(w: dict, ws_id: str, flags: list[tuple[str, dict]], gh: Gh | None = None) -> list[dict]:
    """One pull request per docs repo with every fix that still applies. Returns [{prUrl, prNumber, flagIds, skipped}]."""
    sites = {s["id"]: s for s in w.get("docsSites", [])}
    by_site: dict[str, list[tuple[str, dict]]] = {}
    for fid, f in flags:
        site = sites.get(f.get("docsSiteId"))
        if site and site.get("repo") and f.get("status", "open") == "open":
            by_site.setdefault(site["id"], []).append((fid, f))
    results = []
    own = gh is None
    gh = gh or Gh(w["githubInstallationId"])
    try:
        for sid, items in by_site.items():
            site = sites[sid]
            files: dict[str, tuple[str | None, str | None]] = {}  # path -> (text, sha)
            changed: dict[str, str] = {}
            applied, skipped = [], []
            for fid, f in items:
                ok = False
                for page in [f["docsPath"]] + (f.get("alsoOn") or []):
                    if page not in files:
                        got = gh.file_with_sha(site["repo"], page, site["branch"])
                        files[page] = got if got else (None, None)
                    cur = changed.get(page, files[page][0])
                    nxt = _apply(cur, f, page)
                    if nxt is not None:
                        changed[page] = nxt
                        ok = True
                (applied if ok else skipped).append((fid, f))
            if not applied:
                results.append({"site": sid, "flagIds": [], "skipped": [fid for fid, _ in skipped]})
                continue
            base = gh.get(f"/repos/{site['repo']}/git/ref/heads/{site['branch']}")
            if not base:
                raise HTTPException(400, f"The branch {site['branch']} doesn't exist in {site['repo']} anymore. Update the docs location in setup.")
            branch = f"syncline/fix-{applied[0][0][:8]}-{int(time.time()) % 100000}"
            gh.post(f"/repos/{site['repo']}/git/refs", {"ref": f"refs/heads/{branch}", "sha": base["object"]["sha"]})
            for page, text in changed.items():
                body = {"message": f"docs: update {page}", "content": base64.b64encode(text.encode()).decode(), "branch": branch}
                if files[page][1]:
                    body["sha"] = files[page][1]
                gh.put(f"/repos/{site['repo']}/contents/{page}", body)
            title = f"docs: {applied[0][1]['title']}" if len(applied) == 1 else f"docs: fix {len(applied)} out-of-date docs statements"
            pr = gh.post(f"/repos/{site['repo']}/pulls", {"title": title[:250], "head": branch, "base": site["branch"], "body": _pr_body(applied)})
            ref = ws_ref(ws_id)
            for fid, _f in applied:
                ref.collection("flags").document(fid).update({"status": "pr_open", "prUrl": pr["html_url"], "prNumber": pr["number"], "updatedAt": now_ms()})
            for fid, f in applied[:AGENT_TESTS_PER_PR]:
                if not f.get("agentTest") and agenttest.testable(f):
                    queue_agent_test(ws_id, fid)
            results.append({"site": sid, "prUrl": pr["html_url"], "prNumber": pr["number"], "flagIds": [fid for fid, _ in applied], "skipped": [fid for fid, _ in skipped]})
    finally:
        if own:
            gh.__exit__()
    recompute_health(ws_id)
    return results


def queue_agent_test(ws_id: str, flag_id: str) -> None:
    """Best effort: a pull request never fails because its test couldn't be queued."""
    try:
        if ai.stored_conn(get_secrets(ws_id)):
            jobs.enqueue(f"agent-{ws_id}-{flag_id}", "agent", {"ws": ws_id, "flag": flag_id})
    except Exception:
        traceback.print_exc()


def agent_test(ws_id: str, flag_id: str) -> dict:
    """Have an agent do a task from this flag's page before and after its fix, and keep the result on the flag."""
    ref = ws_ref(ws_id)
    fref = ref.collection("flags").document(flag_id)
    f, w = fref.get().to_dict(), ref.get().to_dict() or {}
    site = next((s for s in w.get("docsSites", []) if s["id"] == (f or {}).get("docsSiteId")), None)
    if not f or not site:
        raise HTTPException(404, "That flag doesn't exist anymore.")
    with Gh(w["githubInstallationId"]) as gh:
        text = Docs(gh, site).text(f.get("docsPath", ""))
    if not text:
        raise HTTPException(404, "Syncline couldn't read that docs page.")
    with ai.using_key(ai.stored_conn(get_secrets(ws_id)), ws_id):
        res = agenttest.run(f, text)
    fref.update({"agentTest": res})
    return res


def _agent_job(p: dict, _attempt: int) -> None:
    try:
        agent_test(p["ws"], p["flag"])
    except (ai.AiError, HTTPException) as e:
        print(f"agent test skipped: {getattr(e, 'detail', e)}")  # can be run again from the flag


jobs.HANDLERS["agent"] = _agent_job


def open_fix_pr(w: dict, ws_id: str, flag_id: str, flag: dict) -> dict:
    """A pull request for one flag."""
    site = next((s for s in w.get("docsSites", []) if s["id"] == flag.get("docsSiteId")), None)
    if not site:
        raise HTTPException(400, "This flag's docs site was removed. Dismiss it instead.")
    if not site.get("repo"):
        raise HTTPException(400, "These docs are a published site, not a repo Syncline can edit. Copy the fix into your docs tool instead.")
    res = open_prs(w, ws_id, [(flag_id, flag)])
    pr = next((r for r in res if r.get("prUrl")), None)
    if not pr:
        raise HTTPException(409, "That text has already changed on the page. Dismiss this flag if it's fixed.")
    return {"prUrl": pr["prUrl"], "prNumber": pr["prNumber"]}


# ---------- Flags fixed by hand ----------

def still_wrong(docs: "Docs", f: dict) -> bool | None:
    """Whether a flag's wrong text is still on its page (or a page it repeats on). None when the page can't be read."""
    if f.get("kind") == "undocumented":
        text = docs.text(f["docsPath"]) if f["docsPath"] in docs.pages() else ""
        first = next((ln.strip() for ln in (f.get("after") or "").splitlines() if ln.strip()), "")
        return not (text and first and first in text)
    before = f.get("before") or ""
    texts = [docs.text(p) for p in [f["docsPath"]] + (f.get("alsoOn") or [])]
    if texts[0] is None and f["docsPath"] in docs.pages():
        return None  # couldn't read it this time: don't guess
    return any(t and before in t for t in texts)


def _mark_fixed(snap_ref) -> None:
    snap_ref.update({"status": "merged", "fixedBy": "manual", "mergedAt": now_ms(), "updatedAt": now_ms()})


def resolve_fixed(ref, docs: dict[str, "Docs"], repo_ids: list[str] | None = None) -> int:
    """Close open flags whose wrong text is gone from the docs: someone fixed it outside Syncline."""
    n = 0
    for snap in ref.collection("flags").where("status", "==", "open").stream():
        f = snap.to_dict()
        if repo_ids is not None and f.get("repoId") not in repo_ids:
            continue
        d = docs.get(f.get("docsSiteId"))
        if not d or not d.pages():
            continue  # the site couldn't be listed this run: never read that as "fixed"
        try:
            if still_wrong(d, f) is False:
                _mark_fixed(snap.reference)
                n += 1
        except Exception:
            traceback.print_exc()
    return n


def recheck_flag(w: dict, ws_id: str, flag_id: str, flag: dict) -> dict:
    """Look at the page again now: close the flag if the wrong text is gone."""
    site = next((s for s in w.get("docsSites", []) if s["id"] == flag.get("docsSiteId")), None)
    if not site:
        raise HTTPException(400, "This flag's docs site was removed. Dismiss it instead.")
    with Gh(w["githubInstallationId"]) as gh:
        d = Docs(gh, site, (w.get("settings") or {}).get("ignorePaths"))
        wrong = still_wrong(d, flag) if d.pages() else None
    if wrong is None:
        raise HTTPException(502, "Couldn't read that page right now. Try again in a minute.")
    ref = ws_ref(ws_id).collection("flags").document(flag_id)
    if not wrong:
        _mark_fixed(ref)
        recompute_health(ws_id)
        return {"stillWrong": False, "status": "merged"}
    ref.update({"recheckedAt": now_ms()})
    return {"stillWrong": True, "status": flag.get("status")}


def sync_workspace_prs(ws_id: str) -> int:
    """Check this workspace's open fix PRs on GitHub now. Returns how many changed."""
    ref = ws_ref(ws_id)
    w = ref.get().to_dict() or {}
    if not w.get("githubInstallationId"):
        return 0
    with Gh(w["githubInstallationId"]) as gh:
        changed = sync_prs(gh, ref)
    if changed:
        recompute_health(ws_id)
    return changed


def sync_all_prs() -> int:
    """For every workspace with fix PRs waiting: catch merges and closes (hourly, and as a backup to the webhook)."""
    n = 0
    for snap in db.collection("workspaces").where("planStatus", "==", "active").stream():
        try:
            if next(iter(snap.reference.collection("flags").where("status", "==", "pr_open").limit(1).stream()), None):
                n += sync_workspace_prs(snap.id)
        except Exception:
            traceback.print_exc()
    return n


def sync_prs(gh: Gh, ref) -> int:
    """Mark fix PRs merged or closed on GitHub, for setups without the webhook. Returns how many flags changed."""
    changed = 0
    for d in ref.collection("flags").where("status", "==", "pr_open").stream():
        f = d.to_dict()
        m = re.match(r"https://github\.com/([^/]+/[^/]+)/pull/(\d+)", f.get("prUrl") or "")
        if not m:
            continue
        pr = gh.get(f"/repos/{m.group(1)}/pulls/{m.group(2)}")
        if not pr or pr.get("state") != "closed":
            continue
        if pr.get("merged_at"):
            d.reference.update({"status": "merged", "mergedAt": _ms(pr["merged_at"]) or now_ms(), "updatedAt": now_ms()})
        else:
            from google.cloud import firestore
            d.reference.update({"status": "open", "prUrl": firestore.DELETE_FIELD, "prNumber": firestore.DELETE_FIELD, "updatedAt": now_ms(),
                                "prClosedCount": firestore.Increment(1)})
        changed += 1
    return changed


# ---------- Warnings on code pull requests, before they merge ----------

COMMENT_MARK = "<!-- syncline-docs-check -->"


def queue_pr_review(ws_id: str, repo_id: str, repo_full: str, number: int) -> None:
    jobs.enqueue(f"pr-{ws_id}-{repo_id}-{number}", "pr", {"ws": ws_id, "repo": repo_id, "name": repo_full, "number": number}, again=True)


def _review_job(p: dict, _attempt: int) -> None:
    with ai.using_key(ai.stored_conn(get_secrets(p["ws"])), p["ws"]):
        try:
            review_pull_request(p["ws"], p["repo"], p["name"], p["number"])
        except ai.AiError as e:
            print(f"PR review skipped: {e}")  # the next push to the pull request tries again


jobs.HANDLERS["pr"] = _review_job


def review_pull_request(ws_id: str, repo_id: str, repo_full: str, number: int) -> dict:
    """Comment on an open code PR with the docs it would make wrong. Updates its one comment instead of adding more."""
    ref = ws_ref(ws_id)
    w = ref.get().to_dict() or {}
    if not ai.has_key():
        return {"skipped": "no AI key"}
    repo = (ref.collection("repos").document(repo_id).get().to_dict() or {})
    site = next((s for s in w.get("docsSites", []) if s["id"] == repo.get("docsSiteId")), None) or (w.get("docsSites") or [None])[0]
    if not site:
        return {"skipped": "no docs"}
    review_ref = ref.collection("prReviews").document(f"{repo_id}-{number}")
    prev = review_ref.get().to_dict() or {}
    with Gh(w["githubInstallationId"]) as gh:
        ignore = (w.get("settings") or {}).get("ignorePaths")
        d = Docs(gh, site, ignore)
        files = gh.paginate(f"/repos/{repo_full}/pulls/{number}/files", limit=300)
        diff, patches = _diff_text(files, len(files), ignore)
        commits = gh.paginate(f"/repos/{repo_full}/pulls/{number}/commits", limit=100)
        messages = "\n".join(f"- {c['commit']['message'].splitlines()[0]}" for c in commits)
        found = []
        if diff.strip() and d.pages():
            res = analyze(repo=repo_full, diff=diff, messages=messages, docs=d,
                          style=(w.get("settings") or {}).get("styleRules", "") if has(w, "styleRules") else "",
                          feedback=_feedback(ref, repo_id))
            # A warning on someone's PR must be right: leave out what the second review rejected or couldn't back.
            for f in res["flags"]:
                if f["confidence"] != "low":
                    found.append(("wrong", f))
            for f in res["missing"]:
                if f.get("after", "").strip() and f["confidence"] != "low":
                    found.append(("missing", f))
        if not found and not prev.get("commentId"):
            review_ref.set({"number": number, "repo": repo_full, "found": 0, "updatedAt": now_ms()})
            return {"found": 0}
        if found:
            lines = [COMMENT_MARK, f"### Syncline: this PR makes {len(found)} docs {'statement' if len(found) == 1 else 'statements'} out of date", ""]
            for kind, f in found[:15]:
                src = d.source_url(f["docsPath"], None)
                if kind == "wrong":
                    lines += [f"- **{f['title']}** — [`{f['docsPath']}`]({src})", f"  ```diff\n  - {f['before']}\n  + {f['after']}\n  ```"]
                else:
                    lines.append(f"- **{f['title']}** — no page covers it yet; suggested for `{f['docsPath']}`")
            lines += ["", "When this merges, Syncline flags these and can open the docs fix as a pull request."
                      + (" (Fix PRs open automatically for this workspace.)" if (w.get("settings") or {}).get("autoPr") else "")]
            body = "\n".join(lines)
        else:
            body = f"{COMMENT_MARK}\n### Syncline: docs still match\nThe latest changes in this PR don't make any docs out of date."
        if prev.get("commentId"):
            gh.patch(f"/repos/{repo_full}/issues/comments/{prev['commentId']}", {"body": body})
            cid = prev["commentId"]
        else:
            cid = gh.post(f"/repos/{repo_full}/issues/{number}/comments", {"body": body})["id"]
    review_ref.set({"number": number, "repo": repo_full, "commentId": cid, "found": len(found), "updatedAt": now_ms()})
    return {"found": len(found), "commentId": cid}


# ---------- Changelog drafts ----------

def draft_changelog(w: dict, ws_id: str, repo_full: str, branch: str, days: int = 30) -> dict:
    """Release notes for what merged since the latest GitHub release (or the last `days` days)."""
    with ai.using_key(ai.stored_conn(get_secrets(ws_id)), ws_id), Gh(w["githubInstallationId"]) as gh:
        if not ai.has_key():
            raise HTTPException(400, "Add your AI key in Settings → AI first.")
        rel = gh.get(f"/repos/{repo_full}/releases/latest")
        head = gh.get(f"/repos/{repo_full}/commits/{branch}")
        if not head:
            raise HTTPException(400, "That repo has no commits yet.")
        since_label = None
        if rel and rel.get("tag_name"):
            base, since_label = rel["tag_name"], f"since {rel['tag_name']}"
        else:
            since = (datetime.now(timezone.utc) - timedelta(days=days)).isoformat()
            commits = gh.paginate(f"/repos/{repo_full}/commits", sha=branch, since=since, limit=300)
            since_label = f"from the last {days} days"
            if not commits:  # quiet repo: the latest commits instead
                commits = gh.paginate(f"/repos/{repo_full}/commits", sha=branch, limit=FIRST_CHECK_COMMITS)[:FIRST_CHECK_COMMITS]
                since_label = "from the latest commits (nothing merged in the last 30 days)"
            if not commits:
                return {"markdown": "", "since": since_label, "commits": 0}
            base = commits[-1]["parents"][0]["sha"] if commits[-1].get("parents") else commits[-1]["sha"]
        cmp = gh.get(f"/repos/{repo_full}/compare/{base}...{head['sha']}")
        if not cmp or not cmp.get("commits"):
            return {"markdown": "", "since": since_label, "commits": 0}
        messages = "\n".join(f"- {c['commit']['message'].splitlines()[0]}" for c in cmp["commits"][-200:])
        diff, _ = _diff_text(cmp.get("files", []), len(cmp.get("files", [])))
        try:
            md = ai.changelog(repo=repo_full, diff=diff, commit_messages=messages)
        except ai.AiError as e:
            raise HTTPException(400, str(e))
    return {"markdown": md, "since": since_label, "commits": len(cmp["commits"])}


# ---------- Coverage: which code the docs mention ----------

GENERIC = {"index", "main", "utils", "util", "helpers", "helper", "types", "constants", "config", "init", "__init__", "mod", "lib", "app",
           "common", "base", "core", "setup", "test", "tests", "models", "model", "schema", "schemas", "styles", "style", "default"}


def coverage(w: dict, repo_full: str, branch: str, site: dict) -> dict:
    """Per folder: how many source files the docs name, by module name (e.g. `episode`), import path
    (`acme.adders.reverb`) or file path. A rough map of what's documented, not a guarantee."""
    with Gh(w["githubInstallationId"]) as gh:
        tree = (gh.get(f"/repos/{repo_full}/git/trees/{branch}", recursive=1) or {}).get("tree", [])
        ignore = (w.get("settings") or {}).get("ignorePaths")
        files = [f for f in source_files(tree) if not f.lower().endswith((".yaml", ".yml", ".toml")) and not ignored(f, ignore)]
        d = Docs(gh, site, ignore)
        pages = d.pages()[:LINK_SCAN_PAGES]
        corpus = "\n".join((d.text(p) or "") for p in pages).lower()
    words = set(re.findall(r"[a-z0-9_]+", corpus))
    dirs: dict[str, list[int]] = {}
    for path in files:
        parts = path.split("/")
        folder = "/".join(parts[:2]) if len(parts) > 2 else (parts[0] if len(parts) > 1 else "(root)")
        stem = re.sub(r"\.[^.]+$", "", parts[-1]).lower()
        names = {stem, stem.replace("-", "_")} - GENERIC
        module = ".".join(parts[:-1] + ([stem] if stem not in ("__init__", "index", "mod") else [])).lower()
        mentioned = (any(len(n) >= 4 and n in words for n in names)
                     or (module.count(".") >= 1 and module in corpus)
                     or path.lower() in corpus)
        tot = dirs.setdefault(folder, [0, 0])
        tot[0] += 1
        tot[1] += int(mentioned)
    rows = sorted(({"path": k, "files": v[0], "documented": v[1], "pct": round(100 * v[1] / v[0])} for k, v in dirs.items()), key=lambda r: -r["files"])
    total, doc = sum(r["files"] for r in rows), sum(r["documented"] for r in rows)
    return {"dirs": rows[:40], "files": total, "documented": doc, "pct": round(100 * doc / total) if total else 0, "pagesRead": len(pages), "computedAt": now_ms()}


# ---------- Impact ----------

def impact(ws_id: str, since_ms: int = 0) -> dict:
    """What Syncline caught, how fast fixes landed, how much of it customers accepted, and how up to date the docs are."""
    ref = ws_ref(ws_id)
    flags = [d.to_dict() for d in ref.collection("flags").where("createdAt", ">=", since_ms).stream()]
    merged = [f for f in flags if f.get("status") == "merged"]
    pr_merged = [f for f in merged if f.get("fixedBy") != "manual"]
    to_fix = [(f.get("mergedAt") or f.get("updatedAt")) - f["createdAt"] for f in merged if f.get("createdAt")]
    code_to_docs = [(f.get("mergedAt") or f.get("updatedAt")) - f["commitAt"] for f in merged if f.get("commitAt")]
    hours = lambda xs: round(statistics.median(xs) / 3_600_000, 1) if xs else None  # noqa: E731
    ratio = lambda a, b: round(a / b, 3) if b else None  # noqa: E731
    dismissed = [f for f in flags if f.get("status") == "dismissed"]
    tested = [t for f in flags if (t := f.get("agentTest") or {}).get("before")]
    closed_unmerged = sum(int(f.get("prClosedCount") or 0) for f in flags)
    high = [f for f in flags if f.get("confidence") == "high"]
    high_decided = [f for f in high if f.get("status") in ("merged", "dismissed")]
    now = now_ms()
    open_now = [d.to_dict() for d in ref.collection("flags").where("status", "in", ["open", "pr_open"]).stream()]
    stale_days = [(now - (f.get("commitAt") or f.get("createdAt") or now)) / 86_400_000 for f in open_now]
    w = ref.get().to_dict() or {}
    pages_checked = (w.get("health") or {}).get("pagesChecked") or 0
    stale_pages = {f.get("docsPath") for f in open_now} | {p for f in open_now for p in (f.get("alsoOn") or [])}
    return {
        "caught": len(flags),
        "high": sum(1 for f in flags if f.get("severity") == "high"),
        "examples": sum(1 for f in flags if f.get("kind") == "example"),
        "undocumented": sum(1 for f in flags if f.get("kind") == "undocumented"),
        "fixed": len(merged),
        "dismissed": len(dismissed),
        "medianHoursToFix": hours(to_fix),
        "medianHoursCodeToDocs": hours(code_to_docs),
        "pagesFixed": len({p for f in merged for p in [f.get("docsPath")] + (f.get("alsoOn") or [])}),
        # Accuracy as customers judge it.
        "acceptance": ratio(len(pr_merged), len(pr_merged) + closed_unmerged),  # fix PRs merged / PRs decided
        "wrongFlagRate": ratio(sum(1 for f in dismissed if f.get("dismissReason") == "not_wrong"), len(flags)),
        "dismissReasons": {r: sum(1 for f in dismissed if (f.get("dismissReason") or "other") == r)
                           for r in ("not_wrong", "intentional", "internal", "other")},
        "editedBeforeMerge": ratio(sum(1 for f in pr_merged if f.get("editedBy")), len(pr_merged)),
        "highConfidenceShare": ratio(len(high), len(flags)),
        "highConfidenceAccepted": ratio(sum(1 for f in high_decided if f.get("status") == "merged"), len(high_decided)),
        # Agent tasks done from the docs, before and after each fix.
        "agentTasks": len(tested),
        "agentBefore": ratio(sum(1 for t in tested if t["before"]["ok"]), len(tested)),
        "agentAfter": ratio(sum(1 for t in tested if t["after"]["ok"]), len(tested)),
        # How up to date the docs are right now.
        "openNow": len(open_now),
        "staleDaysTotal": round(sum(stale_days), 1),
        "oldestOpenDays": round(max(stale_days), 1) if stale_days else 0,
        "pagesChecked": pages_checked,
        "freshness": ratio(max(0, pages_checked - len(stale_pages)), pages_checked),
    }


# ---------- Digests and tickets ----------

def notify(ws_id: str, flags: list[dict]) -> None:
    w = ws_ref(ws_id).get().to_dict() or {}
    sec = get_secrets(ws_id)
    s = w.get("settings") or {}
    try:
        if has(w, "slackDigest") and sec.get("slackWebhookUrl"):
            integrations.slack_digest(sec["slackWebhookUrl"], w.get("name", "your workspace"), flags)
    except Exception:
        traceback.print_exc()
    try:
        if has(w, "emailDigest") and s.get("digestEmails"):
            integrations.email_digest(s["digestEmails"], w.get("name", "your workspace"), flags)
    except Exception:
        traceback.print_exc()
    if has(w, "tickets") and s.get("ticketsAuto") and s.get("ticketsProvider"):
        for f in flags:
            if f["severity"] in ("high", "medium"):
                try:
                    url = create_ticket(w, sec, f)
                    ws_ref(ws_id).collection("flags").document(f["id"]).update({"ticketUrl": url})
                except Exception:
                    traceback.print_exc()


def create_ticket(w: dict, sec: dict, flag: dict) -> str:
    title, desc = integrations.ticket_text(flag)
    provider = (w.get("settings") or {}).get("ticketsProvider")
    if provider == "linear" and sec.get("linear"):
        return integrations.linear_issue(sec["linear"], title, desc)
    if provider == "jira" and sec.get("jira"):
        return integrations.jira_issue(sec["jira"], title, desc)
    raise HTTPException(400, "Connect Jira or Linear in Settings.")


# ---------- Daily schedule ----------

def run_due_checks() -> int:
    """Start the daily check for every workspace whose check hour is now, in its own time zone."""
    started = 0
    for snap in db.collection("workspaces").where("planStatus", "==", "active").stream():
        w = snap.to_dict() or {}
        if not has(w, "dailyCheck") or not w.get("githubInstallationId"):
            continue
        s = w.get("settings") or {}
        try:
            hour = datetime.now(ZoneInfo(s.get("timeZone") or "UTC")).hour
        except Exception:
            hour = datetime.now(timezone.utc).hour
        last = (w.get("lastRun") or {}).get("at", 0)
        if hour == s.get("checkHour", 7) and now_ms() - last > 50 * 60 * 1000:
            started += queue_check(snap.id, "daily")
    return started


def start_scheduler() -> None:
    """Checks at the top of every hour. Run one API process with this on, or call /cron/hourly instead."""
    def loop():
        last_hour = None
        while True:
            h = datetime.now(timezone.utc).strftime("%Y%m%d%H")
            if h != last_hour:
                last_hour = h
                try:
                    run_due_checks()
                except Exception:
                    traceback.print_exc()
                try:
                    sync_all_prs()
                except Exception:
                    traceback.print_exc()
                try:
                    from .reports import run_due_reports
                    run_due_reports()
                except Exception:
                    traceback.print_exc()
            time.sleep(30)
    threading.Thread(target=loop, daemon=True, name="syncline-scheduler").start()
