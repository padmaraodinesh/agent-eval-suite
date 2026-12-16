"""JSON and Markdown renderings of suite results and lint findings."""

from __future__ import annotations

import json
from collections.abc import Sequence

from agent_eval.lint import Finding
from agent_eval.runner import SuiteResult


def suite_json(suite: SuiteResult) -> str:
    return json.dumps(suite.to_dict(), indent=2, sort_keys=False) + "\n"


def _cell(text: str) -> str:
    return text.replace("|", "\\|").replace("\n", " ")


def suite_markdown(suite: SuiteResult) -> str:
    passed = sum(r.score.passed for r in suite.results)
    lines = [
        f"# agent-eval report: `{suite.agent}`",
        "",
        f"- tasks: {len(suite.results)}",
        f"- passed: {passed} ({suite.pass_rate:.1%})",
        f"- mean score: {suite.mean_score:.3f}",
        f"- zeroed by a failed gate: {sum(r.score.gated for r in suite.results)}",
        "",
        "| task | score | pass | failed assertions | note |",
        "|---|---:|:---:|---|---|",
    ]
    for r in suite.results:
        failed = ", ".join(
            f"{o.id}{' (gate)' if o.gate else ''}" for o in r.outcomes if not o.passed
        ) or "-"
        note = r.agent_error or r.note or ""
        mark = "yes" if r.score.passed else "no"
        lines.append(f"| {r.task_id} | {r.score.value:.2f} | {mark} | {_cell(failed)} | {_cell(note)} |")
    return "\n".join(lines) + "\n"


def findings_json(findings: Sequence[Finding]) -> str:
    return json.dumps([f.to_dict() for f in findings], indent=2) + "\n"


def findings_markdown(findings: Sequence[Finding]) -> str:
    if not findings:
        return "No lint findings.\n"
    lines = ["| severity | code | rule | file | message |", "|---|---|---|---|---|"]
    for f in findings:
        lines.append(f"| {f.severity} | {f.code} | {f.rule} | {f.source} | {_cell(f.message)} |")
    return "\n".join(lines) + "\n"
