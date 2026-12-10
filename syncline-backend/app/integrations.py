"""Slack, Linear, Jira and email."""
import html
import re

import httpx
from fastapi import HTTPException

from .settings import APP_URL, env

RESEND_API_KEY = env("RESEND_API_KEY")
EMAIL_FROM = env("EMAIL_FROM", "Syncline <digest@syncline.dev>")


# ---------- Slack ----------

def check_slack_url(url: str) -> None:
    if not re.fullmatch(r"https://hooks\.slack\.com/services/[A-Za-z0-9/_-]+", url or ""):
        raise HTTPException(400, "That doesn't look like a Slack incoming webhook URL (https://hooks.slack.com/services/…).")


def slack_post(url: str, text: str) -> None:
    r = httpx.post(url, json={"text": text, "unfurl_links": False}, timeout=15)
    if r.status_code >= 400:
        raise HTTPException(400, "Slack didn't accept the message. Check the webhook URL.")


def flag_line_slack(f: dict) -> str:
    page = f"<{f['docsUrl']}|{f['docsPath']}>" if f.get("docsUrl") else f"`{f['docsPath']}`"
    owner = f.get("owner") or {}
    who = f" · <@{owner['slackId']}>" if owner.get("slackId") else (f" · {owner['name']}" if owner.get("name") else "")
    return f"• *{f['severity']}* {f['title']} — {page}{who}"


def slack_digest(url: str, workspace_name: str, flags: list[dict]) -> None:
    n = len(flags)
    lines = [f"*{n} docs {'page needs' if n == 1 else 'pages need'} a fix* in {workspace_name}"]
    lines += [flag_line_slack(f) for f in flags[:15]]
    if n > 15:
        lines.append(f"…and {n - 15} more")
    lines.append(f"<{APP_URL}/#/flags|Review and open fix PRs>")
    slack_post(url, "\n".join(lines))


# ---------- Email ----------

def email_enabled() -> bool:
    return bool(RESEND_API_KEY)


def send_email(to: list[str], subject: str, body_html: str) -> None:
    if not RESEND_API_KEY or not to:
        return
    r = httpx.post("https://api.resend.com/emails", headers={"Authorization": f"Bearer {RESEND_API_KEY}"},
                   json={"from": EMAIL_FROM, "to": to, "subject": subject, "html": body_html}, timeout=20)
    if r.status_code >= 400:
        print("email failed", r.status_code, r.text[:300])


def email_digest(to: list[str], workspace_name: str, flags: list[dict]) -> None:
    n = len(flags)
    rows = "".join(
        f"<li><b>{html.escape(f['severity'])}</b> {html.escape(f['title'])}<br><small>{html.escape(f['docsPath'])}</small></li>" for f in flags[:25]
    )
    send_email(to, f"{n} docs {'page needs' if n == 1 else 'pages need'} a fix · {workspace_name}",
               f"<p>Syncline found {n} {'statement' if n == 1 else 'statements'} in your docs that your latest code changes made wrong.</p><ul>{rows}</ul>"
               f'<p><a href="{APP_URL}/#/flags">Review them and open fix PRs</a></p>')


# ---------- Linear ----------

def _linear(api_key: str, query: str, variables: dict) -> dict:
    r = httpx.post("https://api.linear.app/graphql", headers={"Authorization": api_key, "Content-Type": "application/json"},
                   json={"query": query, "variables": variables}, timeout=20)
    data = r.json() if r.content else {}
    if r.status_code >= 400 or data.get("errors"):
        raise HTTPException(400, "Linear didn't accept that. Check the API key and team ID.")
    return data["data"]


def check_linear(api_key: str, team_id: str) -> None:
    data = _linear(api_key, "query($id: String!) { team(id: $id) { id } }", {"id": team_id})
    if not data.get("team"):
        raise HTTPException(400, "Linear couldn't find that team. Use the team's ID, not its name.")


def linear_issue(cfg: dict, title: str, description: str) -> str:
    data = _linear(cfg["apiKey"], """mutation($input: IssueCreateInput!) { issueCreate(input: $input) { success issue { url } } }""",
                   {"input": {"teamId": cfg["teamId"], "title": title, "description": description}})
    return data["issueCreate"]["issue"]["url"]


# ---------- Jira ----------

def _jira_site(site: str) -> str:
    site = re.sub(r"^https?://", "", site.strip()).strip("/")
    if not re.fullmatch(r"[A-Za-z0-9.-]+\.atlassian\.net", site):
        raise HTTPException(400, "Use your Jira Cloud address, like company.atlassian.net.")
    return site


def check_jira(cfg: dict) -> dict:
    site = _jira_site(cfg["site"])
    r = httpx.get(f"https://{site}/rest/api/3/project/{cfg['projectKey']}", auth=(cfg["email"], cfg["apiToken"]), timeout=20)
    if r.status_code in (401, 403):
        raise HTTPException(400, "Jira didn't accept that email and API token.")
    if r.status_code == 404:
        raise HTTPException(400, f"Jira couldn't find project {cfg['projectKey']}.")
    r.raise_for_status()
    return {**cfg, "site": site}


def jira_issue(cfg: dict, title: str, description: str) -> str:
    body = {"fields": {
        "project": {"key": cfg["projectKey"]},
        "summary": title[:250],
        "issuetype": {"name": "Task"},
        "description": {"type": "doc", "version": 1, "content": [
            {"type": "paragraph", "content": [{"type": "text", "text": line}]} for line in description.split("\n") if line.strip()
        ]},
    }}
    r = httpx.post(f"https://{cfg['site']}/rest/api/3/issue", auth=(cfg["email"], cfg["apiToken"]), json=body, timeout=20)
    if r.status_code >= 400:
        print("jira error", r.status_code, r.text[:300])
        raise HTTPException(400, "Jira didn't create the ticket. Check the project allows the Task issue type.")
    return f"https://{cfg['site']}/browse/{r.json()['key']}"


def ticket_text(f: dict) -> tuple[str, str]:
    desc = (f"{f['reason']}\n\nPage: {f.get('docsUrl') or f['docsPath']}\nNow says: {f['before']}\nShould say: {f['after']}\n"
            f"Code change: {f.get('commitUrl') or f['repo']}\nReview in Syncline: {APP_URL}/#/flags")
    return f"Docs: {f['title']}", desc
