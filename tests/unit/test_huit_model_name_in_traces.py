"""The HUIT chat models name their model for tracing (#846).

Phoenix takes an LLM span's ``llm.model_name`` from the run: OpenInference reads
``llm_output``, then ``metadata["ls_model_name"]``, then ``invocation_params``.
LangChain's ``BaseChatModel._get_ls_params`` builds ``ls_model_name`` from a
``model`` or ``model_name`` field, and both HUIT classes have only ``model_id``, so
the pilot's 420 Converse spans had a null model name.

Every test fakes the transport. Nothing here calls HUIT.
"""

import json
from typing import Any, Dict, List

import pytest
from langchain_core.callbacks import BaseCallbackHandler
from langchain_core.messages import HumanMessage
from langchain_core.tools import tool

from src.archi.providers import huit_bedrock_converse_provider as converse
from src.archi.providers import huit_bedrock_provider as anthropic

CONVERSE_MODEL = "nvidia.nemotron-nano-3-30b"
ANTHROPIC_MODEL = "us.anthropic.claude-sonnet-4-5-20250929-v1:0"
KEY = "test-key-do-not-leak"


class _Response:
    status_code = 200

    def __init__(self, payload: Dict[str, Any]) -> None:
        self._payload = payload
        self.text = json.dumps(payload)

    def json(self) -> Dict[str, Any]:
        return self._payload


def _converse_reply() -> Dict[str, Any]:
    return {
        "output": {"message": {"role": "assistant", "content": [{"text": "hello"}]}},
        "stopReason": "end_turn",
        "usage": {"inputTokens": 3, "outputTokens": 5, "totalTokens": 8},
    }


def _anthropic_reply() -> Dict[str, Any]:
    return {
        "content": [{"type": "text", "text": "hello"}],
        "usage": {"input_tokens": 3, "output_tokens": 5},
    }


class _Recorder(BaseCallbackHandler):
    """Keeps what each chat-model start hands to a tracer."""

    def __init__(self) -> None:
        self.starts: List[Dict[str, Any]] = []

    def on_chat_model_start(self, serialized, messages, *, metadata=None, **kwargs):
        self.starts.append(
            {
                "metadata": dict(metadata or {}),
                "invocation_params": dict(kwargs.get("invocation_params") or {}),
            }
        )


def _converse_model(monkeypatch, model_id: str = CONVERSE_MODEL):
    monkeypatch.setattr(
        converse.requests, "post", lambda *a, **k: _Response(_converse_reply())
    )
    return converse.HuitBedrockConverseChat(model_id=model_id, api_key=KEY)


def _anthropic_model(monkeypatch, model_id: str = ANTHROPIC_MODEL):
    monkeypatch.setattr(
        anthropic.requests, "post", lambda *a, **k: _Response(_anthropic_reply())
    )
    return anthropic.HuitBedrockChat(model_id=model_id, api_key=KEY)


MODELS = [
    pytest.param(_converse_model, CONVERSE_MODEL, "huitbedrockconverse", id="converse"),
    pytest.param(_anthropic_model, ANTHROPIC_MODEL, "huitbedrock", id="anthropic"),
]


@tool
def search_docs(query: str) -> str:
    """Search the documentation."""
    return query


@pytest.mark.parametrize("build, model_id, provider", MODELS)
def test_invoke_names_the_model_for_the_tracer(monkeypatch, build, model_id, provider):
    recorder = _Recorder()

    build(monkeypatch).invoke([HumanMessage("hi")], config={"callbacks": [recorder]})

    (start,) = recorder.starts
    assert start["metadata"]["ls_model_name"] == model_id
    # The provider name the spans already carry does not change.
    assert start["metadata"]["ls_provider"] == provider


@pytest.mark.parametrize("build, model_id, provider", MODELS)
def test_a_model_with_tools_bound_names_the_model(
    monkeypatch, build, model_id, provider
):
    """The agent binds its search tools, so its calls go through this path."""
    recorder = _Recorder()
    model = build(monkeypatch).bind_tools([search_docs])

    model.invoke([HumanMessage("hi")], config={"callbacks": [recorder]})

    (start,) = recorder.starts
    assert start["metadata"]["ls_model_name"] == model_id


@pytest.mark.parametrize("build, model_id, provider", MODELS)
def test_stream_names_the_model(monkeypatch, build, model_id, provider):
    """The chat agent runs with stream_mode="messages", which streams the model."""
    recorder = _Recorder()

    list(
        build(monkeypatch).stream(
            [HumanMessage("hi")], config={"callbacks": [recorder]}
        )
    )

    (start,) = recorder.starts
    assert start["metadata"]["ls_model_name"] == model_id


def test_an_unset_model_id_adds_no_empty_name(monkeypatch):
    recorder = _Recorder()

    _converse_model(monkeypatch, model_id="").invoke(
        [HumanMessage("hi")], config={"callbacks": [recorder]}
    )

    (start,) = recorder.starts
    assert "ls_model_name" not in start["metadata"]


@pytest.mark.parametrize("build, model_id, provider", MODELS)
def test_the_api_key_is_not_in_the_trace_inputs(monkeypatch, build, model_id, provider):
    recorder = _Recorder()

    build(monkeypatch).invoke([HumanMessage("hi")], config={"callbacks": [recorder]})

    assert KEY not in json.dumps(recorder.starts, default=str)
