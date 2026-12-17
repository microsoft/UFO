# Copyright (c) Microsoft Corporation.
# Licensed under the MIT License.

import json

import pytest
from PIL import Image

from ufo.agents.processors.context.app_agent_processing_context import (
    AppAgentProcessorContext,
)
from ufo.agents.processors.context.host_agent_processing_context import (
    HostAgentProcessorContext,
)
from ufo.trajectory.parser import Trajectory


@pytest.mark.parametrize(
    "entries, steps, rounds",
    [
        ([], 0, 0),
        (
            [{"session_step": 0, "round_num": 0}, {"session_step": 1, "round_num": 0}],
            2,
            1,
        ),
        ([{"step": 1, "round_num": 0}], 2, 1),
        ([{"round_step": 0, "round_num": 0}, {"round_step": 0, "round_num": 0}], 1, 1),
        ([{"round_step": 3, "round_num": 2}], 0, 3),
        ([{"session_step": 2, "round_step": 7, "round_num": 0}], 3, 1),
        ([{"Step": 2, "Round": 1}], 3, 2),
        ([{"Step": 2, "Round": 0}, {"session_step": 3, "round_num": 1}], 4, 2),
        ([{"session_step": None, "Step": 1, "round_num": "unknown"}], 2, 0),
    ],
)
def test_counts_from_response_log(tmp_path, entries, steps, rounds):
    (tmp_path / "response.log").write_text(
        "".join(json.dumps(entry) + "\n" for entry in entries), encoding="utf-8"
    )
    trajectory = Trajectory(str(tmp_path))
    assert trajectory.step_number == steps
    assert trajectory.round_number == rounds


def test_trajectory_report_after_round_reset(tmp_path):
    screenshot = "action_round_0_final.png"
    Image.new("RGB", (4, 4), "red").save(tmp_path / screenshot)
    entries = [
        HostAgentProcessorContext(session_step=0, round_step=0, round_num=0),
        AppAgentProcessorContext(
            session_step=1,
            round_step=1,
            round_num=0,
            clean_screenshot_path=screenshot,
            annotated_screenshot_path=screenshot,
            selected_control_screenshot_path=screenshot,
            concat_screenshot_path=screenshot,
        ),
        HostAgentProcessorContext(session_step=2, round_step=0, round_num=1),
    ]
    (tmp_path / "response.log").write_text(
        "".join(json.dumps(entry.to_dict()) + "\n" for entry in entries),
        encoding="utf-8",
    )
    trajectory = Trajectory(str(tmp_path))
    report = tmp_path / "report.md"
    trajectory.to_markdown(str(report))
    summary = report.read_text(encoding="utf-8")
    assert "**Total Steps**: 3" in summary
    assert "**Total Rounds**: 2" in summary
    final = trajectory.structured_data["RoundScreenshots"][0]["RoundFinalScreenshot"]
    assert final.getpixel((0, 0)) == (255, 0, 0)


def test_host_context_serializes_the_session_step(tmp_path):
    entry = HostAgentProcessorContext(session_step=2, round_step=0, round_num=1).to_dict()
    assert entry["session_step"] == 2
    (tmp_path / "response.log").write_text(json.dumps(entry) + "\n", encoding="utf-8")
    trajectory = Trajectory(str(tmp_path))
    assert trajectory.step_number == 3
    assert trajectory.round_number == 2
