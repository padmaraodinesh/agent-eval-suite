import pytest

from agent_eval.spec import Step, TaskSpec, load_task_file


def test_step_shorthand() -> None:
    assert Step.model_validate({"add_todo": {"title": "x"}}) == Step(action="add_todo", args={"title": "x"})


def test_check_args_are_collected_from_extra_keys() -> None:
    spec = TaskSpec.model_validate(
        {"id": "t", "instruction": "i", "assertions": [{"id": "a", "check": "file_exists", "path": "p", "gate": True}]}
    )
    assert spec.assertions[0].args == {"path": "p"} and spec.assertions[0].gate


def test_loader_reports_readable_errors(tmp_path) -> None:
    path = tmp_path / "t.yaml"
    path.write_text("id: ok\ninstruction: hi\nunexpected: 1\n")
    with pytest.raises(ValueError, match="unexpected"):
        load_task_file(path)
    path.write_text("- just\n- a list\n")
    with pytest.raises(ValueError, match="mapping"):
        load_task_file(path)
