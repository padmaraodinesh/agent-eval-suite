"""Deterministic, state-based evaluation for tool-using agents."""

from agent_eval.app import AppError, LedgerApp
from agent_eval.checks import CheckResult, StateView, evaluate, register
from agent_eval.lint import Finding, lint
from agent_eval.runner import SuiteResult, TaskResult, run_suite, run_task
from agent_eval.scoring import Score, grade_state, score
from agent_eval.spec import AssertionSpec, CheckSpec, TaskSpec, load_tasks

__version__ = "0.1.0"

__all__ = [
    "AppError",
    "AssertionSpec",
    "CheckResult",
    "CheckSpec",
    "Finding",
    "LedgerApp",
    "Score",
    "StateView",
    "SuiteResult",
    "TaskResult",
    "TaskSpec",
    "evaluate",
    "grade_state",
    "lint",
    "load_tasks",
    "register",
    "run_suite",
    "run_task",
    "score",
]
