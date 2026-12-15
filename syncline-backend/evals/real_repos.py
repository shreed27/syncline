"""Accuracy on real projects: audit public repos at fixed commits, label every flag by hand, score the labels.

    .venv/bin/python -m evals.real_repos run                  # all repos; stops at a plan limit and carries on next time
    .venv/bin/python -m evals.real_repos run --only httpx --pages 5
    .venv/bin/python -m evals.real_repos score                # exit 1 below 95% right, once enough flags are labelled

Flags go to evals/real/flags.jsonl. Read the page and the code at the pinned commit, then set "label" to "right" (the docs
are wrong and the fix is right), "fix" (the docs are wrong but the fix isn't) or "wrong" (the docs were fine), and say why in
"note". Labels are kept when the audit is run again. Nothing is ever sent to these projects.
"""
import argparse
import json
import subprocess
import sys
from pathlib import Path

from app import ai
from app.analyze import StaticDocs
from app.audit import Auditor
from app.codeindex import TEST_PATH, CodeIndex, Snapshot
from app.drift import MAX_PAGE_CHARS, NOT_DOCS

from .run import HERE, _cached_call

REPOS = [  # name, commit, docs folders ("" = anywhere)
    ("openai/openai-agents-python", "bad1b666776cb63989639ea02151fdad612818fb", "docs"),
    ("modelcontextprotocol/python-sdk", "51a5962b1e246802a2cca54e8fdf81799c2a30fb", "docs"),
    ("modelcontextprotocol/typescript-sdk", "afbf9de8303246c7af7a60fa5baa5c85fe6e20db", "docs"),
    ("encode/httpx", "e347fb5e93b91f7cf63a575f595f33db8d90fe20", "docs"),
    ("fastify/fastify", "7cd35164c1fc71eac0f42178a6ef017dde8383f7", "docs"),
    ("openclaw/openclaw", "8c075d23f13e364c88ab0a9a79ef8caca4f4a689", "docs"),
]
TRANSLATED = ("/ja/", "/ko/", "/zh/", "/fr/", "/de/", "/es/", "/zh-CN/")
OUT, MEMORY, CLONES = HERE / "real" / "flags.jsonl", HERE / ".cache" / "real", HERE / ".cache" / "repos"
TARGET, ENOUGH = 0.95, 100


def checkout(name: str, sha: str) -> Path:
    d = CLONES / name.replace("/", "__")
    if not (d / ".git").exists():
        d.mkdir(parents=True, exist_ok=True)
        git = lambda *a: subprocess.run(["git", "-C", str(d), *a], check=True, capture_output=True)  # noqa: E731
        git("init", "-q")
        git("fetch", "-q", "--depth", "1", f"https://github.com/{name}", sha)
        git("-c", "core.hooksPath=/dev/null", "checkout", "-q", "FETCH_HEAD")
    return d


def load() -> list[dict]:
    return [json.loads(ln) for ln in OUT.read_text().splitlines() if ln.strip()] if OUT.exists() else []


def save(rows: list[dict]) -> None:
    OUT.parent.mkdir(exist_ok=True)
    OUT.write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows))


def run(only: str, pages: int) -> None:
    from dotenv import dotenv_values
    import os
    key = os.environ.get("ANTHROPIC_API_KEY") or dotenv_values(HERE.parent / ".env").get("ANTHROPIC_API_KEY")
    ai._call = _cached_call
    MEMORY.mkdir(parents=True, exist_ok=True)
    for name, sha, folder in REPOS:
        if only and only not in name:
            continue
        snap = Snapshot(name, checkout(name, sha))
        docs = StaticDocs({p: t[:MAX_PAGE_CHARS] for p, t in snap.docs.items() if p.startswith(folder + "/") and not NOT_DOCS.search(p)
                           and not TEST_PATH.search(p) and not any(x in p for x in TRANSLATED)})
        mem = MEMORY / f"{name.replace('/', '__')}-{ai.MODEL.split('/')[-1]}.json"
        checked = json.loads(mem.read_text()) if mem.exists() else {}
        rows = load()
        have = {(r["repo"], r["page"], r["before"]) for r in rows}
        with ai.using_key(key):
            a = Auditor(repo=name, docs=docs, index=CodeIndex([snap]), checked=checked, on_progress=lambda: mem.write_text(json.dumps(checked)))
            stopped = None
            try:
                for f in a.run(pages):
                    if (name, f["docsPath"], f["before"]) in have:
                        continue
                    rows.append({"repo": name, "sha": sha, "model": ai.MODEL, "page": f["docsPath"], "source": f["source"], "confidence": f["confidence"],
                                 "title": f["title"], "before": f["before"], "after": f["after"], "codeFile": f["codeFile"], "codeQuote": f["codeQuote"],
                                 "reason": f["reason"], "label": "", "note": ""})
                    save(rows)
                    print(f"  {f['docsPath']}: {f['title']}", flush=True)
            except ai.AiError as e:
                stopped = e
        print(f"{name}: {a.stats}" + (f"\n  STOPPED: {stopped}" if stopped else ""), flush=True)
        if isinstance(stopped, ai.AiLimit):
            break


def score() -> int:
    rows = load()
    done = [r for r in rows if r["label"]]
    print(f"{len(rows)} flags, {len(done)} labelled (aim for {ENOUGH})")
    for by in ("repo", "model", "source", "confidence"):
        for v in sorted({r[by] for r in done}):
            some = [r for r in done if r[by] == v]
            print(f"  {by}={v}: {sum(r['label'] == 'right' for r in some)}/{len(some)} right, {sum(r['label'] == 'fix' for r in some)} right but a bad fix")
    if not done:
        return 0
    right = sum(r["label"] == "right" for r in done) / len(done)
    print(f"Right: {right:.0%}" + ("" if len(done) >= ENOUGH else f". Too few labels to claim {TARGET:.0%}."))
    return int(len(done) >= ENOUGH and right < TARGET)


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("what", choices=["run", "score"])
    p.add_argument("--only", default="")
    p.add_argument("--pages", type=int, default=10, help="pages per repo to compare line by line")
    args = p.parse_args()
    sys.exit(score() if args.what == "score" else run(args.only, args.pages))
