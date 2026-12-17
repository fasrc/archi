"""A step-limit wrap-up keeps the transcript that led to it (#840).

When the compiled agent raises ``GraphRecursionError`` from ``invoke``, LangGraph
returns no state, and ``BaseReActAgent.invoke`` used to hand the wrap-up handler an
empty message list. The benchmark row then held one ``ai_message`` and no
``tool_call`` entry, although the model had searched about 25 times (pilot arm
``pilot-nemnano``, 12 of 35 rows).

These tests drive real LangGraph graphs, including a ``create_agent`` graph with a
fake chat model that asks for a tool on every turn, so the recursion limit is
reached for real. No network.
"""

from __future__ import annotations

import operator
import time
from types import SimpleNamespace
from typing import Annotated, Any, List, Optional, TypedDict
from unittest.mock import patch

from langchain.agents import create_agent
from langchain.agents.middleware.types import (
    AgentMiddleware,
    AgentState,
    PrivateStateAttr,
)
from langchain_core.callbacks import BaseCallbackHandler
from langchain_core.language_models import BaseChatModel
from langchain_core.messages import (
    AIMessage,
    BaseMessage,
    HumanMessage,
    RemoveMessage,
    ToolMessage,
)
from langchain_core.outputs import ChatGeneration, ChatResult
from langchain_core.runnables import RunnableLambda
from langchain_core.tools import tool
from langgraph.checkpoint.memory import InMemorySaver
from langgraph.errors import GraphRecursionError
from langgraph.graph import END, START, StateGraph
from langgraph.graph.message import REMOVE_ALL_MESSAGES, add_messages
from langgraph.types import interrupt

from src.archi.pipelines.agents import base_react
from src.archi.pipelines.agents.base_react import BaseReActAgent
from src.archi.pipelines.agents.utils.graph_state import (
    LastState,
    invoke_keeping_state,
)
from src.bin.service_benchmark import Benchmarker
from src.utils.benchmark_resilience import STEP_LIMIT


class _AlwaysSearchModel(BaseChatModel):
    """Fake chat model that asks for one more search on every call."""

    calls: int = 0

    @property
    def _llm_type(self) -> str:
        return "always-search-fake"

    def bind_tools(self, tools: Any, **kwargs: Any) -> "_AlwaysSearchModel":
        return self

    def _generate(
        self,
        messages: List[BaseMessage],
        stop: Optional[List[str]] = None,
        run_manager: Optional[Any] = None,
        **kwargs: Any,
    ) -> ChatResult:
        self.calls += 1
        message = AIMessage(
            content="",
            tool_calls=[
                {
                    "name": "search_docs",
                    "args": {"query": f"query {self.calls}"},
                    "id": f"call-{self.calls}",
                }
            ],
        )
        return ChatResult(generations=[ChatGeneration(message=message)])


class _TextModel(BaseChatModel):
    """Fake chat model that answers in text and never asks for a tool."""

    @property
    def _llm_type(self) -> str:
        return "text-fake"

    def bind_tools(self, tools: Any, **kwargs: Any) -> "_TextModel":
        return self

    def _generate(
        self,
        messages: List[BaseMessage],
        stop: Optional[List[str]] = None,
        run_manager: Optional[Any] = None,
        **kwargs: Any,
    ) -> ChatResult:
        message = AIMessage(content="wrap-up text")
        return ChatResult(generations=[ChatGeneration(message=message)])


@tool
def search_docs(query: str) -> str:
    """Search the documentation."""
    return f"passage for {query}"


def _agent_graph():
    return create_agent(model=_AlwaysSearchModel(), tools=[search_docs])


def _tool_call_queries(messages: List[BaseMessage]) -> List[str]:
    return [
        call["args"]["query"]
        for message in messages
        if isinstance(message, AIMessage)
        for call in (message.tool_calls or [])
    ]


# --- invoke_keeping_state ----------------------------------------------------


def test_the_last_committed_state_survives_the_recursion_error():
    last = LastState()
    seed = [HumanMessage(content="What does Cannon CPU time cost?")]

    try:
        invoke_keeping_state(
            _agent_graph(), {"messages": seed}, {"recursion_limit": 7}, last
        )
    except GraphRecursionError:
        pass
    else:  # pragma: no cover - the fake never stops asking for tools
        raise AssertionError("the fake model should exhaust the recursion limit")

    messages = last.messages
    assert messages[0].content == "What does Cannon CPU time cost?"
    assert _tool_call_queries(messages) == [
        "query 1",
        "query 2",
        "query 3",
        "query 4",
    ]
    assert [m.content for m in messages if isinstance(m, ToolMessage)] == [
        "passage for query 1",
        "passage for query 2",
        "passage for query 3",
    ]


def test_a_run_that_ends_returns_what_invoke_returns():
    graph = create_agent(model=_TextModel(), tools=[search_docs])
    inputs = {"messages": [HumanMessage(content="hi", id="h")]}

    expected = graph.invoke(inputs)
    got = invoke_keeping_state(graph, inputs, None, LastState())

    assert [(type(m), m.content) for m in got["messages"]] == [
        (type(m), m.content) for m in expected["messages"]
    ]


class _ScratchState(AgentState):
    scratch: Annotated[str, PrivateStateAttr]


class _ScratchMiddleware(AgentMiddleware):
    """Middleware with private state, which ``invoke`` keeps out of its output."""

    state_schema = _ScratchState

    def before_model(self, state, runtime):
        return {"scratch": "private"}


class _RootOutputs(BaseCallbackHandler):
    def __init__(self):
        self.outputs: List[Any] = []

    def on_chain_end(self, outputs, *, run_id, parent_run_id=None, **kwargs):
        if parent_run_id is None:
            self.outputs.append(outputs)


def test_private_state_stays_out_of_the_output_and_the_callbacks():
    """``invoke`` streams only ``output_channels``; so must the helper
    (adversarial review round 2)."""

    def graph():
        return create_agent(
            model=_TextModel(), tools=[search_docs], middleware=[_ScratchMiddleware()]
        )

    inputs = {"messages": [HumanMessage(content="hi", id="h")]}
    via_invoke, via_helper = _RootOutputs(), _RootOutputs()

    expected = graph().invoke(inputs, {"callbacks": [via_invoke]})
    got = invoke_keeping_state(
        graph(), inputs, {"callbacks": [via_helper]}, LastState()
    )

    assert "scratch" not in expected
    assert set(got) == set(expected)
    assert [set(o) for o in via_helper.outputs] == [set(o) for o in via_invoke.outputs]


class _ParallelState(TypedDict):
    messages: Annotated[list, add_messages]
    rounds: Annotated[int, operator.add]


def _parallel_graph(loop: bool):
    """Two parallel nodes; the slower one resets the transcript.

    LangGraph commits parallel writes in task-path order, not completion order,
    so only the graph's own committed state is right here (adversarial review).
    """

    def slow(state):
        time.sleep(0.05)
        return {
            "messages": [
                RemoveMessage(id=REMOVE_ALL_MESSAGES),
                AIMessage(content="a", id=f"a{state['rounds']}"),
            ],
            "rounds": 1,
        }

    def fast(state):
        return {"messages": [AIMessage(content="z", id=f"z{state['rounds']}")]}

    builder = StateGraph(_ParallelState)
    builder.add_node("slow", slow)
    builder.add_node("fast", fast)
    builder.add_edge(START, "slow")
    builder.add_edge(START, "fast")
    builder.add_node("join", lambda state: {})
    builder.add_edge(["slow", "fast"], "join")
    if loop:
        builder.add_edge("join", "slow")
        builder.add_edge("join", "fast")
    else:
        builder.add_edge("join", END)
    return builder.compile()


def test_parallel_writes_are_kept_in_the_order_the_graph_commits():
    inputs = {"messages": [HumanMessage(content="q", id="h")], "rounds": 0}

    expected = _parallel_graph(loop=False).invoke(inputs)
    got = invoke_keeping_state(_parallel_graph(loop=False), inputs, None, LastState())

    assert [m.content for m in got["messages"]] == [
        m.content for m in expected["messages"]
    ]


def test_parallel_writes_before_a_recursion_error_are_the_committed_ones():
    inputs = {"messages": [HumanMessage(content="q", id="h")], "rounds": 0}
    reference = _parallel_graph(loop=False).invoke(inputs)
    last = LastState()

    try:
        invoke_keeping_state(
            _parallel_graph(loop=True), inputs, {"recursion_limit": 4}, last
        )
    except GraphRecursionError:
        pass

    assert last.value is not None
    # Every round commits the same shape the one-round graph commits.
    assert [m.content for m in last.messages] == [
        m.content for m in reference["messages"]
    ]


def test_interrupts_are_merged_the_way_invoke_merges_them():
    class _State(TypedDict):
        messages: Annotated[list, add_messages]

    def ask(state):
        interrupt("approve?")
        return {}

    builder = StateGraph(_State)
    builder.add_node("ask", ask)
    builder.add_edge(START, "ask")
    builder.add_edge("ask", END)
    graph = builder.compile(checkpointer=InMemorySaver())
    inputs = {"messages": [HumanMessage(content="q", id="h")]}

    expected = graph.invoke(inputs, {"configurable": {"thread_id": "a"}})
    got = invoke_keeping_state(
        graph, inputs, {"configurable": {"thread_id": "b"}}, LastState()
    )

    assert [i.value for i in got["__interrupt__"]] == [
        i.value for i in expected["__interrupt__"]
    ]
    assert [m.content for m in got["messages"]] == ["q"]


def test_a_runnable_that_is_not_a_graph_is_invoked_as_before():
    class _Double:
        def __init__(self):
            self.calls = []

        def invoke(self, inputs, config):
            self.calls.append((inputs, config))
            return {"messages": []}

    double = _Double()
    last = LastState()

    assert invoke_keeping_state(double, {"x": 1}, {"y": 2}, last) == {"messages": []}
    assert double.calls == [({"x": 1}, {"y": 2})]
    assert last.messages == []


# --- through BaseReActAgent.invoke and the benchmark row --------------------


def _agent() -> BaseReActAgent:
    spec = SimpleNamespace(tools=[], prompt="Answer from the docs.")
    with patch.object(base_react, "get_model", lambda *a, **k: _TextModel()):
        agent = BaseReActAgent(
            config={"services": {"chat_app": {"providers": {}, "recursion_limit": 7}}},
            agent_spec=spec,
            default_provider="fake",
            default_model="fake-model",
        )
    agent.agent = _agent_graph()
    return agent


def test_invoke_keeps_the_tool_calls_made_before_the_step_limit():
    output = _agent().invoke(
        history=[("User", "What does Cannon CPU time cost?")], vectorstore=None
    )

    assert output.metadata.get("recursion_exhausted") is True
    assert _tool_call_queries(output.messages) == [
        "query 1",
        "query 2",
        "query 3",
        "query 4",
    ]
    # The wrap-up stays the last message and the answer.
    assert output.messages[-1].content == "wrap-up text"
    assert output.answer == "wrap-up text"


def test_a_caller_traced_from_an_enclosing_runnable_still_sees_the_graph():
    """The change adds no callback, so inherited tracing reaches the graph's
    nodes as before (adversarial review)."""
    names: List[str] = []

    class _Names(BaseCallbackHandler):
        def on_chain_start(self, serialized, inputs, **kwargs):
            names.append(kwargs.get("name"))

    agent = _agent()
    outer = RunnableLambda(
        lambda history: agent.invoke(history=history, vectorstore=None)
    )

    outer.invoke([("User", "q")], {"callbacks": [_Names()]})

    assert "model" in names
    assert "tools" in names


class _RowBenchmarker(Benchmarker):
    """Skip Benchmarker.__init__; keep the real ``prepare_messages``."""

    def __init__(self, chain):
        self.chain = chain

    def _resolve_reference_match_fields(
        self, question_item, reference_sources, modes_being_run
    ):
        return ([], [])


def test_the_benchmark_row_is_step_limit_and_keeps_the_tool_calls():
    agent = _agent()
    bench = _RowBenchmarker(
        # The benchmark passes callbacks= (its usage recorder, #835) like archi does.
        chain=lambda history, **kwargs: agent.invoke(
            history=history, vectorstore=None, **kwargs
        ),
    )
    item = {"user_input": "What does Cannon CPU time cost?", "reference": "n/a"}

    row = bench._answer_and_score_question(item, 1, {"RAGAS"})["q_results"]

    assert row["status"] == STEP_LIMIT
    # The four model turns inside the graph and the wrap-up call after it are all
    # recorded (#835), although the wrap-up passes no callbacks. The fake model
    # reports no token counts.
    assert row["usage"]["calls"] == row["usage"]["unreported_calls"] == 5
    assert row["usage"]["input_tokens"] is None
    tool_calls = [m for m in row["messages"] if m["type"] == "tool_call"]
    assert [m["tool_args"] for m in tool_calls] == [
        "query 1",
        "query 2",
        "query 3",
        "query 4",
    ]
    assert row["messages"][-1] == {
        "type": "ai_message",
        "content": "wrap-up text",
        "total_duration": None,
    }
