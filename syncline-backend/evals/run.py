"""Accuracy eval for Syncline's core: does a code change get the right docs flagged, with the right fix?

    .venv/bin/python -m evals.run                 # all cases, on ANTHROPIC_MODEL (+ ANTHROPIC_BASE_URL) from .env
    .venv/bin/python -m evals.run --no-agent      # skip the before/after agent tasks (fewer AI calls)
    .venv/bin/python -m evals.run --rules-only    # the rule layer alone: no AI calls at all
    .venv/bin/python -m evals.run --set generated # 102 template cases in 6 languages, scored by kind and language

Runs the exact pipeline a check runs (app/analyze.py: rules, page picking, findings, proof, grounding, second review),
applies the fixes exactly as a fix PR would, and scores against the labels in cases.py. Every AI answer is cached by
model and exact prompt in evals/.cache, so a run cut short by a rate limit picks up where it stopped and a changed
prompt is asked again.
Each finished run is written to evals/results/ and appended to evals/history.csv, to track accuracy over time.
"""
import argparse
import csv
import hashlib
import json
import os
import re
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

from dotenv import dotenv_values

from app import ai, drift
from app.analyze import StaticDocs, analyze

from .cases import CASES, DOCS
from .generated import GENERATED

HERE = Path(__file__).parent
AGENT_SYSTEM = ("You are a coding agent integrating with the Acme API. Use only the documentation you are given: it is "
                "your only source of truth. Reply with only the code, command or value asked for, with no explanation "
                "and no code fences.")


_real_call = ai._call
CALLS = {"new": 0, "cached": 0}


def _cached_call(system: str, content: str, **kw) -> str:
    """ai._call with a disk cache keyed by model and exact prompt."""
    key = hashlib.sha256(json.dumps([ai.MODEL, system, content, kw.get("schema")], sort_keys=True).encode()).hexdigest()[:24]
    path = HERE / ".cache" / re.sub(r"[^\w.-]", "_", ai.MODEL) / f"{key}.json"
    if path.exists():
        CALLS["cached"] += 1
        return json.loads(path.read_text())
    out = _real_call(system, content, **kw)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(out))
    CALLS["new"] += 1
    return out


def matches(exp: dict, f: dict) -> bool:
    if f.get("docsPath") != exp["page"] and not exp.get("undocumented"):
        return False
    if exp.get("undocumented"):
        blob = (f.get("title", "") + " " + (f.get("after") or ""))
        return f["kind"] == "undocumented" and all(a in blob for a in exp["after"])
    return exp["before"] in (f.get("before") or "")


def fixed_page(page: str, flags: list[dict], docs: dict[str, str]) -> str:
    text = docs[page]
    for f in flags:
        if f["kind"] == "undocumented" and f.get("docsPath") != page:
            continue
        nxt = drift._apply(text, f, page) if f.get("docsPath") == page else None
        text = nxt if nxt is not None else text
    return text


def agent(page_text: str, task: str) -> str:
    return ai._call(AGENT_SYSTEM, f"<documentation>\n{page_text}\n</documentation>\n\n<task>{task}</task>", effort="low", max_tokens=2000).strip()


def run_case(c: dict, with_agent: bool, use_ai: bool = True) -> dict:
    r = {"id": c["id"], "positive": bool(c.get("expect")), "kind": c.get("kind"), "lang": c.get("lang")}
    t, docs = time.time(), c.get("docs") or DOCS
    res = analyze(repo=c["repo"], diff=c["diff"], messages=c["messages"], docs=StaticDocs(docs), use_ai=use_ai)
    flags = res["flags"] + res["missing"]
    picked = (res["stats"].get("picked") or []) + res["stats"]["forcedPages"]
    r.update(picked=picked, flags=flags, dropped=res["stats"]["unproven"], rejected=res["stats"]["rejected"],
             corrected=res["stats"]["corrected"], rule_added=res["stats"]["ruleAdded"])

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
        applies = exp.get("undocumented") or drift._apply(docs[f["docsPath"]], f, f["docsPath"]) is not None
        hits.append({"expect": exp, "caught": True, "fix_ok": fix_ok, "applies": bool(applies), "flag": f.get("title")})
    r["hits"] = hits
    r["page_hit"] = all(e["page"] in picked for e in expect if not e.get("undocumented"))
    r["extra"] = [f for i, f in enumerate(flags) if i not in used]

    if with_agent and use_ai and c.get("agent"):
        a = c["agent"]
        before = agent(docs[a["page"]], a["task"])
        after_text = fixed_page(a["page"], flags, docs)
        after = agent(after_text, a["task"])
        ok = lambda s: all(re.search(m, s.strip().strip("`"), re.M) for m in a["must"])  # noqa: E731
        r["agent"] = {"before": before, "after": after, "before_ok": ok(before), "after_ok": ok(after),
                      "docs_changed": after_text != docs[a["page"]]}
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
        "rejected_by_review": sum(r["rejected"] for r in results),
        "corrected_by_review": sum(r["corrected"] for r in results),
        "added_by_rules": sum(r["rule_added"] for r in results),
        "high_confidence_precision": _hc_precision(results),
        "agent_success_before": sum(a["before_ok"] for a in agents) / len(agents) if agents else None,
        "agent_success_after": sum(a["after_ok"] for a in agents) / len(agents) if agents else None,
        "agent_tasks": len(agents),
    }
    p, rc = s["precision"], s["recall"]
    s["f1"] = 2 * p * rc / (p + rc) if p and rc else 0.0
    return s


def _hc_precision(results: list[dict]) -> float | None:
    """Precision among high-confidence flags only: what automatic PRs would contain."""
    good = bad = 0
    for r in results:
        caught_titles = {h.get("flag") for h in r.get("hits", []) if h.get("caught")}
        for f in r["flags"]:
            if f.get("confidence") != "high":
                continue
            if f in r["extra"]:
                bad += 1
            elif f.get("title") in caught_titles:
                good += 1
    return good / (good + bad) if good + bad else None


def pct(x):
    return "—" if x is None else f"{x * 100:.0f}%"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--no-agent", action="store_true")
    ap.add_argument("--only", help="comma-separated case ids")
    ap.add_argument("--rules-only", action="store_true", help="the rule layer alone, no AI calls")
    ap.add_argument("--set", choices=["core", "generated"], default="core", help="core: the 16 hand-written cases")
    ap.add_argument("--min-recall", type=float, default=0, help="exit 1 below this (0-1), for CI")
    ap.add_argument("--min-precision", type=float, default=0)
    ap.add_argument("--no-save", action="store_true", help="don't add this run to the history")
    args = ap.parse_args()
    key = os.environ.get("ANTHROPIC_API_KEY") or dotenv_values(HERE.parent / ".env").get("ANTHROPIC_API_KEY")
    if not key and not args.rules_only:
        sys.exit("Set ANTHROPIC_API_KEY in syncline-backend/.env")
    if args.rules_only:
        ai.MODEL = "rules-only"
    ai._call = _cached_call
    cases = [c for c in (GENERATED if args.set == "generated" else CASES) if not args.only or c["id"] in args.only.split(",")]
    results = []
    with ai.using_key(key, None):
        for c in cases:
            try:
                r = run_case(c, not args.no_agent, use_ai=not args.rules_only)
            except ai.AiError as e:
                print(f"STOPPED at {c['id']}: {e}\nAnswers so far are cached; run again to continue.")
                sys.exit(2)
            results.append(r)
            mark = "  ".join(("✓" if h["caught"] else "✗") + " " + (h["expect"].get("before") or "new: " + h["expect"]["after"][0]) for h in r["hits"]) or ("clean ✓" if not r["flags"] else "FALSE ALARM ✗")
            ag = r.get("agent")
            print(f"{c['id']:<28} {mark:<48} extra={len(r['extra'])}" + (f"  agent {'✓' if ag['before_ok'] else '✗'}→{'✓' if ag['after_ok'] else '✗'}" if ag else ""), flush=True)
            for f in r["extra"]:
                print(f"{'':<28} extra: {f.get('docsPath')}: {f.get('title')} | {f.get('before')!r} → {f.get('after')!r}")

    s = summary(results)
    print(f"""
Model: {ai.MODEL}   ({CALLS['new']} new AI calls, {CALLS['cached']} cached)
  Breakages caught (recall)     {s['caught']}/{s['breakages']}  {pct(s['recall'])}
  Flags that were right (prec.) {pct(s['precision'])}   extra flags: {s['extra_flags']}
  F1                            {s['f1'] * 100:.0f}
  Clean changes, no false alarm {s['clean_cases'] - s['false_alarm_cases']}/{s['clean_cases']}
  Right page picked             {pct(s['page_pick_recall'])}
  Fix text correct              {pct(s['fix_correct'])}
  Fix applies cleanly in a PR   {pct(s['fix_applies'])}
  Unprovable flags dropped      {s['dropped_unproven']}
  Second review: rejected {s['rejected_by_review']}, corrected {s['corrected_by_review']};  added by rules: {s['added_by_rules']}
  High-confidence precision     {pct(s['high_confidence_precision'])}   (what automatic PRs would contain)
  Agent task success            {pct(s['agent_success_before'])} on stale docs → {pct(s['agent_success_after'])} after Syncline's fixes ({s['agent_tasks']} tasks)""")

    for by in ("kind", "lang") if args.set == "generated" else ():
        print(f"\n  By {by}:")
        for v in dict.fromkeys(r[by] for r in results):
            some = [r for r in results if r[by] == v]
            hits = [h for r in some for h in r["hits"]]
            print(f"    {v:<24} " + (f"caught {sum(h['caught'] for h in hits)}/{len(hits)}, fix right {sum(h.get('fix_ok', False) for h in hits)}" if hits else "nothing to catch")
                  + f", wrong flags {sum(len(r['extra']) for r in some)}")
    failed = [f"{n} {pct(s[n])} is below {pct(m)}" for n, m in (("recall", args.min_recall), ("precision", args.min_precision)) if (s[n] or 0) < m]
    if failed:
        print("\nFAILED: " + "; ".join(failed))
    if args.no_save:
        sys.exit(1 if failed else 0)
    stamp = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H%M%SZ")
    (HERE / "results").mkdir(exist_ok=True)
    out = HERE / "results" / f"{stamp}-{re.sub(r'[^\w.-]', '_', ai.MODEL)}.json"
    out.write_text(json.dumps({"model": ai.MODEL, "set": args.set, "at": stamp, "summary": s, "cases": results}, indent=1, default=str))
    hist = HERE / "history.csv"
    new = not hist.exists()
    with hist.open("a", newline="") as fh:
        w = csv.writer(fh)
        if new:
            w.writerow(["at", "model", "cases", "breakages", "caught", "recall", "precision", "f1", "false_alarm_cases",
                        "page_pick_recall", "fix_correct", "fix_applies", "agent_before", "agent_after", "hc_precision", "set"])
        w.writerow([stamp, ai.MODEL, len(results), s["breakages"], s["caught"], s["recall"], s["precision"], round(s["f1"], 3),
                    s["false_alarm_cases"], s["page_pick_recall"], s["fix_correct"], s["fix_applies"],
                    s["agent_success_before"], s["agent_success_after"], s["high_confidence_precision"], args.set])
    print(f"\nSaved {out.relative_to(HERE.parent)} and appended evals/history.csv")
    sys.exit(1 if failed else 0)


if __name__ == "__main__":
    main()
