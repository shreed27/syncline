"""A check per merged PR: merges that land close together in different repos all get checked."""
from app import drift


def test_merges_in_different_repos_are_all_checked():
    a = {"ws": "w", "trigger": "merge", "repos": ["1"]}
    assert drift._one_check(a, {"ws": "w", "trigger": "merge", "repos": ["2", "1"]})["repos"] == ["1", "2"]


def test_a_check_of_every_repo_covers_a_merge():
    daily = {"ws": "w", "trigger": "daily", "repos": None}
    assert drift._one_check(daily, {"ws": "w", "trigger": "merge", "repos": ["2"]}) == daily
    assert drift._one_check({"ws": "w", "trigger": "merge", "repos": ["2"]}, daily)["repos"] is None


def test_a_full_audit_stays_a_full_audit():
    got = drift._one_check({"ws": "w", "trigger": "merge", "repos": ["1"]}, {"ws": "w", "trigger": "audit", "repos": None})
    assert got["trigger"] == "audit" and got["repos"] is None
