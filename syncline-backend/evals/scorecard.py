"""Writes the dashboard's model scorecard from saved eval runs: the latest full run of the 16 core cases per model.

    .venv/bin/python -m evals.scorecard

Only measured numbers go in. A model without a full run isn't listed, and the dashboard says it hasn't been scored.
"""
import json
from pathlib import Path

from .cases import CASES

HERE = Path(__file__).parent
OUT = HERE.parent.parent / "syncline-frontend" / "shared" / "scorecard.json"


def build() -> dict:
    models = {}
    for p in sorted((HERE / "results").glob("*.json")):  # names start with the time, so the last one wins
        d = json.loads(p.read_text())
        s = d["summary"]
        if d["model"] == "rules-only" or d.get("set", "core") != "core" or {c["id"] for c in d["cases"]} != {c["id"] for c in CASES}:
            continue
        models[d["model"].split("/")[-1]] = {"at": d["at"][:10], "caught": s["caught"], "breakages": s["breakages"], "wrongFlags": s["extra_flags"],
                                             "fixesRight": round((s["fix_correct"] or 0) * s["caught"])}
    return {"cases": len(CASES), "models": dict(sorted(models.items()))}


if __name__ == "__main__":
    OUT.write_text(json.dumps(build(), indent=2) + "\n")
    print(OUT.read_text())
