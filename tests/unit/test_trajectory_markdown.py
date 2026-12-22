import json

from ufo.trajectory.parser import Trajectory


def test_markdown_preserves_host_and_app_step_order(tmp_path):
    steps = [
        {"agent_type": "HostAgent", "round_step": 0, "thought": "Open editor"},
        {
            "agent_type": "AppAgent",
            "session_step": 1,
            "action": [{"action_string": "type_text()", "result": "ok"}],
            "annotated_screenshot_path": "logs/annotated.png",
            "selected_control_screenshot_path": "logs/selected.png",
        },
        {"agent_type": "HostAgent", "round_step": 0, "status": "FINISH"},
    ]
    (tmp_path / "response.log").write_text(
        "\n".join(json.dumps(step) for step in steps), encoding="utf-8"
    )
    output = tmp_path / "output.md"
    Trajectory(str(tmp_path)).to_markdown(str(output))

    report = output.read_text(encoding="utf-8")
    _, first, second, third = report.split("### Step ")
    assert first.startswith("0:") and "**Thought**: Open editor" in first
    assert second.startswith("1:") and "**Action**: type_text()" in second
    assert "**Result**: ok" in second
    assert 'src="./annotated.png"' in second and 'src="./selected.png"' in second
    assert third.startswith("2:") and "**Status**: FINISH" in third
    assert report.count("**Agent**: HostAgent") == 2
    assert report.count("<img ") == 2


def test_markdown_host_only_uses_recorded_step_and_requested_keys(tmp_path):
    step = {"agent_type": "HostAgent", "step": 7, "status": "FINISH", "thought": "Done"}
    (tmp_path / "response.log").write_text(json.dumps(step), encoding="utf-8")
    output = tmp_path / "output.md"
    Trajectory(str(tmp_path)).to_markdown(str(output), key_shown=["status"])

    report = output.read_text(encoding="utf-8")
    assert "### Step 7:\n- **Status**: FINISH" in report
    assert "**Thought**" not in report and "**Agent**" not in report
    assert "<img " not in report
