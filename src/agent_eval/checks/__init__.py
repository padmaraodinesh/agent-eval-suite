"""Assertion DSL: a registry of checks over sandbox state."""

from agent_eval.checks import builtin as _builtin  # noqa: F401  (registers the built-in checks)
from agent_eval.checks.registry import (
    REGISTRY,
    CheckDef,
    CheckError,
    CheckResult,
    StateView,
    evaluate,
    iter_problems,
    register,
)

__all__ = [
    "REGISTRY",
    "CheckDef",
    "CheckError",
    "CheckResult",
    "StateView",
    "evaluate",
    "iter_problems",
    "register",
]
