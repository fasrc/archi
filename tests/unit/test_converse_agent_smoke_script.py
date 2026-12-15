"""The verdict logic of `scripts/benchmarking/converse_agent_smoke.py`.

The script itself calls the live proxy and is not run here. Its pass/fail rule is a
pure function, and it is the part that decides whether the multi-round path was really
exercised, so it is pinned: a run in which only archi's forced first search happened
must not pass.
"""

from __future__ import annotations

import importlib.util
from pathlib import Path

_SCRIPT = (
    Path(__file__).resolve().parents[2]
    / "scripts"
    / "benchmarking"
    / "converse_agent_smoke.py"
)
_spec = importlib.util.spec_from_file_location("converse_agent_smoke", _SCRIPT)
smoke = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(smoke)

REASONING = {"reasoningContent": {"reasoningText": {"text": "t", "signature": "s"}}}
TOOL_USE = {"toolUse": {"toolUseId": "t1", "name": "search", "input": {"query": "q"}}}
RESULT = {"toolResult": {"toolUseId": "t1", "content": [{"text": "r"}]}}
USER = {"role": "user", "content": [{"text": "q"}]}


def _exchange(reply_blocks, messages=None, usage=None):
    return {
        "body": {"messages": messages or [USER]},
        "reply": {
            "output": {"message": {"role": "assistant", "content": reply_blocks}},
            "stopReason": "end_turn",
            "usage": usage or {"inputTokens": 10, "outputTokens": 2},
        },
    }


def _replayed(blocks):
    return [
        USER,
        {"role": "assistant", "content": blocks},
        {"role": "user", "content": [RESULT]},
    ]


def test_a_real_second_round_passes():
    result = smoke.evaluate(
        [
            _exchange([TOOL_USE]),
            _exchange([{"text": "answer"}], messages=_replayed([TOOL_USE])),
        ],
        "answer",
        None,
    )
    assert result["passed"]
    assert result["model_calls"] == 2
    assert result["model_tool_calls"] == 1
    assert (result["input_tokens"], result["output_tokens"]) == (20, 4)


def test_answering_on_the_first_call_does_not_pass():
    result = smoke.evaluate([_exchange([{"text": "answer"}])], "answer", None)
    assert not result["passed"]
    assert not result["checks"]["model_issued_a_tool_call"]


def test_the_forced_pass_only_needs_a_clean_answer():
    exchanges = [_exchange([{"text": "answer"}])]
    assert smoke.evaluate(exchanges, "answer", None, require_own_search=False)["passed"]
    assert not smoke.evaluate(exchanges, "", None, require_own_search=False)["passed"]
    assert not smoke.evaluate(exchanges, "answer", "boom", require_own_search=False)[
        "passed"
    ]


def test_the_own_search_pass_turns_the_forced_search_off():
    config = smoke.arm_config({}, "m", "FASRCDocsAgent", 100, forced_search=False)
    assert config["services"]["chat_app"]["force_initial_retrieval"] is False


def test_a_tool_call_with_no_following_call_does_not_pass():
    result = smoke.evaluate([_exchange([TOOL_USE])], "answer", None)
    assert not result["checks"]["model_called_again_after_its_tool_call"]


def test_reasoning_returned_but_not_sent_back_does_not_pass():
    result = smoke.evaluate(
        [
            _exchange([REASONING, TOOL_USE]),
            _exchange([{"text": "answer"}], messages=_replayed([TOOL_USE])),
        ],
        "answer",
        None,
    )
    assert not result["checks"]["reasoning_sent_back"]
    assert not result["passed"]


def test_reasoning_only_in_the_last_reply_has_nothing_to_send_back():
    result = smoke.evaluate(
        [
            _exchange([TOOL_USE]),
            _exchange([REASONING, {"text": "answer"}], messages=_replayed([TOOL_USE])),
        ],
        "answer",
        None,
    )
    assert result["checks"]["reasoning_sent_back"]
    assert result["passed"]


def test_reasoning_sent_back_passes():
    result = smoke.evaluate(
        [
            _exchange([REASONING, TOOL_USE]),
            _exchange([{"text": "answer"}], messages=_replayed([REASONING, TOOL_USE])),
        ],
        "answer",
        None,
    )
    assert result["passed"]


def test_an_error_or_an_empty_answer_does_not_pass():
    exchanges = [
        _exchange([TOOL_USE]),
        _exchange([{"text": "a"}], messages=_replayed([TOOL_USE])),
    ]
    assert not smoke.evaluate(exchanges, "a", "RuntimeError: HTTP 400")["passed"]
    assert not smoke.evaluate(exchanges, "  ", None)["passed"]


def test_arm_config_points_the_stack_at_one_converse_model():
    base = {
        "services": {
            "chat_app": {
                "agent_class": "CMSCompOpsAgent",
                "providers": {"openai": {"enabled": True}},
                "evaluations": {"x": 1},
                "context_editing": {"keep": 1, "context_windows": {"m": 5}},
            }
        }
    }
    config = smoke.arm_config(base, "some.model", "FASRCDocsAgent", 2048)
    chat = config["services"]["chat_app"]

    assert (chat["agent_class"], chat["default_provider"], chat["default_model"]) == (
        "FASRCDocsAgent",
        "huit_bedrock_converse",
        "some.model",
    )
    assert chat["force_initial_retrieval"] is True
    assert chat["providers"]["huit_bedrock_converse"]["extra_kwargs"] == {
        "max_tokens": 2048
    }
    assert chat["providers"]["openai"] == {"enabled": True}
    assert "evaluations" not in chat
    assert chat["context_editing"]["keep"] == 1
    assert base["services"]["chat_app"]["agent_class"] == "CMSCompOpsAgent"
