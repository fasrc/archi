"""End a turn with an answer once its tool calls reach a configured cap (#839).

The per-tool budgets (``services.chat_app.tool_budgets``) make an over-budget tool
return a message, but they do not end the turn: a model that keeps searching
moves to another tool. In the 2026-12-16 hosted-model pilot, Nemotron 3 Nano did
that until the 50-step recursion limit on 12 of 35 questions, and the answer was
then a description of the attempt.

``services.chat_app.max_tool_calls_per_turn`` (or ``max_tool_calls_per_turn`` in
the pipeline config, which wins) sets a cap on all tool calls in one turn. A turn
is everything after the latest ``HumanMessage``, so a search that an agent
prefills before the model runs (``FASRCDocsAgent``'s forced first search) counts.

The cap is checked before each model call. When the count has reached it, that
call has no tools bound and its system prompt tells the model to answer from what
was retrieved, or to say that the documentation does not cover the question. A
reply that still asks for a tool has its tool calls removed, so the turn ends. One
model reply that asks for several tools at once can go past the cap; those calls
still run, and the next model call has no tools.

When the key is not set, no middleware is built and nothing changes.
"""

from __future__ import annotations

from typing import Any, Awaitable, Callable, Dict, List, Optional, Sequence

from langchain.agents.middleware.types import (
    AgentMiddleware,
    ModelRequest,
    ModelResponse,
)
from langchain_core.messages import AIMessage, BaseMessage, HumanMessage

from src.archi.pipelines.agents.utils.context_budget import positive_int
from src.utils.logging import get_logger

logger = get_logger(__name__)

CONFIG_KEY = "max_tool_calls_per_turn"

CAP_INSTRUCTION = (
    "You have used the {cap} tool calls allowed for this question, and no tools "
    "are available now. Answer the user's question now, using only the documents "
    "and tool results above. If they do not contain the answer, say plainly that "
    "the documentation does not cover this question. Do not describe your "
    "searches, your steps or this limit."
)

# The answer when the capped reply has no text of its own.
NO_ANSWER_TEXT = "I could not find an answer to this question in the documentation."


def tool_calls_this_turn(messages: Sequence[BaseMessage]) -> int:
    """Count the tool calls that AI messages asked for after the latest question."""
    count = 0
    for message in reversed(messages):
        if isinstance(message, HumanMessage):
            break
        if isinstance(message, AIMessage):
            count += len(message.tool_calls or [])
    return count


def _chat_app(config: Any) -> Dict[str, Any]:
    if not isinstance(config, dict):
        return {}
    services = config.get("services")
    if not isinstance(services, dict):
        return {}
    chat = services.get("chat_app")
    return chat if isinstance(chat, dict) else {}


def read_tool_call_cap(config: Any, pipeline_config: Any) -> Optional[int]:
    """The configured cap, or ``None`` when it is not set or not valid.

    The pipeline config wins over ``services.chat_app``. A value that is not a
    whole number of 1 or more is logged and ignored, so no cap is set.
    """
    source = f"pipeline_config.{CONFIG_KEY}"
    value = (
        pipeline_config.get(CONFIG_KEY) if isinstance(pipeline_config, dict) else None
    )
    if value is None:
        source = f"services.chat_app.{CONFIG_KEY}"
        value = _chat_app(config).get(CONFIG_KEY)
    if value is None:
        return None
    cap = positive_int(value)
    if cap is None:
        logger.warning(
            "Ignoring %s=%r: the cap must be a whole number of 1 or more; "
            "no tool-call cap is set",
            source,
            value,
        )
    return cap


def _has_text(content: Any) -> bool:
    if isinstance(content, str):
        return bool(content.strip())
    for block in content or []:
        if isinstance(block, str) and block.strip():
            return True
        if isinstance(block, dict) and str(block.get("text") or "").strip():
            return True
    return False


def _without_tool_calls(message: AIMessage) -> AIMessage:
    """The same reply with its tool calls removed, so the turn ends."""
    content = message.content
    if isinstance(content, list):
        content = [
            block
            for block in content
            if not (isinstance(block, dict) and block.get("type") == "tool_use")
        ]
    if not _has_text(content):
        content = NO_ANSWER_TEXT
    extra = {
        key: value
        for key, value in (message.additional_kwargs or {}).items()
        if key != "tool_calls"
    }
    return AIMessage(
        content=content,
        additional_kwargs=extra,
        response_metadata=message.response_metadata,
        usage_metadata=message.usage_metadata,
        id=message.id,
        name=message.name,
    )


class ToolCallCapMiddleware(AgentMiddleware):
    """Take the tools away from a turn that has used its tool calls."""

    def __init__(self, cap: int) -> None:
        super().__init__()
        self.cap = cap

    def _capped(self, request: ModelRequest) -> Optional[ModelRequest]:
        used = tool_calls_this_turn(request.messages)
        if used < self.cap:
            return None
        logger.info(
            "Tool-call cap reached: %d of %d tool calls this turn; the next model "
            "call has no tools",
            used,
            self.cap,
        )
        instruction = CAP_INSTRUCTION.format(cap=self.cap)
        prompt = (
            f"{request.system_prompt}\n\n{instruction}"
            if request.system_prompt
            else instruction
        )
        return request.override(tools=[], tool_choice=None, system_prompt=prompt)

    def _clean(self, result: Any) -> Any:
        if isinstance(result, AIMessage):
            return self._clean_message(result)
        if isinstance(result, ModelResponse) and result.structured_response is None:
            result.result = [
                self._clean_message(m) if isinstance(m, AIMessage) else m
                for m in result.result
            ]
        return result

    def _clean_message(self, message: AIMessage) -> AIMessage:
        if not (message.tool_calls or message.invalid_tool_calls):
            return message
        logger.warning(
            "The model asked for %d tool call(s) after the tool-call cap of %d; "
            "they were dropped and the turn ends",
            len(message.tool_calls) + len(message.invalid_tool_calls),
            self.cap,
        )
        return _without_tool_calls(message)

    def wrap_model_call(
        self, request: ModelRequest, handler: Callable[[ModelRequest], Any]
    ) -> Any:
        """Call the model without tools once the turn has reached the cap."""
        capped = self._capped(request)
        if capped is None:
            return handler(request)
        return self._clean(handler(capped))

    async def awrap_model_call(
        self, request: ModelRequest, handler: Callable[[ModelRequest], Awaitable[Any]]
    ) -> Any:
        """Async twin of :meth:`wrap_model_call`."""
        capped = self._capped(request)
        if capped is None:
            return await handler(request)
        return self._clean(await handler(capped))


def build_tool_call_cap_middleware(
    *, config: Any, pipeline_config: Any
) -> List[AgentMiddleware]:
    """One cap middleware when the cap is set, else an empty list."""
    cap = read_tool_call_cap(config, pipeline_config)
    return [ToolCallCapMiddleware(cap)] if cap else []
