"""Cache read and cache write counts in ``UsageRecorder`` records (#835).

Providers bill prompt-cache reads and writes at their own rates, so a record keeps
them apart from plain input where the provider reports them, and keeps its old
shape where it does not.
"""

from __future__ import annotations

from typing import Optional

from langchain_core.messages import AIMessage
from langchain_core.outputs import ChatGeneration, LLMResult

from src.utils.llm_usage import UsageRecorder, sum_usage


def _result(*msgs: AIMessage) -> LLMResult:
    return LLMResult(generations=[[ChatGeneration(message=m) for m in msgs]])


def _reply(
    input_tokens: int, output_tokens: int, details: Optional[dict] = None
) -> AIMessage:
    usage: dict = {
        "input_tokens": input_tokens,
        "output_tokens": output_tokens,
        "total_tokens": input_tokens + output_tokens,
    }
    if details is not None:
        usage["input_token_details"] = details
    return AIMessage(content="hi", usage_metadata=usage)


def test_cache_counts_are_kept_where_a_provider_reports_them():
    rec = UsageRecorder(provider="huit_bedrock_converse", model="claude")
    rec.on_llm_end(_result(_reply(100, 5, {"cache_read": 60, "cache_creation": 30})))
    rec.on_llm_end(_result(_reply(40, 5, {"cache_read": 20})))

    snap = rec.snapshot()
    assert snap is not None
    assert (snap["cache_read_tokens"], snap["cache_write_tokens"]) == (80, 30)
    (entry,) = snap["by_model"]
    assert (entry["cache_read_tokens"], entry["cache_write_tokens"]) == (80, 30)
    assert (entry["input_tokens"], entry["output_tokens"], entry["calls"]) == (
        140,
        10,
        2,
    )


def test_without_cache_counts_the_snapshot_keeps_its_shape():
    """The QA runtime records keep their shape when no provider reports a cache."""
    rec = UsageRecorder(provider="p", model="m")
    rec.on_llm_end(_result(_reply(10, 5)))

    snap = rec.snapshot()
    assert snap is not None
    assert set(snap) == {
        "input_tokens",
        "output_tokens",
        "calls",
        "unreported_calls",
        "by_model",
    }
    assert "cache_read_tokens" not in snap["by_model"][0]


def test_an_invalid_cache_count_is_ignored():
    rec = UsageRecorder(provider="p", model="m")
    msg = _reply(10, 5, {})
    # Set after construction: LangChain's validation would turn True into 1.
    msg.usage_metadata["input_token_details"] = {
        "cache_read": True,
        "cache_creation": -1,
    }
    rec.on_llm_end(_result(msg))

    snap = rec.snapshot()
    assert snap is not None
    assert "cache_read_tokens" not in snap
    assert "cache_write_tokens" not in snap


def test_sum_usage_adds_cache_counts_where_reported():
    with_cache = UsageRecorder(provider="p", model="m")
    with_cache.on_llm_end(_result(_reply(10, 5, {"cache_read": 4})))
    without_cache = UsageRecorder(provider="p", model="m")
    without_cache.on_llm_end(_result(_reply(7, 1)))

    total = sum_usage([with_cache.snapshot(), without_cache.snapshot()])

    assert total is not None
    assert total["cache_read_tokens"] == 4
    assert "cache_write_tokens" not in total
    (entry,) = total["by_model"]
    assert (entry["input_tokens"], entry["cache_read_tokens"]) == (17, 4)
