"""The step-limit wrap-up answers the question; it does not narrate the attempt (#839).

At the recursion limit, ``_handle_recursion_limit_error`` asks the model for one
last message. The prompt asked for "1) Brief summary of what was attempted", and
the pilot's answers began "**1. Summary of the attempt** The agent tried to ...".
That text was returned to the user, and to the benchmark, as the answer.

A unit test cannot run a real model, so the fake here obeys its prompt: when the
prompt asks for a summary of the attempt, it writes one. No network.
"""

from __future__ import annotations

import asyncio
from types import SimpleNamespace
from typing import Any, List, Optional
from unittest.mock import patch

from langchain_core.documents import Document
from langchain_core.language_models import BaseChatModel
from langchain_core.messages import (
    AIMessage,
    BaseMessage,
    HumanMessage,
    SystemMessage,
    ToolMessage,
)
from langchain_core.outputs import ChatGeneration, ChatResult
from langgraph.errors import GraphRecursionError

from src.archi.pipelines.agents import base_react
from src.archi.pipelines.agents.base_react import BaseReActAgent

QUESTION = "What is the exact dollar-per-core-hour price for Cannon CPU time?"
ANSWER = "FASRC does not publish a per-core-hour price for Cannon."
NARRATION = "**1. Summary of the attempt** The agent tried to find the price."


class _ObedientModel(BaseChatModel):
    """Writes the narration when the prompt asks for it, the answer otherwise."""

    prompts: List[str] = []

    @property
    def _llm_type(self) -> str:
        return "obedient-fake"

    def _generate(
        self,
        messages: List[BaseMessage],
        stop: Optional[List[str]] = None,
        run_manager: Optional[Any] = None,
        **kwargs: Any,
    ) -> ChatResult:
        system = messages[0]
        assert isinstance(system, SystemMessage)
        self.prompts.append(system.content)
        lowered = system.content.lower()
        asks_for_narration = "summar" in lowered and "attempt" in lowered
        text = NARRATION if asks_for_narration else ANSWER
        return ChatResult(generations=[ChatGeneration(message=AIMessage(text))])


def _agent(model: BaseChatModel) -> BaseReActAgent:
    spec = SimpleNamespace(tools=[], prompt="Answer from the docs.")
    with patch.object(base_react, "get_model", lambda *a, **k: model):
        agent = BaseReActAgent(
            config={"services": {"chat_app": {"providers": {}}}},
            agent_spec=spec,
            default_provider="fake",
            default_model="fake-model",
        )
    memory = agent.start_run_memory()
    memory.record_documents(
        "search_vectorstore_hybrid",
        [
            Document(
                page_content="Cannon is free to use for FASRC account holders.",
                metadata={"path": "docs/cannon/pricing.md"},
            )
        ],
    )
    return agent


def _transcript() -> List[BaseMessage]:
    return [
        HumanMessage(QUESTION),
        AIMessage(
            content="",
            tool_calls=[
                {"name": "search_vectorstore_hybrid", "args": {"query": "q"}, "id": "a"}
            ],
        ),
        ToolMessage(content="Cannon is free to use.", tool_call_id="a"),
    ]


def _error() -> GraphRecursionError:
    return GraphRecursionError("Recursion limit of 50 reached")


def test_the_wrap_up_is_an_answer_not_a_summary_of_the_attempt():
    model = _ObedientModel(prompts=[])
    agent = _agent(model)

    output = agent._handle_recursion_limit_error(
        error=_error(),
        recursion_limit=50,
        latest_messages=_transcript(),
        agent_inputs=None,
    )

    assert output.answer == ANSWER
    assert "Summary of the attempt" not in output.answer
    assert output.metadata.get("recursion_exhausted") is True


def test_the_async_wrap_up_is_an_answer_too():
    model = _ObedientModel(prompts=[])
    agent = _agent(model)

    output = asyncio.run(
        agent._handle_recursion_limit_error_async(
            error=_error(),
            recursion_limit=50,
            latest_messages=_transcript(),
            agent_inputs=None,
        )
    )

    assert output.answer == ANSWER


def test_the_question_comes_from_the_inputs_when_the_transcript_lacks_it():
    """The stream handler passes the messages it emitted: AI and tool messages,
    no question. The removed step notes used to carry "Latest user message"
    (adversarial review), so the prompt reads the inputs instead."""
    agent = _agent(_ObedientModel(prompts=[]))
    transcript = _transcript()[1:]

    prompt = agent._build_wrap_up_prompt(
        50, _error(), transcript, {"messages": [HumanMessage(QUESTION)]}
    )

    assert f"User request or latest message:\n{QUESTION}" in prompt


def test_the_prompt_asks_for_an_answer_or_a_plain_not_covered():
    agent = _agent(_ObedientModel(prompts=[]))

    prompt = agent._build_wrap_up_prompt(50, _error(), _transcript(), None)

    assert QUESTION in prompt
    assert "documentation does not cover" in prompt
    # The evidence stays: the retrieved document and the recent turns.
    assert "docs/cannon/pricing.md" in prompt
    assert "Cannon is free to use." in prompt
    # The parts that invited a narration are gone.
    lowered = prompt.lower()
    assert "what was attempted" not in lowered
    assert "recursion limit" not in lowered
    assert "error detail" not in lowered
    assert "notes / steps" not in lowered
