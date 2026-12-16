import json

import pytest

from agent_eval.app import AppError, LedgerApp


def test_add_expense_stores_cents_and_logs_action(app: LedgerApp) -> None:
    new_id = app.apply("add_expense", date="2026-03-14", category="food", amount=42.5, note="lunch")
    row = [r for r in app.expenses("2026-03") if r["id"] == new_id][0]
    assert row["amount_cents"] == 4250
    assert app.log == [{"action": "add_expense", "args": {"date": "2026-03-14", "category": "food", "amount": 42.5, "note": "lunch"}}]


@pytest.mark.parametrize(
    "kwargs",
    [
        {"date": "14/03/2026", "category": "food", "amount": 1.0},
        {"date": "2026-03-14", "category": " ", "amount": 1.0},
        {"date": "2026-03-14", "category": "food", "amount": -5},
        {"date": "2026-03-14", "category": "food", "amount": True},
    ],
)
def test_add_expense_rejects_bad_input(app: LedgerApp, kwargs: dict) -> None:
    with pytest.raises(AppError):
        app.add_expense(**kwargs)


def test_unknown_action_and_missing_ids_raise(app: LedgerApp) -> None:
    with pytest.raises(AppError, match="unknown action"):
        app.apply("drop_database")
    with pytest.raises(AppError, match="no expense with id 999"):
        app.apply("delete_expense", id=999)
    with pytest.raises(AppError, match="bad arguments"):
        app.apply("complete_todo", todo_id=1)


def test_file_actions_cannot_escape_sandbox_or_touch_db(app: LedgerApp) -> None:
    with pytest.raises(AppError, match="escapes"):
        app.write_file("../outside.txt", "x")
    with pytest.raises(AppError, match="database"):
        app.write_file("app.db", "x")


def test_export_month_json_totals(app: LedgerApp) -> None:
    app.export_month("2026-02", "exports/feb.json")
    payload = json.loads((app.root / "exports/feb.json").read_text())
    assert payload["count"] == 8
    assert payload["total"] == pytest.approx(1471.65)
    assert payload["by_category"]["fun"] == pytest.approx(134.0)


def test_rename_category_updates_budgets(app: LedgerApp) -> None:
    assert app.rename_category("fun", "entertainment") == 4
    assert {r["category"] for r in app.expenses()} >= {"entertainment"}
    with pytest.raises(AppError):
        app.rename_category("fun", "x")


def test_requires_existing_database(tmp_path) -> None:
    with pytest.raises(AppError, match="no app.db"):
        LedgerApp(tmp_path)
