"""A step-limit wrap-up keeps the transcript that led to it (#840).

When the compiled agent raises ``GraphRecursionError`` from ``invoke``, LangGraph
returns no state, and ``BaseReActAgent.invoke`` used to hand the wrap-up handler an
empty message list. The benchmark row then held one ``ai_message`` and no
``tool_call`` entry, although the model had searched about 25 times (pilot arm
``pilot-nemnano``, 12 of 35 rows).

These tests drive a real ``create_agent`` graph with a fake chat model that asks
for a tool on every turn, so the recursion limit is reached for real. No network.
"""

from __future__ import annotations

import uuid
from types import SimpleNamespace
from typing import Any, List, Optional
from unittest.mock import patch

from langchain.agents import create_agent
from langchain_core.language_models import BaseChatModel
from langchain_core.messages import (
    AIMessage,
    BaseMessage,
    HumanMessage,
    RemoveMessage,
    ToolMessage,
)
from langchain_core.outputs import ChatGeneration, ChatResult
from langchain_core.tools import tool
from langgraph.errors import GraphRecursionError
from langgraph.types import Command

from src.archi.pipelines.agents import base_react
from src.archi.pipelines.agents.base_react import BaseReActAgent
from src.archi.pipelines.agents.utils.transcript_recorder import (
    GraphTranscriptRecorder,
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


class _WrapUpModel(BaseChatModel):
    """Fake chat model for the agent's own wrap-up call: plain text, no tools."""

    @property
    def _llm_type(self) -> str:
        return "wrap-up-fake"

    def bind_tools(self, tools: Any, **kwargs: Any) -> "_WrapUpModel":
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


def _graph():
    return create_agent(model=_AlwaysSearchModel(), tools=[search_docs])


def _tool_call_queries(messages: List[BaseMessage]) -> List[str]:
    return [
        call["args"]["query"]
        for message in messages
        if isinstance(message, AIMessage)
        for call in (message.tool_calls or [])
    ]


# --- the recorder against a real graph -------------------------------------


def test_the_recorder_rebuilds_the_state_lost_to_the_recursion_error():
    seed = [HumanMessage(content="What does Cannon CPU time cost?")]
    recorder = GraphTranscriptRecorder(seed)

    try:
        _graph().invoke(
            {"messages": seed}, {"recursion_limit": 7, "callbacks": [recorder]}
        )
    except GraphRecursionError:
        pass
    else:  # pragma: no cover - the fake never stops asking for tools
        raise AssertionError("the fake model should exhaust the recursion limit")

    messages = recorder.messages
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


def test_the_recorder_matches_the_state_of_a_run_that_ends_normally():
    seed = [HumanMessage(content="hi")]
    recorder = GraphTranscriptRecorder(seed)
    graph = create_agent(model=_WrapUpModel(), tools=[search_docs])

    state = graph.invoke({"messages": seed}, {"callbacks": [recorder]})

    assert [m.content for m in recorder.messages] == [
        m.content for m in state["messages"]
    ]


# --- the recorder's event handling, driven directly ------------------------


def _node_run(recorder: GraphTranscriptRecorder, root, outputs, parent=None):
    node = uuid.uuid4()
    recorder.on_chain_start({}, {}, run_id=node, parent_run_id=parent or root)
    recorder.on_chain_end(outputs, run_id=node, parent_run_id=parent or root)
    return node


def test_nested_runs_inside_a_node_are_not_counted_twice():
    recorder = GraphTranscriptRecorder([HumanMessage(content="q", id="h")])
    root = uuid.uuid4()
    recorder.on_chain_start({}, {}, run_id=root, parent_run_id=None)
    node = _node_run(
        recorder, root, {"messages": [AIMessage(content="from the node", id="a1")]}
    )
    # A chain inside that node returns a "messages" key of its own.
    _node_run(
        recorder,
        root,
        {"messages": [AIMessage(content="nested", id="n1")]},
        parent=node,
    )

    assert [m.content for m in recorder.messages] == ["q", "from the node"]


def test_a_command_update_and_a_removal_are_applied_like_the_graph_does():
    recorder = GraphTranscriptRecorder([HumanMessage(content="q", id="h")])
    root = uuid.uuid4()
    recorder.on_chain_start({}, {}, run_id=root, parent_run_id=None)
    _node_run(recorder, root, {"messages": [AIMessage(content="old", id="a1")]})
    _node_run(
        recorder,
        root,
        Command(
            update={
                "messages": [
                    RemoveMessage(id="a1"),
                    AIMessage(content="new", id="a2"),
                ]
            }
        ),
    )
    _node_run(recorder, root, {"jump_to": None})  # an update with no messages
    _node_run(recorder, root, None)  # a node that returned nothing

    assert [m.content for m in recorder.messages] == ["q", "new"]


def test_an_unreadable_update_never_breaks_the_run():
    recorder = GraphTranscriptRecorder([HumanMessage(content="q", id="h")])
    root = uuid.uuid4()
    recorder.on_chain_start({}, {}, run_id=root, parent_run_id=None)
    _node_run(recorder, root, {"messages": [RemoveMessage(id="no-such-id")]})

    # The bad update is skipped; what was recorded before it is kept.
    assert [m.content for m in recorder.messages] == ["q"]


# --- through BaseReActAgent.invoke and the benchmark row --------------------


def _agent() -> BaseReActAgent:
    spec = SimpleNamespace(tools=[], prompt="Answer from the docs.")
    with patch.object(base_react, "get_model", lambda *a, **k: _WrapUpModel()):
        agent = BaseReActAgent(
            config={"services": {"chat_app": {"providers": {}, "recursion_limit": 7}}},
            agent_spec=spec,
            default_provider="fake",
            default_model="fake-model",
        )
    agent.agent = _graph()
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
        chain=lambda history: agent.invoke(history=history, vectorstore=None)
    )
    item = {"user_input": "What does Cannon CPU time cost?", "reference": "n/a"}

    row = bench._answer_and_score_question(item, 1, {"RAGAS"})["q_results"]

    assert row["status"] == STEP_LIMIT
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
