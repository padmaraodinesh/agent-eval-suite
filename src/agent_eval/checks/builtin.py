"""Built-in checks over sandbox state.

Convention: a state the agent produced (missing file, wrong value, malformed JSON) is a plain
failure. ``error=True`` is reserved for problems in the task spec itself (bad SQL, path
escaping the sandbox), so the linter can tell broken tasks from failing agents.
"""

from __future__ import annotations

import json
import math
import re
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from agent_eval import jsonpath
from agent_eval.checks.registry import CheckError, CheckResult, StateView, evaluate, register
from agent_eval.spec import CheckSpec

_MAX_EVIDENCE = 80


def _short(value: Any) -> str:
    text = repr(value)
    return text if len(text) <= _MAX_EVIDENCE else text[: _MAX_EVIDENCE - 3] + "..."


def _is_number(value: Any) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def values_equal(actual: Any, expected: Any) -> bool:
    """Equality that treats ``3`` and ``3.0`` as equal but never ``True`` and ``1``."""
    if _is_number(actual) and _is_number(expected):
        return math.isclose(actual, expected, rel_tol=0.0, abs_tol=1e-9)
    if isinstance(actual, bool) != isinstance(expected, bool):
        return False
    return bool(actual == expected)


class _Args(BaseModel):
    model_config = ConfigDict(extra="forbid")


def _read_optional(state: StateView, rel: str) -> str | None:
    target = state.resolve(rel)
    return target.read_text() if target.is_file() else None


def _scalar(state: StateView, query: str) -> Any:
    rows = state.query(query)
    if len(rows) != 1 or len(rows[0]) != 1:
        shape = f"{len(rows)} row(s) x {len(rows[0]) if rows else 0} column(s)"
        raise CheckError(f"query must return exactly one value, got {shape}")
    return rows[0][0]


# -- files -----------------------------------------------------------------------------------


class FileExistsArgs(_Args):
    path: str


@register("file_exists", FileExistsArgs, "A regular file exists at `path`.")
def file_exists(args: FileExistsArgs, state: StateView) -> CheckResult:
    target = state.resolve(args.path)
    if target.is_file():
        return CheckResult(True, f"{args.path} exists ({target.stat().st_size} bytes)")
    return CheckResult(False, f"{args.path} does not exist")


class GlobCountArgs(_Args):
    pattern: str = Field(min_length=1)
    expected: int = Field(ge=0)

    @field_validator("pattern")
    @classmethod
    def _relative(cls, value: str) -> str:
        if value.startswith("/") or ".." in value.split("/"):
            raise ValueError("pattern must be relative to the sandbox and must not contain '..'")
        return value


@register("glob_count", GlobCountArgs, "Exactly `expected` regular files match the glob `pattern` (supports **).")
def glob_count(args: GlobCountArgs, state: StateView) -> CheckResult:
    matches = sorted(
        p.relative_to(state.root).as_posix() for p in state.root.glob(args.pattern) if p.is_file()
    )
    shown = ", ".join(matches[:5]) + (", ..." if len(matches) > 5 else "")
    return CheckResult(
        len(matches) == args.expected,
        f"{len(matches)} file(s) match {args.pattern!r}, expected {args.expected}" + (f" [{shown}]" if matches else ""),
    )


class FileContainsArgs(_Args):
    path: str
    text: str = Field(min_length=1)
    case_sensitive: bool = True


@register("file_contains", FileContainsArgs, "The file at `path` contains the substring `text`.")
def file_contains(args: FileContainsArgs, state: StateView) -> CheckResult:
    content = _read_optional(state, args.path)
    if content is None:
        return CheckResult(False, f"{args.path} does not exist")
    haystack, needle = (content, args.text) if args.case_sensitive else (content.lower(), args.text.lower())
    if needle in haystack:
        return CheckResult(True, f"{args.path} contains {_short(args.text)}")
    return CheckResult(False, f"{args.path} does not contain {_short(args.text)}")


class FileMatchesArgs(_Args):
    path: str
    pattern: str

    @field_validator("pattern")
    @classmethod
    def _compiles(cls, value: str) -> str:
        try:
            re.compile(value)
        except re.error as exc:
            raise ValueError(f"invalid regex: {exc}") from exc
        return value


@register("file_matches", FileMatchesArgs, "The regex `pattern` matches somewhere in the file (MULTILINE).")
def file_matches(args: FileMatchesArgs, state: StateView) -> CheckResult:
    content = _read_optional(state, args.path)
    if content is None:
        return CheckResult(False, f"{args.path} does not exist")
    match = re.search(args.pattern, content, re.MULTILINE)
    if match:
        return CheckResult(True, f"{args.path} matches /{args.pattern}/ at {_short(match.group(0))}")
    return CheckResult(False, f"{args.path} has no match for /{args.pattern}/")


def _load_json(state: StateView, rel: str) -> tuple[Any, str | None]:
    content = _read_optional(state, rel)
    if content is None:
        return None, f"{rel} does not exist"
    try:
        return json.loads(content), None
    except json.JSONDecodeError as exc:
        return None, f"{rel} is not valid JSON ({exc.msg} at line {exc.lineno})"


class JsonPathEqualsArgs(_Args):
    path: str
    json_path: str
    expected: Any

    @field_validator("json_path")
    @classmethod
    def _parses(cls, value: str) -> str:
        jsonpath.parse(value)
        return value


@register("json_path_equals", JsonPathEqualsArgs, "The JSON file value at `json_path` equals `expected`.")
def json_path_equals(args: JsonPathEqualsArgs, state: StateView) -> CheckResult:
    document, problem = _load_json(state, args.path)
    if problem:
        return CheckResult(False, problem)
    try:
        actual = jsonpath.resolve(document, args.json_path)
    except jsonpath.JsonPathError as exc:
        return CheckResult(False, f"{args.path}: {exc}")
    ok = values_equal(actual, args.expected)
    verb = "==" if ok else "!="
    return CheckResult(ok, f"{args.path} {args.json_path} = {_short(actual)} {verb} {_short(args.expected)}")


# -- database --------------------------------------------------------------------------------


class SqlScalarArgs(_Args):
    query: str = Field(min_length=1)
    expected: Any


@register("sql_scalar_equals", SqlScalarArgs, "A single-value SQL query returns `expected`.")
def sql_scalar_equals(args: SqlScalarArgs, state: StateView) -> CheckResult:
    actual = _scalar(state, args.query)
    ok = values_equal(actual, args.expected)
    return CheckResult(ok, f"query returned {_short(actual)}, expected {_short(args.expected)}")


class SqlRowCountArgs(_Args):
    query: str = Field(min_length=1)
    expected: int = Field(ge=0)


@register("sql_row_count", SqlRowCountArgs, "A SQL query returns exactly `expected` rows.")
def sql_row_count(args: SqlRowCountArgs, state: StateView) -> CheckResult:
    count = len(state.query(args.query))
    return CheckResult(count == args.expected, f"query returned {count} row(s), expected {args.expected}")


# -- numbers ---------------------------------------------------------------------------------


class NumericCloseArgs(_Args):
    expected: float
    abs_tol: float = Field(default=0.005, ge=0)
    rel_tol: float = Field(default=0.0, ge=0)
    query: str | None = None
    path: str | None = None
    json_path: str | None = None
    pattern: str | None = None

    @model_validator(mode="after")
    def _one_source(self) -> NumericCloseArgs:
        if self.query is not None:
            if self.path or self.json_path or self.pattern:
                raise ValueError("use either `query` or `path` (+ `json_path` or `pattern`), not both")
        elif self.path is not None:
            if (self.json_path is None) == (self.pattern is None):
                raise ValueError("with `path`, give exactly one of `json_path` or `pattern`")
            if self.pattern is not None:
                compiled = re.compile(self.pattern)
                if compiled.groups != 1:
                    raise ValueError("`pattern` must have exactly one capture group")
            if self.json_path is not None:
                jsonpath.parse(self.json_path)
        else:
            raise ValueError("give a value source: `query`, or `path` with `json_path`/`pattern`")
        return self


def _numeric_source(args: NumericCloseArgs, state: StateView) -> tuple[Any, str | None]:
    if args.query is not None:
        return _scalar(state, args.query), None
    assert args.path is not None
    if args.json_path is not None:
        document, problem = _load_json(state, args.path)
        if problem:
            return None, problem
        try:
            return jsonpath.resolve(document, args.json_path), None
        except jsonpath.JsonPathError as exc:
            return None, f"{args.path}: {exc}"
    content = _read_optional(state, args.path)
    if content is None:
        return None, f"{args.path} does not exist"
    assert args.pattern is not None
    match = re.search(args.pattern, content, re.MULTILINE)
    if match is None:
        return None, f"{args.path} has no match for /{args.pattern}/"
    return match.group(1), None


@register("numeric_close", NumericCloseArgs, "A number (from SQL, a JSON path or a regex group) is within tolerance of `expected`.")
def numeric_close(args: NumericCloseArgs, state: StateView) -> CheckResult:
    raw, problem = _numeric_source(args, state)
    if problem:
        return CheckResult(False, problem)
    try:
        actual = float(str(raw).replace(",", "")) if not _is_number(raw) else float(raw)
    except ValueError:
        return CheckResult(False, f"value {_short(raw)} is not a number")
    ok = math.isclose(actual, args.expected, rel_tol=args.rel_tol, abs_tol=args.abs_tol)
    return CheckResult(
        ok, f"value {actual:g} vs expected {args.expected:g} (abs_tol={args.abs_tol:g}, rel_tol={args.rel_tol:g})"
    )


# -- combinators -----------------------------------------------------------------------------


class ManyArgs(_Args):
    of: list[CheckSpec] = Field(min_length=1)


class OneArg(_Args):
    of: CheckSpec


def _combine(results: list[CheckResult], passed: bool, label: str) -> CheckResult:
    errored = any(r.error for r in results) and not passed
    n_pass = sum(r.passed for r in results)
    return CheckResult(passed, f"{label}: {n_pass}/{len(results)} passed", errored, tuple(results))


@register("all_of", ManyArgs, "Every check in `of` passes.", children=lambda a: list(a.of))
def all_of(args: ManyArgs, state: StateView) -> CheckResult:
    results = [evaluate(spec, state) for spec in args.of]
    return _combine(results, all(r.passed for r in results), "all_of")


@register("any_of", ManyArgs, "At least one check in `of` passes.", children=lambda a: list(a.of))
def any_of(args: ManyArgs, state: StateView) -> CheckResult:
    results = [evaluate(spec, state) for spec in args.of]
    return _combine(results, any(r.passed for r in results), "any_of")


@register("not", OneArg, "The check in `of` fails (an evaluation error never counts as a pass).", children=lambda a: [a.of])
def not_(args: OneArg, state: StateView) -> CheckResult:
    inner = evaluate(args.of, state)
    if inner.error:
        return CheckResult(False, f"not: inner check errored ({inner.evidence})", True, (inner,))
    return CheckResult(not inner.passed, f"not: inner {'passed' if inner.passed else 'failed'}", False, (inner,))
