from agent_eval.checks import CheckResult
from agent_eval.scoring import AssertionOutcome, score
from agent_eval.spec import TaskSpec


def outcome(aid: str, passed: bool, gate: bool = False) -> AssertionOutcome:
    return AssertionOutcome(aid, "x", gate, False, CheckResult(passed, ""))


def task(**extra) -> TaskSpec:
    return TaskSpec.model_validate({"id": "t", "instruction": "do it", **extra})


def test_failed_gate_zeroes_score() -> None:
    result = score(task(), [outcome("g", False, gate=True), outcome("a", True), outcome("b", True)])
    assert result.value == 0.0 and result.gated and result.failed_gates == ("g",)
    assert not result.passed


def test_partial_credit_without_rubric() -> None:
    result = score(task(), [outcome("g", True, gate=True), outcome("a", True), outcome("b", False)])
    assert result.value == 0.5 and not result.passed


def test_weighted_rubric_and_threshold() -> None:
    spec = task(
        pass_threshold=0.75,
        rubric=[
            {"id": "c1", "weight": 0.8, "assertions": ["a", "b"]},
            {"id": "c2", "weight": 0.2, "assertions": ["c"]},
        ],
    )
    result = score(spec, [outcome("a", True), outcome("b", True), outcome("c", False)])
    assert result.value == 0.8 and result.passed
    result = score(spec, [outcome("a", True), outcome("b", False), outcome("c", True)])
    assert result.value == 0.6 and not result.passed


def test_all_gates_passing_scores_one() -> None:
    assert score(task(), [outcome("g", True, gate=True)]).value == 1.0
