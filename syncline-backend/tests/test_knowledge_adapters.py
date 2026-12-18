import json
from app.knowledge import SourceManifest, api_diff, scip


def _manifest():
    return SourceManifest("ws", "product", "owner/repo", "a" * 40, "product_code")


def test_oasdiff_disabled_is_not_a_clean_result(monkeypatch):
    monkeypatch.delenv("OASDIFF_BIN", raising=False)
    result = api_diff.compare_specs("openapi: 3.0.0", "openapi: 3.0.1")
    assert result == {"status": "disabled", "changes": [], "reason": "oasdiff_not_configured"}


def test_oasdiff_normalizes_json_output_and_does_not_shell(tmp_path):
    executable = tmp_path / "oasdiff-fake"
    executable.write_text("#!/usr/bin/env python3\nimport json\nprint(json.dumps({'changes':[{'id':'response-added','level':'INFO','text':'Response added'}]}))\n")
    executable.chmod(0o755)
    result = api_diff.compare_specs("openapi: 3.0.0", "openapi: 3.0.1", binary=str(executable))
    assert result["status"] == "complete"
    assert result["changes"] == [{"id": "response-added", "level": "INFO", "text": "Response added"}]


def test_oasdiff_failure_does_not_become_empty_success(tmp_path):
    executable = tmp_path / "oasdiff-fail"
    executable.write_text("#!/usr/bin/env python3\nraise SystemExit(2)\n")
    executable.chmod(0o755)
    result = api_diff.compare_specs("{}", "{}", binary=str(executable))
    assert result["status"] == "error"
    assert result["reason"] == "oasdiff_failed"


def test_merge_diff_adapter_uses_immutable_base_and_head_refs(monkeypatch, tmp_path):
    class FakeGithub:
        def __init__(self):
            self.refs = []

        def raw_file(self, repo, path, ref):
            self.refs.append((repo, path, ref))
            return "openapi: 3.0.0\ninfo: {title: API, version: 1}\npaths: {}\n"

    executable = tmp_path / "oasdiff-fake"
    executable.write_text("#!/usr/bin/env python3\nimport json\nprint(json.dumps({'changes':[]}))\n")
    executable.chmod(0o755)
    monkeypatch.setenv("OASDIFF_BIN", str(executable))
    gh = FakeGithub()
    result = api_diff.compare_changed_specs(gh, "owner/repo", "b" * 40, "a" * 40, ["openapi.yaml"])
    assert result["status"] == "complete"
    assert result["specs"] == ["openapi.yaml"]
    assert gh.refs == [("owner/repo", "openapi.yaml", "b" * 40), ("owner/repo", "openapi.yaml", "a" * 40)]


def test_merge_diff_without_baseline_reports_partial(monkeypatch):
    monkeypatch.setenv("OASDIFF_BIN", "/unused")
    result = api_diff.compare_changed_specs(object(), "owner/repo", None, "a" * 40, ["openapi.yaml"])
    assert result["status"] == "partial"
    assert result["reason"] == "api_diff_baseline_unavailable"


def test_scip_artifact_path_is_bound_to_repo_and_commit(tmp_path):
    sha = "a" * 40
    assert scip.index_path(str(tmp_path), "owner/repo", sha) == tmp_path / "owner" / "repo" / f"{sha}.scip.json"
    assert scip.index_path(str(tmp_path), "../repo", sha) is None
    assert scip.index_path(str(tmp_path), "owner/repo", "not-a-sha") is None


def test_scip_records_keep_definition_identity_and_reference_edges(tmp_path):
    index = {
        "metadata": {"revision": "a" * 40},
        "documents": [{
            "relativePath": "src/api.py",
            "symbols": [{"symbol": "scip-python python owner 1.0 pkg/api.py/create."}],
            "occurrences": [
                {"range": [4, 0, 8], "symbol": "scip-python python owner 1.0 pkg/api.py/create.", "symbolRoles": 1},
                {"range": [20, 2, 8], "symbol": "scip-python python owner 1.0 pkg/api.py/create.", "symbolRoles": 2},
            ],
        }],
    }
    index_file = tmp_path / "index.json"
    index_file.write_text(json.dumps(index))
    rows = list(scip.records_from_file(index_file, _manifest()))
    assert len(rows) == 2
    definition, reference = rows
    assert definition["props"]["symbolKind"] == "scip_definition"
    assert definition["props"]["line"] == 5
    assert reference["props"]["symbolKind"] == "scip_reference"
    assert reference["props"]["line"] == 21
    assert reference["links"][0]["kind"] == "SAME_SYMBOL"


def test_scip_rejects_indexes_with_wrong_revision(tmp_path):
    index_file = tmp_path / "index.json"
    index_file.write_text(json.dumps({"metadata": {"revision": "b" * 40}, "documents": []}))
    try:
        list(scip.records_from_file(index_file, _manifest()))
    except ValueError as exc:
        assert "revision" in str(exc)
    else:
        raise AssertionError("wrong commit revision must be rejected")
