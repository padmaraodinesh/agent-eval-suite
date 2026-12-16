"""Command-line interface: ``agent-eval lint``, ``agent-eval run``, ``agent-eval checks``."""

from __future__ import annotations

from enum import Enum
from pathlib import Path
from typing import Annotated, Optional

import typer
from rich.console import Console
from rich.markup import escape
from rich.table import Table

from agent_eval.agents import load_agent
from agent_eval.checks import REGISTRY
from agent_eval.lint import has_errors, lint
from agent_eval.report import findings_json, findings_markdown, suite_json, suite_markdown
from agent_eval.runner import run_suite
from agent_eval.spec import load_tasks

app = typer.Typer(add_completion=False, no_args_is_help=True, help="Grade agents on final application state.")
console = Console()


class Format(str, Enum):
    text = "text"
    json = "json"
    markdown = "markdown"


TasksDir = Annotated[Path, typer.Argument(help="Directory of task YAML files.", exists=True, file_okay=False)]
FixturesOpt = Annotated[
    Optional[list[Path]],
    typer.Option("--fixtures", "-f", help="Extra fixture directory (repeatable). <tasks>/fixtures is always searched."),
]


def _fixture_dirs(tasks_dir: Path, extra: list[Path] | None) -> list[Path]:
    return [tasks_dir / "fixtures", *(extra or [])]


@app.command("lint")
def lint_cmd(
    tasks_dir: TasksDir,
    fixtures: FixturesOpt = None,
    fmt: Annotated[Format, typer.Option("--format", help="Output format.")] = Format.text,
    strict: Annotated[bool, typer.Option(help="Exit non-zero on warnings too.")] = False,
) -> None:
    """Check task specs for authoring mistakes. Exits 1 if any error is found."""
    loaded = load_tasks(tasks_dir)
    findings = lint(loaded, _fixture_dirs(tasks_dir, fixtures))
    if fmt is Format.json:
        typer.echo(findings_json(findings), nl=False)
    elif fmt is Format.markdown:
        typer.echo(findings_markdown(findings), nl=False)
    else:
        console.print(f"linted {len(loaded.tasks)} task(s) in {tasks_dir} ({len(loaded.errors)} unparsable)")
        for f in findings:
            style = "red" if f.severity == "error" else "yellow"
            console.print(
                f"[{style}]{f.severity:<7}[/] {f.code} {f.rule:<28} {escape(f.source)}: {escape(f.message)}",
                highlight=False,
                soft_wrap=True,
            )
    errors = sum(f.severity == "error" for f in findings)
    warnings = len(findings) - errors
    if fmt is Format.text:
        console.print(f"{errors} error(s), {warnings} warning(s)")
    if has_errors(findings) or (strict and findings):
        raise typer.Exit(1)


@app.command("run")
def run_cmd(
    tasks_dir: TasksDir,
    agent: Annotated[str, typer.Option("--agent", "-a", help="reference | sloppy | noop | module:function")] = "reference",
    fixtures: FixturesOpt = None,
    json_out: Annotated[Optional[Path], typer.Option("--json", help="Write the JSON report here.")] = None,
    md_out: Annotated[Optional[Path], typer.Option("--markdown", help="Write the Markdown report here.")] = None,
    skip_lint: Annotated[bool, typer.Option(help="Run even if the linter reports errors.")] = False,
    only: Annotated[Optional[list[str]], typer.Option("--task", "-t", help="Run only these task ids.")] = None,
) -> None:
    """Run an agent on every task and grade the final state."""
    try:
        agent_fn = load_agent(agent)
    except ValueError as exc:
        raise typer.BadParameter(str(exc), param_hint="--agent") from exc
    loaded = load_tasks(tasks_dir)
    fixture_dirs = _fixture_dirs(tasks_dir, fixtures)
    if not skip_lint:
        findings = lint(loaded, fixture_dirs)
        if has_errors(findings):
            console.print("[red]Lint errors found; fix them or pass --skip-lint.[/]")
            console.print(escape(findings_markdown([f for f in findings if f.severity == "error"])))
            raise typer.Exit(2)
    tasks = loaded.specs
    if only:
        unknown = set(only) - {t.id for t in tasks}
        if unknown:
            raise typer.BadParameter(f"unknown task id(s): {', '.join(sorted(unknown))}", param_hint="--task")
        tasks = [t for t in tasks if t.id in only]

    suite = run_suite(tasks, agent_fn, fixture_dirs, agent)

    table = Table(title=f"agent={agent}")
    for col, justify in (("task", "left"), ("score", "right"), ("pass", "center"), ("failed", "left"), ("note", "left")):
        table.add_column(col, justify=justify, overflow="fold")  # type: ignore[arg-type]
    for r in suite.results:
        failed = ", ".join(o.id for o in r.outcomes if not o.passed) or "-"
        mark = "[green]yes[/]" if r.score.passed else "[red]no[/]"
        table.add_row(r.task_id, f"{r.score.value:.2f}", mark, escape(failed), escape(r.agent_error or r.note or ""))
    console.print(table)
    passed = sum(r.score.passed for r in suite.results)
    console.print(
        f"passed {passed}/{len(suite.results)} ({suite.pass_rate:.1%}), mean score {suite.mean_score:.3f}, "
        f"gated {sum(r.score.gated for r in suite.results)}"
    )
    if json_out:
        json_out.write_text(suite_json(suite))
    if md_out:
        md_out.write_text(suite_markdown(suite))


@app.command("checks")
def checks_cmd() -> None:
    """List the registered checks."""
    table = Table(title="registered checks")
    table.add_column("check")
    table.add_column("arguments")
    table.add_column("description", overflow="fold")
    for name in sorted(REGISTRY):
        definition = REGISTRY[name]
        args = ", ".join(definition.args_model.model_fields)
        table.add_row(name, args, definition.description)
    console.print(table)


def main() -> None:
    app()


if __name__ == "__main__":
    main()
