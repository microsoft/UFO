# Copyright (c) Microsoft Corporation.
# Licensed under the MIT License.

from __future__ import annotations

from enum import Enum
from typing import TYPE_CHECKING, Dict, Optional, Type

from ufo.agents.states.basic import AgentState, AgentStateManager
from config.config_loader import get_ufo_config
from ufo.module.context import Context

ufo_config = get_ufo_config()

if TYPE_CHECKING:
    from ufo.agents.agent.app_agent import AppAgent
    from ufo.agents.agent.host_agent import HostAgent
    from ufo.agents.states.app_agent_state import AppAgentState


class HostAgentStatus(Enum):
    """
    Store the status of the host agent.
    """

    ERROR = "ERROR"
    FINISH = "FINISH"
    CONTINUE = "CONTINUE"
    ASSIGN = "ASSIGN"
    FAIL = "FAIL"
    PENDING = "PENDING"
    CONFIRM = "CONFIRM"


class HostAgentStateManager(AgentStateManager):
    """
    The class to manage the states of the host agent.
    """

    _state_mapping: Dict[str, Type[HostAgentState]] = {}

    @property
    def none_state(self) -> AgentState:
        """
        The none state of the state manager.
        """
        return NoneHostAgentState()


class HostAgentState(AgentState):
    """
    The abstract class for the host agent state.
    """

    async def handle(
        self, agent: "HostAgent", context: Optional["Context"] = None
    ) -> None:
        """
        Handle the agent for the current step.
        :param agent: The agent to handle.
        :param context: The context for the agent and session.
        """
        pass

    @classmethod
    def agent_class(cls) -> Type[HostAgent]:
        """
        Handle the agent for the current step.
        """
        from ufo.agents.agent.host_agent import HostAgent

        return HostAgent

    def next_state(self, agent: "HostAgent") -> AgentState:
        """
        Get the next state of the agent.
        :param agent: The current agent.
        """
        status = agent.status

        state = HostAgentStateManager().get_state(status)
        return state

    def next_agent(self, agent: "HostAgent") -> HostAgent:
        """
        Get the agent for the next step.
        :param agent: The agent for the current step.
        :return: The agent for the next step.
        """
        return agent

    def is_subtask_end(self) -> bool:
        """
        Check if the subtask ends.
        :return: True if the subtask ends, False otherwise.
        """
        return False


@HostAgentStateManager.register
class FinishHostAgentState(HostAgentState):
    """
    The class for the finish host agent state.
    """

    def is_round_end(self) -> bool:
        """
        Check if the round ends.
        :return: True if the round ends, False otherwise.
        """
        return True

    @classmethod
    def name(cls) -> str:
        """
        The class name of the state.
        :return: The class name of the
        """
        return HostAgentStatus.FINISH.value


@HostAgentStateManager.register
class ContinueHostAgentState(HostAgentState):
    """
    The class for the continue host agent state.
    """

    async def handle(
        self, agent: "HostAgent", context: Optional["Context"] = None
    ) -> None:
        """
        Handle the agent for the current step.
        :param agent: The agent to handle.
        :param context: The context for the agent and session.
        """
        await agent.process(context)

    def next_state(self, agent: "HostAgent") -> AppAgentState:
        """
        Get the next state of the agent.
        :param agent: The current agent.
        :return: The state for the next step.
        """

        # Transition to the app agent state.
        # Lazy import to avoid circular dependency.

        return super().next_state(agent)

    def next_agent(self, agent: "HostAgent") -> AppAgent:
        """
        Get the agent for the next step.
        :param agent: The agent for the current step.
        :return: The agent for the next step.
        """

        return agent

    def is_round_end(self) -> bool:
        """
        Check if the round ends.
        :return: True if the round ends, False otherwise.
        """
        return False

    @classmethod
    def name(cls) -> str:
        """
        The class name of the state.
        :return: The class name of the state.
        """
        return HostAgentStatus.CONTINUE.value


@HostAgentStateManager.register
class AssignHostAgentState(HostAgentState):
    """
    The class for the assign host agent state.
    """

    async def handle(
        self, agent: "HostAgent", context: Optional["Context"] = None
    ) -> None:
        """
        Handle the agent for the current step.
        :param agent: The agent to handle.
        :param context: The context for the agent and session.
        """
        agent.create_subagent(context)

    def next_state(self, agent: "HostAgent") -> AppAgentState:
        """
        Get the next state of the agent.
        :param agent: The current agent.
        :return: The state for the next step.
        """

        # Transition to the app agent state.
        # Lazy import to avoid circular dependency.

        next_agent = self.next_agent(agent)

        from ufo.agents.agent.app_agent import OpenAIOperatorAgent

        if type(next_agent) == OpenAIOperatorAgent:

            from ufo.agents.states.operator_state import ContinueOpenAIOperatorState

            return ContinueOpenAIOperatorState()
        else:
            from ufo.agents.states.app_agent_state import ContinueAppAgentState

            return ContinueAppAgentState()

    def next_agent(self, agent: "HostAgent") -> AppAgent:
        """
        Get the agent for the next step.
        :param agent: The agent for the current step.
        :return: The agent for the next step.
        """

        return agent.get_active_appagent()

    def is_round_end(self) -> bool:
        """
        Check if the round ends.
        :return: True if the round ends, False otherwise.
        """
        return False

    @classmethod
    def name(cls) -> str:
        """
        The class name of the state.
        :return: The class name of the state.
        """
        return HostAgentStatus.ASSIGN.value


@HostAgentStateManager.register
class ConfirmHostAgentState(HostAgentState):
    """
    The class for the confirm host agent state.
    """

    def __init__(self) -> None:
        """
        Initialize the confirm state.
        """
        self._confirm = None

    async def handle(
        self, agent: "HostAgent", context: Optional["Context"] = None
    ) -> None:
        """
        Handle the agent for the current step.
        :param agent: The agent to handle.
        :param context: The context for the agent and session.
        """
        self._confirm = agent.process_confirmation()
        await agent.process_resume()

    def next_state(self, agent: "HostAgent") -> AgentState:
        """
        Get the next state of the agent.
        :param agent: The current agent.
        :return: The state for the next step.
        """
        return super().next_state(agent)

    def is_round_end(self) -> bool:
        """
        Check if the round ends.
        :return: True if the round ends, False otherwise.
        """
        return False

    @classmethod
    def name(cls) -> str:
        """
        The class name of the state.
        :return: The class name of the state.
        """
        return HostAgentStatus.CONFIRM.value


@HostAgentStateManager.register
class PendingHostAgentState(HostAgentState):
    """
    The class for the pending host agent state.
    """

    async def handle(
        self, agent: "HostAgent", context: Optional["Context"] = None
    ) -> None:
        """
        Handle the agent for the current step.
        :param agent: The agent to handle.
        :param context: The context for the agent and session.
        """

        # Ask the user questions to help the agent to proceed.
        agent.process_asker(ask_user=ufo_config.system.ask_question)

    def is_round_end(self) -> bool:
        """
        Check if the round ends.
        :return: True if the round ends, False otherwise.
        """
        return False

    def next_state(self, agent: HostAgent) -> AgentState:
        """
        Get the next state of the agent.
        :param agent: The current agent.
        :return: The state for the next step.
        """
        agent.status = HostAgentStatus.CONTINUE.value
        return ContinueHostAgentState()

    @classmethod
    def name(cls) -> str:
        """
        The class name of the state.
        :return: The class name of the state.
        """
        return HostAgentStatus.PENDING.value


@HostAgentStateManager.register
class ErrorHostAgentState(HostAgentState):
    """
    The class for the error host agent state.
    """

    def is_round_end(self) -> bool:
        """
        Check if the round ends.
        :return: True if the round ends, False otherwise.
        """
        return True

    def next_state(self, agent: HostAgent) -> AgentState:
        """
        Get the next state of the agent.
        :param agent: The current agent.
        :return: The state for the next step.
        """
        return FinishHostAgentState()

    @classmethod
    def name(cls) -> str:
        """
        The class name of the state.
        :return: The class name of the
        """
        return HostAgentStatus.ERROR.value


@HostAgentStateManager.register
class FailHostAgentState(HostAgentState):
    """
    The class for the fail host agent state.
    """

    def is_round_end(self) -> bool:
        """
        Check if the round ends.
        :return: True if the round ends, False otherwise.
        """
        return True

    def next_state(self, agent: HostAgent) -> AgentState:
        """
        Get the next state of the agent.
        :param agent: The current agent.
        :return: The state for the next step.
        """
        return FinishHostAgentState()

    @classmethod
    def name(cls) -> str:
        """
        The class name of the state.
        :return: The class name of the
        """
        return HostAgentStatus.FAIL.value


@HostAgentStateManager.register
class NoneHostAgentState(HostAgentState):
    """
    The class for the none host agent state.
    """

    def is_round_end(self) -> bool:
        """
        Check if the round ends.
        :return: True if the round ends, False otherwise.
        """
        return True

    @classmethod
    def name(cls) -> str:
        """
        The class name of the state.
        :return: The class name of the state.
        """
        return ""
