"""Retry an OpenRouter upstream error that arrives inside a 200 response (#843).

OpenRouter streams, so it sends ``200 OK`` before the upstream provider answers.
When that provider is rate-limited, the error comes as the first SSE event, the
openai SDK raises a plain ``openai.APIError``, and ``max_retries`` (which retries
only non-2xx statuses) never fires. In the 2026-12-16 pilot, ``pilot-gpt5mini``
lost 11 of 35 questions this way.

The fake here is the HTTP transport (``httpx.MockTransport``): the real openai
SDK parses the stream and raises its real error. No network.
"""

from __future__ import annotations

import asyncio
import json
import logging
from typing import Any, Callable, Dict, List

import httpx
import openai
import pytest
from langchain_core.messages import HumanMessage
from langchain_core.tools import tool
from langchain_openai import ChatOpenAI

from src.archi.providers import openrouter_retry
from src.archi.providers.base import ProviderConfig, ProviderType
from src.archi.providers.openrouter_provider import OpenRouterProvider
from src.archi.providers.openrouter_retry import (
    OpenRouterRetryChat,
    upstream_error_code,
)

FAKE_KEY = "sk-or-test-not-a-real-key"
RATE_LIMITED = {
    "code": 429,
    "message": (
        "openai/gpt-5-mini is temporarily rate-limited upstream. Please retry "
        "shortly, or add your own provider key"
    ),
}


def _event(payload: Dict[str, Any]) -> str:
    return f"data: {json.dumps(payload)}\n\n"


def _chunk(delta: Dict[str, Any], finish: Any = None) -> Dict[str, Any]:
    return {
        "id": "gen-1",
        "object": "chat.completion.chunk",
        "created": 1,
        "model": "openai/gpt-5-mini",
        "choices": [{"index": 0, "delta": delta, "finish_reason": finish}],
    }


def _error_event(error: Dict[str, Any]) -> str:
    payload = _chunk({"content": ""}, "error")
    payload["error"] = error
    return _event(payload)


def _text_stream(text: str) -> str:
    return (
        _event(_chunk({"role": "assistant", "content": text}))
        + _event(_chunk({}, "stop"))
        + "data: [DONE]\n\n"
    )


def _tool_call_stream() -> str:
    call = {
        "index": 0,
        "id": "call_1",
        "type": "function",
        "function": {"name": "search_docs", "arguments": '{"query": "cannon"}'},
    }
    return (
        _event(_chunk({"role": "assistant", "content": None, "tool_calls": [call]}))
        + _event(_chunk({}, "tool_calls"))
        + "data: [DONE]\n\n"
    )


class _Server:
    """Answers each request with the next scripted body and counts requests."""

    def __init__(self, *bodies: Any) -> None:
        self.bodies = list(bodies)
        self.requests: List[Dict[str, Any]] = []

    def _respond(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(json.loads(request.content))
        body = self.bodies.pop(0)
        if isinstance(body, httpx.Response):
            return body
        if isinstance(body, dict):
            return httpx.Response(200, json=body)
        return httpx.Response(
            200, headers={"content-type": "text/event-stream"}, content=body
        )

    def handler(self) -> Callable[[httpx.Request], httpx.Response]:
        return self._respond

    async def ahandler(self, request: httpx.Request) -> httpx.Response:
        return self._respond(request)


@pytest.fixture(autouse=True)
def _no_sleep(monkeypatch):
    delays: List[float] = []
    monkeypatch.setattr(openrouter_retry, "_sleep", delays.append)

    async def _asleep(seconds: float) -> None:
        delays.append(seconds)

    monkeypatch.setattr(openrouter_retry, "_asleep", _asleep)
    return delays


def _model(server: _Server, retries: int = 3, **extra: Any) -> OpenRouterRetryChat:
    kwargs: Dict[str, Any] = {
        "model": "openai/gpt-5-mini",
        "api_key": FAKE_KEY,
        "base_url": "https://openrouter.test/api/v1",
        "streaming": True,
        "max_retries": 0,
        "upstream_retries": retries,
        "http_client": httpx.Client(transport=httpx.MockTransport(server.handler())),
        "http_async_client": httpx.AsyncClient(
            transport=httpx.MockTransport(server.ahandler)
        ),
    }
    kwargs.update(extra)
    return OpenRouterRetryChat(**kwargs)


# --- the acceptance criteria ---------------------------------------------------


def test_an_upstream_error_once_then_an_answer_gives_one_reply_in_two_attempts():
    server = _Server(_error_event(RATE_LIMITED), _text_stream("It is free."))

    reply = _model(server).invoke([HumanMessage("What does Cannon cost?")])

    assert reply.content == "It is free."
    assert len(server.requests) == 2


def test_a_non_retryable_error_is_raised_after_one_attempt():
    server = _Server(_error_event({"code": 400, "message": "Invalid model specified"}))

    with pytest.raises(openai.APIError, match="Invalid model specified"):
        _model(server).invoke([HumanMessage("q")])

    assert len(server.requests) == 1


def test_bind_tools_on_the_returned_model_still_produces_tool_calls():
    @tool
    def search_docs(query: str) -> str:
        """Search the documentation."""
        return query

    server = _Server(_error_event(RATE_LIMITED), _tool_call_stream())

    reply = _model(server).bind_tools([search_docs]).invoke([HumanMessage("q")])

    assert reply.tool_calls == [
        {
            "name": "search_docs",
            "args": {"query": "cannon"},
            "id": "call_1",
            "type": "tool_call",
        }
    ]
    assert len(server.requests) == 2
    assert server.requests[1]["tools"][0]["function"]["name"] == "search_docs"


# --- when not to retry -----------------------------------------------------------


def test_an_error_after_the_first_chunk_is_not_retried():
    """A partial answer has already reached the caller's callbacks."""
    partial = _event(_chunk({"role": "assistant", "content": "It is"}))
    server = _Server(partial + _error_event({"code": 502, "message": "disconnected"}))

    with pytest.raises(openai.APIError, match="disconnected"):
        _model(server).invoke([HumanMessage("q")])

    assert len(server.requests) == 1


def test_the_retries_stop_at_the_configured_count(_no_sleep):
    server = _Server(*[_error_event(RATE_LIMITED)] * 3)

    with pytest.raises(openai.APIError, match="rate-limited upstream"):
        _model(server, retries=2).invoke([HumanMessage("q")])

    assert len(server.requests) == 3
    assert len(_no_sleep) == 2


def test_an_http_status_error_is_left_to_max_retries():
    """A non-2xx status is an APIStatusError: the SDK's own retry handles it."""
    server = _Server(httpx.Response(429, json={"error": RATE_LIMITED}))

    with pytest.raises(openai.RateLimitError):
        _model(server).invoke([HumanMessage("q")])

    assert len(server.requests) == 1


# --- the other paths -------------------------------------------------------------


def test_a_5xx_upstream_error_is_retried():
    server = _Server(
        _error_event({"code": 503, "message": "No available providers"}),
        _text_stream("ok"),
    )

    assert _model(server).invoke([HumanMessage("q")]).content == "ok"
    assert len(server.requests) == 2


def test_the_async_path_retries():
    server = _Server(_error_event(RATE_LIMITED), _text_stream("It is free."))

    reply = asyncio.run(_model(server).ainvoke([HumanMessage("q")]))

    assert reply.content == "It is free."
    assert len(server.requests) == 2


def test_the_async_path_does_not_retry_a_non_retryable_error():
    server = _Server(_error_event({"code": 401, "message": "No auth"}))

    with pytest.raises(openai.APIError, match="No auth"):
        asyncio.run(_model(server).ainvoke([HumanMessage("q")]))

    assert len(server.requests) == 1


def test_a_non_streaming_reply_with_an_error_body_is_retried():
    """With ``streaming: false``, OpenRouter returns the error in a 200 JSON body
    and langchain_openai raises ``ValueError(error_dict)``."""
    answer = {
        "id": "gen-2",
        "object": "chat.completion",
        "created": 1,
        "model": "openai/gpt-5-mini",
        "choices": [
            {
                "index": 0,
                "message": {"role": "assistant", "content": "ok"},
                "finish_reason": "stop",
            }
        ],
    }
    server = _Server({"error": RATE_LIMITED}, answer)

    reply = _model(server, streaming=False).invoke([HumanMessage("q")])

    assert reply.content == "ok"
    assert len(server.requests) == 2


def test_the_async_non_streaming_path_retries():
    answer = {
        "id": "gen-2",
        "object": "chat.completion",
        "created": 1,
        "model": "openai/gpt-5-mini",
        "choices": [
            {
                "index": 0,
                "message": {"role": "assistant", "content": "ok"},
                "finish_reason": "stop",
            }
        ],
    }
    server = _Server({"error": RATE_LIMITED}, answer)

    reply = asyncio.run(_model(server, streaming=False).ainvoke([HumanMessage("q")]))

    assert reply.content == "ok"
    assert len(server.requests) == 2


# --- backoff and logging -----------------------------------------------------------


def test_the_backoff_grows_and_is_capped(_no_sleep):
    server = _Server(*[_error_event(RATE_LIMITED)] * 7)

    with pytest.raises(openai.APIError):
        _model(server, retries=6).invoke([HumanMessage("q")])

    ceilings = [min(openrouter_retry.MAX_DELAY, 2.0 * 2**n) for n in range(6)]
    assert len(_no_sleep) == 6
    for delay, ceiling in zip(_no_sleep, ceilings):
        assert ceiling / 2 <= delay <= ceiling


def test_a_retry_is_logged_without_the_api_key(caplog):
    server = _Server(_error_event(RATE_LIMITED), _text_stream("ok"))

    with caplog.at_level(logging.WARNING):
        _model(server).invoke([HumanMessage("q")])

    assert "upstream error 429" in caplog.text
    assert "attempt 1 of 4" in caplog.text
    assert FAKE_KEY not in caplog.text


def test_a_retry_log_leaves_out_the_upstream_message(caplog):
    # The upstream message is provider text that the operator does not control;
    # a provider that echoes request data must not put it in the service log.
    leaky = {"code": 429, "message": f"rate-limited; key was {FAKE_KEY}"}
    server = _Server(_error_event(leaky), _text_stream("ok"))

    with caplog.at_level(logging.WARNING):
        _model(server).invoke([HumanMessage("q")])

    assert "upstream error 429" in caplog.text
    assert FAKE_KEY not in caplog.text
    assert "rate-limited; key was" not in caplog.text


# --- the classifier ---------------------------------------------------------------


def _api_error(body: Any) -> openai.APIError:
    request = httpx.Request("POST", "https://openrouter.test/api/v1/chat/completions")
    return openai.APIError("upstream", request, body=body)


@pytest.mark.parametrize(
    "exc, code",
    [
        (_api_error({"code": 429, "message": "x"}), 429),
        (_api_error({"code": "502", "message": "x"}), 502),
        (_api_error({"code": 400, "message": "x"}), None),
        (_api_error({"code": "server_error", "message": "x"}), None),
        (_api_error({"message": "no code"}), None),
        (_api_error("not a dict"), None),
        (ValueError({"code": 503, "message": "x"}), 503),
        (ValueError("plain"), None),
        (RuntimeError({"code": 429}), None),
    ],
)
def test_upstream_error_code(exc, code):
    assert upstream_error_code(exc) == code


# --- the provider -----------------------------------------------------------------


def _provider(extra_kwargs: Dict[str, Any]) -> OpenRouterProvider:
    return OpenRouterProvider(
        ProviderConfig(
            provider_type=ProviderType.OPENROUTER,
            api_key_env="OPENROUTER_API_KEY",
            base_url="https://openrouter.test/api/v1",
            extra_kwargs=extra_kwargs,
        )
    )


def test_without_the_key_the_provider_returns_a_plain_chat_openai(monkeypatch):
    monkeypatch.setenv("OPENROUTER_API_KEY", FAKE_KEY)

    model = _provider({"max_retries": 4}).get_chat_model("openai/gpt-5-mini")

    assert type(model) is ChatOpenAI
    assert model.max_retries == 4


def test_the_key_turns_the_retry_on(monkeypatch):
    monkeypatch.setenv("OPENROUTER_API_KEY", FAKE_KEY)

    model = _provider({"upstream_retries": 3}).get_chat_model("openai/gpt-5-mini")

    assert isinstance(model, OpenRouterRetryChat)
    assert model.upstream_retries == 3
    assert model.streaming is True
    assert "upstream_retries" not in model.model_kwargs


@pytest.mark.parametrize("value", [0, None])
def test_zero_or_null_keeps_the_plain_model(monkeypatch, value):
    monkeypatch.setenv("OPENROUTER_API_KEY", FAKE_KEY)

    model = _provider({"upstream_retries": value}).get_chat_model("m")

    assert type(model) is ChatOpenAI
    assert "upstream_retries" not in model.model_kwargs


@pytest.mark.parametrize("value", [-1, "3", True, 2.5])
def test_an_invalid_count_is_ignored_with_a_warning(monkeypatch, caplog, value):
    monkeypatch.setenv("OPENROUTER_API_KEY", FAKE_KEY)

    with caplog.at_level(logging.WARNING):
        model = _provider({"upstream_retries": value}).get_chat_model("m")

    assert type(model) is ChatOpenAI
    assert "upstream_retries" in caplog.text
    assert "upstream_retries" not in model.model_kwargs
