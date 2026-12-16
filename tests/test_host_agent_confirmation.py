# Copyright (c) Microsoft Corporation.
# Licensed under the MIT License.

"""Regression tests for consent before HostAgent action dispatch."""

import asyncio
import json
from types import SimpleNamespace

import pytest

from aip.messages import Result, ResultStatus
from config.config_loader import get_ufo_config
from ufo.agents.agent.host_agent import HostAgent
from ufo.agents.processors.context.processing_context import ProcessingResult
from ufo.agents.processors.schemas.response_schema import HostAgentResponse
from ufo.agents.processors.schemas.target import TargetInfo, TargetKind, TargetRegistry
from ufo.agents.processors.strategies.host_agent_processing_strategy import (
    DesktopDataCollectionStrategy,
    HostLLMInteractionStrategy,
)
from ufo.agents.states.host_agent_state import HostAgentStateManager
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
        results = []
        for command in commands:
            payload = (
                {"root_name": "notepad.exe"}
                if command.tool_name == "select_application_window"
                else "executed"
            )
            results.append(
                Result(
                    status=ResultStatus.SUCCESS,
                    result=payload,
                    namespace="test",
                )
            )
        return results


class RecordingLog:
    def __init__(self):
        self.entries = []

    def write(self, text):
        self.entries.append(json.loads(text))


@pytest.fixture
def host_harness(monkeypatch):
    dispatcher = RecordingDispatcher()
    log = RecordingLog()
    context = Context(command_dispatcher=dispatcher)
    context.set(ContextNames.LOGGER, log)
    context.set(ContextNames.REQUEST, "Open notepad")

    agent = HostAgent(
        name="HostAgent",
        is_visual=False,
        main_prompt="ufo/prompts/share/base/host_agent.yaml",
        example_prompt="ufo/prompts/examples/nonvisual/host_agent_example.yaml",
        api_prompt="ufo/prompts/share/base/api.yaml",
    )
    agent._context_provision_executed = True

    window_target = TargetInfo(
        kind=TargetKind.WINDOW, id="1", name="Notepad", type="Window"
    )
    data = SimpleNamespace(
        agent=agent,
        context=context,
        dispatcher=dispatcher,
        log=log,
        window_target=window_target,
        prompts=[],
        decision=True,
        prompt_error=None,
        llm_calls=0,
        response=None,
    )

    async def collect_desktop(self, agent, context):
        registry = TargetRegistry()
        registry.register(data.window_target)
        return ProcessingResult(
            success=True,
            data={
                "desktop_screenshot_url": "",
                "desktop_screenshot_path": "",
                "application_windows_info": [data.window_target],
                "target_registry": registry,
                "target_info_list": registry.to_list(keep_keys=["id", "name", "kind"]),
            },
        )

    async def model_response(self, agent, context):
        data.llm_calls += 1
        resp = data.response
        return ProcessingResult(
            success=True,
            data={
                "parsed_response": resp,
                "response_text": resp.model_dump_json(),
                "llm_cost": 0.25,
                "prompt_message": [],
                "subtask": resp.current_subtask,
                "plan": resp.plan or [],
                "host_message": resp.message,
                "status": resp.status,
                "result": resp.result,
                "question_list": resp.questions,
                "function_name": resp.function,
                "function_arguments": resp.arguments or {},
            },
        )

    def ask(action, target):
        assert dispatcher.calls == []
        data.prompts.append((action, target))
        if data.prompt_error:
            raise data.prompt_error
        return data.decision

    monkeypatch.setattr(get_ufo_config().system, "safe_guard", True)
    monkeypatch.setattr(DesktopDataCollectionStrategy, "execute", collect_desktop)
    monkeypatch.setattr(HostLLMInteractionStrategy, "execute", model_response)
    monkeypatch.setattr(interactor, "sensitive_step_asker", ask)
    return data


def host_response(function="run_shell", arguments=None, status="CONTINUE", subtask=""):
    if arguments is None:
        arguments = {"bash_command": "notepad.exe"} if function == "run_shell" else {}
    return HostAgentResponse(
        observation="Desktop observed",
        thought="Execute host action",
        status=status,
        current_subtask=subtask,
        plan=[],
        function=function,
        arguments=arguments,
    )


@pytest.mark.parametrize("status", ["CONTINUE", "FINISH", "CONFIRM"])
def test_run_shell_suspends_before_dispatch_regardless_of_status(host_harness, status):
    host_harness.response = host_response(status=status)
    asyncio.run(host_harness.agent.process(host_harness.context))

    assert host_harness.agent.status == "CONFIRM"
    assert host_harness.dispatcher.calls == []
    assert host_harness.prompts == []
    assert host_harness.agent.memory.length == 0
    assert host_harness.log.entries[-1]["status"] == "CONFIRM"
    assert host_harness.log.entries[-1]["action"][0]["result"]["status"] == "none"

    confirm_state = HostAgentStateManager().get_state("CONFIRM")
    assert confirm_state.name() == "CONFIRM"
    assert not confirm_state.is_round_end()


@pytest.mark.parametrize(
    "reported_status,expected_next_status",
    [
        ("CONTINUE", "CONTINUE"),
        ("FINISH", "FINISH"),
        ("CONFIRM", "CONTINUE"),
    ],
)
def test_approval_executes_saved_host_action_once_without_new_model_call(
    host_harness, reported_status, expected_next_status
):
    host_harness.response = host_response(status=reported_status)
    asyncio.run(host_harness.agent.process(host_harness.context))

    state = HostAgentStateManager().get_state(host_harness.agent.status)
    asyncio.run(state.handle(host_harness.agent, host_harness.context))

    assert len(host_harness.prompts) == 1
    assert "run_shell" in host_harness.prompts[0][0]
    assert "notepad.exe" in host_harness.prompts[0][0]
    assert len(host_harness.dispatcher.calls) == 1
    command = host_harness.dispatcher.calls[0][0]
    assert command.tool_name == "run_shell"
    assert command.parameters == {"bash_command": "notepad.exe"}
    assert host_harness.llm_calls == 1
    assert host_harness.context.get(ContextNames.SESSION_COST) == 0.25
    assert host_harness.agent.memory.length == 1
    assert host_harness.log.entries[-1]["action"][0]["result"]["status"] == "success"
    assert state.next_state(host_harness.agent).name() == expected_next_status

    with pytest.raises(RuntimeError):
        asyncio.run(host_harness.agent.process_resume())
    assert len(host_harness.dispatcher.calls) == 1


def test_denial_discards_host_action_and_records_skipped_result(host_harness):
    host_harness.response = host_response(status="CONTINUE")
    host_harness.decision = False
    asyncio.run(host_harness.agent.process(host_harness.context))

    state = HostAgentStateManager().get_state(host_harness.agent.status)
    asyncio.run(state.handle(host_harness.agent, host_harness.context))

    assert host_harness.dispatcher.calls == []
    next_state = state.next_state(host_harness.agent)
    assert next_state.name() == "FINISH"
    assert next_state.is_round_end()
    assert host_harness.agent.memory.length == 1
    entry = host_harness.log.entries[-1]
    assert entry["status"] == "FINISH"
    assert entry["action"][0]["result"]["status"] == "skipped"

    with pytest.raises(RuntimeError):
        asyncio.run(host_harness.agent.process_resume())
    assert host_harness.dispatcher.calls == []


def test_arbitrary_non_selection_host_command_requires_confirmation(host_harness):
    host_harness.response = host_response(
        function="custom_host_tool",
        arguments={"target": "system"},
        status="CONTINUE",
    )
    asyncio.run(host_harness.agent.process(host_harness.context))

    assert host_harness.agent.status == "CONFIRM"
    assert host_harness.dispatcher.calls == []


def test_select_application_window_dispatches_without_confirmation(host_harness):
    host_harness.response = host_response(
        function="select_application_window",
        arguments={"id": "1", "name": "Notepad"},
        status="ASSIGN",
        subtask="Write notes",
    )
    asyncio.run(host_harness.agent.process(host_harness.context))

    assert host_harness.agent.status == "ASSIGN"
    assert host_harness.prompts == []
    assert len(host_harness.dispatcher.calls) == 1
    assert host_harness.dispatcher.calls[0][0].tool_name == "select_application_window"
    assert host_harness.context.get(ContextNames.APPLICATION_ROOT_NAME) == "notepad.exe"
    assert host_harness.context.get(ContextNames.APPLICATION_PROCESS_NAME) == "Notepad"


def test_select_application_window_with_confirm_status_pauses_and_promotes_on_approval(
    host_harness,
):
    host_harness.response = host_response(
        function="select_application_window",
        arguments={"id": "1", "name": "Notepad"},
        status="CONFIRM",
        subtask="Write notes",
    )
    asyncio.run(host_harness.agent.process(host_harness.context))

    assert host_harness.agent.status == "CONFIRM"
    assert host_harness.dispatcher.calls == []
    assert not host_harness.context.get(ContextNames.APPLICATION_ROOT_NAME)

    state = HostAgentStateManager().get_state(host_harness.agent.status)
    asyncio.run(state.handle(host_harness.agent, host_harness.context))

    assert len(host_harness.prompts) == 1
    assert host_harness.prompts[0][1] == "Notepad"
    assert len(host_harness.dispatcher.calls) == 1
    assert host_harness.context.get(ContextNames.APPLICATION_ROOT_NAME) == "notepad.exe"
    assert host_harness.context.get(ContextNames.APPLICATION_PROCESS_NAME) == "Notepad"
    assert state.next_state(host_harness.agent).name() == "ASSIGN"


@pytest.mark.parametrize("status", ["FINISH", "PENDING"])
def test_empty_host_function_completes_without_confirmation(host_harness, status):
    host_harness.response = host_response(function="", arguments={}, status=status)
    asyncio.run(host_harness.agent.process(host_harness.context))

    assert host_harness.agent.status == status
    assert host_harness.prompts == []
    assert host_harness.dispatcher.calls == []


def test_host_safe_guard_disabled_dispatches_run_shell_without_confirmation(
    host_harness, monkeypatch
):
    monkeypatch.setattr(get_ufo_config().system, "safe_guard", False)
    host_harness.response = host_response(status="CONTINUE")
    asyncio.run(host_harness.agent.process(host_harness.context))

    assert host_harness.agent.status == "CONTINUE"
    assert host_harness.prompts == []
    assert len(host_harness.dispatcher.calls) == 1


def test_host_resume_without_decision_cannot_execute(host_harness):
    host_harness.response = host_response(status="CONTINUE")
    asyncio.run(host_harness.agent.process(host_harness.context))

    with pytest.raises(RuntimeError):
        asyncio.run(host_harness.agent.process_resume())
    assert host_harness.dispatcher.calls == []


def test_host_prompt_failure_keeps_action_unexecuted(host_harness):
    host_harness.response = host_response(status="CONTINUE")
    host_harness.prompt_error = EOFError("No interactive input")
    asyncio.run(host_harness.agent.process(host_harness.context))

    state = HostAgentStateManager().get_state(host_harness.agent.status)
    with pytest.raises(EOFError):
        asyncio.run(state.handle(host_harness.agent, host_harness.context))
    assert host_harness.dispatcher.calls == []
    with pytest.raises(RuntimeError):
        asyncio.run(host_harness.agent.process_resume())


def test_host_confirmation_uses_snapshot_not_later_response_mutation(host_harness):
    host_harness.response = host_response(status="CONTINUE")
    asyncio.run(host_harness.agent.process(host_harness.context))

    assert host_harness.agent.status == "CONFIRM"
    assert host_harness.dispatcher.calls == []

    host_harness.response.arguments["bash_command"] = "calc.exe"
    host_harness.response.function = "mutated_tool"

    state = HostAgentStateManager().get_state(host_harness.agent.status)
    asyncio.run(state.handle(host_harness.agent, host_harness.context))

    assert len(host_harness.prompts) == 1
    assert "calc.exe" not in str(host_harness.prompts)
    assert "mutated_tool" not in str(host_harness.prompts)
    assert len(host_harness.dispatcher.calls) == 1
    command = host_harness.dispatcher.calls[0][0]
    assert command.tool_name == "run_shell"
    assert command.parameters == {"bash_command": "notepad.exe"}


def test_host_dispatch_failure_is_not_replayed(host_harness):
    host_harness.response = host_response(status="CONTINUE")
    asyncio.run(host_harness.agent.process(host_harness.context))
    host_harness.dispatcher.error = RuntimeError("Dispatch failed")

    state = HostAgentStateManager().get_state(host_harness.agent.status)
    asyncio.run(state.handle(host_harness.agent, host_harness.context))

    assert len(host_harness.dispatcher.calls) == 1
    assert host_harness.agent.status == "ERROR"
    assert state.next_state(host_harness.agent).name() == "ERROR"
    with pytest.raises(RuntimeError):
        asyncio.run(host_harness.agent.process_resume())
    assert len(host_harness.dispatcher.calls) == 1


def test_host_cancelled_dispatch_is_not_replayed(host_harness):
    host_harness.response = host_response(status="CONTINUE")
    asyncio.run(host_harness.agent.process(host_harness.context))
    host_harness.dispatcher.error = asyncio.CancelledError()

    state = HostAgentStateManager().get_state(host_harness.agent.status)
    with pytest.raises(asyncio.CancelledError):
        asyncio.run(state.handle(host_harness.agent, host_harness.context))
    assert host_harness.agent.status == "ERROR"
    with pytest.raises(RuntimeError):
        asyncio.run(host_harness.agent.process_resume())
    assert len(host_harness.dispatcher.calls) == 1


def test_disabling_safe_guard_while_host_paused_resumes_without_prompt(
    host_harness, monkeypatch
):
    host_harness.response = host_response(status="CONTINUE")
    asyncio.run(host_harness.agent.process(host_harness.context))
    monkeypatch.setattr(get_ufo_config().system, "safe_guard", False)

    state = HostAgentStateManager().get_state(host_harness.agent.status)
    asyncio.run(state.handle(host_harness.agent, host_harness.context))

    assert host_harness.prompts == []
    assert len(host_harness.dispatcher.calls) == 1
    assert host_harness.agent.status == "CONTINUE"
