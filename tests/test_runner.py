import hashlib
from pathlib import Path

from agent_eval.agents import AGENTS, load_agent, pick_mutation
from agent_eval.report import suite_json, suite_markdown
from agent_eval.runner import run_suite, run_task
from agent_eval.spec import load_tasks

from conftest import FIXTURES, TASKS_DIR


def _tasks():
    return load_tasks(TASKS_DIR).specs


def test_suite_has_enough_tasks() -> None:
    assert 15 <= len(_tasks()) <= 20


def test_reference_passes_everything_and_noop_nothing() -> None:
    tasks = _tasks()
    assert run_suite(tasks, AGENTS["reference"], FIXTURES, "reference").pass_rate == 1.0
    noop = run_suite(tasks, AGENTS["noop"], FIXTURES, "noop")
    assert noop.pass_rate == 0.0 and noop.mean_score == 0.0


def test_sloppy_agent_is_deterministic_and_fails() -> None:
    tasks = _tasks()
    first = suite_json(run_suite(tasks, AGENTS["sloppy"], FIXTURES, "sloppy"))
    second = suite_json(run_suite(tasks, AGENTS["sloppy"], FIXTURES, "sloppy"))
    assert first == second
    assert '"pass_rate": 0.0' in first
    by_id = {t.id: t for t in tasks}
    assert pick_mutation(by_id["add-expense"]) == "round_numbers"
    assert pick_mutation(by_id["purge-early-january"]) == "off_by_one_ids"


def test_agent_crash_is_recorded_and_partial_state_graded() -> None:
    task = next(t for t in _tasks() if t.id == "recategorize-rides")

    def crashes_midway(spec, app):
        app.apply("update_expense", id=6, category="transport")
        raise RuntimeError("tool timeout")

    result = run_task(task, crashes_midway, FIXTURES)
    assert result.agent_error == "RuntimeError: tool timeout"
    assert result.actions == 1
    assert not result.score.passed


def test_grading_ignores_transcript() -> None:
    """Different action sequences that reach the same state get the same score."""
    task = next(t for t in _tasks() if t.id == "rename-fun-category")

    def one_by_one(spec, app):
        for expense_id in (4, 10, 15):
            app.apply("update_expense", id=expense_id, category="entertainment")
        app.apply("rename_category", old="fun", new="entertainment")

    def leaves_old_budget(spec, app):
        for row in app.expenses():
            if row["category"] == "fun":
                app.apply("update_expense", id=row["id"], category="entertainment")
        app.apply("set_budget", category="entertainment", limit=100)

    direct = run_task(task, AGENTS["reference"], FIXTURES)
    roundabout = run_task(task, one_by_one, FIXTURES)
    assert (direct.actions, roundabout.actions) == (1, 4)
    assert direct.score.value == roundabout.score.value == 1.0
    assert run_task(task, leaves_old_budget, FIXTURES).score.value == 0.8


def test_fixture_directory_is_never_modified() -> None:
    def digest() -> str:
        h = hashlib.sha256()
        for p in sorted((FIXTURES[0]).rglob("*")):
            if p.is_file():
                h.update(p.as_posix().encode() + p.read_bytes())
        return h.hexdigest()

    before = digest()
    run_suite(_tasks(), AGENTS["sloppy"], FIXTURES, "sloppy")
    assert digest() == before


def test_load_agent_by_module_path_and_markdown_report() -> None:
    agent = load_agent("agent_eval.agents:reference_agent")
    suite = run_suite(_tasks()[:2], agent, FIXTURES, "custom")
    md = suite_markdown(suite)
    assert "| add-expense | 1.00 | yes |" in md
