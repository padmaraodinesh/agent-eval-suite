"""Built-in agents and agent loading.

An agent is any callable ``(task, app) -> str | None``. It should read ``task.instruction``
and change state through ``app.apply(...)``; the optional return value is a free-text note
copied into the report. The reference agent is an oracle that replays the task's
``solution`` steps: it proves every task is solvable and that the grader agrees.
"""

from __future__ import annotations

import hashlib
import importlib
from collections.abc import Callable
from typing import Any

from agent_eval.app import LedgerApp
from agent_eval.spec import Step, TaskSpec

Agent = Callable[[TaskSpec, LedgerApp], "str | None"]


def _replay(steps: list[Step], app: LedgerApp) -> None:
    for step in steps:
        app.apply(step.action, **step.args)


def reference_agent(task: TaskSpec, app: LedgerApp) -> str | None:
    _replay(task.solution, app)
    return None


def noop_agent(task: TaskSpec, app: LedgerApp) -> str | None:
    return "did nothing"


def _map_args(steps: list[Step], fn: Callable[[str, Any], Any]) -> list[Step]:
    return [Step(action=s.action, args={k: fn(k, v) for k, v in s.args.items()}) for s in steps]


def _skip_last(steps: list[Step]) -> list[Step]:
    return steps[:-1]


def _round_numbers(steps: list[Step]) -> list[Step]:
    return _map_args(steps, lambda k, v: float(round(v)) if isinstance(v, float) else v)


def _off_by_one_ids(steps: list[Step]) -> list[Step]:
    return _map_args(steps, lambda k, v: v + 1 if k == "id" and isinstance(v, int) else v)


def _truncate_text(steps: list[Step]) -> list[Step]:
    return _map_args(steps, lambda k, v: v.splitlines(keepends=True)[0] if k == "text" and isinstance(v, str) and v else v)


_NAME_KEYS = ("category", "title", "value", "new", "dst", "path")


def _typo_in_name(steps: list[Step]) -> list[Step]:
    """Drop the last character of the first name-like string argument in the plan."""
    for i, step in enumerate(steps):
        for key in _NAME_KEYS:
            value = step.args.get(key)
            if isinstance(value, str) and len(value) > 1:
                changed = Step(action=step.action, args={**step.args, key: value[:-1]})
                return [*steps[:i], changed, *steps[i + 1 :]]
    return steps


MUTATIONS: dict[str, Callable[[list[Step]], list[Step]]] = {
    "off_by_one_ids": _off_by_one_ids,
    "round_numbers": _round_numbers,
    "truncate_text": _truncate_text,
    "typo_in_name": _typo_in_name,
    "skip_last_step": _skip_last,
}


def _stable_index(task_id: str, n: int) -> int:
    return int(hashlib.sha256(task_id.encode()).hexdigest(), 16) % n


def pick_mutation(task: TaskSpec) -> str:
    """Pick one mutation that actually changes this task's plan.

    The choice is stable per task id (sha256, so it does not depend on PYTHONHASHSEED).
    ``skip_last_step`` is only used when no other mutation applies.
    """
    applicable = [
        name for name, fn in MUTATIONS.items() if name != "skip_last_step" and fn(task.solution) != task.solution
    ]
    if not applicable:
        return "skip_last_step"
    return applicable[_stable_index(task.id, len(applicable))]


def sloppy_agent(task: TaskSpec, app: LedgerApp) -> str | None:
    """Replays the solution with one realistic, deterministic defect."""
    name = pick_mutation(task)
    _replay(MUTATIONS[name](task.solution), app)
    return f"mutation={name}"


AGENTS: dict[str, Agent] = {
    "reference": reference_agent,
    "sloppy": sloppy_agent,
    "noop": noop_agent,
}


def load_agent(name: str) -> Agent:
    """Return a built-in agent by name, or import ``package.module:function``."""
    if name in AGENTS:
        return AGENTS[name]
    if ":" not in name:
        raise ValueError(f"unknown agent {name!r}; use one of {sorted(AGENTS)} or 'module:function'")
    module_name, _, attr = name.partition(":")
    try:
        module = importlib.import_module(module_name)
    except ImportError as exc:
        raise ValueError(f"cannot import agent module {module_name!r}: {exc}") from exc
    agent = getattr(module, attr, None)
    if not callable(agent):
        raise ValueError(f"{name!r} is not a callable agent")
    return agent
