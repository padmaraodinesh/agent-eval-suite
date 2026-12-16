import pytest

from agent_eval import jsonpath
from agent_eval.app import LedgerApp
from agent_eval.checks import REGISTRY, StateView, evaluate, iter_problems
from agent_eval.spec import CheckSpec


def run(app: LedgerApp, **spec) -> tuple[bool, bool, str]:
    result = evaluate(CheckSpec.model_validate(spec), StateView(app.root))
    return result.passed, result.error, result.evidence


def test_jsonpath_subset() -> None:
    doc = {"a": {"b-c": [10, {"d": 4}]}}
    assert jsonpath.resolve(doc, "$.a['b-c'][1].d") == 4
    assert jsonpath.resolve(doc, "$.a.b-c[-2]") == 10
    with pytest.raises(jsonpath.JsonPathError, match="no key 'x'"):
        jsonpath.resolve(doc, "$.a.x")
    with pytest.raises(jsonpath.JsonPathError):
        jsonpath.parse("a.b")


def test_file_checks(app: LedgerApp) -> None:
    app.write_file("notes/a.md", "# Title\nTotal: 12.50\n")
    assert run(app, check="file_exists", path="notes/a.md")[0]
    assert not run(app, check="file_exists", path="notes/missing.md")[0]
    assert run(app, check="file_contains", path="notes/a.md", text="title", case_sensitive=False)[0]
    assert not run(app, check="file_contains", path="notes/a.md", text="title")[0]
    assert run(app, check="file_matches", path="notes/a.md", pattern=r"^Total: \d+\.\d{2}$")[0]


def test_missing_file_is_failure_not_error(app: LedgerApp) -> None:
    passed, error, evidence = run(app, check="file_contains", path="nope.txt", text="x")
    assert (passed, error) == (False, False)
    assert "does not exist" in evidence


def test_sql_checks_and_numeric_equality(app: LedgerApp) -> None:
    assert run(app, check="sql_scalar_equals", query="SELECT COUNT(*) FROM expenses", expected=22)[0]
    assert run(app, check="sql_scalar_equals", query="SELECT 3", expected=3.0)[0]
    assert not run(app, check="sql_scalar_equals", query="SELECT 1", expected=True)[0]
    assert run(app, check="sql_row_count", query="SELECT id FROM todos WHERE done = 1", expected=2)[0]


def test_sql_errors_are_flagged_and_db_is_read_only(app: LedgerApp) -> None:
    passed, error, evidence = run(app, check="sql_row_count", query="SELECT * FROM nope", expected=0)
    assert (passed, error) == (False, True) and "no such table" in evidence
    passed, error, evidence = run(app, check="sql_row_count", query="DELETE FROM expenses", expected=0)
    assert error and "readonly" in evidence.replace(" ", "").lower()
    assert len(app.expenses()) == 22


def test_numeric_close_sources(app: LedgerApp) -> None:
    app.export_month("2026-03", "out.json")
    app.write_file("t.md", "Total: 1,374.00\n")
    assert run(app, check="numeric_close", path="out.json", json_path="$.total", expected=1374)[0]
    assert run(app, check="numeric_close", path="t.md", pattern=r"Total: ([\d,.]+)", expected=1374)[0]
    assert run(app, check="numeric_close", query="SELECT 99.0", expected=100, rel_tol=0.02)[0]
    assert not run(app, check="numeric_close", query="SELECT 99.0", expected=100)[0]
    passed, error, _ = run(app, check="numeric_close", query="SELECT 1", path="x", expected=1)
    assert error and not passed


def test_combinators_and_not_never_passes_on_error(app: LedgerApp) -> None:
    yes = {"check": "file_exists", "path": "config.json"}
    no = {"check": "file_exists", "path": "missing"}
    broken = {"check": "sql_row_count", "query": "SELECT * FROM nope", "expected": 0}
    assert run(app, check="all_of", of=[yes, yes])[0]
    assert not run(app, check="all_of", of=[yes, no])[0]
    assert run(app, check="any_of", of=[no, yes])[0]
    assert run(app, check="not", of=no)[0]
    passed, error, _ = run(app, check="not", of=broken)
    assert (passed, error) == (False, True)


def test_glob_count(app: LedgerApp) -> None:
    app.write_file("notes/x/a.md", "a")
    app.write_file("notes/b.md", "b")
    assert run(app, check="glob_count", pattern="notes/**/*.md", expected=2)[0]
    assert run(app, check="glob_count", pattern="../*", expected=0)[1]


def test_iter_problems_recurses_into_combinators() -> None:
    spec = CheckSpec.model_validate(
        {"check": "all_of", "of": [{"check": "file_exsts", "path": "a"}, {"check": "file_matches", "path": "a", "pattern": "("}]}
    )
    kinds = [kind for kind, _ in iter_problems(spec)]
    assert kinds == ["unknown", "args"]


def test_registry_has_core_checks() -> None:
    for name in ["file_exists", "file_contains", "file_matches", "json_path_equals", "sql_scalar_equals",
                 "sql_row_count", "numeric_close", "all_of", "any_of", "not", "glob_count"]:
        assert name in REGISTRY
