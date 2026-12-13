"""Turn what customers did with flags into eval material.

    .venv/bin/python -m evals.harvest              # every workspace
    .venv/bin/python -m evals.harvest --days 30    # only flags from the last 30 days

Writes evals/feedback/feedback.jsonl (git-ignored: it holds customer docs and code). Each line is one signal:

- "false_alarm": dismissed as "the docs are right". Becomes a case with no `expect`.
- "fix_edited":  merged after someone reworded the fix. `human_after` is the right answer for that case.
- "pr_rejected": a fix PR was closed without merging. Look at why before writing a case.

Write a case for cases.py from each one (with the customer's names replaced) so the same mistake is caught by the
eval from then on. The counts printed at the end are the production accuracy picture.
"""
import argparse
import json
import time
from pathlib import Path

from app.firebase import db

HERE = Path(__file__).parent


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--days", type=int, default=0)
    args = ap.parse_args()
    since = int((time.time() - args.days * 86400) * 1000) if args.days else 0
    out_dir = HERE / "feedback"
    out_dir.mkdir(exist_ok=True)
    counts = {"flags": 0, "false_alarm": 0, "fix_edited": 0, "pr_rejected": 0, "merged": 0}
    by_conf: dict[str, dict[str, int]] = {}
    with (out_dir / "feedback.jsonl").open("w") as fh:
        for w in db.collection("workspaces").stream():
            if (w.to_dict() or {}).get("test"):
                continue
            for d in w.reference.collection("flags").where("createdAt", ">=", since).stream():
                f = d.to_dict()
                counts["flags"] += 1
                conf = by_conf.setdefault(f.get("confidence") or "unknown", {"flags": 0, "merged": 0, "false_alarm": 0})
                conf["flags"] += 1
                base = {"workspace": w.id, "flag": d.id, "repo": f.get("repo"), "commitUrl": f.get("commitUrl"),
                        "page": f.get("docsPath"), "kind": f.get("kind"), "before": f.get("before"),
                        "ai_after": f.get("originalAfter") or f.get("after"), "confidence": f.get("confidence"),
                        "source": f.get("source"), "title": f.get("title")}
                if f.get("status") == "merged":
                    counts["merged"] += 1
                    conf["merged"] += 1
                if f.get("status") == "dismissed" and f.get("dismissReason") == "not_wrong":
                    counts["false_alarm"] += 1
                    conf["false_alarm"] += 1
                    fh.write(json.dumps({"signal": "false_alarm", **base, "note": f.get("dismissNote")}) + "\n")
                if f.get("status") == "merged" and f.get("editedBy"):
                    counts["fix_edited"] += 1
                    fh.write(json.dumps({"signal": "fix_edited", **base, "human_after": f.get("after")}) + "\n")
                if f.get("prClosedCount"):
                    counts["pr_rejected"] += 1
                    fh.write(json.dumps({"signal": "pr_rejected", **base}) + "\n")
    print(json.dumps({"counts": counts, "byConfidence": by_conf}, indent=1))
    print(f"\nWrote {out_dir / 'feedback.jsonl'}")


if __name__ == "__main__":
    main()
