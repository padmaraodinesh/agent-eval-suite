"""Grade a final state against a task's assertions and turn the outcomes into a score."""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from agent_eval.checks import CheckResult, StateView, evaluate
from agent_eval.spec import TaskSpec


@dataclass(frozen=True)
class AssertionOutcome:
    id: str
    check: str
    gate: bool
    invariant: bool
    result: CheckResult

    @property
    def passed(self) -> bool:
        return self.result.passed

    def to_dict(self) -> dict[str, Any]:
        data = {"id": self.id, "check": self.check, "gate": self.gate, **self.result.to_dict()}
        if self.invariant:
            data["invariant"] = True
        return data


@dataclass(frozen=True)
class CriterionScore:
    id: str
    weight: float
    score: float


@dataclass(frozen=True)
class Score:
    value: float
    passed: bool
    gated: bool
    failed_gates: tuple[str, ...] = ()
    criteria: tuple[CriterionScore, ...] = field(default_factory=tuple)


def grade_state(task: TaskSpec, root: Path | str) -> list[AssertionOutcome]:
    state = StateView(root)
    return [
        AssertionOutcome(a.id, a.check, a.gate, a.invariant, evaluate(a, state)) for a in task.assertions
    ]


def score(task: TaskSpec, outcomes: list[AssertionOutcome]) -> Score:
    """Compute the task score.

    * Any failed gate assertion zeroes the task.
    * With a rubric, each criterion earns the fraction of its listed assertions that passed,
      weighted by ``weight``.
    * Without a rubric, the score is the fraction of non-gate assertions that passed (1.0 if
      every assertion is a gate and they all passed).
    """
    by_id = {o.id: o for o in outcomes}
    failed_gates = tuple(o.id for o in outcomes if o.gate and not o.passed)

    criteria: list[CriterionScore] = []
    if task.rubric:
        for criterion in task.rubric:
            hits = [by_id[a].passed for a in criterion.assertions if a in by_id]
            fraction = sum(hits) / len(criterion.assertions)
            criteria.append(CriterionScore(criterion.id, criterion.weight, fraction))
        raw = sum(c.weight * c.score for c in criteria)
    else:
        scored = [o for o in outcomes if not o.gate]
        if scored:
            raw = sum(o.passed for o in scored) / len(scored)
        else:
            raw = 1.0 if outcomes else 0.0

    value = 0.0 if failed_gates else round(min(max(raw, 0.0), 1.0), 6)
    return Score(
        value=value,
        passed=value >= task.pass_threshold - 1e-9 and not failed_gates,
        gated=bool(failed_gates),
        failed_gates=failed_gates,
        criteria=tuple(criteria),
    )
