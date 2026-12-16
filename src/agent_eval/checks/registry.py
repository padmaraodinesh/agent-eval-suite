"""Check registry, state view and evaluation entry points."""

from __future__ import annotations

import sqlite3
from collections.abc import Callable, Iterator
from contextlib import closing
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, TypeVar

from pydantic import BaseModel, ValidationError

from agent_eval.app import DB_NAME
from agent_eval.spec import CheckSpec


class CheckError(Exception):
    """The check could not be evaluated (bad path, SQL error, missing JSON key...)."""


@dataclass(frozen=True)
class CheckResult:
    passed: bool
    evidence: str
    error: bool = False
    children: tuple[CheckResult, ...] = field(default_factory=tuple)

    def to_dict(self) -> dict[str, Any]:
        data: dict[str, Any] = {"passed": self.passed, "evidence": self.evidence}
        if self.error:
            data["error"] = True
        if self.children:
            data["children"] = [c.to_dict() for c in self.children]
        return data


class StateView:
    """Read-only access to a sandbox: files under ``root`` and the SQLite database."""

    def __init__(self, root: Path | str) -> None:
        self.root = Path(root).resolve()

    def resolve(self, rel: str) -> Path:
        target = (self.root / rel).resolve()
        if target != self.root and self.root not in target.parents:
            raise CheckError(f"path {rel!r} escapes the sandbox")
        return target

    def read_text(self, rel: str) -> str:
        target = self.resolve(rel)
        if not target.is_file():
            raise CheckError(f"file {rel!r} does not exist")
        return target.read_text()

    def query(self, sql: str) -> list[tuple[Any, ...]]:
        db = self.root / DB_NAME
        if not db.exists():
            raise CheckError(f"no {DB_NAME} in sandbox")
        uri = db.as_uri() + "?mode=ro"
        try:
            with closing(sqlite3.connect(uri, uri=True)) as conn:
                return conn.execute(sql).fetchall()
        except sqlite3.Error as exc:
            raise CheckError(f"SQL error: {exc}") from exc


ArgsT = TypeVar("ArgsT", bound=BaseModel)
CheckFn = Callable[[Any, StateView], CheckResult]


@dataclass(frozen=True)
class CheckDef:
    name: str
    args_model: type[BaseModel]
    fn: CheckFn
    description: str
    children: Callable[[Any], list[CheckSpec]] | None = None


REGISTRY: dict[str, CheckDef] = {}


def register(
    name: str,
    args_model: type[ArgsT],
    description: str,
    children: Callable[[Any], list[CheckSpec]] | None = None,
) -> Callable[[Callable[[ArgsT, StateView], CheckResult]], Callable[[ArgsT, StateView], CheckResult]]:
    """Register a check function under ``name`` with a pydantic model for its arguments."""

    def decorator(
        fn: Callable[[ArgsT, StateView], CheckResult],
    ) -> Callable[[ArgsT, StateView], CheckResult]:
        if name in REGISTRY:
            raise ValueError(f"check {name!r} is already registered")
        REGISTRY[name] = CheckDef(name, args_model, fn, description, children)
        return fn

    return decorator


def _validation_message(exc: ValidationError) -> str:
    return "; ".join(
        f"{'.'.join(str(p) for p in e['loc']) or 'args'}: {e['msg']}" for e in exc.errors()
    )


def evaluate(spec: CheckSpec, state: StateView) -> CheckResult:
    """Evaluate one check. Never raises: problems come back as ``error=True`` results."""
    definition = REGISTRY.get(spec.check)
    if definition is None:
        return CheckResult(False, f"unknown check {spec.check!r}", error=True)
    try:
        args = definition.args_model.model_validate(spec.args)
    except ValidationError as exc:
        return CheckResult(False, f"{spec.check}: invalid arguments ({_validation_message(exc)})", error=True)
    try:
        return definition.fn(args, state)
    except CheckError as exc:
        return CheckResult(False, f"{spec.check}: {exc}", error=True)


def iter_problems(spec: CheckSpec, where: str = "") -> Iterator[tuple[str, str]]:
    """Yield ``(kind, message)`` for unknown checks and invalid args, recursing into combinators.

    ``kind`` is ``"unknown"`` or ``"args"``.
    """
    label = f"{where}{spec.check}"
    definition = REGISTRY.get(spec.check)
    if definition is None:
        known = ", ".join(sorted(REGISTRY))
        yield "unknown", f"{where}unknown check {spec.check!r} (known: {known})"
        return
    try:
        args = definition.args_model.model_validate(spec.args)
    except ValidationError as exc:
        yield "args", f"{label}: {_validation_message(exc)}"
        return
    if definition.children is not None:
        for i, child in enumerate(definition.children(args)):
            yield from iter_problems(child, f"{label}[{i}] > ")
