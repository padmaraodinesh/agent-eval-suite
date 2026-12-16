from __future__ import annotations

import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from agent_eval.app import LedgerApp  # noqa: E402

TASKS_DIR = ROOT / "tasks"
FIXTURES = [TASKS_DIR / "fixtures"]
BAD_TASKS_DIR = ROOT / "examples" / "bad_tasks"


@pytest.fixture
def app(tmp_path: Path) -> LedgerApp:
    """A sandbox built from the base fixture's seed data."""
    seed = (FIXTURES[0] / "base" / "seed.sql").read_text()
    instance = LedgerApp.create(tmp_path / "state", seed)
    (instance.root / "config.json").write_text('{"currency": "USD", "owner": "demo"}\n')
    return instance
