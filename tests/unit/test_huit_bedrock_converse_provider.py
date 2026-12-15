"""The HUIT Bedrock Converse provider.

Converse is Bedrock's one request shape for every model it hosts. These tests pin the
translation between LangChain messages and that shape, including the history rules the
live proxy enforces (probed 2026-12-15; see the change's design.md).

Every test fakes the transport. Nothing here calls HUIT.
"""

import json

import pytest
from langchain_core.messages import AIMessage, HumanMessage, SystemMessage, ToolMessage
from pydantic import BaseModel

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


# --- 3. tools out, tool calls in ------------------------------------------------

SEARCH_TOOL = {
    "title": "search_docs",
    "description": "Search the docs.",
    "type": "object",
    "properties": {"query": {"type": "string"}},
    "required": ["query"],
}


class SearchArgs(BaseModel):
    """Search the docs."""

    query: str


def _tool_use(tool_id="t1", name="search_docs", query="gpu"):
    return {"toolUse": {"toolUseId": tool_id, "name": name, "input": {"query": query}}}


@pytest.mark.parametrize("tool", [SEARCH_TOOL, SearchArgs])
def test_bound_tool_arrives_as_a_tool_spec(monkeypatch, tool):
    calls = _capture(monkeypatch)
    _model().bind_tools([tool]).invoke("hi")

    spec = calls[0]["body"]["toolConfig"]["tools"][0]["toolSpec"]
    assert spec["name"] in ("search_docs", "SearchArgs")
    assert spec["description"] == "Search the docs."
    assert spec["inputSchema"]["json"]["properties"]["query"]["type"] == "string"
    assert "parameters" not in spec


@pytest.mark.parametrize(
    "choice,expected",
    [
        ("auto", {"auto": {}}),
        ("any", {"any": {}}),
        ("search_docs", {"tool": {"name": "search_docs"}}),
        ({"tool": {"name": "x"}}, {"tool": {"name": "x"}}),
    ],
)
def test_tool_choice_mapping(monkeypatch, choice, expected):
    calls = _capture(monkeypatch)
    _model().bind_tools([SEARCH_TOOL], tool_choice=choice).invoke("hi")
    assert calls[0]["body"]["toolConfig"]["toolChoice"] == expected


def test_no_tool_choice_omits_the_key_and_unknown_keywords_are_tolerated(monkeypatch):
    calls = _capture(monkeypatch)
    # langchain-core's with_structured_output passes ls_structured_output_format.
    _model().bind_tools(
        [SEARCH_TOOL], ls_structured_output_format={"schema": SEARCH_TOOL}
    ).invoke("hi")
    assert "toolChoice" not in calls[0]["body"]["toolConfig"]


def test_no_tools_bound_means_no_tool_config(monkeypatch):
    calls = _capture(monkeypatch)
    _model().invoke("hi")
    assert "toolConfig" not in calls[0]["body"]


def test_tool_request_becomes_a_tool_call(monkeypatch):
    _capture(monkeypatch, _reply([_tool_use()], stop="tool_use"))
    result = _model().bind_tools([SEARCH_TOOL]).invoke("hi")

    assert result.content == ""
    assert len(result.tool_calls) == 1
    call = result.tool_calls[0]
    assert (call["id"], call["name"], call["args"]) == (
        "t1",
        "search_docs",
        {"query": "gpu"},
    )


def test_text_beside_a_tool_request_is_kept(monkeypatch):
    _capture(monkeypatch, _reply([{"text": "Searching."}, _tool_use()]))
    result = _model().bind_tools([SEARCH_TOOL]).invoke("hi")
    assert result.content == "Searching."
    assert len(result.tool_calls) == 1


# --- 4. multi-round history rules ------------------------------------------------


def _ai_call(*ids, content=""):
    return AIMessage(
        content=content,
        tool_calls=[
            {"name": "search_docs", "args": {"query": "gpu"}, "id": i} for i in ids
        ],
    )


def _kinds(turn):
    return [next(iter(block)) for block in turn["content"]]


def test_second_round_carries_the_request_and_its_result():
    _, turns = mod.build_converse_messages(
        [
            HumanMessage(content="q"),
            _ai_call("t1"),
            ToolMessage(content="Use --gres=gpu:1", tool_call_id="t1"),
        ]
    )
    assert [t["role"] for t in turns] == ["user", "assistant", "user"]
    assert turns[1]["content"] == [_tool_use("t1")]
    assert turns[2]["content"] == [
        {"toolResult": {"toolUseId": "t1", "content": [{"text": "Use --gres=gpu:1"}]}}
    ]


def test_forced_search_with_empty_text_emits_no_text_block():
    forced = "forced_search_0123456789abcdef0123456789abcdef"
    _, turns = mod.build_converse_messages(
        [
            HumanMessage(content="q"),
            _ai_call(forced, content=""),
            ToolMessage(content="r", tool_call_id=forced),
        ]
    )
    assert _kinds(turns[1]) == ["toolUse"]


def test_parallel_tool_results_share_one_user_turn_in_call_order():
    _, turns = mod.build_converse_messages(
        [
            HumanMessage(content="q"),
            _ai_call("a1", "a2"),
            ToolMessage(content="r1", tool_call_id="a1"),
            ToolMessage(content="r2", tool_call_id="a2"),
        ]
    )
    assert len(turns) == 3
    results = turns[2]["content"]
    assert [b["toolResult"]["toolUseId"] for b in results] == ["a1", "a2"]


def test_blank_tool_result_gets_placeholder_text():
    _, turns = mod.build_converse_messages(
        [
            HumanMessage(content="q"),
            _ai_call("t1"),
            ToolMessage(content="", tool_call_id="t1"),
        ]
    )
    text = turns[2]["content"][0]["toolResult"]["content"][0]["text"]
    assert text.strip()


def test_assistant_first_history_gets_a_leading_user_turn():
    _, turns = mod.build_converse_messages(
        [AIMessage(content="Summary so far."), HumanMessage(content="q")]
    )
    assert turns[0]["role"] == "user"
    assert turns[0]["content"][0]["text"].strip()
    assert turns[1] == {"role": "assistant", "content": [{"text": "Summary so far."}]}


def test_assistant_message_with_nothing_to_send_emits_no_turn():
    _, turns = mod.build_converse_messages(
        [HumanMessage(content="q"), AIMessage(content="  "), HumanMessage(content="r")]
    )
    assert [t["role"] for t in turns] == ["user", "user"]


def test_tool_result_whose_request_was_cropped_is_sent_as_text():
    _, turns = mod.build_converse_messages(
        [
            ToolMessage(
                content="orphan result", tool_call_id="gone", name="search_docs"
            ),
            HumanMessage(content="q"),
        ]
    )
    assert all("toolResult" not in block for t in turns for block in t["content"])
    assert turns[0]["role"] == "user"
    assert "orphan result" in turns[0]["content"][0]["text"]


def test_tool_request_whose_result_was_cropped_is_sent_as_text():
    _, turns = mod.build_converse_messages(
        [HumanMessage(content="q"), _ai_call("t1"), HumanMessage(content="next")]
    )
    assert all("toolUse" not in block for t in turns for block in t["content"])
    assert "search_docs" in turns[1]["content"][0]["text"]


def test_three_round_loop(monkeypatch):
    calls = _capture(
        monkeypatch,
        _reply([_tool_use("t1", query="gpu")], stop="tool_use"),
        _reply([_tool_use("t2", query="gres")], stop="tool_use"),
        _reply([{"text": "Use --gres=gpu:1."}]),
    )
    model = _model().bind_tools([SEARCH_TOOL])
    history = [HumanMessage(content="How do I request a GPU?")]
    for _ in range(3):
        reply = model.invoke(history)
        history.append(reply)
        for call in reply.tool_calls:
            history.append(ToolMessage(content="passage", tool_call_id=call["id"]))

    assert len(calls) == 3
    first, second, third = (c["body"]["messages"] for c in calls)
    assert second[: len(first)] == first
    assert third[: len(second)] == second
    assert history[-1].content == "Use --gres=gpu:1."


# --- 5. tool history with no tools bound -----------------------------------------


def test_tool_history_without_bound_tools_is_flattened_to_text(monkeypatch):
    calls = _capture(monkeypatch)
    _model().invoke(
        [
            HumanMessage(content="q"),
            _ai_call("t1"),
            ToolMessage(content="Use --gres=gpu:1", tool_call_id="t1"),
            HumanMessage(content="Summarise."),
        ]
    )
    body = calls[0]["body"]
    assert "toolConfig" not in body
    blocks = [block for turn in body["messages"] for block in turn["content"]]
    assert all(set(block) == {"text"} for block in blocks)
    joined = " ".join(block["text"] for block in blocks)
    assert "search_docs" in joined and "gpu" in joined
    assert "Use --gres=gpu:1" in joined
