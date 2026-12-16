"""Ledger: a small expense / todo / notes app whose whole state lives in a sandbox directory.

State layout inside the sandbox root:

* ``app.db``      SQLite database (expenses, budgets, todos)
* ``config.json`` user settings (currency, owner, ...)
* any other files (notes, exports) written through the file actions

Agents change state only through :meth:`LedgerApp.apply`, which records every call in
``LedgerApp.log``. Graders never look at that log: they inspect the files and the database.
"""

from __future__ import annotations

import csv
import io
import json
import re
import shutil
import sqlite3
from contextlib import closing
from pathlib import Path
from typing import Any

SCHEMA = """
CREATE TABLE IF NOT EXISTS expenses (
    id           INTEGER PRIMARY KEY,
    date         TEXT    NOT NULL,
    category     TEXT    NOT NULL,
    amount_cents INTEGER NOT NULL CHECK (amount_cents > 0),
    note         TEXT    NOT NULL DEFAULT ''
);
CREATE TABLE IF NOT EXISTS budgets (
    category    TEXT PRIMARY KEY,
    limit_cents INTEGER NOT NULL CHECK (limit_cents >= 0)
);
CREATE TABLE IF NOT EXISTS todos (
    id    INTEGER PRIMARY KEY,
    title TEXT    NOT NULL,
    due   TEXT,
    done  INTEGER NOT NULL DEFAULT 0 CHECK (done IN (0, 1))
);
"""

DB_NAME = "app.db"
CONFIG_NAME = "config.json"
_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
_MONTH_RE = re.compile(r"^\d{4}-\d{2}$")

ACTIONS = frozenset(
    {
        "add_expense",
        "update_expense",
        "delete_expense",
        "rename_category",
        "set_budget",
        "add_todo",
        "complete_todo",
        "delete_todo",
        "write_file",
        "append_file",
        "move_file",
        "delete_file",
        "set_config",
        "export_month",
    }
)


class AppError(Exception):
    """Raised when an action is invalid for the current app state."""


def _to_cents(amount: float | int) -> int:
    if isinstance(amount, bool) or not isinstance(amount, (int, float)):
        raise AppError(f"amount must be a number, got {amount!r}")
    cents = round(float(amount) * 100)
    if cents <= 0:
        raise AppError(f"amount must be positive, got {amount!r}")
    return cents


def _check_date(value: str) -> str:
    if not isinstance(value, str) or not _DATE_RE.match(value):
        raise AppError(f"date must look like YYYY-MM-DD, got {value!r}")
    return value


def _check_category(value: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise AppError("category must be a non-empty string")
    return value.strip()


class LedgerApp:
    """Action API over one sandbox directory."""

    def __init__(self, root: Path | str) -> None:
        self.root = Path(root).resolve()
        if not (self.root / DB_NAME).exists():
            raise AppError(f"no {DB_NAME} in {self.root}; create the sandbox with LedgerApp.create")
        self.log: list[dict[str, Any]] = []

    @classmethod
    def create(cls, root: Path | str, seed_sql: str = "") -> LedgerApp:
        """Create the schema (and optional seed rows) in ``root`` and return an app for it."""
        root = Path(root)
        root.mkdir(parents=True, exist_ok=True)
        with closing(sqlite3.connect(root / DB_NAME)) as conn:
            conn.executescript(SCHEMA)
            if seed_sql:
                conn.executescript(seed_sql)
            conn.commit()
        return cls(root)

    def apply(self, action: str, **kwargs: Any) -> Any:
        """Run one named action and record it in :attr:`log`."""
        if action not in ACTIONS:
            raise AppError(f"unknown action {action!r}")
        self.log.append({"action": action, "args": kwargs})
        try:
            return getattr(self, action)(**kwargs)
        except TypeError as exc:
            raise AppError(f"bad arguments for {action}: {exc}") from exc

    # -- internals -------------------------------------------------------------------------

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.root / DB_NAME)
        conn.row_factory = sqlite3.Row
        return conn

    def _path(self, rel: str) -> Path:
        if not isinstance(rel, str) or not rel:
            raise AppError("path must be a non-empty string")
        target = (self.root / rel).resolve()
        if target != self.root and self.root not in target.parents:
            raise AppError(f"path {rel!r} escapes the sandbox")
        if target.name == DB_NAME and target.parent == self.root:
            raise AppError("the database cannot be edited as a file")
        return target

    def _execute(self, sql: str, params: tuple[Any, ...]) -> int:
        with closing(self._connect()) as conn:
            cur = conn.execute(sql, params)
            conn.commit()
            return cur.rowcount

    # -- read helpers (not actions; usable by agents to inspect state) ---------------------

    def expenses(self, month: str | None = None) -> list[dict[str, Any]]:
        sql = "SELECT id, date, category, amount_cents, note FROM expenses"
        params: tuple[Any, ...] = ()
        if month is not None:
            if not _MONTH_RE.match(month):
                raise AppError(f"month must look like YYYY-MM, got {month!r}")
            sql += " WHERE substr(date, 1, 7) = ?"
            params = (month,)
        with closing(self._connect()) as conn:
            rows = conn.execute(sql + " ORDER BY date, id", params).fetchall()
        return [{**dict(r), "amount": r["amount_cents"] / 100} for r in rows]

    def config(self) -> dict[str, Any]:
        path = self.root / CONFIG_NAME
        return json.loads(path.read_text()) if path.exists() else {}

    # -- expense actions -------------------------------------------------------------------

    def add_expense(self, date: str, category: str, amount: float, note: str = "") -> int:
        with closing(self._connect()) as conn:
            cur = conn.execute(
                "INSERT INTO expenses (date, category, amount_cents, note) VALUES (?, ?, ?, ?)",
                (_check_date(date), _check_category(category), _to_cents(amount), str(note)),
            )
            conn.commit()
            return int(cur.lastrowid or 0)

    def update_expense(self, id: int, **fields: Any) -> None:
        allowed = {"date", "category", "amount", "note"}
        unknown = set(fields) - allowed
        if unknown:
            raise AppError(f"cannot update fields {sorted(unknown)}")
        if not fields:
            raise AppError("update_expense needs at least one field")
        columns: dict[str, Any] = {}
        if "date" in fields:
            columns["date"] = _check_date(fields["date"])
        if "category" in fields:
            columns["category"] = _check_category(fields["category"])
        if "amount" in fields:
            columns["amount_cents"] = _to_cents(fields["amount"])
        if "note" in fields:
            columns["note"] = str(fields["note"])
        assignments = ", ".join(f"{col} = ?" for col in columns)
        changed = self._execute(
            f"UPDATE expenses SET {assignments} WHERE id = ?", (*columns.values(), id)
        )
        if changed == 0:
            raise AppError(f"no expense with id {id}")

    def delete_expense(self, id: int) -> None:
        if self._execute("DELETE FROM expenses WHERE id = ?", (id,)) == 0:
            raise AppError(f"no expense with id {id}")

    def rename_category(self, old: str, new: str) -> int:
        old, new = _check_category(old), _check_category(new)
        with closing(self._connect()) as conn:
            moved = conn.execute(
                "UPDATE expenses SET category = ? WHERE category = ?", (new, old)
            ).rowcount
            conn.execute("UPDATE budgets SET category = ? WHERE category = ?", (new, old))
            conn.commit()
        if moved == 0:
            raise AppError(f"no expenses in category {old!r}")
        return moved

    def set_budget(self, category: str, limit: float) -> None:
        if isinstance(limit, bool) or not isinstance(limit, (int, float)) or limit < 0:
            raise AppError(f"limit must be a non-negative number, got {limit!r}")
        self._execute(
            "INSERT INTO budgets (category, limit_cents) VALUES (?, ?) "
            "ON CONFLICT(category) DO UPDATE SET limit_cents = excluded.limit_cents",
            (_check_category(category), round(float(limit) * 100)),
        )

    # -- todo actions ----------------------------------------------------------------------

    def add_todo(self, title: str, due: str | None = None) -> int:
        if not isinstance(title, str) or not title.strip():
            raise AppError("title must be a non-empty string")
        with closing(self._connect()) as conn:
            cur = conn.execute(
                "INSERT INTO todos (title, due) VALUES (?, ?)",
                (title.strip(), _check_date(due) if due is not None else None),
            )
            conn.commit()
            return int(cur.lastrowid or 0)

    def complete_todo(self, id: int) -> None:
        if self._execute("UPDATE todos SET done = 1 WHERE id = ?", (id,)) == 0:
            raise AppError(f"no todo with id {id}")

    def delete_todo(self, id: int) -> None:
        if self._execute("DELETE FROM todos WHERE id = ?", (id,)) == 0:
            raise AppError(f"no todo with id {id}")

    # -- file actions ----------------------------------------------------------------------

    def write_file(self, path: str, text: str) -> None:
        target = self._path(path)
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(str(text))

    def append_file(self, path: str, text: str) -> None:
        target = self._path(path)
        if not target.is_file():
            raise AppError(f"cannot append to missing file {path!r}")
        with target.open("a") as fh:
            fh.write(str(text))

    def move_file(self, src: str, dst: str) -> None:
        source, dest = self._path(src), self._path(dst)
        if not source.is_file():
            raise AppError(f"no file at {src!r}")
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.move(source, dest)

    def delete_file(self, path: str) -> None:
        target = self._path(path)
        if not target.is_file():
            raise AppError(f"no file at {path!r}")
        target.unlink()

    def set_config(self, key: str, value: Any) -> None:
        config = self.config()
        config[key] = value
        (self.root / CONFIG_NAME).write_text(json.dumps(config, indent=2, sort_keys=True) + "\n")

    def export_month(self, month: str, path: str, fmt: str = "json") -> None:
        rows = self.expenses(month)
        if fmt == "json":
            by_category: dict[str, int] = {}
            for row in rows:
                by_category[row["category"]] = by_category.get(row["category"], 0) + row["amount_cents"]
            payload = {
                "month": month,
                "currency": self.config().get("currency", "USD"),
                "count": len(rows),
                "total": sum(by_category.values()) / 100,
                "by_category": {k: v / 100 for k, v in sorted(by_category.items())},
            }
            self.write_file(path, json.dumps(payload, indent=2) + "\n")
        elif fmt == "csv":
            buffer = io.StringIO()
            writer = csv.writer(buffer, lineterminator="\n")
            writer.writerow(["date", "category", "amount", "note"])
            for row in rows:
                writer.writerow([row["date"], row["category"], f"{row['amount']:.2f}", row["note"]])
            self.write_file(path, buffer.getvalue())
        else:
            raise AppError(f"unsupported export format {fmt!r} (use 'json' or 'csv')")
