"""Monthly docs health report (Business and Enterprise): what drifted, what got fixed, what's still open."""
import html
import traceback
from datetime import datetime, timezone
from zoneinfo import ZoneInfo

from . import integrations
from .core import get_secrets, has, now_ms, ws_ref
from .firebase import db
from .settings import APP_URL


def _tz(w: dict) -> ZoneInfo:
    try:
        return ZoneInfo((w.get("settings") or {}).get("timeZone") or "UTC")
    except Exception:
        return ZoneInfo("UTC")


def _month_bounds(year: int, month: int, tz: ZoneInfo) -> tuple[int, int]:
    start = datetime(year, month, 1, tzinfo=tz)
    end = datetime(year + (month == 12), month % 12 + 1, 1, tzinfo=tz)
    return int(start.timestamp() * 1000), int(end.timestamp() * 1000)


def drift_impact(ws_id: str, since_ms: int) -> dict:
    from .drift import impact  # imported here: drift imports this module for its scheduler
    return impact(ws_id, since_ms)


def build_report(ws_id: str, w: dict, year: int, month: int, until_ms: int | None = None) -> dict:
    tz = _tz(w)
    start, end = _month_bounds(year, month, tz)
    end = min(end, until_ms or end)
    ref = ws_ref(ws_id)
    # Two single-field range queries (no composite index needed), merged here.
    touched = {d.id: d.to_dict() for d in ref.collection("flags").where("updatedAt", ">=", start).stream()}
    touched.update({d.id: d.to_dict() for d in ref.collection("flags").where("createdAt", ">=", start).stream()})
    in_month = lambda t: start <= (t or 0) < end  # noqa: E731
    found = [f for f in touched.values() if in_month(f.get("createdAt"))]
    fixed = [f for f in touched.values() if f.get("status") == "merged" and in_month(f.get("updatedAt"))]
    dismissed = [f for f in touched.values() if f.get("status") == "dismissed" and in_month(f.get("updatedAt"))]
    still_open = [d.to_dict() for d in ref.collection("flags").where("status", "in", ["open", "pr_open"]).stream()]
    runs = [r.to_dict() for r in ref.collection("runs").where("startedAt", ">=", start).stream()]
    runs = [r for r in runs if in_month(r.get("startedAt"))]

    by_repo: dict[str, int] = {}
    for f in found:
        by_repo[f.get("repo", "?")] = by_repo.get(f.get("repo", "?"), 0) + 1
    prev = ref.collection("reports").document(f"{year - (month == 1)}-{(month - 2) % 12 + 1:02d}").get()
    score = (w.get("health") or {}).get("score")
    prev_score = (prev.to_dict() or {}).get("score") if prev.exists else None
    return {
        "month": f"{year}-{month:02d}",
        "label": datetime(year, month, 1).strftime("%B %Y"),
        "score": score,
        "scoreChange": None if score is None or prev_score is None else score - prev_score,
        "found": len(found),
        "fixed": len(fixed),
        "dismissed": len(dismissed),
        "open": len(still_open),
        "openHigh": sum(1 for f in still_open if f.get("severity") == "high"),
        "checks": len(runs),
        "pagesChecked": (w.get("health") or {}).get("pagesChecked", 0),
        "topRepos": sorted(by_repo.items(), key=lambda x: -x[1])[:5],
        "impact": drift_impact(ws_id, start),
        "oldestOpen": [{"title": f.get("title"), "docsPath": f.get("docsPath"), "severity": f.get("severity"), "status": f.get("status")}
                       for f in sorted(still_open, key=lambda f: f.get("createdAt", 0))[:5]],
    }


def _email_html(w: dict, r: dict) -> str:
    change = "" if r["scoreChange"] is None else f" ({'+' if r['scoreChange'] >= 0 else ''}{r['scoreChange']} since last month)"
    repos = "".join(f"<li>{html.escape(name)}: {n}</li>" for name, n in r["topRepos"]) or "<li>No drift this month.</li>"
    oldest = "".join(f"<li><b>{html.escape(f['severity'] or '')}</b> {html.escape(f['title'] or '')}<br><small>{html.escape(f['docsPath'] or '')}</small></li>" for f in r["oldestOpen"])
    return (
        f"<h2>{html.escape(w.get('name', 'Your'))} docs health · {r['label']}</h2>"
        f"<p style='font-size:28px;margin:8px 0'><b>{r['score'] if r['score'] is not None else '—'}</b>/100{change}</p>"
        f"<p>{r['found']} statements went out of date · {r['fixed']} fixed · {r['dismissed']} dismissed · "
        f"{r['open']} still open ({r['openHigh']} high) · {r['checks']} checks across {r['pagesChecked']} pages.</p>"
        + _impact_html(r.get("impact") or {})
        + f"<h3>Where drift came from</h3><ul>{repos}</ul>"
        + (f"<h3>Waiting longest</h3><ul>{oldest}</ul>" if oldest else "")
        + f'<p><a href="{APP_URL}/#/flags">Open Syncline</a></p>'
    )


def _hours(h) -> str:
    return "—" if h is None else (f"{h:g} hours" if h < 48 else f"{h / 24:.1f} days")


def _impact_html(i: dict) -> str:
    if not i.get("caught"):
        return ""
    return (f"<h3>Bugs prevented</h3><p>{i['caught']} mismatches caught ({i['high']} high, {i['examples']} broken examples, "
            f"{i['undocumented']} undocumented features) · {i['fixed']} fixes merged across {i['pagesFixed']} pages · "
            f"median {_hours(i['medianHoursToFix'])} from flag to merged fix"
            + (f", {_hours(i['medianHoursCodeToDocs'])} from code change to docs fix" if i.get("medianHoursCodeToDocs") is not None else "") + ".</p>")


def _slack_text(w: dict, r: dict) -> str:
    change = "" if r["scoreChange"] is None else f" ({'+' if r['scoreChange'] >= 0 else ''}{r['scoreChange']})"
    lines = [f"*Docs health for {r['label']}: {r['score'] if r['score'] is not None else '—'}/100{change}*",
             f"{r['found']} went out of date · {r['fixed']} fixed · {r['open']} still open ({r['openHigh']} high)"]
    i = r.get("impact") or {}
    if i.get("fixed"):
        lines.append(f"{i['fixed']} fixes merged · median {_hours(i['medianHoursToFix'])} from flag to fix")
    if r["topRepos"]:
        lines.append("Most drift: " + ", ".join(f"{n} ({c})" for n, c in r["topRepos"][:3]))
    lines.append(f"<{APP_URL}/#/flags|Open Syncline>")
    return "\n".join(lines)


def send_report(ws_id: str, w: dict, r: dict) -> dict:
    """Email the digest list (or the owner) and post to Slack. Returns where it went."""
    s = w.get("settings") or {}
    to = s.get("digestEmails") or []
    if not to and w.get("ownerUid"):
        owner = db.collection("users").document(w["ownerUid"]).get()
        if owner.exists and owner.to_dict().get("email"):
            to = [owner.to_dict()["email"]]
    sent = {"email": False, "slack": False}
    if to and integrations.email_enabled():
        integrations.send_email(to, f"{w.get('name', 'Your')} docs health · {r['label']}", _email_html(w, r))
        sent["email"] = True
    hook = get_secrets(ws_id).get("slackWebhookUrl")
    if hook:
        try:
            integrations.slack_post(hook, _slack_text(w, r))
            sent["slack"] = True
        except Exception:
            traceback.print_exc()
    return sent


def run_due_reports() -> int:
    """On the 1st of each month, at the workspace's check hour, send last month's report once."""
    sent = 0
    for snap in db.collection("workspaces").where("planStatus", "==", "active").stream():
        w = snap.to_dict() or {}
        if not has(w, "monthlyReports"):
            continue
        local = datetime.now(_tz(w))
        if local.day != 1 or local.hour != (w.get("settings") or {}).get("checkHour", 7):
            continue
        year, month = (local.year - 1, 12) if local.month == 1 else (local.year, local.month - 1)
        doc = snap.reference.collection("reports").document(f"{year}-{month:02d}")
        if doc.get().exists:
            continue
        try:
            r = build_report(snap.id, w, year, month)
            r["sentTo"] = send_report(snap.id, w, r)
            r["createdAt"] = now_ms()
            doc.set(r)
            sent += 1
        except Exception:
            traceback.print_exc()
    return sent


def month_to_date(ws_id: str, w: dict) -> dict:
    now = datetime.now(_tz(w))
    return build_report(ws_id, w, now.year, now.month, until_ms=int(datetime.now(timezone.utc).timestamp() * 1000) + 1)
