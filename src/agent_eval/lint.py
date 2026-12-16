"""Rule-based task linter (a "QA reviewer" for task authors).

Static rules look at the spec only. State rules build the initial sandbox and evaluate the
assertions against it, and replay the reference solution to prove the task is solvable.
"""

from __future__ import annotations

import math
import re
from collections import Counter
from collections.abc import Iterator, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from agent_eval.agents import reference_agent
from agent_eval.checks import iter_problems
from agent_eval.runner import run_task
from agent_eval.sandbox import FixtureNotFound, find_fixture, sandbox
from agent_eval.scoring import grade_state
from agent_eval.spec import CheckSpec, LoadResult, TaskSpec

ERROR = "error"
WARNING = "warning"

RULES: dict[str, tuple[str, str]] = {
    "AE000": ("schema", ERROR),
    "AE001": ("no-state-assertions", ERROR),
    "AE002": ("unknown-check", ERROR),
    "AE003": ("invalid-args", ERROR),
    "AE004": ("duplicate-task-id", ERROR),
    "AE005": ("rubric-weights", ERROR),
    "AE006": ("rubric-unknown-assertion", ERROR),
    "AE007": ("unscored-assertion", WARNING),
    "AE008": ("trivially-satisfied", ERROR),
    "AE009": ("assertion-passes-initially", WARNING),
    "AE010": ("instruction-leaks-answer", ERROR),
    "AE011": ("missing-fixture", ERROR),
    "AE012": ("reference-solution-fails", ERROR),
    "AE013": ("assertion-errors", ERROR),
    "AE014": ("invariant-fails-initially", WARNING),
    "AE015": ("no-reference-solution", WARNING),
    "AE016": ("duplicate-assertion-id", ERROR),
    "AE017": ("setup-fails", ERROR),
}


@dataclass(frozen=True)
class Finding:
    code: str
    task_id: str | None
    source: str
    message: str

    @property
    def rule(self) -> str:
        return RULES[self.code][0]

    @property
    def severity(self) -> str:
        return RULES[self.code][1]

    def to_dict(self) -> dict[str, Any]:
        return {
            "code": self.code,
            "rule": self.rule,
            "severity": self.severity,
            "task_id": self.task_id,
            "source": self.source,
            "message": self.message,
        }


def _expected_values(spec: CheckSpec) -> Iterator[Any]:
    """Yield literal answers in a check tree (``expected`` and ``text`` arguments)."""
    for key, value in spec.args.items():
        if key in {"expected", "text"}:
            yield value
        elif key == "of":
            children = value if isinstance(value, list) else [value]
            for child in children:
                if isinstance(child, dict) and "check" in child:
                    yield from _expected_values(CheckSpec.model_validate(child))


def _renderings(value: Any) -> set[str]:
    if isinstance(value, bool) or value is None:
        return set()
    if isinstance(value, (int, float)):
        number = float(value)
        forms = {f"{number:.2f}", f"{number:g}", f"{number:,.2f}"}
        if number.is_integer():
            forms.add(str(int(number)))
        return forms
    if isinstance(value, str) and len(value.strip()) >= 2:
        return {value.strip()}
    return set()


def _leaks(instruction: str, value: Any) -> str | None:
    for form in sorted(_renderings(value), key=len, reverse=True):
        if re.search(rf"(?<![\w.]){re.escape(form)}(?![\w]|\.\d)", instruction, re.IGNORECASE):
            return form
    return None


def _static_rules(task: TaskSpec, source: str) -> Iterator[Finding]:
    tid = task.id

    def find(code: str, message: str) -> Finding:
        return Finding(code, tid, source, message)

    if not any(not a.invariant for a in task.assertions):
        yield find("AE001", "no assertions check the outcome of the task" if task.assertions else "task has no assertions")

    for aid, n in Counter(a.id for a in task.assertions).items():
        if n > 1:
            yield find("AE016", f"assertion id {aid!r} is used {n} times")

    for assertion in task.assertions:
        for kind, message in iter_problems(assertion):
            yield find("AE002" if kind == "unknown" else "AE003", f"{assertion.id}: {message}")

    if task.rubric:
        total = sum(c.weight for c in task.rubric)
        if not math.isclose(total, 1.0, abs_tol=1e-6):
            yield find("AE005", f"rubric weights sum to {total:g}, expected 1")
        known = {a.id for a in task.assertions}
        referenced: set[str] = set()
        for criterion in task.rubric:
            for ref in criterion.assertions:
                referenced.add(ref)
                if ref not in known:
                    yield find("AE006", f"criterion {criterion.id!r} references unknown assertion {ref!r}; it can never score")
        for assertion in task.assertions:
            if assertion.id not in referenced and not assertion.gate:
                yield find("AE007", f"assertion {assertion.id!r} is neither a gate nor used by any rubric criterion")

    for assertion in task.assertions:
        if not assertion.derived:
            continue
        for value in _expected_values(assertion):
            form = _leaks(task.instruction, value)
            if form is not None:
                yield find("AE010", f"instruction contains {form!r}, the expected value of derived assertion {assertion.id!r}")

    if not task.solution:
        yield find("AE015", "no reference solution; solvability is not verified")


def _state_rules(task: TaskSpec, source: str, fixture_dirs: Sequence[Path]) -> Iterator[Finding]:
    tid = task.id
    try:
        find_fixture(task.fixture, fixture_dirs)
    except FixtureNotFound as exc:
        yield Finding("AE011", tid, source, str(exc))
        return
    try:
        with sandbox(task, fixture_dirs) as app:
            outcomes = grade_state(task, app.root)
    except Exception as exc:  # noqa: BLE001 - setup steps come from user YAML
        yield Finding("AE017", tid, source, f"setup failed: {type(exc).__name__}: {exc}")
        return

    errored = {o.id for o in outcomes if o.result.error}
    for o in outcomes:
        if o.id in errored:
            yield Finding("AE013", tid, source, f"{o.id}: {o.result.evidence}")

    outcome_checks = [o for o in outcomes if not o.invariant and o.id not in errored]
    if outcome_checks and all(o.passed for o in outcome_checks) and not errored:
        yield Finding("AE008", tid, source, "every outcome assertion already passes on the initial state; a no-op agent would pass")
    else:
        for o in outcome_checks:
            if o.passed:
                yield Finding("AE009", tid, source, f"{o.id} already passes on the initial state ({o.result.evidence}); mark it invariant if intended")
    for o in outcomes:
        if o.invariant and not o.passed and o.id not in errored:
            yield Finding("AE014", tid, source, f"invariant {o.id} does not hold on the initial state ({o.result.evidence})")

    if task.solution and not errored:
        result = run_task(task, reference_agent, fixture_dirs)
        if not result.score.passed:
            failing = [o.id for o in result.outcomes if not o.passed]
            detail = result.agent_error or f"failing: {', '.join(failing) or 'score below threshold'}"
            yield Finding("AE012", tid, source, f"reference solution scores {result.score.value:.2f} ({detail})")


def lint(loaded: LoadResult, fixture_dirs: Sequence[Path], state_checks: bool = True) -> list[Finding]:
    """Return every finding for a loaded task directory, sorted by source then code."""
    findings: list[Finding] = [Finding("AE000", None, e.source.name, e.message) for e in loaded.errors]

    ids = Counter(t.spec.id for t in loaded.tasks)
    for item in loaded.tasks:
        source = item.source.name
        if ids[item.spec.id] > 1:
            others = sorted(t.source.name for t in loaded.tasks if t.spec.id == item.spec.id and t is not item)
            findings.append(Finding("AE004", item.spec.id, source, f"task id also used in {', '.join(others)}"))
        static = list(_static_rules(item.spec, source))
        findings.extend(static)
        broken_spec = any(f.code in {"AE002", "AE003"} for f in static)
        if state_checks and not broken_spec:
            findings.extend(_state_rules(item.spec, source, fixture_dirs))

    return sorted(findings, key=lambda f: (f.source, f.code, f.message))


def has_errors(findings: Sequence[Finding]) -> bool:
    return any(f.severity == ERROR for f in findings)
