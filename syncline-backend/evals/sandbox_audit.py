"""Full audits of public projects, run by the app itself, in throwaway workspaces.

    .venv/bin/python -m evals.sandbox_audit encode/httpx fastify/fastify      # default: the projects below
    .venv/bin/python -m evals.sandbox_audit --ai claude-cli --model opus …    # the AI through the Claude command line

Each project gets its own workspace (marked test) with the project as both code and docs. The real check runs:
download, index, every check, proof and review, flags saved by drift.run_check. Nothing is written to GitHub: fix PRs are
off, and the app only reads public repos. The flags are added to evals/real/flags.jsonl for hand labelling (labels already
there are kept), and the workspace is deleted. `--ai claude-cli` sends the AI calls through `claude -p` with no tools, on
this machine's Claude sign-in, instead of a stored key; everything else is unchanged.
"""
import argparse
import json
import os
import subprocess
import sys
import tempfile
import uuid

from app import ai, drift
from app.core import save_secrets, ws_ref
from app.firebase import db
from app.github import Gh

from .real_repos import load, save

PROJECTS = ["encode/httpx", "fastify/fastify", "modelcontextprotocol/python-sdk", "modelcontextprotocol/typescript-sdk", "openai/openai-agents-python"]
INSTALLATION = int(os.environ.get("SYNCLINE_TEST_INSTALLATION", "191016702"))
UID = "sandbox-audit"
LIMIT = ("usage limit", "rate limit", "limit reached", "out of extra usage", "credit balance")


def claude_cli(model: str):
    """An _call_anthropic stand-in: one `claude -p` run per request, no tools, no project files, no saved session."""
    work = tempfile.mkdtemp(prefix="syncline-cli-")
    env = {k: v for k, v in os.environ.items() if not k.startswith(("CLAUDECODE", "CLAUDE_CODE_ENTRYPOINT", "ANTHROPIC_"))}

    def call(system: str, content: str, schema: dict | None, max_tokens: int, effort: str) -> str:
        cmd = ["claude", "-p", "--model", model, "--tools", "", "--output-format", "json", "--no-session-persistence",
               "--setting-sources", "", "--strict-mcp-config", "--disable-slash-commands", "--system-prompt", ai._with_schema(system, schema)]
        try:
            r = subprocess.run(cmd, input=content, capture_output=True, text=True, timeout=900, cwd=work, env=env)
        except subprocess.TimeoutExpired:
            raise ai.AiError("The Claude command line took too long.")
        try:
            out = json.loads(r.stdout)
        except ValueError:
            out = {"is_error": True, "result": (r.stderr or r.stdout)[-400:]}
        text = str(out.get("result") or "")
        if out.get("is_error") or r.returncode:
            if any(x in text.lower() for x in LIMIT):
                raise ai.AiLimit(f"Claude plan limit: {text[:200]}")
            if ai.TOO_BIG.search(text):
                raise ai.AiTooBig(text[:200])
            raise ai.AiError(f"Claude command line failed: {text[:200]}")
        return ai._json_only(text) if schema else text
    return call


def workspace(gh: Gh, name: str) -> tuple[str, dict]:
    info = gh.get(f"/repos/{name}")
    tree = gh.get(f"/repos/{name}/git/trees/{info['default_branch']}", recursive=1) or {}
    folder = next((f for f in drift.DOCS_FOLDERS if any(t["path"].startswith(f + "/") and t["path"].endswith(drift.DOC_EXT) for t in tree.get("tree", []))), "")
    ws_id = f"test-sandbox-{uuid.uuid4().hex[:10]}"
    ref = ws_ref(ws_id)
    ref.set({"name": f"Sandbox: {name}", "ownerUid": UID, "members": {UID: "owner"}, "plan": "business", "planStatus": "active", "test": True,
             "githubInstallationId": INSTALLATION, "githubAccount": name.split("/")[0],
             "docsSites": [{"id": "site", "repo": name, "branch": info["default_branch"], "path": folder, "baseUrl": ""}],
             "settings": {"checkHour": 99, "timeZone": "UTC", "digestEmails": [], "slackConnected": False, "ticketsAuto": False, "autoPr": False},
             "createdAt": 0})
    ref.collection("repos").document(str(info["id"])).set({"fullName": name, "defaultBranch": info["default_branch"], "enabled": True, "docsSiteId": "site", "openFlags": 0})
    return ws_id, info


def delete(ref) -> None:
    for col in ref.collections():
        for d in col.stream():
            delete(d.reference)
    ref.delete()


def main() -> int:
    p = argparse.ArgumentParser()
    p.add_argument("projects", nargs="*", default=PROJECTS)
    p.add_argument("--ai", choices=["stored", "claude-cli"], default="claude-cli")
    p.add_argument("--model", default="opus")
    p.add_argument("--pages", default="12", help="AUDIT_PAGES for these runs")
    p.add_argument("--keep", action="store_true", help="keep the workspaces, to look at them in the dashboard")
    args = p.parse_args()
    drift.AUDIT_PAGES = int(args.pages)
    label = f"claude-cli:{args.model}" if args.ai == "claude-cli" else ai.MODEL
    if args.ai == "claude-cli":
        ai._call_anthropic = claude_cli(args.model)
    stopped = 0
    with Gh(INSTALLATION) as gh:
        for name in args.projects:
            ws_id, info = workspace(gh, name)
            ref = ws_ref(ws_id)
            try:
                save_secrets(ws_id, {"ai": {"provider": "anthropic", "label": "Claude", "model": label, "format": "anthropic", "baseUrl": None, "key": "local"}})
                drift.run_check(ws_id, "audit")
                run = next(iter(ref.collection("runs").stream())).to_dict()
                repo = ref.collection("repos").document(str(info["id"])).get().to_dict()
                flags = [f.to_dict() for f in ref.collection("flags").stream()]
                rows = load()
                have = {(r["repo"], r["page"], r["before"]) for r in rows}
                for f in flags:
                    if (name, f["docsPath"], f["before"]) not in have:
                        rows.append({"repo": name, "sha": f.get("commitUrl", "").rsplit("/", 1)[-1], "model": label, "page": f["docsPath"], "source": f.get("source"),
                                     "confidence": f.get("confidence"), "title": f["title"], "before": f["before"], "after": f["after"], "codeFile": f.get("codeFile", ""),
                                     "codeQuote": f.get("codeQuote", ""), "reason": f["reason"], "label": "", "note": "", "via": "app"})
                save(rows)
                print(f"{name}: {len(flags)} flags · {json.dumps(repo.get('lastAudit'))}" + (f"\n  error: {run['error']}" if run.get("error") else ""), flush=True)
                if "plan limit" in (run.get("error") or ""):
                    stopped = 2
                    break
            finally:
                if not args.keep:
                    delete(ref)
    return stopped


if __name__ == "__main__":
    sys.exit(main())
