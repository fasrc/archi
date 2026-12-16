"""A turn ends with an answer once its tool calls reach a configured cap (#839).

In the 2026-12-16 hosted-model pilot, Nemotron 3 Nano searched with one new query
after another, across three tools, until the 50-step recursion limit on 12 of 35
questions. The per-tool budget only made one tool return a message; nothing ended
the turn.

``services.chat_app.max_tool_calls_per_turn`` sets a cap on all tool calls in a
turn. When it is reached, the next model call has no tools bound and an
instruction to answer from what was retrieved. When it is not set, nothing
changes.

These tests drive real ``create_agent`` graphs with fake chat models. No network.
"""

from __future__ import annotations

import asyncio
import logging
from types import SimpleNamespace
from typing import Any, List, Optional
from unittest.mock import patch

import pytest
from langchain.agents import create_agent
from langchain.agents.middleware.types import ModelResponse
from langchain_core.language_models import BaseChatModel
from langchain_core.messages import (
    AIMessage,
    BaseMessage,
    HumanMessage,
    SystemMessage,
    ToolMessage,
)
from langchain_core.outputs import ChatGeneration, ChatResult
from langchain_core.tools import tool

from src.archi.pipelines.agents import base_react
from src.archi.pipelines.agents.base_react import BaseReActAgent
from src.archi.pipelines.agents.utils.context_middleware import ContextBudgetMiddleware
from src.archi.pipelines.agents.utils.tool_call_cap import (
    NO_ANSWER_TEXT,
    ToolCallCapMiddleware,
    build_tool_call_cap_middleware,
    read_tool_call_cap,
    tool_calls_this_turn,
)

ANSWER = "Cannon CPU time is not billed per core-hour."


class _ToolHungryModel(BaseChatModel):
    """Asks for one more search whenever tools are bound; answers in text otherwise.

    This is the pilot's failure in small: with tools, the model never stops.
    """

    calls: List[dict] = []

    @property
    def _llm_type(self) -> str:
        return "tool-hungry-fake"

    def bind_tools(self, tools: Any, **kwargs: Any):
        return self.bind(tools=list(tools), **kwargs)

    def _generate(
        self,
        messages: List[BaseMessage],
        stop: Optional[List[str]] = None,
        run_manager: Optional[Any] = None,
        **kwargs: Any,
    ) -> ChatResult:
        has_tools = bool(kwargs.get("tools"))
        self.calls.append({"tools": has_tools, "messages": list(messages)})
        if has_tools:
            n = sum(1 for call in self.calls if call["tools"])
            message = AIMessage(
                content="",
                tool_calls=[
                    {"name": "search_docs", "args": {"query": f"q{n}"}, "id": f"c{n}"}
                ],
            )
        else:
            message = AIMessage(content=ANSWER)
        return ChatResult(generations=[ChatGeneration(message=message)])


class _StubbornModel(BaseChatModel):
    """Asks for a tool on every call, even when no tools are bound."""

    content: Any = ""
    calls: int = 0

    @property
    def _llm_type(self) -> str:
        return "stubborn-fake"

    def bind_tools(self, tools: Any, **kwargs: Any):
        return self.bind(tools=list(tools), **kwargs)

    def _generate(
        self,
        messages: List[BaseMessage],
        stop: Optional[List[str]] = None,
        run_manager: Optional[Any] = None,
        **kwargs: Any,
    ) -> ChatResult:
        self.calls += 1
        message = AIMessage(
            content=self.content,
            tool_calls=[
                {
                    "name": "search_docs",
                    "args": {"query": f"q{self.calls}"},
                    "id": f"c{self.calls}",
                }
            ],
            additional_kwargs={"tool_calls": [{"id": f"c{self.calls}"}], "keep": 1},
        )
        return ChatResult(generations=[ChatGeneration(message=message)])


@tool
def search_docs(query: str) -> str:
    """Search the documentation."""
    return f"passage for {query}"


def _graph(model: BaseChatModel, cap: Optional[int]):
    middleware = [ToolCallCapMiddleware(cap)] if cap else []
    return create_agent(
        model=model,
        tools=[search_docs],
        middleware=middleware,
        system_prompt="Answer from the docs.",
    )


def _tool_messages(messages: List[BaseMessage]) -> List[ToolMessage]:
    return [m for m in messages if isinstance(m, ToolMessage)]


# --- the cap in a real agent graph -------------------------------------------


def test_a_model_that_always_asks_for_a_tool_ends_with_an_answer_after_the_cap():
    model = _ToolHungryModel(calls=[])

    result = _graph(model, cap=3).invoke(
        {"messages": [HumanMessage("What does Cannon CPU time cost?")]},
        {"recursion_limit": 50},
    )

    final = result["messages"][-1]
    assert isinstance(final, AIMessage)
    assert final.content == ANSWER
    assert not final.tool_calls
    assert len(_tool_messages(result["messages"])) == 3
    # Three calls with tools and one without: far fewer than the step limit.
    assert [call["tools"] for call in model.calls] == [True, True, True, False]


def test_the_capped_call_tells_the_model_to_answer_from_the_results():
    model = _ToolHungryModel(calls=[])

    _graph(model, cap=2).invoke(
        {"messages": [HumanMessage("What does Cannon CPU time cost?")]},
        {"recursion_limit": 50},
    )

    capped = model.calls[-1]["messages"]
    system = capped[0]
    assert isinstance(system, SystemMessage)
    assert system.content.startswith("Answer from the docs.")
    assert "documentation does not cover" in system.content
    assert "Do not describe your searches" in system.content
    # The calls before the cap keep the original system prompt only.
    assert model.calls[0]["messages"][0].content == "Answer from the docs."
    # The retrieved results stay in the capped request.
    assert any(isinstance(m, ToolMessage) for m in capped)


def test_without_the_cap_the_same_model_runs_to_the_step_limit():
    """The control: with no cap, nothing changes."""
    from langgraph.errors import GraphRecursionError

    with pytest.raises(GraphRecursionError):
        _graph(_ToolHungryModel(calls=[]), cap=None).invoke(
            {"messages": [HumanMessage("q")]}, {"recursion_limit": 12}
        )


def test_the_async_path_obeys_the_cap():
    model = _ToolHungryModel(calls=[])

    result = asyncio.run(
        _graph(model, cap=2).ainvoke(
            {"messages": [HumanMessage("q")]}, {"recursion_limit": 50}
        )
    )

    assert result["messages"][-1].content == ANSWER
    assert [call["tools"] for call in model.calls] == [True, True, False]


def test_only_tool_calls_after_the_latest_question_count():
    model = _ToolHungryModel(calls=[])
    earlier_turn: List[BaseMessage] = [HumanMessage("first question")]
    for n in range(4):
        earlier_turn.append(
            AIMessage(
                content="",
                tool_calls=[{"name": "search_docs", "args": {}, "id": f"old{n}"}],
            )
        )
        earlier_turn.append(ToolMessage(content="old", tool_call_id=f"old{n}"))
    earlier_turn.append(AIMessage(content="first answer"))

    _graph(model, cap=2).invoke(
        {"messages": [*earlier_turn, HumanMessage("second question")]},
        {"recursion_limit": 50},
    )

    assert [call["tools"] for call in model.calls] == [True, True, False]


def test_a_prefilled_search_round_counts_toward_the_cap():
    """FASRCDocsAgent prefills one forced search before the model runs. It is a
    tool call in the turn, so it counts."""
    model = _ToolHungryModel(calls=[])
    forced = [
        HumanMessage("q"),
        AIMessage(
            content="",
            tool_calls=[{"name": "search_docs", "args": {"query": "q"}, "id": "f"}],
        ),
        ToolMessage(content="forced passage", tool_call_id="f"),
    ]

    _graph(model, cap=1).invoke({"messages": forced}, {"recursion_limit": 50})

    assert [call["tools"] for call in model.calls] == [False]


def test_a_model_that_asks_for_tools_without_any_still_ends_the_turn(caplog):
    model = _StubbornModel(content="Partial answer.")

    with caplog.at_level(logging.WARNING):
        result = _graph(model, cap=2).invoke(
            {"messages": [HumanMessage("q")]}, {"recursion_limit": 50}
        )

    final = result["messages"][-1]
    assert final.content == "Partial answer."
    assert final.tool_calls == []
    assert "tool_calls" not in final.additional_kwargs
    assert final.additional_kwargs.get("keep") == 1
    assert model.calls == 3
    assert "after the tool-call cap" in caplog.text


def test_an_empty_reply_after_the_cap_says_nothing_was_found():
    result = _graph(_StubbornModel(content=""), cap=1).invoke(
        {"messages": [HumanMessage("q")]}, {"recursion_limit": 50}
    )

    assert result["messages"][-1].content == NO_ANSWER_TEXT


def test_tool_use_blocks_are_dropped_from_a_list_reply_after_the_cap():
    content = [
        {"type": "text", "text": "From the docs: no."},
        {"type": "tool_use", "id": "c1", "name": "search_docs", "input": {}},
    ]

    result = _graph(_StubbornModel(content=content), cap=1).invoke(
        {"messages": [HumanMessage("q")]}, {"recursion_limit": 50}
    )

    assert result["messages"][-1].content == [
        {"type": "text", "text": "From the docs: no."}
    ]


def test_a_plain_string_block_counts_as_text():
    content = [
        "From the docs: no.",
        {"type": "tool_use", "id": "c1", "name": "search_docs", "input": {}},
    ]

    result = _graph(_StubbornModel(content=content), cap=1).invoke(
        {"messages": [HumanMessage("q")]}, {"recursion_limit": 50}
    )

    assert result["messages"][-1].content == ["From the docs: no."]


def test_a_list_reply_with_no_text_says_nothing_was_found():
    content = [{"type": "tool_use", "id": "c1", "name": "search_docs", "input": {}}]

    result = _graph(_StubbornModel(content=content), cap=1).invoke(
        {"messages": [HumanMessage("q")]}, {"recursion_limit": 50}
    )

    assert result["messages"][-1].content == NO_ANSWER_TEXT


def test_a_bare_message_result_is_cleaned_too():
    middleware = ToolCallCapMiddleware(1)
    request = SimpleNamespace(
        messages=[
            HumanMessage("q"),
            AIMessage(content="", tool_calls=[{"name": "t", "args": {}, "id": "a"}]),
        ],
        system_prompt=None,
        override=lambda **kw: SimpleNamespace(**kw),
    )
    stray = AIMessage(
        content="ok", tool_calls=[{"name": "t", "args": {}, "id": "b"}], id="m1"
    )

    out = middleware.wrap_model_call(request, lambda req: stray)

    assert out.content == "ok"
    assert out.tool_calls == []
    assert out.id == "m1"


def test_a_structured_response_is_left_alone():
    middleware = ToolCallCapMiddleware(1)
    request = SimpleNamespace(
        messages=[
            HumanMessage("q"),
            AIMessage(content="", tool_calls=[{"name": "t", "args": {}, "id": "a"}]),
        ],
        system_prompt="base",
        override=lambda **kw: SimpleNamespace(**kw),
    )
    reply = AIMessage(
        content="", tool_calls=[{"name": "Answer", "args": {}, "id": "s"}]
    )
    response = ModelResponse(result=[reply], structured_response={"a": 1})

    out = middleware.wrap_model_call(request, lambda req: response)

    assert out is response
    assert out.result[0].tool_calls


def test_tool_calls_this_turn_counts_parallel_calls_and_stops_at_the_question():
    messages = [
        AIMessage(content="", tool_calls=[{"name": "t", "args": {}, "id": "x"}]),
        HumanMessage("q"),
        AIMessage(
            content="",
            tool_calls=[
                {"name": "t", "args": {}, "id": "a"},
                {"name": "t", "args": {}, "id": "b"},
            ],
        ),
        ToolMessage(content="", tool_call_id="a"),
        ToolMessage(content="", tool_call_id="b"),
    ]

    assert tool_calls_this_turn(messages) == 2
    assert tool_calls_this_turn([]) == 0


# --- config ------------------------------------------------------------------


def _config(value: Any) -> dict:
    return {"services": {"chat_app": {"max_tool_calls_per_turn": value}}}


def test_an_unset_cap_builds_no_middleware():
    assert build_tool_call_cap_middleware(config={}, pipeline_config={}) == []
    assert build_tool_call_cap_middleware(config=None, pipeline_config=None) == []
    assert (
        build_tool_call_cap_middleware(config=_config(None), pipeline_config={}) == []
    )


def test_the_chat_app_key_sets_the_cap():
    built = build_tool_call_cap_middleware(config=_config(6), pipeline_config={})

    assert len(built) == 1
    assert isinstance(built[0], ToolCallCapMiddleware)
    assert built[0].cap == 6


def test_the_pipeline_key_overrides_the_chat_app_key():
    assert read_tool_call_cap(_config(6), {"max_tool_calls_per_turn": 4}) == 4
    assert read_tool_call_cap(_config(6), {"max_tool_calls_per_turn": None}) == 6


@pytest.mark.parametrize("value", [0, -2, True, False, "6", "six", 2.5, [3], {"a": 1}])
def test_an_invalid_cap_is_ignored_with_a_warning(value, caplog):
    with caplog.at_level(logging.WARNING):
        assert read_tool_call_cap(_config(value), None) is None

    assert "max_tool_calls_per_turn" in caplog.text


@pytest.mark.parametrize(
    "config",
    [
        {"services": "x"},
        {"services": {"chat_app": "x"}},
        {"services": {}},
        "not a dict",
    ],
)
def test_a_malformed_config_means_no_cap(config):
    assert read_tool_call_cap(config, "not a dict") is None


# --- through BaseReActAgent --------------------------------------------------


def _agent(chat_app: dict, model: BaseChatModel) -> BaseReActAgent:
    spec = SimpleNamespace(tools=[], prompt="Answer from the docs.")
    with patch.object(base_react, "get_model", lambda *a, **k: model):
        agent = BaseReActAgent(
            config={"services": {"chat_app": {"providers": {}, **chat_app}}},
            agent_spec=spec,
            default_provider="fake",
            default_model="fake-model",
        )
    agent.agent = agent._create_agent([search_docs], agent.middleware)
    return agent


def test_the_agent_puts_the_cap_outside_the_other_middleware():
    """The first middleware is the outermost, so the cap counts the turn's tool
    calls before the context bound edits the request."""
    agent = _agent(
        {
            "max_tool_calls_per_turn": 3,
            "context_editing": {"context_window": 128000},
        },
        _ToolHungryModel(calls=[]),
    )

    middleware = agent.middleware
    assert isinstance(middleware[0], ToolCallCapMiddleware)
    assert middleware[0].cap == 3
    assert isinstance(middleware[1], ContextBudgetMiddleware)


def test_the_agent_without_the_key_has_no_cap():
    agent = _agent({}, _ToolHungryModel(calls=[]))

    assert not any(isinstance(m, ToolCallCapMiddleware) for m in agent.middleware)


def test_agent_invoke_answers_after_the_cap_instead_of_the_step_limit():
    model = _ToolHungryModel(calls=[])
    agent = _agent({"max_tool_calls_per_turn": 3, "recursion_limit": 50}, model)

    output = agent.invoke(
        history=[("User", "What does Cannon CPU time cost?")], vectorstore=None
    )

    assert output.answer == ANSWER
    assert not output.metadata.get("recursion_exhausted")
    assert len(model.calls) == 4
