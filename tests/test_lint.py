from collections import defaultdict

from agent_eval.lint import _leaks, has_errors, lint
from agent_eval.spec import load_tasks

from conftest import BAD_TASKS_DIR, FIXTURES, TASKS_DIR


def test_example_tasks_are_clean() -> None:
    assert lint(load_tasks(TASKS_DIR), FIXTURES) == []


def test_bad_tasks_trigger_expected_rules() -> None:
    findings = lint(load_tasks(BAD_TASKS_DIR), FIXTURES)
    by_file = defaultdict(set)
    for f in findings:
        by_file[f.source].add(f.code)
    assert by_file["b1-only-invariants.yaml"] == {"AE001"}
    assert {"AE004", "AE008"} <= by_file["b2-already-true.yaml"]
    assert {"AE002", "AE005", "AE006", "AE007"} <= by_file["b3-typo-and-weights.yaml"]
    assert by_file["b4-leaky-instruction.yaml"] == {"AE010"}
    assert {"AE004", "AE013"} <= by_file["b5-duplicate-and-bad-sql.yaml"]
    assert by_file["b6-wrong-expected.yaml"] == {"AE012"}
    assert by_file["b7-not-yaml-task.yaml"] == {"AE000"}
    assert has_errors(findings)


def test_leak_detection_matches_whole_numbers_only() -> None:
    assert _leaks("the total is 4241.60 today", 4241.6) == "4241.60"
    assert _leaks("the total is 4,241.60", 4241.6) == "4,241.60"
    assert _leaks("budget 14241.60", 4241.6) is None
    assert _leaks("id 70", 7) is None
    assert _leaks("write FUN here", "fun") == "fun"


def test_missing_fixture_is_reported(tmp_path) -> None:
    (tmp_path / "t.yaml").write_text(
        "id: t\ninstruction: i\nfixture: nowhere\nassertions:\n"
        "  - {id: a, check: file_exists, path: x}\nsolution: []\n"
    )
    codes = {f.code for f in lint(load_tasks(tmp_path), FIXTURES)}
    assert "AE011" in codes
