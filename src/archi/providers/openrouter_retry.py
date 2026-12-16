"""Retry an OpenRouter upstream error that arrives inside a 200 response (#843).

OpenRouter streams, so it commits ``200 OK`` as soon as the upstream provider
accepts the request. An error after that point, even before the first token,
comes as an SSE event with a top-level ``error`` (``{"code": 429, "message":
"... is temporarily rate-limited upstream ..."}``). The openai SDK raises a plain
``openai.APIError`` with that dict as ``body``, and ``max_retries`` never fires:
it retries only non-2xx statuses. With ``streaming: false``, the error comes in a
200 JSON body, and ``langchain_openai`` raises ``ValueError(error_dict)``.

``OpenRouterRetryChat`` is ``ChatOpenAI`` with a retry for those two cases, when
the error code is 429 or 5xx and no chunk has reached the caller yet. It is a
subclass, not ``with_retry``, so ``bind_tools`` keeps working. The provider builds
it only when ``extra_kwargs.upstream_retries`` is set; otherwise it returns a
plain ``ChatOpenAI``, as before.
"""

from __future__ import annotations

import asyncio
import random
import time
from typing import Any, AsyncIterator, Dict, Iterator, Optional

import openai
from langchain_core.outputs import ChatGenerationChunk, ChatResult
from langchain_openai import ChatOpenAI

from src.utils.logging import get_logger

logger = get_logger(__name__)

CONFIG_KEY = "upstream_retries"
BASE_DELAY = 2.0
MAX_DELAY = 30.0


def _sleep(seconds: float) -> None:
    time.sleep(seconds)


async def _asleep(seconds: float) -> None:
    await asyncio.sleep(seconds)


def _error_body(exc: BaseException) -> Optional[Dict[str, Any]]:
    if isinstance(exc, (openai.APIStatusError, openai.APIConnectionError)):
        # A real HTTP status or a broken connection: the SDK's max_retries
        # already covers these.
        return None
    if isinstance(exc, openai.APIError):
        body = exc.body
    elif isinstance(exc, ValueError) and exc.args:
        body = exc.args[0]
    else:
        return None
    return body if isinstance(body, dict) else None


def upstream_error_code(exc: BaseException) -> Optional[int]:
    """The code of an upstream error worth a retry (429 or 5xx), else ``None``."""
    body = _error_body(exc)
    if body is None:
        return None
    try:
        code = int(body.get("code"))
    except (TypeError, ValueError):
        return None
    return code if code == 429 or 500 <= code <= 599 else None


def _delay(attempt: int) -> float:
    """Capped exponential backoff with jitter: half to all of the ceiling."""
    ceiling = min(MAX_DELAY, BASE_DELAY * 2 ** (attempt - 1))
    return random.uniform(ceiling / 2, ceiling)


class OpenRouterRetryChat(ChatOpenAI):
    """``ChatOpenAI`` that retries an upstream 429 or 5xx sent inside a 200."""

    upstream_retries: int = 0
    """How many times to retry after the first attempt."""

    def _retry_delay(self, exc: BaseException, attempt: int) -> Optional[float]:
        """The wait before retry *attempt*, or ``None`` to raise *exc*."""
        code = upstream_error_code(exc)
        if code is None or attempt > self.upstream_retries:
            return None
        delay = _delay(attempt)
        # The upstream message is provider text and can echo request data, so
        # only the code goes to the log. A final failure still raises it.
        logger.warning(
            "OpenRouter upstream error %d before the first chunk for %s "
            "(attempt %d of %d); retrying in %.1f s",
            code,
            self.model_name,
            attempt,
            self.upstream_retries + 1,
            delay,
        )
        return delay

    def _stream(self, *args: Any, **kwargs: Any) -> Iterator[ChatGenerationChunk]:
        attempt = 0
        while True:
            attempt += 1
            started = False
            try:
                for chunk in super()._stream(*args, **kwargs):
                    started = True
                    yield chunk
                return
            except (openai.APIError, ValueError) as exc:
                delay = None if started else self._retry_delay(exc, attempt)
                if delay is None:
                    raise
            _sleep(delay)

    async def _astream(
        self, *args: Any, **kwargs: Any
    ) -> AsyncIterator[ChatGenerationChunk]:
        attempt = 0
        while True:
            attempt += 1
            started = False
            try:
                async for chunk in super()._astream(*args, **kwargs):
                    started = True
                    yield chunk
                return
            except (openai.APIError, ValueError) as exc:
                delay = None if started else self._retry_delay(exc, attempt)
                if delay is None:
                    raise
            await _asleep(delay)

    def _generate(self, *args: Any, **kwargs: Any) -> ChatResult:
        attempt = 0
        while True:
            attempt += 1
            try:
                return super()._generate(*args, **kwargs)
            except (openai.APIError, ValueError) as exc:
                delay = self._retry_delay(exc, attempt)
                if delay is None:
                    raise
            _sleep(delay)

    async def _agenerate(self, *args: Any, **kwargs: Any) -> ChatResult:
        attempt = 0
        while True:
            attempt += 1
            try:
                return await super()._agenerate(*args, **kwargs)
            except (openai.APIError, ValueError) as exc:
                delay = self._retry_delay(exc, attempt)
                if delay is None:
                    raise
            await _asleep(delay)


def build_openrouter_chat(model_kwargs: Dict[str, Any]) -> ChatOpenAI:
    """The chat model for *model_kwargs*, with the retry only when it is set.

    ``upstream_retries`` is removed from *model_kwargs* in every case, so it never
    reaches the request body. Unset, ``null`` or ``0`` gives a plain
    ``ChatOpenAI``, exactly as before. A value that is not a whole number of 0 or
    more is logged and ignored.
    """
    value = model_kwargs.pop(CONFIG_KEY, None)
    if value is None or (type(value) is int and value == 0):
        return ChatOpenAI(**model_kwargs)
    if type(value) is not int or value < 0:
        logger.warning(
            "Ignoring extra_kwargs.%s=%r for OpenRouter: it must be a whole number "
            "of 0 or more; upstream errors are not retried",
            CONFIG_KEY,
            value,
        )
        return ChatOpenAI(**model_kwargs)
    return OpenRouterRetryChat(upstream_retries=value, **model_kwargs)
