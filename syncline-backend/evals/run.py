"""Accuracy eval for Syncline's core: does a code change get the right docs flagged, with the right fix?

    .venv/bin/python -m evals.run                 # all cases, on ANTHROPIC_MODEL (+ ANTHROPIC_BASE_URL) from .env
    .venv/bin/python -m evals.run --no-agent      # skip the before/after agent tasks (fewer AI calls)

Runs the same two AI steps a check runs (pick pages, then find flags), keeps only flags the check would keep (quoted
text really on the page), applies the fixes exactly as a fix PR would, and scores against the labels in cases.py.
AI answers are cached per model in evals/.cache, so a run cut short by a rate limit picks up where it stopped.
Each finished run is written to evals/results/ and appended to evals/history.csv, to track accuracy over time.
"""
import argparse
import csv
import json
import re
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

from dotenv import dotenv_values

from app import ai, drift

from .cases import CASES, DOCS

HERE = Path(__file__).parent
AGENT_SYSTEM = ("You are a coding agent integrating with the Acme API. Use only the documentation you are given: it is "
                "your only source of truth. Reply with only the code, command or value asked for, with no explanation "
                "and no code fences.")


def cached(step: str, case_id: str, fn):
    path = HERE / ".cache" / re.sub(r"[^\w.-]", "_", ai.MODEL) / f"{case_id}.{step}.json"
    if path.exists():
        return json.loads(path.read_text()), False
    out = fn()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(out))
    return out, True


def heads() -> dict[str, str]:
    return {p: " ".join(ln.strip() for ln in t.splitlines() if ln.strip())[:240] for p, t in DOCS.items()}


def kept(flags: list[dict], missing: list[dict]) -> tuple[list[dict], list[dict]]:
    """(flags the check would store, flags it would drop because they can't be proven on the page)."""
    keep, drop, seen = [], [], set()
    for f in flags:
        page, before = f.get("docsPath", ""), f.get("before") or ""
        text = DOCS.get(page)
        if not text or not before.strip() or before not in text or before == f.get("after") or (page, before) in seen:
            drop.append(f)
            continue
        seen.add((page, before))
        keep.append({**f, "kind": f.get("kind") or "statement"})
    for f in missing:
        page = f.get("docsPath", "")
        if (f.get("after") or "").strip() and (page in DOCS or (page.startswith("docs/") and page.endswith(".md"))):
            keep.append({**f, "kind": "undocumented"})
        else:
            drop.append(f)
    return keep, drop


def matches(exp: dict, f: dict) -> bool:
    if f.get("docsPath") != exp["page"] and not exp.get("undocumented"):
        return False
    if exp.get("undocumented"):
        blob = (f.get("title", "") + " " + (f.get("after") or ""))
        return f["kind"] == "undocumented" and all(a in blob for a in exp["after"])
    return exp["before"] in (f.get("before") or "")


def fixed_page(page: str, flags: list[dict]) -> str:
    text = DOCS[page]
    for f in flags:
        if f["kind"] == "undocumented" and f.get("docsPath") != page:
            continue
        nxt = drift._apply(text, f, page) if f.get("docsPath") == page else None
        text = nxt if nxt is not None else text
    return text


def agent(page_text: str, task: str) -> str:
    return ai._call(AGENT_SYSTEM, f"<documentation>\n{page_text}\n</documentation>\n\n<task>{task}</task>", effort="low", max_tokens=2000).strip()


def run_case(c: dict, with_agent: bool) -> dict:
    r = {"id": c["id"], "positive": bool(c.get("expect")), "calls": 0}
    t = time.time()
    picked, new = cached("pick", c["id"], lambda: ai.pick_pages(c["diff"], c["messages"], list(DOCS), repo=c["repo"], heads=heads()))
    r["calls"] += new
    pages = {p: DOCS[p] for p in picked if p in DOCS}
    out, new = cached("flags", c["id"], lambda: list(ai.find_flags(repo=c["repo"], diff=c["diff"], commit_messages=c["messages"],
                                                                     pages=pages, all_pages=list(DOCS))))
    r["calls"] += new
    flags, dropped = kept(*out)
    r.update(picked=picked, flags=flags, dropped=len(dropped))

    expect = c.get("expect") or []
    used, hits = set(), []
    for exp in expect:
        i = next((i for i, f in enumerate(flags) if i not in used and matches(exp, f)), None)
        if i is None:
            hits.append({"expect": exp, "caught": False})
            continue
        used.add(i)
        f = flags[i]
        fix_ok = all(a in (f.get("after") or "") for a in exp["after"])
        applies = exp.get("undocumented") or drift._apply(DOCS[f["docsPath"]], f, f["docsPath"]) is not None
        hits.append({"expect": exp, "caught": True, "fix_ok": fix_ok, "applies": bool(applies), "flag": f.get("title")})
    r["hits"] = hits
    r["page_hit"] = all(e["page"] in picked for e in expect if not e.get("undocumented"))
    r["extra"] = [f for i, f in enumerate(flags) if i not in used]

    if with_agent and c.get("agent"):
        a = c["agent"]
        before, new = cached("agent_before", c["id"], lambda: agent(DOCS[a["page"]], a["task"]))
        r["calls"] += new
        after_text = fixed_page(a["page"], flags)
        after, new = cached("agent_after", c["id"], lambda: agent(after_text, a["task"]))
        r["calls"] += new
        ok = lambda s: all(re.search(m, s.strip().strip("`"), re.M) for m in a["must"])  # noqa: E731
        r["agent"] = {"before": before, "after": after, "before_ok": ok(before), "after_ok": ok(after),
                      "docs_changed": after_text != DOCS[a["page"]]}
    r["seconds"] = round(time.time() - t, 1)
    return r


def summary(results: list[dict]) -> dict:
    pos = [r for r in results if r["positive"]]
    neg = [r for r in results if not r["positive"]]
    hits = [h for r in pos for h in r["hits"]]
    tp = sum(h["caught"] for h in hits)
    extra = sum(len(r["extra"]) for r in results)
    agents = [r["agent"] for r in results if r.get("agent")]
    s = {
        "breakages": len(hits),
        "caught": tp,
        "recall": tp / len(hits) if hits else None,
        "precision": tp / (tp + extra) if tp + extra else None,
        "extra_flags": extra,
        "false_alarm_cases": sum(1 for r in neg if r["flags"]),
        "clean_cases": len(neg),
        "page_pick_recall": sum(r["page_hit"] for r in pos) / len(pos) if pos else None,
        "fix_correct": sum(h.get("fix_ok", False) for h in hits) / tp if tp else None,
        "fix_applies": sum(h.get("applies", False) for h in hits) / tp if tp else None,
        "dropped_unproven": sum(r["dropped"] for r in results),
        "agent_success_before": sum(a["before_ok"] for a in agents) / len(agents) if agents else None,
        "agent_success_after": sum(a["after_ok"] for a in agents) / len(agents) if agents else None,
        "agent_tasks": len(agents),
    }
    p, rc = s["precision"], s["recall"]
    s["f1"] = 2 * p * rc / (p + rc) if p and rc else 0.0
    return s


def pct(x):
    return "—" if x is None else f"{x * 100:.0f}%"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--no-agent", action="store_true")
    ap.add_argument("--only", help="comma-separated case ids")
    args = ap.parse_args()
    key = dotenv_values(HERE.parent / ".env").get("ANTHROPIC_API_KEY")
    if not key:
        sys.exit("Set ANTHROPIC_API_KEY in syncline-backend/.env")
    cases = [c for c in CASES if not args.only or c["id"] in args.only.split(",")]
    results, calls = [], 0
    with ai.using_key(key, None):
        for c in cases:
            try:
                r = run_case(c, not args.no_agent)
            except ai.AiError as e:
                print(f"STOPPED at {c['id']}: {e}\nAnswers so far are cached; run again to continue.")
                sys.exit(2)
            calls += r["calls"]
            results.append(r)
            mark = "  ".join(("✓" if h["caught"] else "✗") + " " + (h["expect"].get("before") or "new: " + h["expect"]["after"][0]) for h in r["hits"]) or ("clean ✓" if not r["flags"] else "FALSE ALARM ✗")
            ag = r.get("agent")
            print(f"{c['id']:<28} {mark:<48} extra={len(r['extra'])}" + (f"  agent {'✓' if ag['before_ok'] else '✗'}→{'✓' if ag['after_ok'] else '✗'}" if ag else ""), flush=True)
            for f in r["extra"]:
                print(f"{'':<28} extra: {f.get('docsPath')}: {f.get('title')} | {f.get('before')!r} → {f.get('after')!r}")

    s = summary(results)
    print(f"""
Model: {ai.MODEL}   ({calls} new AI calls)
  Breakages caught (recall)     {s['caught']}/{s['breakages']}  {pct(s['recall'])}
  Flags that were right (prec.) {pct(s['precision'])}   extra flags: {s['extra_flags']}
  F1                            {s['f1'] * 100:.0f}
  Clean changes, no false alarm {s['clean_cases'] - s['false_alarm_cases']}/{s['clean_cases']}
  Right page picked             {pct(s['page_pick_recall'])}
  Fix text correct              {pct(s['fix_correct'])}
  Fix applies cleanly in a PR   {pct(s['fix_applies'])}
  Unprovable flags dropped      {s['dropped_unproven']}
  Agent task success            {pct(s['agent_success_before'])} on stale docs → {pct(s['agent_success_after'])} after Syncline's fixes ({s['agent_tasks']} tasks)""")

    stamp = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H%M%SZ")
    (HERE / "results").mkdir(exist_ok=True)
    out = HERE / "results" / f"{stamp}-{re.sub(r'[^\w.-]', '_', ai.MODEL)}.json"
    out.write_text(json.dumps({"model": ai.MODEL, "at": stamp, "summary": s, "cases": results}, indent=1, default=str))
    hist = HERE / "history.csv"
    new = not hist.exists()
    with hist.open("a", newline="") as fh:
        w = csv.writer(fh)
        if new:
            w.writerow(["at", "model", "cases", "breakages", "caught", "recall", "precision", "f1", "false_alarm_cases",
                        "page_pick_recall", "fix_correct", "fix_applies", "agent_before", "agent_after"])
        w.writerow([stamp, ai.MODEL, len(results), s["breakages"], s["caught"], s["recall"], s["precision"], round(s["f1"], 3),
                    s["false_alarm_cases"], s["page_pick_recall"], s["fix_correct"], s["fix_applies"],
                    s["agent_success_before"], s["agent_success_after"]])
    print(f"\nSaved {out.relative_to(HERE.parent)} and appended evals/history.csv")


if __name__ == "__main__":
    main()
