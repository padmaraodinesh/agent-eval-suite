import json

from typer.testing import CliRunner

from agent_eval.cli import app

from conftest import BAD_TASKS_DIR, FIXTURES, TASKS_DIR

runner = CliRunner()


def test_lint_exit_codes() -> None:
    assert runner.invoke(app, ["lint", str(TASKS_DIR)]).exit_code == 0
    bad = runner.invoke(app, ["lint", str(BAD_TASKS_DIR), "--fixtures", str(FIXTURES[0]), "--format", "json"])
    assert bad.exit_code == 1
    assert {f["code"] for f in json.loads(bad.stdout)} >= {"AE001", "AE010", "AE012"}


def test_run_writes_reports(tmp_path) -> None:
    out_json, out_md = tmp_path / "r.json", tmp_path / "r.md"
    result = runner.invoke(
        app, ["run", str(TASKS_DIR), "--agent", "sloppy", "--json", str(out_json), "--markdown", str(out_md)]
    )
    assert result.exit_code == 0, result.output
    data = json.loads(out_json.read_text())
    assert data["agent"] == "sloppy" and data["tasks"] == 18
    assert out_md.read_text().startswith("# agent-eval report")


def test_run_refuses_tasks_with_lint_errors() -> None:
    result = runner.invoke(app, ["run", str(BAD_TASKS_DIR), "--fixtures", str(FIXTURES[0])])
    assert result.exit_code == 2


def test_unknown_agent_is_a_usage_error() -> None:
    result = runner.invoke(app, ["run", str(TASKS_DIR), "--agent", "does-not-exist"])
    assert result.exit_code == 2
