"""The answering model's token usage in a benchmark result file (#835).

A result file stored the judge's usage (``judge_usage``) and nothing for the model
that answered. Each question now carries ``usage`` (a ``UsageRecorder`` snapshot
of its agent call) and each arm carries ``answer_usage`` (their sum), in the same
shape as ``judge_usage``.

Two rules keep the numbers honest:

- **No invented zeros.** Where no call reported usage, the token counts are
  ``None``, not ``0``; ``unreported_calls`` says how many calls that was.
- **Null, not zeros, for an arm with nothing recorded.** ``answer_usage`` is
  ``None`` when no question recorded a model call.
"""

from __future__ import annotations

import copy
from contextlib import contextmanager
from contextvars import ContextVar
from typing import Any, Dict, Generator, List, Mapping, Optional

from langchain_core.tracers.context import register_configure_hook

from src.utils.generate_benchmark_report import (  # noqa: F401 - re-exported
    NOT_RECORDED,
    format_answer_usage_markdown,
)
from src.utils.llm_usage import CACHE_TOKEN_KEYS, UsageRecorder, sum_usage

TOKEN_KEYS = ("input_tokens", "output_tokens", *CACHE_TOKEN_KEYS)
UNKNOWN = "unknown"

# LangChain adds the handler in this variable to every callback manager it builds,
# so a model call that passes no callbacks reports to it too. The same mechanism
# backs langchain_core's get_usage_metadata_callback; registered once, at import.
_ACTIVE_RECORDER: ContextVar[Optional[UsageRecorder]] = ContextVar(
    "archi_benchmark_answer_recorder", default=None
)
register_configure_hook(_ACTIVE_RECORDER, inheritable=True)


@contextmanager
def recording(recorder: UsageRecorder) -> Generator[UsageRecorder, None, None]:
    """Report every model call made inside the block to ``recorder``.

    The agent calls the model with no callbacks in three places: the history
    summary before its graph run, the wrap-up answer after a step limit, and the
    shortened retry after a context overflow. Passing ``callbacks=`` reaches only
    the graph run; this block reaches all of them. LangChain adds a handler only
    once to a callback manager, so a call that also passes the recorder counts once.
    """
    token = _ACTIVE_RECORDER.set(recorder)
    try:
        yield recorder
    finally:
        _ACTIVE_RECORDER.reset(token)


def answer_recorder(chain_kwargs: Optional[Mapping[str, Any]]) -> UsageRecorder:
    """A recorder labelled with the provider and model the chain answers with."""
    kwargs = chain_kwargs or {}
    return UsageRecorder(
        str(kwargs.get("default_provider") or UNKNOWN),
        str(kwargs.get("default_model") or UNKNOWN),
    )


def _blocks(usage: Dict[str, Any]) -> List[Dict[str, Any]]:
    return [usage, *usage.get("by_model", [])]


def _without_invented_zeros(
    usage: Optional[Dict[str, Any]]
) -> Optional[Dict[str, Any]]:
    if usage is None:
        return None
    usage = copy.deepcopy(usage)
    for block in _blocks(usage):
        calls = block.get("calls") or 0
        if calls and (block.get("unreported_calls") or 0) >= calls:
            for key in TOKEN_KEYS:
                if key in block:
                    block[key] = None
    return usage


def _as_counts(usage: Mapping[str, Any]) -> Dict[str, Any]:
    """A stored usage with ``None`` counts read back as 0 reported tokens."""
    counts = copy.deepcopy(dict(usage))
    for block in _blocks(counts):
        for key in TOKEN_KEYS:
            if key in block and block[key] is None:
                block[key] = 0
    return counts


def question_usage(recorder: UsageRecorder) -> Optional[Dict[str, Any]]:
    """One question's usage, or ``None`` when the agent made no model call."""
    return _without_invented_zeros(recorder.snapshot())


def arm_answer_usage(
    question_results: Optional[Mapping[str, Any]],
) -> Optional[Dict[str, Any]]:
    """The arm's ``answer_usage``: the sum of its questions' ``usage``."""
    usages = [
        _as_counts(result["usage"])
        for result in (question_results or {}).values()
        if isinstance(result, Mapping) and isinstance(result.get("usage"), Mapping)
    ]
    return _without_invented_zeros(sum_usage(usages))
