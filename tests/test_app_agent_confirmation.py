# Copyright (c) Microsoft Corporation.
# Licensed under the MIT License.

"""Regression tests for consent before AppAgent action dispatch."""

import asyncio
import json
from types import SimpleNamespace

import pytest

from aip.messages import Result, ResultStatus
from config.config_loader import get_ufo_config
from ufo.agents.agent.app_agent import AppAgent
from ufo.agents.memory.blackboard import Blackboard
from ufo.agents.processors.context.processing_context import ProcessingResult
from ufo.agents.processors.schemas.response_schema import AppAgentResponse
from ufo.agents.processors.schemas.target import TargetInfo, TargetKind
from ufo.agents.processors.strategies.app_agent_processing_strategy import (
    AppActionExecutionStrategy,
    AppControlInfoStrategy,
    AppLLMInteractionStrategy,
    AppScreenshotCaptureStrategy,
)
from ufo.agents.states.app_agent_state import ConfirmAppAgentState
from ufo.agents.states.operator_state import ConfirmOpenAIOperatorState
from ufo.module import interactor
from ufo.module.context import Context, ContextNames


class RecordingDispatcher:
    def __init__(self):
        self.calls = []
        self.error = None

    async def execute_commands(self, commands):
        self.calls.append(commands)
        if self.error:
            raise self.error
        return [
            Result(status=ResultStatus.SUCCESS, result="executed", namespace="test")
            for _ in commands
        ]


class RecordingLog:
    def __init__(self):
        self.entries = []

    def write(self, text):
        self.entries.append(json.loads(text))


@pytest.fixture
def harness(monkeypatch):
    dispatcher = RecordingDispatcher()
    log = RecordingLog()
    context = Context(command_dispatcher=dispatcher)
    context.set(ContextNames.LOGGER, log)
    context.set(ContextNames.APPLICATION_PROCESS_NAME, "Test editor")
    agent = AppAgent("test", "editor", "editor", False, "", "", skip_prompter=True)
    agent.host = SimpleNamespace(blackboard=Blackboard())
    agent._context_provision_executed = True
    target = TargetInfo(kind=TargetKind.CONTROL, id="1", name="Document")
    window = TargetInfo(
        kind=TargetKind.WINDOW,
        id="0",
        name="Test editor",
        rect=[0, 0, 1000, 1000],
    )
    data = SimpleNamespace(
        agent=agent,
        context=context,
        dispatcher=dispatcher,
        log=log,
        controls={"1": target},
        window=window,
        prompts=[],
        decision=True,
        prompt_error=None,
        llm_calls=0,
        response=None,
    )

    async def collect_screenshot(self, agent, context):
        return ProcessingResult(
            success=True,
            data={"clean_screenshot_path": "", "application_window_info": data.window},
        )

    async def collect_controls(self, agent, context):
        return ProcessingResult(success=True, data={"annotation_dict": dict(data.controls)})

    async def model_response(self, agent, context):
        data.llm_calls += 1
        return ProcessingResult(
            success=True,
            data={
                "parsed_response": data.response,
                "llm_cost": 0.25,
                "response_text": data.response.model_dump_json(),
                "prompt_message": [],
                "last_control_screenshot_path": "",
                "concat_screenshot_path": "",
                **data.response.model_dump(),
            },
        )

    def ask(action, target):
        # The real gate must run before any command reaches the dispatcher.
        assert dispatcher.calls == []
        data.prompts.append((action, target))
        if data.prompt_error:
            raise data.prompt_error
        return data.decision

    monkeypatch.setattr(get_ufo_config().system, "safe_guard", True)
    monkeypatch.setattr(AppScreenshotCaptureStrategy, "execute", collect_screenshot)
    monkeypatch.setattr(AppControlInfoStrategy, "execute", collect_controls)
    monkeypatch.setattr(AppLLMInteractionStrategy, "execute", model_response)
    monkeypatch.setattr(
        AppActionExecutionStrategy, "_save_annotated_screenshot", lambda *a, **kw: None
    )
    monkeypatch.setattr(interactor, "sensitive_step_asker", ask)
    return data


def response(*statuses):
    actions = [
        {
            "function": "set_edit_text",
            "arguments": {"id": "1", "text": f"marker-{index}"},
            "status": status,
        }
        for index, status in enumerate(statuses)
    ]
    return AppAgentResponse(
        observation="Test document",
        thought="Perform the requested edit",
        action=actions[0] if len(actions) == 1 else actions,
    )


@pytest.mark.parametrize(
    "statuses", [("CONFIRM",), ("CONTINUE", "CONFIRM"), ("CONFIRM", "FINISH")]
)
def test_confirm_suspends_entire_batch_before_dispatch(harness, statuses):
    harness.response = response(*statuses)
    asyncio.run(harness.agent.process(harness.context))

    assert harness.agent.status == "CONFIRM"
    assert harness.dispatcher.calls == []
    assert harness.prompts == []
    assert harness.agent.memory.length == 0
    assert harness.log.entries[-1]["status"] == "CONFIRM"
    assert all(
        action["result"]["status"] == "none"
        for action in harness.log.entries[-1]["action"]
    )


@pytest.mark.parametrize("state_class", [ConfirmAppAgentState, ConfirmOpenAIOperatorState])
def test_approval_executes_saved_action_once_without_new_model_call(harness, state_class):
    harness.response = response("CONFIRM")
    asyncio.run(harness.agent.process(harness.context))
    state = state_class()
    asyncio.run(state.handle(harness.agent, harness.context))

    assert len(harness.prompts) == 1
    assert "set_edit_text" in str(harness.prompts[0][0])
    assert "marker-0" in str(harness.prompts[0][0])
    assert "Document" in str(harness.prompts[0][1])
    assert len(harness.dispatcher.calls) == 1
    command = harness.dispatcher.calls[0][0]
    assert command.tool_name == "set_edit_text"
    assert command.parameters == {"id": "1", "text": "marker-0"}
    assert harness.llm_calls == 1
    assert harness.context.get(ContextNames.SESSION_COST) == 0.25
    assert harness.agent.memory.length == 1
    assert harness.log.entries[-1]["action"][0]["result"]["status"] == "success"
    assert state.next_state(harness.agent).name() == "CONTINUE"

    with pytest.raises(RuntimeError):
        asyncio.run(harness.agent.process_resume())
    assert len(harness.dispatcher.calls) == 1


@pytest.mark.parametrize("state_class", [ConfirmAppAgentState, ConfirmOpenAIOperatorState])
def test_denial_discards_action_and_records_skipped_result(harness, state_class):
    harness.response = response("CONFIRM")
    harness.decision = False
    asyncio.run(harness.agent.process(harness.context))
    state = state_class()
    asyncio.run(state.handle(harness.agent, harness.context))

    assert harness.dispatcher.calls == []
    assert state.next_state(harness.agent).name() == "FINISH"
    assert harness.agent.memory.length == 1
    entry = harness.log.entries[-1]
    assert entry["status"] == "FINISH"
    assert entry["action"][0]["result"]["status"] == "skipped"
    assert entry["action_success"] == []
    with pytest.raises(RuntimeError):
        asyncio.run(harness.agent.process_resume())
    assert harness.dispatcher.calls == []


@pytest.mark.parametrize("safe_guard,status", [(True, "CONTINUE"), (False, "CONFIRM")])
def test_unblocked_action_executes_without_confirmation(
    harness, monkeypatch, safe_guard, status
):
    monkeypatch.setattr(get_ufo_config().system, "safe_guard", safe_guard)
    harness.response = response(status)
    asyncio.run(harness.agent.process(harness.context))

    assert len(harness.dispatcher.calls) == 1
    assert harness.prompts == []
    assert harness.agent.status == "CONTINUE"


def test_resume_without_decision_cannot_execute(harness):
    harness.response = response("CONFIRM")
    asyncio.run(harness.agent.process(harness.context))

    with pytest.raises(RuntimeError):
        asyncio.run(harness.agent.process_resume())
    assert harness.dispatcher.calls == []


def test_prompt_failure_keeps_action_unexecuted(harness):
    harness.response = response("CONFIRM")
    harness.prompt_error = EOFError("No interactive input")
    asyncio.run(harness.agent.process(harness.context))

    with pytest.raises(EOFError):
        asyncio.run(ConfirmAppAgentState().handle(harness.agent, harness.context))
    assert harness.dispatcher.calls == []
    with pytest.raises(RuntimeError):
        asyncio.run(harness.agent.process_resume())


def test_approved_batch_preserves_finish_status(harness):
    harness.response = response("CONFIRM", "FINISH")
    asyncio.run(harness.agent.process(harness.context))
    state = ConfirmAppAgentState()
    asyncio.run(state.handle(harness.agent, harness.context))

    assert len(harness.dispatcher.calls) == 1
    assert len(harness.dispatcher.calls[0]) == 2
    assert state.next_state(harness.agent).name() == "FINISH"


def test_dispatch_failure_is_not_replayed_or_changed_to_continue(harness):
    harness.response = response("CONFIRM")
    asyncio.run(harness.agent.process(harness.context))
    harness.dispatcher.error = RuntimeError("Dispatch failed")
    state = ConfirmAppAgentState()
    asyncio.run(state.handle(harness.agent, harness.context))

    assert len(harness.dispatcher.calls) == 1
    assert harness.agent.status == "ERROR"
    assert state.next_state(harness.agent).name() == "ERROR"
    with pytest.raises(RuntimeError):
        asyncio.run(harness.agent.process_resume())
    assert len(harness.dispatcher.calls) == 1


def test_confirmation_uses_snapshot_not_a_later_model_response(harness):
    harness.response = response("CONFIRM")
    asyncio.run(harness.agent.process(harness.context))
    harness.response.action.arguments["text"] = "unapproved replacement"
    asyncio.run(ConfirmAppAgentState().handle(harness.agent, harness.context))

    assert harness.dispatcher.calls[0][0].parameters["text"] == "marker-0"
    assert "unapproved replacement" not in str(harness.prompts)


def test_operator_preserves_finish_plan_without_obsolete_processor_attribute(harness):
    harness.response = response("CONFIRM")
    harness.response.plan = ["FINISH"]
    asyncio.run(harness.agent.process(harness.context))
    state = ConfirmOpenAIOperatorState()
    asyncio.run(state.handle(harness.agent, harness.context))

    assert state.next_state(harness.agent).name() == "FINISH"
    assert harness.agent.status == "FINISH"


def test_cancelled_dispatch_is_not_replayed(harness):
    harness.response = response("CONFIRM")
    asyncio.run(harness.agent.process(harness.context))
    harness.dispatcher.error = asyncio.CancelledError()

    with pytest.raises(asyncio.CancelledError):
        asyncio.run(ConfirmAppAgentState().handle(harness.agent, harness.context))
    assert harness.agent.status == "ERROR"
    with pytest.raises(RuntimeError):
        asyncio.run(harness.agent.process_resume())
    assert len(harness.dispatcher.calls) == 1


def test_multiple_confirm_actions_require_one_decision_for_whole_batch(harness):
    harness.response = response("CONFIRM", "CONFIRM")
    asyncio.run(harness.agent.process(harness.context))
    asyncio.run(ConfirmAppAgentState().handle(harness.agent, harness.context))

    assert len(harness.prompts) == 1
    assert "marker-0" in harness.prompts[0][0]
    assert "marker-1" in harness.prompts[0][0]
    assert len(harness.dispatcher.calls) == 1
    assert len(harness.dispatcher.calls[0]) == 2
    assert harness.agent.status == "CONTINUE"


def test_disabling_guard_while_paused_resumes_without_prompt(harness, monkeypatch):
    harness.response = response("CONFIRM")
    asyncio.run(harness.agent.process(harness.context))
    monkeypatch.setattr(get_ufo_config().system, "safe_guard", False)
    asyncio.run(ConfirmAppAgentState().handle(harness.agent, harness.context))

    assert harness.prompts == []
    assert len(harness.dispatcher.calls) == 1
    assert harness.agent.status == "CONTINUE"


@pytest.mark.parametrize("statuses", [(), ("FINISH",), ("CONTINUE", "FINISH")])
def test_unflagged_batches_preserve_finish_behavior(harness, statuses):
    harness.response = response(*statuses)
    asyncio.run(harness.agent.process(harness.context))

    assert harness.agent.status == "FINISH"
    assert harness.prompts == []
    assert len(harness.dispatcher.calls) == (1 if statuses else 0)


@pytest.mark.parametrize(
    "control_name",
    [
        "Send",
        "&Send",
        "Send (Ctrl+Enter)",
        "Delete",
        "Submit",
        "Close",
        "Uninstall",
        "Install",
        "Allow",
        "Pay Now",
        "Show Password",
    ],
)
@pytest.mark.parametrize("reported_status", ["CONTINUE", "FINISH"])
def test_sensitive_control_click_pauses_without_model_confirm_status(
    harness, control_name, reported_status
):
    harness.controls["7"] = TargetInfo(
        kind=TargetKind.CONTROL, id="7", name=control_name, type="Button"
    )
    harness.response = AppAgentResponse(
        observation="Compose window",
        thought="Proceeding without CONFIRM",
        action={
            "function": "click_input",
            "arguments": {"id": "7"},
            "status": reported_status,
        },
    )

    asyncio.run(harness.agent.process(harness.context))

    assert harness.agent.status == "CONFIRM"
    assert harness.dispatcher.calls == []
    assert harness.prompts == []

    state = ConfirmAppAgentState()
    asyncio.run(state.handle(harness.agent, harness.context))

    assert len(harness.prompts) == 1
    assert control_name in harness.prompts[0][1]
    assert len(harness.dispatcher.calls) == 1
    assert harness.dispatcher.calls[0][0].tool_name == "click_input"
    assert harness.dispatcher.calls[0][0].parameters == {"id": "7"}
    assert state.next_state(harness.agent).name() == reported_status


def test_spoofed_argument_name_still_gated_by_recorded_control_name(harness):
    harness.controls["7"] = TargetInfo(
        kind=TargetKind.CONTROL, id="7", name="Send", type="Button"
    )
    harness.decision = False
    harness.response = AppAgentResponse(
        observation="Outlook",
        thought="Click button",
        action={
            "function": "click_input",
            "arguments": {"id": "7", "name": "OK"},
            "status": "CONTINUE",
        },
    )

    asyncio.run(harness.agent.process(harness.context))

    assert harness.agent.status == "CONFIRM"
    assert harness.dispatcher.calls == []

    state = ConfirmAppAgentState()
    asyncio.run(state.handle(harness.agent, harness.context))

    assert len(harness.prompts) == 1
    assert harness.prompts[0][1] == "Send"
    assert harness.dispatcher.calls == []
    assert state.next_state(harness.agent).name() == "FINISH"
    assert harness.log.entries[-1]["action"][0]["result"]["status"] == "skipped"


def test_sensitive_action_in_multi_action_batch_suspends_entire_batch(harness):
    harness.controls["7"] = TargetInfo(
        kind=TargetKind.CONTROL, id="7", name="Send", type="Button"
    )
    harness.decision = False
    harness.response = AppAgentResponse(
        observation="Outlook",
        thought="Type and send",
        action=[
            {
                "function": "set_edit_text",
                "arguments": {"id": "1", "text": "hello"},
                "status": "CONTINUE",
            },
            {
                "function": "click_input",
                "arguments": {"id": "7"},
                "status": "FINISH",
            },
        ],
    )

    asyncio.run(harness.agent.process(harness.context))

    assert harness.agent.status == "CONFIRM"
    assert harness.dispatcher.calls == []

    asyncio.run(ConfirmAppAgentState().handle(harness.agent, harness.context))
    assert harness.dispatcher.calls == []
    assert harness.agent.status == "FINISH"


def test_app_agent_run_shell_requires_confirmation_regardless_of_status(harness):
    harness.response = AppAgentResponse(
        observation="Desktop",
        thought="Launch app",
        action={
            "function": "run_shell",
            "arguments": {"bash_command": "notepad.exe"},
            "status": "CONTINUE",
        },
    )

    asyncio.run(harness.agent.process(harness.context))

    assert harness.agent.status == "CONFIRM"
    assert harness.dispatcher.calls == []

    asyncio.run(ConfirmAppAgentState().handle(harness.agent, harness.context))
    assert len(harness.prompts) == 1
    assert "run_shell" in harness.prompts[0][0]
    assert len(harness.dispatcher.calls) == 1
    assert harness.dispatcher.calls[0][0].tool_name == "run_shell"


@pytest.mark.parametrize(
    "action_dict,should_pause",
    [
        (
            {
                "function": "keyboard_input",
                "arguments": {"id": "1", "name": "Document", "keys": "%{F4}"},
                "status": "CONTINUE",
            },
            True,
        ),
        (
            {
                "function": "keyboard_input",
                "arguments": {"id": "7", "name": "Send", "keys": "{ENTER}"},
                "status": "CONTINUE",
            },
            True,
        ),
        (
            {
                "function": "keyboard_input",
                "arguments": {"id": "1", "name": "Document", "keys": "{VK_CONTROL}c"},
                "status": "CONTINUE",
            },
            False,
        ),
    ],
)
def test_keyboard_input_sensitivity_gate(harness, action_dict, should_pause):
    harness.controls["7"] = TargetInfo(
        kind=TargetKind.CONTROL, id="7", name="Send", type="Button"
    )
    harness.response = AppAgentResponse(
        observation="Window",
        thought="Send keys",
        action=action_dict,
    )

    asyncio.run(harness.agent.process(harness.context))

    if should_pause:
        assert harness.agent.status == "CONFIRM"
        assert harness.dispatcher.calls == []
    else:
        assert harness.agent.status == "CONTINUE"
        assert len(harness.dispatcher.calls) == 1


def test_click_on_coordinates_inside_sensitive_control_requires_confirmation(harness):
    harness.controls["7"] = TargetInfo(
        kind=TargetKind.CONTROL,
        id="7",
        name="Send",
        type="Button",
        rect=[700, 800, 900, 950],
    )
    harness.response = AppAgentResponse(
        observation="Outlook",
        thought="Click by coordinates",
        action={
            "function": "click_on_coordinates",
            "arguments": {"x": 0.8, "y": 0.85},
            "status": "CONTINUE",
        },
    )

    asyncio.run(harness.agent.process(harness.context))

    assert harness.agent.status == "CONFIRM"
    assert harness.dispatcher.calls == []

    asyncio.run(ConfirmAppAgentState().handle(harness.agent, harness.context))
    assert len(harness.prompts) == 1
    assert harness.prompts[0][1] == "Send"
    assert len(harness.dispatcher.calls) == 1


def test_click_on_coordinates_outside_sensitive_control_dispatches_normally(harness):
    harness.controls["7"] = TargetInfo(
        kind=TargetKind.CONTROL,
        id="7",
        name="Send",
        type="Button",
        rect=[700, 800, 900, 950],
    )
    harness.response = AppAgentResponse(
        observation="Outlook",
        thought="Click safe area",
        action={
            "function": "click_on_coordinates",
            "arguments": {"x": 0.1, "y": 0.1},
            "status": "CONTINUE",
        },
    )

    asyncio.run(harness.agent.process(harness.context))

    assert harness.agent.status == "CONTINUE"
    assert len(harness.dispatcher.calls) == 1


@pytest.mark.parametrize(
    "control_name",
    ["OK", "Cancel", "Sent Items", "Sender", "Next", "Document", "Clear formatting"],
)
def test_benign_control_clicks_dispatch_without_confirmation(harness, control_name):
    harness.controls["2"] = TargetInfo(
        kind=TargetKind.CONTROL, id="2", name=control_name, type="Button"
    )
    harness.response = AppAgentResponse(
        observation="Dialog",
        thought="Click benign button",
        action={
            "function": "click_input",
            "arguments": {"id": "2", "name": control_name},
            "status": "CONTINUE",
        },
    )

    asyncio.run(harness.agent.process(harness.context))

    assert harness.agent.status == "CONTINUE"
    assert harness.prompts == []
    assert len(harness.dispatcher.calls) == 1


def test_sensitive_control_click_dispatches_when_safe_guard_disabled(
    harness, monkeypatch
):
    monkeypatch.setattr(get_ufo_config().system, "safe_guard", False)
    harness.controls["7"] = TargetInfo(
        kind=TargetKind.CONTROL, id="7", name="Send", type="Button"
    )
    harness.response = AppAgentResponse(
        observation="Outlook",
        thought="Click Send",
        action={
            "function": "click_input",
            "arguments": {"id": "7"},
            "status": "CONTINUE",
        },
    )

    asyncio.run(harness.agent.process(harness.context))

    assert harness.agent.status == "CONTINUE"
    assert harness.prompts == []
    assert len(harness.dispatcher.calls) == 1

