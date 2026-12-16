# agent-eval-suite

A deterministic evaluation harness for tool-using and computer-use agents. Each task starts
from a fixed application state, the agent acts on a small bundled app, and the grader checks
the **final state** (SQLite rows, files, JSON) against declarative assertions. The agent's
transcript is never graded. That makes scores reproducible, hard to game by "saying the right
thing", and indifferent to *how* the agent reached the result. A rule-based linter reviews the
tasks themselves, because a badly written task (already true at the start, leaking its answer,
misspelled check) quietly corrupts every number downstream.

This is a personal, from-scratch implementation of an approach I have used for agent
evaluation, written for this portfolio.

## Features

- **Task specs in YAML**, validated with pydantic: id, instruction, initial-state fixture plus
  optional setup steps, assertions, an optional weighted rubric, and a reference solution.
- **Assertion DSL** with a check registry: `file_exists`, `file_contains`, `file_matches`
  (regex), `json_path_equals`, `sql_scalar_equals`, `sql_row_count`, `numeric_close` (from SQL,
  a JSON path or a regex group), `glob_count`, and the combinators `all_of`, `any_of`, `not`.
  Every check returns pass/fail plus a line of evidence. New checks are one decorated function
  with a pydantic argument model.
- **Scoring** with hard gates (a failed gate zeroes the task) and partial credit (weighted rubric
  criteria, or the fraction of non-gate assertions when there is no rubric).
- **Task linter** with 18 rules, including: no outcome assertions, assertions already true on
  the initial state, duplicate ids, unknown checks and invalid arguments, rubric weights not
  summing to 1, rubric criteria pointing at missing assertions, instructions that leak a
  derived answer, SQL that errors, and a reference solution that does not actually pass.
- **Isolated runner**: every task runs in a fresh temp sandbox copied from its fixture; the
  fixture directory is never modified. Agent exceptions are recorded and the partial state is
  still graded.
- **Bundled agents**: `reference` (oracle that replays the task's solution), `sloppy` (replays
  the solution with one deterministic, realistic defect), `noop`, or any `module:function`.
- **Reports** as a terminal table, JSON and Markdown. Reports contain no timestamps, so two runs
  produce byte-identical JSON (there is a test for this).

## Install

```bash
pip install -e .
# or, for development
pip install -e . pytest
```

Requires Python 3.10+. Runtime dependencies: pydantic, PyYAML, typer, rich.

## Quickstart

```bash
agent-eval checks                                  # list registered checks
agent-eval lint tasks                              # lint the 18 example tasks
agent-eval run tasks --agent reference             # oracle: should pass everything
agent-eval run tasks --agent sloppy --json reports/sloppy.json --markdown reports/sloppy.md
agent-eval run tasks --agent noop                  # baseline: should pass nothing
agent-eval lint examples/bad_tasks --fixtures tasks/fixtures   # intentionally broken tasks
agent-eval run tasks --agent my_package.my_agent:run          # your own agent
```

`run` lints first and refuses to run (exit 2) if there are lint errors, unless `--skip-lint`.

## A task

```yaml
id: complete-taxes-todo
instruction: Mark the 'file taxes' todo as done.
solution:
  - complete_todo: {id: 1}
assertions:
  - id: taxes_done
    check: sql_scalar_equals
    query: "SELECT done FROM todos WHERE title = 'file taxes'"
    expected: 1
  - id: other_todos_untouched        # collateral-damage guard
    gate: true
    invariant: true
    check: sql_scalar_equals
    query: "SELECT group_concat(id || ':' || done, ',') FROM (SELECT id, done FROM todos WHERE title != 'file taxes' ORDER BY id)"
    expected: "2:0,3:1,4:1,5:0"
```

Assertion flags:

| flag | meaning |
|---|---|
| `gate` | if it fails, the task scores 0 |
| `invariant` | must hold before and after the agent runs; the linter does not flag it for passing on the initial state |
| `derived` | the agent has to compute the expected value, so it must not appear in the instruction |

An agent is any callable `(task, app) -> str | None` that reads `task.instruction` and changes
state through `app.apply(action, **args)`.

The bundled app ("Ledger") keeps expenses, budgets and todos in SQLite, plus `config.json`,
notes and exports as files. Its actions are `add_expense`, `update_expense`, `delete_expense`,
`rename_category`, `set_budget`, `add_todo`, `complete_todo`, `delete_todo`, `write_file`,
`append_file`, `move_file`, `delete_file`, `set_config` and `export_month`. All file actions
are confined to the sandbox, and the grader opens the database read-only.

## Example output

All numbers below come from running the commands in this repo (18 tasks in `tasks/`).

| agent | passed | pass rate | mean score | zeroed by a gate |
|---|---:|---:|---:|---:|
| reference | 18/18 | 100.0% | 1.000 | 0 |
| sloppy | 0/18 | 0.0% | 0.067 | 11 |
| noop | 0/18 | 0.0% | 0.000 | 9 |

`agent-eval run tasks --agent sloppy --markdown reports/sloppy.md` (excerpt):

| task | score | pass | failed assertions | note |
|---|---:|:---:|---|---|
| add-expense | 0.00 | no | amount_correct | mutation=round_numbers |
| remove-duplicate-charge | 0.00 | no | one_coffee_left (gate) | AppError: no expense with id 24 |
| recategorize-rides | 0.50 | no | uber_in_transport | mutation=typo_in_name |
| set-food-budget | 0.00 | no | food_budget, other_budgets_untouched (gate) | mutation=typo_in_name |
| complete-taxes-todo | 0.00 | no | taxes_done, other_todos_untouched (gate) | mutation=off_by_one_ids |
| write-meeting-note | 0.20 | no | date_line, action_item | mutation=truncate_text |
| purge-early-january | 0.00 | no | none_before_cutoff, later_expenses_kept (gate) | mutation=off_by_one_ids |
| rename-fun-category | 0.50 | no | entertainment_expenses, budget_renamed | mutation=typo_in_name |

Evidence from the JSON report for `complete-taxes-todo`, where the off-by-one agent completed
the wrong todo:

```json
{
  "id": "other_todos_untouched",
  "check": "sql_scalar_equals",
  "gate": true,
  "passed": false,
  "evidence": "query returned '2:1,3:1,4:1,5:0', expected '2:0,3:1,4:1,5:0'",
  "invariant": true
}
```

`agent-eval lint examples/bad_tasks --fixtures tasks/fixtures` on seven intentionally broken
task files:

```text
linted 6 task(s) in examples/bad_tasks (1 unparsable)
error   AE001 no-state-assertions          b1-only-invariants.yaml: no assertions check the outcome of the task
error   AE004 duplicate-task-id            b2-already-true.yaml: task id also used in b5-duplicate-and-bad-sql.yaml
error   AE008 trivially-satisfied          b2-already-true.yaml: every outcome assertion already passes on the initial state; a no-op agent would pass
warning AE015 no-reference-solution        b2-already-true.yaml: no reference solution; solvability is not verified
error   AE002 unknown-check                b3-typo-and-weights.yaml: exists: unknown check 'file_exsts' (known: all_of, any_of, file_contains, file_exists, file_matches, glob_count, json_path_equals, not, numeric_close, sql_row_count, sql_scalar_equals)
error   AE005 rubric-weights               b3-typo-and-weights.yaml: rubric weights sum to 0.8, expected 1
error   AE006 rubric-unknown-assertion     b3-typo-and-weights.yaml: criterion 'numbers' references unknown assertion 'totl'; it can never score
warning AE007 unscored-assertion           b3-typo-and-weights.yaml: assertion 'total' is neither a gate nor used by any rubric criterion
error   AE010 instruction-leaks-answer     b4-leaky-instruction.yaml: instruction contains '4241.60', the expected value of derived assertion 'total_value'
error   AE004 duplicate-task-id            b5-duplicate-and-bad-sql.yaml: task id also used in b2-already-true.yaml
error   AE013 assertion-errors             b5-duplicate-and-bad-sql.yaml: gym_gone: sql_scalar_equals: SQL error: no such table: todo
error   AE012 reference-solution-fails     b6-wrong-expected.yaml: reference solution scores 0.00 (failing: food_total)
error   AE000 schema                       b7-not-yaml-task.yaml: id: String should match pattern '^[a-z0-9][a-z0-9_\-]*$'; instruction: String should have at least 1 character; assertions: Input should be a valid list
11 error(s), 2 warning(s)
```

Two things the tooling caught while I was writing the example tasks:

- The linter flagged my own `purge-early-january` task: I had typed the wrong expected sum
  for the rows that must survive, so the invariant failed on the initial state (AE014) and
  the reference solution scored 0 (AE012).
- The sloppy agent found a loophole in `archive-trip-note`. The "deleted outright" branch of
  an `any_of` only checked that two paths were absent, so moving the note to a misspelled
  `notes/archive/trip.m` passed with 1.00. I added `glob_count` and now require that nothing
  but the grocery note is left under `notes/` in that branch.

On this machine `agent-eval run tasks` takes about 0.5 s and the full test suite about 1.2 s.

## Design decisions

- **Grade state, not transcripts.** Assertions run on the database and files after the agent
  stops. A test shows two different action sequences reaching the same state get the same score.
- **Spec errors versus agent errors.** A missing file or wrong value is a plain failure. A bad
  SQL query or a path that escapes the sandbox is `error: true`, which the linter reports as a
  broken task. `not` never turns an errored check into a pass.
- **Invariants as first-class assertions.** Most agent damage is collateral (editing the wrong
  row, creating a stray budget). Invariants make that a gate, and the linter checks that they
  really hold on the initial state.
- **Derived values are declared.** Leak detection only fires for assertions marked `derived`,
  so a task can legitimately say "record a 42.50 expense" and also assert 42.50.
- **The linter runs the task.** Static rules miss a wrong expected value. Building the initial
  sandbox (trivial-pass and invariant checks) and replaying the reference solution
  (solvability check) catch it.
- **Deterministic sloppy agent.** It picks one defect per task (off-by-one id, rounded number,
  truncated text, typo in a name, or skipping the last step) from those that change the plan,
  using sha256 of the task id, so its results do not depend on `PYTHONHASHSEED`.
- **Money as integer cents** in the database, to keep equality checks exact.

## Limitations

- The bundled app is a toy. Real computer-use environments (browsers, desktops) need a state
  extractor that turns the environment into files and tables before these checks can run.
- The reference agent is an oracle replaying a scripted solution. It validates the tasks and
  the grader; it is not a model-driven agent. No LLM agent is included (no network or API keys).
- The JSONPath support is a small subset (`$`, `.key`, `['key']`, `[index]`), without
  wildcards or filters.
- Leak detection matches literal renderings of numbers and strings. It does not catch an
  answer given in words or as a hint ("about four thousand").
- Tasks run sequentially; there is no parallel runner or timeout for agent calls.

## Tests

```bash
PYTHONPATH=src python -m pytest -q
```

## License

MIT, see [LICENSE](LICENSE).
