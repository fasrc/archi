"""The HUIT Bedrock Converse provider.

Converse is Bedrock's one request shape for every model it hosts. These tests pin the
translation between LangChain messages and that shape, including the history rules the
live proxy enforces (probed 2026-12-15; see the change's design.md).

Every test fakes the transport. Nothing here calls HUIT.
"""

import json

import pytest
import requests
from langchain_core.messages import AIMessage, HumanMessage, SystemMessage, ToolMessage
from pydantic import BaseModel

from src.archi.pipelines.agents.base_react import BaseReActAgent
from src.archi.providers import get_provider, get_provider_by_name
from src.archi.providers import huit_bedrock_converse_provider as mod
from src.archi.providers.base import ProviderConfig, ProviderType
from src.archi.providers.huit_bedrock_converse_provider import (
    HuitBedrockConverseChat,
    HuitBedrockConverseProvider,
)
from src.utils.llm_usage import UsageRecorder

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


# --- 6. reasoning blocks -----------------------------------------------------------

REASONING = {
    "reasoningContent": {
        "reasoningText": {"text": "The user wants GPUs.", "signature": "sig-abc"}
    }
}


def _reasoned_reply(monkeypatch, model=None):
    """One reply holding reasoning + a tool request; returns (message, calls)."""
    calls = _capture(
        monkeypatch,
        _reply([REASONING, _tool_use("t1")], stop="tool_use"),
        _reply([{"text": "done"}]),
    )
    model = model or _model()
    message = model.bind_tools([SEARCH_TOOL]).invoke("q")
    return message, calls


def test_reasoning_is_kept_out_of_the_answer(monkeypatch):
    _capture(monkeypatch, _reply([REASONING, {"text": "Use --gres=gpu:1."}]))
    result = _model().invoke("q")
    assert result.content == "Use --gres=gpu:1."
    stash = result.additional_kwargs["converse_content"]
    assert stash["model_id"] == MODEL
    assert stash["blocks"][0] == REASONING


def test_reasoning_is_replayed_verbatim(monkeypatch):
    message, calls = _reasoned_reply(monkeypatch)
    _model().bind_tools([SEARCH_TOOL]).invoke(
        [
            HumanMessage(content="q"),
            message,
            ToolMessage(content="r", tool_call_id="t1"),
        ]
    )
    assistant = calls[1]["body"]["messages"][1]
    assert assistant == {"role": "assistant", "content": [REASONING, _tool_use("t1")]}


def test_replay_survives_an_edit_to_an_earlier_tool_result(monkeypatch):
    message, calls = _reasoned_reply(monkeypatch)
    forced = _ai_call("f1")
    _model().bind_tools([SEARCH_TOOL]).invoke(
        [
            HumanMessage(content="q"),
            forced,
            ToolMessage(content="[cleared]", tool_call_id="f1"),
            message,
            ToolMessage(content="r", tool_call_id="t1"),
        ]
    )
    assert calls[1]["body"]["messages"][3]["content"] == [REASONING, _tool_use("t1")]


def test_edited_message_is_rebuilt_without_reasoning(monkeypatch):
    message, calls = _reasoned_reply(monkeypatch)
    edited = message.model_copy(update={"content": "I changed this."})
    _model().bind_tools([SEARCH_TOOL]).invoke(
        [HumanMessage(content="q"), edited, ToolMessage(content="r", tool_call_id="t1")]
    )
    assistant = calls[1]["body"]["messages"][1]["content"]
    assert assistant == [{"text": "I changed this."}, _tool_use("t1")]


def test_changed_tool_calls_are_rebuilt_without_reasoning(monkeypatch):
    message, calls = _reasoned_reply(monkeypatch)
    edited = message.model_copy(
        update={
            "tool_calls": [{"name": "search_docs", "args": {"query": "x"}, "id": "t9"}]
        }
    )
    _model().bind_tools([SEARCH_TOOL]).invoke(
        [HumanMessage(content="q"), edited, ToolMessage(content="r", tool_call_id="t9")]
    )
    assert calls[1]["body"]["messages"][1]["content"] == [_tool_use("t9", query="x")]


UNSIGNED_REASONING = {
    "reasoningContent": {"reasoningText": {"text": "The user wants GPUs."}}
}
REDACTED_REASONING = {"reasoningContent": {"redactedContent": "b3BhcXVl"}}


def _replay_of(monkeypatch, reasoning):
    """The assistant turn sent back after a reply holding ``reasoning`` + a tool call."""
    calls = _capture(
        monkeypatch,
        _reply([reasoning, _tool_use("t1")], stop="tool_use"),
        _reply([{"text": "done"}]),
    )
    message = _model().bind_tools([SEARCH_TOOL]).invoke("q")
    _model().bind_tools([SEARCH_TOOL]).invoke(
        [
            HumanMessage(content="q"),
            message,
            ToolMessage(content="r", tool_call_id="t1"),
        ]
    )
    return calls[1]["body"]["messages"][1]["content"]


def test_unsigned_reasoning_is_not_sent_back(monkeypatch):
    # Nemotron 3 Super on Bedrock returns reasoning with no signature and answers a
    # request that sends it back with HTTP 400 ("cannot contain reasoning content").
    assert _replay_of(monkeypatch, UNSIGNED_REASONING) == [_tool_use("t1")]


def test_redacted_reasoning_is_replayed_verbatim(monkeypatch):
    assert _replay_of(monkeypatch, REDACTED_REASONING) == [
        REDACTED_REASONING,
        _tool_use("t1"),
    ]


def test_blocks_from_another_model_are_not_replayed(monkeypatch):
    message, calls = _reasoned_reply(monkeypatch)
    other = HuitBedrockConverseChat(model_id="other.model", api_key=KEY)
    other.bind_tools([SEARCH_TOOL]).invoke(
        [
            HumanMessage(content="q"),
            message,
            ToolMessage(content="r", tool_call_id="t1"),
        ]
    )
    assert calls[1]["body"]["messages"][1]["content"] == [_tool_use("t1")]


def test_stored_blocks_are_not_replayed_when_tools_are_flattened(monkeypatch):
    message, calls = _reasoned_reply(monkeypatch)
    _model().invoke(
        [
            HumanMessage(content="q"),
            message,
            ToolMessage(content="r", tool_call_id="t1"),
        ]
    )
    blocks = [b for t in calls[1]["body"]["messages"] for b in t["content"]]
    assert all(set(block) == {"text"} for block in blocks)


# --- 7. sampling, limits, timeout ---------------------------------------------------


def test_default_request_sends_max_tokens_and_no_temperature(monkeypatch):
    calls = _capture(monkeypatch)
    _model().invoke("hi")
    assert calls[0]["body"]["inferenceConfig"] == {"maxTokens": 4096}


def test_configured_sampling_is_sent(monkeypatch):
    calls = _capture(monkeypatch)
    _model(temperature=0.3, top_p=0.9, max_tokens=512).invoke("hi", stop=["END"])
    assert calls[0]["body"]["inferenceConfig"] == {
        "maxTokens": 512,
        "temperature": 0.3,
        "topP": 0.9,
        "stopSequences": ["END"],
    }


def _provider(extra_kwargs=None):
    return HuitBedrockConverseProvider(
        ProviderConfig(
            provider_type=ProviderType.HUIT_BEDROCK_CONVERSE,
            api_key=KEY,
            extra_kwargs=extra_kwargs or {},
        )
    )


def test_extra_kwargs_reach_the_model(monkeypatch):
    calls = _capture(monkeypatch)
    provider = _provider({"temperature": 0.3, "max_tokens": 900, "max_retries": 1})
    model = provider.get_chat_model(MODEL)
    model.invoke("hi")
    assert calls[0]["body"]["inferenceConfig"] == {"maxTokens": 900, "temperature": 0.3}
    assert model.max_retries == 1


def test_call_keywords_win_over_extra_kwargs():
    model = _provider({"temperature": 0.3}).get_chat_model(MODEL, temperature=0.7)
    assert model.temperature == 0.7


def test_timeout_is_an_alias_for_request_timeout(monkeypatch):
    calls = _capture(monkeypatch)
    model = _provider().get_chat_model(MODEL, timeout=300.5)
    model.invoke("hi")
    assert calls[0]["timeout"] == 300.5


def test_explicit_request_timeout_wins_over_the_alias():
    model = _provider().get_chat_model(MODEL, timeout=300, request_timeout=45)
    assert model.request_timeout == 45


# --- 8. usage and errors -------------------------------------------------------------


def test_plain_usage_is_reported(monkeypatch):
    usage = {"inputTokens": 443, "outputTokens": 58, "totalTokens": 501}
    _capture(monkeypatch, _reply(usage=usage, stop="end_turn"))
    result = _model().invoke("hi")
    assert result.usage_metadata == {
        "input_tokens": 443,
        "output_tokens": 58,
        "total_tokens": 501,
    }
    assert result.response_metadata["usage"] == usage
    assert result.response_metadata["model_name"] == MODEL
    assert result.response_metadata["stop_reason"] == "end_turn"


def test_cache_counts_are_reported(monkeypatch):
    usage = {
        "inputTokens": 100,
        "outputTokens": 10,
        "totalTokens": 110,
        "cacheReadInputTokens": 300,
        "cacheWriteInputTokens": 50,
    }
    _capture(monkeypatch, _reply(usage=usage))
    result = _model().invoke("hi")
    assert result.usage_metadata["input_token_details"] == {
        "cache_read": 300,
        "cache_creation": 50,
    }


def test_zero_cache_counts_add_no_details(monkeypatch):
    usage = {
        "inputTokens": 1,
        "outputTokens": 1,
        "totalTokens": 2,
        "cacheReadInputTokens": 0,
        "cacheWriteInputTokens": 0,
    }
    _capture(monkeypatch, _reply(usage=usage))
    assert "input_token_details" not in _model().invoke("hi").usage_metadata


def test_missing_usage_leaves_usage_metadata_unset(monkeypatch):
    _capture(monkeypatch, _reply(usage=None))
    assert _model().invoke("hi").usage_metadata is None


def test_usage_recorder_sees_the_call(monkeypatch):
    usage = {"inputTokens": 443, "outputTokens": 58, "totalTokens": 501}
    _capture(monkeypatch, _reply(usage=usage))
    recorder = UsageRecorder("huit_bedrock_converse", "fallback-name")
    _model().invoke("hi", config={"callbacks": [recorder]})
    entry = recorder.snapshot()["by_model"][0]
    assert (entry["model"], entry["calls"], entry["unreported_calls"]) == (MODEL, 1, 0)
    assert (entry["input_tokens"], entry["output_tokens"]) == (443, 58)


# The four messages HUIT returned for an over-long prompt on 2026-12-15
# (overflow_probe.json in the trial's evidence folder), one per vendor.
OVERFLOW_MESSAGES = [
    "The model returned the following errors: prompt is too long: "
    "4200065 tokens > 1000000 maximum",
    "The model returned the following errors: ErrorEvent { error: APIError { type: "
    '"BadRequestError", code: Some(400), message: "This model\'s maximum context '
    "length is 262144 tokens. However, you requested 10 output tokens",
    "The model returned the following errors: Input Tokens Exceeded: Number of input "
    "tokens exceeds maximum length. Please update the input to try again.",
    "Input is too long for requested model.",
]


def _error(status, message):
    return _Response({"message": message}, status=status)


@pytest.mark.parametrize("message", OVERFLOW_MESSAGES)
def test_over_long_prompt_raises_what_the_agent_recognises(monkeypatch, message):
    calls = _capture(monkeypatch, _error(400, message))
    with pytest.raises(mod.HuitBedrockContextOverflowError) as raised:
        _model().invoke("hi")
    assert BaseReActAgent._is_context_overflow_error(raised.value)
    assert len(calls) == 1


def test_throttle_then_success_retries(monkeypatch):
    sleeps = []
    monkeypatch.setattr(mod.time, "sleep", sleeps.append)
    calls = _capture(monkeypatch, _error(429, "Too many requests"), _reply())
    assert _model().invoke("hi").content == "hello"
    assert len(calls) == 2
    assert len(sleeps) == 1


def test_persistent_throttling_gives_up_after_max_retries(monkeypatch):
    monkeypatch.setattr(mod.time, "sleep", lambda _: None)
    calls = _capture(monkeypatch, _error(429, "Too many requests"))
    with pytest.raises(RuntimeError, match="429"):
        _model(max_retries=2).invoke("hi")
    assert len(calls) == 3


@pytest.mark.parametrize("status", [500, 502, 503, 504])
def test_transient_server_errors_are_retried(monkeypatch, status):
    monkeypatch.setattr(mod.time, "sleep", lambda _: None)
    calls = _capture(monkeypatch, _error(status, "upstream"), _reply())
    _model().invoke("hi")
    assert len(calls) == 2


def test_other_client_error_is_not_retried_and_is_truncated(monkeypatch):
    monkeypatch.setattr(mod.time, "sleep", lambda _: None)
    calls = _capture(monkeypatch, _error(400, "x" * 2000))
    with pytest.raises(RuntimeError) as raised:
        _model().invoke("hi")
    assert not isinstance(raised.value, mod.HuitBedrockContextOverflowError)
    assert len(calls) == 1
    assert "HTTP 400" in str(raised.value)
    assert len(str(raised.value)) < 700


def test_the_key_never_appears_in_an_error_or_repr(monkeypatch):
    monkeypatch.setattr(mod.time, "sleep", lambda _: None)
    _capture(monkeypatch, _error(403, f"denied for {KEY}"))
    with pytest.raises(RuntimeError) as raised:
        _model(max_retries=0).invoke("hi")
    assert KEY not in str(raised.value)
    assert KEY not in repr(_model())


# --- 9. wiring ------------------------------------------------------------------------

PILOT_MODELS = [
    "us.anthropic.claude-haiku-5-5",
    "us.anthropic.claude-sonnet-5-5",
    "nvidia.nemotron-super-3-120b",
    "nvidia.nemotron-nano-3-30b",
    "mistral.mistral-large-3-675b-instruct",
    "us.amazon.nova-2-lite-v1:0",
]


def test_resolves_by_display_name_helper(monkeypatch):
    monkeypatch.setenv("HUIT_API_KEY", KEY)
    provider = get_provider_by_name("huit_bedrock_converse", use_cache=False)
    assert isinstance(provider, HuitBedrockConverseProvider)


def test_pilot_models_are_listed_as_tool_capable_and_not_streaming(monkeypatch):
    monkeypatch.setenv("HUIT_API_KEY", KEY)
    models = {m.id: m for m in HuitBedrockConverseProvider().list_models()}
    for model_id in PILOT_MODELS:
        assert models[model_id].supports_tools is True
        assert models[model_id].supports_streaming is False
        assert models[model_id].context_window > 0


def test_an_empty_config_model_list_falls_back_to_the_defaults():
    provider = _provider()
    provider.config.models = []
    assert [m.id for m in provider.list_models()] == PILOT_MODELS


# --- review follow-ups ---------------------------------------------------------------


def test_replayed_blocks_never_carry_a_blank_text_block(monkeypatch):
    """A model may return an empty text block beside its tool request.

    Replaying it verbatim would send the one thing Claude rejects.
    """
    calls = _capture(
        monkeypatch,
        _reply([REASONING, {"text": ""}, _tool_use("t1")], stop="tool_use"),
        _reply([{"text": "done"}]),
    )
    model = _model().bind_tools([SEARCH_TOOL])
    message = model.invoke("q")
    model.invoke(
        [
            HumanMessage(content="q"),
            message,
            ToolMessage(content="r", tool_call_id="t1"),
        ]
    )
    assert calls[1]["body"]["messages"][1]["content"] == [REASONING, _tool_use("t1")]


def test_a_reply_without_reasoning_is_rebuilt_not_replayed(monkeypatch):
    """Replay exists for signed reasoning; without any, the rebuild path is used."""
    calls = _capture(
        monkeypatch,
        _reply([{"text": "  "}, _tool_use("t1")], stop="tool_use"),
        _reply([{"text": "done"}]),
    )
    model = _model().bind_tools([SEARCH_TOOL])
    message = model.invoke("q")
    model.invoke(
        [
            HumanMessage(content="q"),
            message,
            ToolMessage(content="r", tool_call_id="t1"),
        ]
    )
    assert calls[1]["body"]["messages"][1]["content"] == [_tool_use("t1")]


def test_stream_falls_back_to_one_whole_reply(monkeypatch):
    calls = _capture(monkeypatch, _reply([{"text": "whole answer"}]))
    chunks = list(_model().stream("hi"))
    assert "".join(chunk.content for chunk in chunks) == "whole answer"
    assert len(calls) == 1


@pytest.mark.parametrize(
    "failure", [requests.ConnectionError("reset"), requests.Timeout("slow")]
)
def test_a_network_failure_is_retried(monkeypatch, failure):
    monkeypatch.setattr(mod.time, "sleep", lambda _: None)
    attempts = []

    def flaky_post(url, headers=None, data=None, timeout=None):
        attempts.append(url)
        if len(attempts) == 1:
            raise failure
        return _Response(_reply())

    monkeypatch.setattr(mod.requests, "post", flaky_post)
    assert _model().invoke("hi").content == "hello"
    assert len(attempts) == 2


def test_a_persistent_network_failure_is_raised_after_max_retries(monkeypatch):
    monkeypatch.setattr(mod.time, "sleep", lambda _: None)
    attempts = []

    def dead_post(url, headers=None, data=None, timeout=None):
        attempts.append(url)
        raise requests.ConnectionError("reset")

    monkeypatch.setattr(mod.requests, "post", dead_post)
    with pytest.raises(requests.ConnectionError):
        _model(max_retries=1).invoke("hi")
    assert len(attempts) == 2


# --- trial plan requirements: inline thinking text, model-specific request fields ----


def test_inline_thinking_text_is_stripped_from_the_answer(monkeypatch):
    """Nova writes its reasoning into the text as <thinking>…</thinking>.

    Every consumer of the answer (the chat page, the judge) would read it as part of
    the answer, so it is removed. The raw blocks keep it.
    """
    raw = (
        "<thinking>The user wants GPUs.\nSearch first.</thinking>\n\nUse --gres=gpu:1."
    )
    _capture(monkeypatch, _reply([{"text": raw}]))
    result = _model().invoke("hi")
    assert result.content == "Use --gres=gpu:1."
    assert result.additional_kwargs["converse_content"]["blocks"] == [{"text": raw}]


def test_text_without_thinking_tags_is_untouched(monkeypatch):
    _capture(monkeypatch, _reply([{"text": "Compare a < b and b > c."}]))
    assert _model().invoke("hi").content == "Compare a < b and b > c."


def test_a_turn_that_was_only_thinking_text_is_not_sent_back_as_text(monkeypatch):
    calls = _capture(
        monkeypatch,
        _reply([{"text": "<thinking>plan</thinking>"}, _tool_use("t1")]),
        _reply([{"text": "done"}]),
    )
    model = _model().bind_tools([SEARCH_TOOL])
    message = model.invoke("q")
    assert message.content == ""
    model.invoke(
        [
            HumanMessage(content="q"),
            message,
            ToolMessage(content="r", tool_call_id="t1"),
        ]
    )
    assert calls[1]["body"]["messages"][1]["content"] == [_tool_use("t1")]


def test_additional_model_request_fields_are_passed_through(monkeypatch):
    calls = _capture(monkeypatch)
    fields = {"reasoningConfig": {"type": "disabled"}}
    provider = _provider({"additional_model_request_fields": fields})
    provider.get_chat_model(MODEL).invoke("hi")
    assert calls[0]["body"]["additionalModelRequestFields"] == fields


def test_no_additional_fields_by_default(monkeypatch):
    calls = _capture(monkeypatch)
    _model().invoke("hi")
    assert "additionalModelRequestFields" not in calls[0]["body"]
