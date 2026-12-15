"""The HUIT Bedrock Converse provider.

Converse is Bedrock's one request shape for every model it hosts. These tests pin the
translation between LangChain messages and that shape, including the history rules the
live proxy enforces (probed 2026-12-15; see the change's design.md).

Every test fakes the transport. Nothing here calls HUIT.
"""

import json

import pytest
from langchain_core.messages import AIMessage, HumanMessage, SystemMessage, ToolMessage

from src.archi.providers import get_provider
from src.archi.providers import huit_bedrock_converse_provider as mod
from src.archi.providers.base import ProviderConfig, ProviderType
from src.archi.providers.huit_bedrock_converse_provider import (
    HuitBedrockConverseChat,
    HuitBedrockConverseProvider,
)

MODEL = "nvidia.nemotron-nano-3-30b"
KEY = "test-key-do-not-leak"


def _reply(content=None, stop="end_turn", usage="default"):
    """A Converse reply payload."""
    payload = {
        "output": {
            "message": {
                "role": "assistant",
                "content": content if content is not None else [{"text": "hello"}],
            }
        },
        "stopReason": stop,
    }
    if usage == "default":
        usage = {"inputTokens": 3, "outputTokens": 5, "totalTokens": 8}
    if usage is not None:
        payload["usage"] = usage
    return payload


class _Response:
    def __init__(self, payload, status=200, text=None):
        self._payload = payload
        self.status_code = status
        self.text = text if text is not None else json.dumps(payload)

    def json(self):
        return self._payload


def _capture(monkeypatch, *responses):
    """Patch the module's `requests.post`. Returns the list of captured calls.

    Each positional argument is a reply payload or a ready `_Response`; they are
    served in order and the last one repeats.
    """
    queue = [r if isinstance(r, _Response) else _Response(r) for r in responses]
    if not queue:
        queue = [_Response(_reply())]
    calls = []

    def fake_post(url, headers=None, data=None, timeout=None):
        calls.append(
            {
                "url": url,
                "headers": headers,
                "body": json.loads(data or "{}"),
                "timeout": timeout,
            }
        )
        return queue[min(len(calls) - 1, len(queue) - 1)]

    monkeypatch.setattr(mod.requests, "post", fake_post)
    return calls


def _model(**kwargs):
    return HuitBedrockConverseChat(model_id=MODEL, api_key=KEY, **kwargs)


# --- 1. the provider resolves and posts to /converse -------------------------


def test_provider_resolves_by_name_and_posts_to_converse(monkeypatch):
    monkeypatch.setenv("HUIT_API_KEY", KEY)
    calls = _capture(monkeypatch)

    provider = get_provider("huit_bedrock_converse", use_cache=False)
    assert provider.is_configured
    result = provider.get_chat_model(MODEL).invoke("hi")

    assert result.content == "hello"
    assert len(calls) == 1
    assert calls[0]["url"] == (
        "https://go.apis.huit.harvard.edu/ais-bedrock-llm/v2" f"/model/{MODEL}/converse"
    )
    assert calls[0]["headers"]["x-api-key"] == KEY
    assert calls[0]["body"]["messages"]


def test_missing_key_fails_before_any_request(monkeypatch):
    calls = _capture(monkeypatch)
    model = HuitBedrockConverseChat(model_id=MODEL, api_key="")

    with pytest.raises(ValueError, match="HUIT_API_KEY"):
        model.invoke("hi")
    assert calls == []


def test_custom_config_still_loads_the_key_from_the_environment(monkeypatch):
    monkeypatch.setenv("HUIT_API_KEY", KEY)
    calls = _capture(monkeypatch)
    config = ProviderConfig(
        provider_type=ProviderType.HUIT_BEDROCK_CONVERSE,
        base_url="https://proxy.example/v9/",
    )

    provider = get_provider("huit_bedrock_converse", config=config, use_cache=False)
    provider.get_chat_model(MODEL).invoke("hi")

    assert calls[0]["headers"]["x-api-key"] == KEY
    assert calls[0]["url"] == f"https://proxy.example/v9/model/{MODEL}/converse"


def test_provider_class_defaults_its_own_config(monkeypatch):
    monkeypatch.setenv("HUIT_API_KEY", KEY)
    provider = HuitBedrockConverseProvider()
    assert provider.provider_type is ProviderType.HUIT_BEDROCK_CONVERSE
    assert provider.config.api_key_env == "HUIT_API_KEY"


# --- 2. plain conversation translation ----------------------------------------


def test_system_text_is_separated_from_the_turns():
    system, turns = mod.build_converse_messages(
        [SystemMessage(content="Be brief."), HumanMessage(content="hi")]
    )
    assert system == [{"text": "Be brief."}]
    assert turns == [{"role": "user", "content": [{"text": "hi"}]}]


def test_no_system_message_means_no_system_key(monkeypatch):
    calls = _capture(monkeypatch)
    _model().invoke([HumanMessage(content="hi")])
    assert "system" not in calls[0]["body"]


def test_assistant_text_becomes_an_assistant_turn():
    _, turns = mod.build_converse_messages(
        [
            HumanMessage(content="hi"),
            AIMessage(content="hello"),
            HumanMessage(content="more"),
        ]
    )
    assert [t["role"] for t in turns] == ["user", "assistant", "user"]
    assert turns[1]["content"] == [{"text": "hello"}]


def test_list_form_content_is_flattened_to_one_text_block():
    _, turns = mod.build_converse_messages(
        [
            HumanMessage(
                content=[
                    {"type": "text", "text": "How do I "},
                    {"type": "text", "text": "request a GPU?"},
                ]
            )
        ]
    )
    assert turns == [{"role": "user", "content": [{"text": "How do I request a GPU?"}]}]
