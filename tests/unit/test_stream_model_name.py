"""A streamed reply names its model once (#847).

OpenRouter sends more than one stream chunk with a ``finish_reason``.
langchain_openai writes ``model_name`` on each of them, and the chunk merge joins
string values, so the merged reply names ``openai/gpt-5-mini`` as
``openai/gpt-5-miniopenai/gpt-5-mini``. These tests cover the two readers: the usage
recorder and the agent's final-event model.

Every test fakes the transport. Nothing here calls OpenRouter.
"""

import json
from typing import Any, Dict

import httpx
from langchain_core.messages import AIMessageChunk, HumanMessage
from langchain_openai import ChatOpenAI

from src.archi.pipelines.agents.base_react import BaseReActAgent
from src.utils.llm_usage import UsageRecorder

MODEL = "openai/gpt-5-mini"


def _event(payload: Dict[str, Any]) -> str:
    return f"data: {json.dumps(payload)}\n\n"


def _chunk(delta: Dict[str, Any], finish: Any = None, **extra: Any) -> Dict[str, Any]:
    payload = {
        "id": "gen-1",
        "object": "chat.completion.chunk",
        "created": 1,
        "model": MODEL,
        "choices": [{"index": 0, "delta": delta, "finish_reason": finish}],
    }
    payload.update(extra)
    return payload


def _openrouter_stream() -> str:
    """An answer, then two chunks that both carry a finish_reason."""
    usage = {"prompt_tokens": 10, "completion_tokens": 2, "total_tokens": 12}
    return (
        _event(_chunk({"role": "assistant", "content": "It is free."}))
        + _event(_chunk({}, "stop"))
        + _event(_chunk({}, "stop", usage=usage))
        + "data: [DONE]\n\n"
    )


def _model() -> ChatOpenAI:
    def respond(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            headers={"content-type": "text/event-stream"},
            content=_openrouter_stream(),
        )

    return ChatOpenAI(
        model=MODEL,
        api_key="sk-test-not-a-real-key",
        base_url="https://openrouter.test/api/v1",
        streaming=True,
        max_retries=0,
        http_client=httpx.Client(transport=httpx.MockTransport(respond)),
    )


def test_a_streamed_openrouter_reply_is_recorded_under_one_model_name():
    recorder = UsageRecorder(provider="openrouter", model=MODEL)

    reply = _model().invoke([HumanMessage("q")], config={"callbacks": [recorder]})

    # The merge doubles the name on the reply itself.
    assert reply.response_metadata["model_name"] == MODEL + MODEL
    snap = recorder.snapshot()
    assert snap is not None
    (entry,) = snap["by_model"]
    assert entry["model"] == MODEL
    assert (entry["input_tokens"], entry["output_tokens"]) == (10, 2)


def _agent() -> BaseReActAgent:
    # The two readers use no agent state.
    return BaseReActAgent.__new__(BaseReActAgent)


def test_the_final_event_model_is_named_once():
    merged = AIMessageChunk(content="It is free.") + AIMessageChunk(
        content="", response_metadata={"model_name": MODEL}
    )
    merged = merged + AIMessageChunk(
        content="", response_metadata={"model_name": MODEL}
    )

    assert _agent()._extract_model_from_messages([HumanMessage("q"), merged]) == MODEL


def test_the_metadata_fallback_names_the_model_once():
    agent = _agent()

    assert agent._extract_model_from_metadata({"model_name": MODEL * 2}) == MODEL
    assert agent._extract_model_from_metadata({"model": MODEL}) == MODEL
    assert agent._extract_model_from_metadata({}) is None
    assert agent._extract_model_from_metadata(None) is None
