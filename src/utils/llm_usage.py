"""LLM token usage recorder — a lock-safe langchain callback handler (D1-D3, D6)."""

from __future__ import annotations

import threading
from typing import Any, Dict, Iterable, List, Optional, Tuple

from langchain_core.callbacks import BaseCallbackHandler
from langchain_core.messages import AIMessage
from langchain_core.outputs import LLMResult


def _valid_count(v: Any) -> bool:
    return isinstance(v, int) and not isinstance(v, bool) and v >= 0


def single_model_name(name: Any, configured: Optional[str]) -> Any:
    """Undo the repetition a stream merge writes into a model name (#847).

    langchain_openai writes ``model_name`` on each stream chunk that has a
    ``finish_reason``, and LangChain merges chunks by joining their string values.
    OpenRouter sends more than one such chunk, so ``X`` comes back as ``XX``.

    A name that is the *configured* id written two or more times becomes that id.
    Any other value is returned as is: without the configured id, a doubled ``ab``
    cannot be told from a clean ``abab``.
    """
    if not (isinstance(name, str) and configured and name != configured):
        return name
    copies, rest = divmod(len(name), len(configured))
    return configured if rest == 0 and name == configured * copies else name


def llm_model_name(llm: Any) -> Optional[str]:
    """The model id a chat model was built with, or ``None``.

    Reads ``model_name`` and ``model`` (LangChain's OpenAI-style models) and
    ``model_id`` (the HUIT models), through one ``bound`` wrapper.
    """
    llm = getattr(llm, "bound", llm)
    for attr in ("model_name", "model", "model_id"):
        value = getattr(llm, attr, None)
        if isinstance(value, str) and value:
            return value
    return None


def message_usage(message: Any) -> Optional[Tuple[int, int]]:
    """Return (input_tokens, output_tokens) from a message, or None if unreported."""
    if isinstance(message, AIMessage):
        meta = message.usage_metadata
        if meta:
            i = meta.get("input_tokens")
            o = meta.get("output_tokens")
            if _valid_count(i) and _valid_count(o):
                return (i, o)

        resp = getattr(message, "response_metadata", {}) or {}
        for key, i_key, o_key in [
            ("usage", "input_tokens", "output_tokens"),
            ("token_usage", "prompt_tokens", "completion_tokens"),
        ]:
            block = resp.get(key)
            if isinstance(block, dict):
                i = block.get(i_key)
                o = block.get(o_key)
                if _valid_count(i) and _valid_count(o):
                    return (i, o)

    return None


# (key in usage_metadata["input_token_details"], key in a usage snapshot)
_CACHE_DETAILS = (
    ("cache_read", "cache_read_tokens"),
    ("cache_creation", "cache_write_tokens"),
)
CACHE_TOKEN_KEYS = tuple(name for _, name in _CACHE_DETAILS)
_COUNT_KEYS = ("input_tokens", "output_tokens", "calls", "unreported_calls")


def message_cache_usage(message: Any) -> Dict[str, int]:
    """Cache read and cache write counts, where the provider reports them (#835).

    LangChain's ``usage_metadata["input_token_details"]`` carries them as
    ``cache_read`` and ``cache_creation``. They are priced differently from plain
    input, so a snapshot keeps them apart. A key is left out when not reported.
    """
    meta = getattr(message, "usage_metadata", None)
    details = meta.get("input_token_details") if isinstance(meta, dict) else None
    if not isinstance(details, dict):
        return {}
    return {
        name: details[key]
        for key, name in _CACHE_DETAILS
        if _valid_count(details.get(key))
    }


def _usage_entry(provider: str, model: str, counts: Dict[str, int]) -> Dict[str, Any]:
    entry: Dict[str, Any] = {"provider": provider, "model": model}
    entry.update({key: counts[key] for key in _COUNT_KEYS})
    entry.update({key: counts[key] for key in CACHE_TOKEN_KEYS if key in counts})
    return entry


def _usage_total(entries: List[Dict[str, Any]]) -> Dict[str, Any]:
    total: Dict[str, Any] = {key: sum(e[key] for e in entries) for key in _COUNT_KEYS}
    for key in CACHE_TOKEN_KEYS:
        if any(key in e for e in entries):
            total[key] = sum(e.get(key, 0) for e in entries)
    total["by_model"] = entries
    return total


class UsageRecorder(BaseCallbackHandler):
    """Accumulates token usage from LLM calls via on_llm_end."""

    def __init__(self, provider: str, model: str) -> None:
        super().__init__()
        self._provider = provider
        self._default_model = model
        self._lock = threading.Lock()
        self._called = False
        self._by_model: Dict[Tuple[str, str], Dict[str, int]] = {}

    def on_llm_end(self, response: LLMResult, **kwargs: Any) -> None:
        from langchain_core.outputs import ChatGeneration

        with self._lock:
            self._called = True
            # One inner list is one call. Its candidates (n > 1) share the
            # request-level usage, so count the first candidate that reports.
            for gen_list in response.generations:
                model = self._default_model
                counts: Optional[Tuple[int, int]] = None
                cache: Dict[str, int] = {}
                for gen in gen_list:
                    if not isinstance(gen, ChatGeneration):
                        continue
                    counts = message_usage(gen.message)
                    if counts is not None:
                        cache = message_cache_usage(gen.message)
                        model = self._message_model(gen.message)
                        break
                self._bump(self._provider, model, counts, cache)

    def _message_model(self, msg: Any) -> str:
        resp_meta = getattr(msg, "response_metadata", {}) or {}
        return single_model_name(
            resp_meta.get("model_name")
            or resp_meta.get("model")
            or self._default_model,
            self._default_model,
        )

    def _bump(
        self,
        provider: str,
        model: str,
        counts: Optional[Tuple[int, int]],
        cache: Optional[Dict[str, int]] = None,
    ) -> None:
        key = (provider, model)
        if key not in self._by_model:
            self._by_model[key] = {
                "input_tokens": 0,
                "output_tokens": 0,
                "calls": 0,
                "unreported_calls": 0,
            }
        entry = self._by_model[key]
        entry["calls"] += 1
        if counts is not None:
            entry["input_tokens"] += counts[0]
            entry["output_tokens"] += counts[1]
            for name, value in (cache or {}).items():
                entry[name] = entry.get(name, 0) + value
        else:
            entry["unreported_calls"] += 1

    def snapshot(self) -> Optional[Dict[str, Any]]:
        """Return the usage summary, or None if no LLM call finished."""
        with self._lock:
            if not self._called:
                return None
            return _usage_total(
                [
                    _usage_entry(provider, model, counts)
                    for (provider, model), counts in sorted(self._by_model.items())
                ]
            )


def sum_usage(
    usages: Iterable[Optional[Dict[str, Any]]],
) -> Optional[Dict[str, Any]]:
    """Merge a list of usage snapshots; returns None if all inputs are None."""
    by_model: Dict[Tuple[str, str], Dict[str, int]] = {}
    any_real = False

    for u in usages:
        if u is None:
            continue
        if not isinstance(u, dict):
            raise ValueError(f"sum_usage expects dicts or None, got {type(u)!r}")
        any_real = True
        for entry in u.get("by_model", []):
            key = (entry["provider"], entry["model"])
            acc = by_model.setdefault(key, {name: 0 for name in _COUNT_KEYS})
            for name in _COUNT_KEYS:
                acc[name] += entry[name]
            for name in CACHE_TOKEN_KEYS:
                if name in entry:
                    acc[name] = acc.get(name, 0) + entry[name]

    if not any_real:
        return None

    return _usage_total(
        [
            _usage_entry(provider, model, counts)
            for (provider, model), counts in sorted(by_model.items())
        ]
    )


def phase_usage_totals(
    prep_rows: Iterable[Dict[str, Any]],
    answer_rows: Iterable[Dict[str, Any]],
    result_rows: Iterable[Dict[str, Any]],
) -> Dict[str, Optional[Dict[str, Any]]]:
    """Return {"prepare", "run", "score"} usage sums from the three row sets (D6)."""

    def _phase_sum(rows: Iterable[Dict[str, Any]]) -> Optional[Dict[str, Any]]:
        return sum_usage(row.get("usage") for row in rows)

    return {
        "prepare": _phase_sum(prep_rows),
        "run": _phase_sum(answer_rows),
        "score": _phase_sum(result_rows),
    }
