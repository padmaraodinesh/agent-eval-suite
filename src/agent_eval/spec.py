"""Task specification models and the YAML loader."""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml
from pydantic import BaseModel, ConfigDict, Field, ValidationError, model_validator


class CheckSpec(BaseModel):
    """One check call: the check name plus its arguments as extra keys.

    YAML form: ``{check: file_exists, path: notes/a.md}``.
    """

    model_config = ConfigDict(extra="allow")

    check: str = Field(min_length=1)

    @property
    def args(self) -> dict[str, Any]:
        return dict(self.model_extra or {})


class AssertionSpec(CheckSpec):
    """A named check over the final state.

    * ``gate``: if it fails, the whole task scores 0.
    * ``invariant``: expected to hold before *and* after the agent runs (collateral-damage
      guard). The linter does not flag it for passing on the initial state.
    * ``derived``: the expected value must be computed by the agent, so it must not appear
      in the instruction.
    """

    id: str = Field(min_length=1)
    description: str = ""
    gate: bool = False
    invariant: bool = False
    derived: bool = False


class Step(BaseModel):
    """One app action. Accepts ``{action: x, args: {...}}`` or the shorthand ``{x: {...}}``."""

    model_config = ConfigDict(extra="forbid")

    action: str
    args: dict[str, Any] = Field(default_factory=dict)

    @model_validator(mode="before")
    @classmethod
    def _shorthand(cls, data: Any) -> Any:
        if isinstance(data, dict) and "action" not in data and len(data) == 1:
            (name, args), = data.items()
            return {"action": name, "args": args or {}}
        return data


class Criterion(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str = Field(min_length=1)
    weight: float = Field(ge=0)
    assertions: list[str] = Field(min_length=1)
    description: str = ""


class TaskSpec(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str = Field(pattern=r"^[a-z0-9][a-z0-9_\-]*$")
    instruction: str = Field(min_length=1)
    fixture: str = "base"
    setup: list[Step] = Field(default_factory=list)
    assertions: list[AssertionSpec] = Field(default_factory=list)
    rubric: list[Criterion] | None = None
    solution: list[Step] = Field(default_factory=list)
    pass_threshold: float = Field(default=1.0, ge=0.0, le=1.0)
    tags: list[str] = Field(default_factory=list)


@dataclass(frozen=True)
class LoadedTask:
    spec: TaskSpec
    source: Path


@dataclass(frozen=True)
class LoadError:
    source: Path
    message: str


@dataclass
class LoadResult:
    tasks: list[LoadedTask] = field(default_factory=list)
    errors: list[LoadError] = field(default_factory=list)

    @property
    def specs(self) -> list[TaskSpec]:
        return [t.spec for t in self.tasks]


def _format_validation_error(exc: ValidationError) -> str:
    parts = []
    for err in exc.errors():
        loc = ".".join(str(p) for p in err["loc"]) or "<root>"
        parts.append(f"{loc}: {err['msg']}")
    return "; ".join(parts)


def load_task_file(path: Path) -> TaskSpec:
    """Parse and validate one task file. Raises ``ValueError`` with a readable message."""
    try:
        data = yaml.safe_load(path.read_text())
    except yaml.YAMLError as exc:
        raise ValueError(f"invalid YAML: {exc}") from exc
    if not isinstance(data, dict):
        raise ValueError("a task file must contain a mapping at the top level")
    try:
        return TaskSpec.model_validate(data)
    except ValidationError as exc:
        raise ValueError(_format_validation_error(exc)) from exc


def load_tasks(directory: Path | str) -> LoadResult:
    """Load every ``*.yaml`` / ``*.yml`` file directly inside ``directory`` (sorted by name).

    Files that fail to parse are collected as errors instead of aborting the load, so the
    linter can report all problems at once.
    """
    directory = Path(directory)
    if not directory.is_dir():
        raise FileNotFoundError(f"task directory not found: {directory}")
    result = LoadResult()
    files = sorted(p for p in directory.iterdir() if p.suffix in {".yaml", ".yml"} and p.is_file())
    for path in files:
        try:
            result.tasks.append(LoadedTask(load_task_file(path), path))
        except ValueError as exc:
            result.errors.append(LoadError(path, str(exc)))
    return result
