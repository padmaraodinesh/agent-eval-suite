"""Turn a fixture directory plus a task's setup steps into a fresh, isolated sandbox."""

from __future__ import annotations

import shutil
import tempfile
from collections.abc import Iterator, Sequence
from contextlib import contextmanager
from pathlib import Path

from agent_eval.app import LedgerApp
from agent_eval.spec import TaskSpec

SEED_FILE = "seed.sql"


class FixtureNotFound(FileNotFoundError):
    pass


def find_fixture(name: str, search_dirs: Sequence[Path]) -> Path:
    for directory in search_dirs:
        candidate = Path(directory) / name
        if candidate.is_dir():
            return candidate
    searched = ", ".join(str(d) for d in search_dirs) or "<none>"
    raise FixtureNotFound(f"fixture {name!r} not found (searched: {searched})")


def materialize(task: TaskSpec, search_dirs: Sequence[Path], dest: Path) -> LedgerApp:
    """Copy the task's fixture into ``dest``, build ``app.db`` from ``seed.sql`` and run setup.

    The returned app has an empty action log, so setup steps never count as agent actions.
    """
    source = find_fixture(task.fixture, search_dirs)
    shutil.copytree(source, dest, dirs_exist_ok=True)
    seed_path = dest / SEED_FILE
    seed_sql = seed_path.read_text() if seed_path.exists() else ""
    seed_path.unlink(missing_ok=True)
    app = LedgerApp.create(dest, seed_sql)
    for step in task.setup:
        app.apply(step.action, **step.args)
    app.log.clear()
    return app


@contextmanager
def sandbox(task: TaskSpec, search_dirs: Sequence[Path]) -> Iterator[LedgerApp]:
    """Yield an app over a temporary sandbox that is deleted afterwards."""
    with tempfile.TemporaryDirectory(prefix=f"agent-eval-{task.id}-") as tmp:
        yield materialize(task, search_dirs, Path(tmp) / "state")
