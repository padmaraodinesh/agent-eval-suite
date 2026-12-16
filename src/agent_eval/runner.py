"""Run agents on tasks in isolated sandboxes and grade the resulting state."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from agent_eval.agents import Agent
from agent_eval.sandbox import sandbox
from agent_eval.scoring import AssertionOutcome, Score, grade_state, score
from agent_eval.spec import TaskSpec


@dataclass(frozen=True)
class TaskResult:
    task_id: str
    score: Score
    outcomes: tuple[AssertionOutcome, ...]
    actions: int
    agent_error: str | None = None
    note: str | None = None

    def to_dict(self) -> dict[str, Any]:
        data: dict[str, Any] = {
            "task_id": self.task_id,
            "score": round(self.score.value, 4),
            "passed": self.score.passed,
            "gated": self.score.gated,
            "actions": self.actions,
            "assertions": [o.to_dict() for o in self.outcomes],
        }
        if self.score.criteria:
            data["criteria"] = [
                {"id": c.id, "weight": c.weight, "score": round(c.score, 4)} for c in self.score.criteria
            ]
        if self.agent_error:
            data["agent_error"] = self.agent_error
        if self.note:
            data["note"] = self.note
        return data


@dataclass(frozen=True)
class SuiteResult:
    agent: str
    results: tuple[TaskResult, ...] = field(default_factory=tuple)

    @property
    def pass_rate(self) -> float:
        return sum(r.score.passed for r in self.results) / len(self.results) if self.results else 0.0

    @property
    def mean_score(self) -> float:
        return sum(r.score.value for r in self.results) / len(self.results) if self.results else 0.0

    def to_dict(self) -> dict[str, Any]:
        return {
            "agent": self.agent,
            "tasks": len(self.results),
            "passed": sum(r.score.passed for r in self.results),
            "pass_rate": round(self.pass_rate, 4),
            "mean_score": round(self.mean_score, 4),
            "gated": sum(r.score.gated for r in self.results),
            "results": [r.to_dict() for r in self.results],
        }


def run_task(task: TaskSpec, agent: Agent, fixture_dirs: Sequence[Path]) -> TaskResult:
    """Run ``agent`` on a fresh copy of the task's initial state, then grade that state.

    An agent exception is recorded, not raised: whatever state the agent left behind is
    still graded, exactly as if a real agent had crashed mid-task.
    """
    with sandbox(task, fixture_dirs) as app:
        error: str | None = None
        note: str | None = None
        try:
            returned = agent(task, app)
            note = str(returned) if returned is not None else None
        except Exception as exc:  # noqa: BLE001 - any agent failure is a result, not a crash
            error = f"{type(exc).__name__}: {exc}"
        outcomes = grade_state(task, app.root)
        return TaskResult(
            task_id=task.id,
            score=score(task, outcomes),
            outcomes=tuple(outcomes),
            actions=len(app.log),
            agent_error=error,
            note=note,
        )


def run_suite(
    tasks: Sequence[TaskSpec], agent: Agent, fixture_dirs: Sequence[Path], agent_name: str
) -> SuiteResult:
    return SuiteResult(agent_name, tuple(run_task(t, agent, fixture_dirs) for t in tasks))
