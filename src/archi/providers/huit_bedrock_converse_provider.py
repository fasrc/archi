"""Harvard HUIT Bedrock provider over the Converse API.

Bedrock's Converse API is one request shape for every model Bedrock hosts: the
conversation, the tools the model may call, and the tool results sent back. HUIT's
proxy serves it at ``{base_url}/model/{model_id}/converse``, authenticated with an
``x-api-key`` header carrying a Harvard-issued key (``HUIT_API_KEY``).

This is the agent route for any Bedrock model. The older ``huit_bedrock`` provider
posts Anthropic-format bodies to ``/invoke``; it serves the RAGAS judge and is left
alone.

The proxy enforces rules on the conversation that differ by model. Each rule below
was confirmed against the live proxy on 2026-12-15 and is enforced for every request
this module builds, so a caller never has to know which model it is talking to:

- a text block is never empty (Claude rejects one);
- every result answering one assistant turn's tool requests sits in a single user
  turn (all models reject them split);
- a request holding tool blocks carries the tool list (all models reject it without);
- the first turn is a user turn (Nova rejects an assistant-first conversation).
"""

from __future__ import annotations

import json
import math
import re
import time
from typing import (
    Any,
    Callable,
    Dict,
    List,
    Optional,
    Sequence,
    Set,
    Tuple,
    Type,
    Union,
)

import requests
from langchain_core.callbacks.manager import CallbackManagerForLLMRun
from langchain_core.language_models import LangSmithParams, LanguageModelInput
from langchain_core.language_models.chat_models import BaseChatModel
from langchain_core.messages import (
    AIMessage,
    BaseMessage,
    SystemMessage,
    ToolCall,
    ToolMessage,
)
from langchain_core.messages.utils import count_tokens_approximately
from langchain_core.outputs import ChatGeneration, ChatResult
from langchain_core.runnables import Runnable
from langchain_core.tools import BaseTool
from langchain_core.utils.function_calling import convert_to_openai_tool
from pydantic import Field

from src.archi.providers.base import (
    BaseProvider,
    ModelInfo,
    ProviderConfig,
    ProviderType,
)
from src.utils.logging import get_logger

logger = get_logger(__name__)

# `count_tokens_approximately`'s default, so text and messages count the same way.
CHARS_PER_TOKEN = 4.0


DEFAULT_HUIT_BEDROCK_CONVERSE_BASE_URL = (
    "https://go.apis.huit.harvard.edu/ais-bedrock-llm/v2"
)
API_KEY_ENV = "HUIT_API_KEY"


def _model(model_id: str, display_name: str, context_window: int) -> ModelInfo:
    return ModelInfo(
        id=model_id,
        name=model_id,
        display_name=f"{display_name} (HUIT Bedrock Converse)",
        context_window=context_window,
        supports_tools=True,
        supports_streaming=False,
        supports_vision=False,
    )


# The six models of the 2026-12 hosted-model trial. Context windows are what the proxy
# itself reported or accepted on 2026-12-15 (overflow_probe.json and
# overflow_probe_2.json in the hosted-model-screen-2026-12 evidence folder), not figures
# from a model card:
#   Haiku 5.5           rejected with "... > 1000000 maximum"
#   Nemotron 3 Super    rejected with "maximum context length is 131072 tokens"
#   Nemotron 3 Nano     rejected with "maximum context length is 262144 tokens"
#   Mistral Large 3     rejected with "maximum context length is 262144 tokens"
#   Nova 2 Lite         accepted 300,050 input tokens and rejected 1.4M without naming
#                       its limit, so 300,000 is the largest size known to work
#   Sonnet 5.5          not probed; Anthropic's published window, the same as Haiku 5.5
# A deployment can declare its own with `context_editing.context_windows`.
DEFAULT_HUIT_BEDROCK_CONVERSE_MODELS: List[ModelInfo] = [
    _model("us.anthropic.claude-haiku-5-5", "Claude Haiku 5.5", 1_000_000),
    _model("us.anthropic.claude-sonnet-5-5", "Claude Sonnet 5.5", 1_000_000),
    _model("nvidia.nemotron-super-3-120b", "Nemotron 3 Super", 131_072),
    _model("nvidia.nemotron-nano-3-30b", "Nemotron 3 Nano", 262_144),
    _model("mistral.mistral-large-3-675b-instruct", "Mistral Large 3", 262_144),
    _model("us.amazon.nova-2-lite-v1:0", "Nova 2 Lite", 300_000),
]

# Where a reply's raw content blocks are kept on the returned message, so a reasoning
# block (which carries a signature) can be sent back exactly as it arrived.
STASH_KEY = "converse_content"

CHAT_MODEL_SETTINGS = (
    "max_tokens",
    "temperature",
    "top_p",
    "request_timeout",
    "max_retries",
    "additional_model_request_fields",
)

# Some models (Nova) write their reasoning into the answer text between these tags
# instead of returning a separate reasoning block.
_INLINE_THINKING = re.compile(r"<thinking>.*?</thinking>\s*", re.DOTALL)
RETRY_STATUSES = frozenset({429, 500, 502, 503, 504})
MAX_BACKOFF_SECONDS = 30.0

# How HUIT words "the input exceeds the model's context window", lowercased. One request
# over the window was sent to one model per vendor on 2026-12-15 (overflow_probe.json in
# the hosted-model-screen-2026-12 evidence folder):
#   Claude Haiku 5.5:  "prompt is too long: 4200065 tokens > 1000000 maximum"
#   Nemotron 3 Nano:   "This model's maximum context length is 262144 tokens. However, ..."
#   Mistral Large 3:   "This model's maximum context length is 262144 tokens. However, ..."
#   Nova 2 Lite:       "Input Tokens Exceeded: Number of input tokens exceeds maximum length."
# The last entry is Bedrock's own wording, for models that were not probed.
OVERFLOW_MARKERS = (
    "prompt is too long",
    "maximum context length",
    "input tokens exceeded",
    "input is too long",
)


class HuitBedrockContextOverflowError(RuntimeError):
    """The prompt exceeds the model's context window.

    The agent decides whether to degrade gracefully by looking for ``ContextOverflow``
    in the exception's type name (``BaseReActAgent._is_context_overflow_error``), so
    the name of this class is part of its contract.
    """


def _text_of(content: Any) -> str:
    """The text of a LangChain message content, which may be a list of parts."""
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        parts: List[str] = []
        for part in content:
            if isinstance(part, str):
                parts.append(part)
            elif isinstance(part, dict) and isinstance(part.get("text"), str):
                parts.append(part["text"])
        return "".join(parts)
    return "" if content is None else str(content)


TOOL_RESULT_PLACEHOLDER = "(no content)"
LEADING_USER_TEXT = "(conversation continues)"


def _tool_call_as_text(name: str, args: Any) -> str:
    return f"[called {name} with {json.dumps(args, sort_keys=True, default=str)}]"


def _tool_result_as_text(name: Optional[str], text: str) -> str:
    return f"[result of {name or 'tool'}] {text or TOOL_RESULT_PLACEHOLDER}"


def to_converse_tool(tool: Any) -> Dict[str, Any]:
    """Convert any tool form LangChain accepts into a Converse ``toolSpec``.

    ``convert_to_openai_tool`` already normalises a JSON-schema dict, a Pydantic
    class, a ``BaseTool`` and a plain callable into one shape, so the mapping here
    is a rename.
    """
    function = convert_to_openai_tool(tool)["function"]
    spec: Dict[str, Any] = {
        "name": function["name"],
        "inputSchema": {
            "json": function.get("parameters") or {"type": "object", "properties": {}}
        },
    }
    if function.get("description"):
        spec["description"] = function["description"]
    return {"toolSpec": spec}


def to_converse_tool_choice(tool_choice: Union[str, Dict[str, Any]]) -> Dict[str, Any]:
    """Encode a LangChain ``tool_choice`` as Converse's ``toolChoice`` object."""
    if isinstance(tool_choice, dict):
        return tool_choice
    if tool_choice in ("auto", "any"):
        return {tool_choice: {}}
    return {"tool": {"name": tool_choice}}


def _is_signed_reasoning(block: Dict[str, Any]) -> bool:
    """Whether a content block is reasoning the model expects to get back.

    Claude signs its reasoning (or returns it redacted) and checks it on the next
    request. Nemotron 3 Super on Bedrock returns reasoning with no signature and
    rejects a request that sends it back (HTTP 400, "cannot contain reasoning
    content"), so unsigned reasoning is never replayed.
    """
    reasoning = block.get("reasoningContent")
    if not isinstance(reasoning, dict):
        return False
    if reasoning.get("redactedContent"):
        return True
    text = reasoning.get("reasoningText")
    return isinstance(text, dict) and bool(text.get("signature"))


def _replayable_blocks(
    message: AIMessage, model_id: Optional[str]
) -> Optional[List[Dict[str, Any]]]:
    """The reply's stored raw blocks, if they may be sent back unchanged.

    They may when the same model produced them and nothing has edited the message
    since: its tool call ids and its text still equal what the blocks hold. Otherwise
    the turn is rebuilt from the message, without reasoning blocks.

    Replay exists for reasoning blocks, which carry a signature and cannot be
    rebuilt. A reply without a signed one takes the rebuild path, and a blank text
    block the model returned is dropped from a replayed list: it is the one block
    Claude rejects, and it is not part of what was signed.
    """
    stash = (message.additional_kwargs or {}).get(STASH_KEY)
    if not isinstance(stash, dict) or not model_id:
        return None
    blocks = stash.get("blocks")
    if stash.get("model_id") != model_id or not isinstance(blocks, list):
        return None
    if not any(_is_signed_reasoning(b) for b in blocks):
        return None
    stored_ids = [b["toolUse"].get("toolUseId") for b in blocks if "toolUse" in b]
    stored_text = "".join(b["text"] for b in blocks if "text" in b)
    if stored_ids != [call.get("id") for call in message.tool_calls or []]:
        return None
    if stored_text != _text_of(message.content):
        return None
    return [b for b in blocks if "text" not in b or b["text"].strip()]


def _assistant_turn(
    message: AIMessage, answered: Set[str], flatten_tools: bool
) -> List[Dict[str, Any]]:
    """The content blocks of one assistant turn.

    A tool call is sent as a ``toolUse`` block only when its result follows; a call
    whose result was cropped out of the history is rendered as text, because
    Converse rejects an unanswered ``toolUse``.
    """
    blocks: List[Dict[str, Any]] = []
    text = _text_of(message.content)
    if text.strip():
        blocks.append({"text": text})
    for call in message.tool_calls or []:
        if not flatten_tools and call.get("id") in answered:
            blocks.append(
                {
                    "toolUse": {
                        "toolUseId": call["id"],
                        "name": call["name"],
                        "input": call.get("args") or {},
                    }
                }
            )
        else:
            blocks.append(
                {"text": _tool_call_as_text(call["name"], call.get("args") or {})}
            )
    return blocks


def _tool_results_turn(
    tool_messages: List[ToolMessage], call_ids: List[str], flatten_tools: bool
) -> List[Dict[str, Any]]:
    """The content blocks of the user turn that answers one assistant turn.

    Every result for that turn goes in this single turn, in the order the calls
    were made. A result that matches no call in the turn is rendered as text.
    """
    results: Dict[str, Dict[str, Any]] = {}
    loose: List[Dict[str, Any]] = []
    for tool_message in tool_messages:
        text = _text_of(tool_message.content)
        call_id = tool_message.tool_call_id
        if flatten_tools or call_id not in call_ids or call_id in results:
            loose.append({"text": _tool_result_as_text(tool_message.name, text)})
            continue
        results[call_id] = {
            "toolResult": {
                "toolUseId": call_id,
                "content": [
                    {"text": text if text.strip() else TOOL_RESULT_PLACEHOLDER}
                ],
            }
        }
    ordered = [results[call_id] for call_id in call_ids if call_id in results]
    return ordered + loose


def build_converse_messages(
    messages: List[BaseMessage],
    *,
    flatten_tools: bool = False,
    model_id: Optional[str] = None,
) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]]]:
    """Translate LangChain messages into Converse ``system`` and ``messages``.

    Pure: no I/O, no model state. Returns ``(system_blocks, turns)``. With
    ``flatten_tools`` every tool call and tool result is rendered as text, for a
    request that carries no tool list. ``model_id`` names the model being called; an
    assistant message that this model returned is replayed from its stored raw blocks.
    """
    system: List[Dict[str, Any]] = []
    turns: List[Dict[str, Any]] = []

    def add(role: str, blocks: List[Dict[str, Any]]) -> None:
        if blocks:
            turns.append({"role": role, "content": blocks})

    index = 0
    while index < len(messages):
        message = messages[index]
        index += 1
        if isinstance(message, SystemMessage):
            text = _text_of(message.content)
            if text.strip():
                system.append({"text": text})
        elif isinstance(message, AIMessage):
            following: List[ToolMessage] = []
            while index < len(messages) and isinstance(messages[index], ToolMessage):
                following.append(messages[index])  # type: ignore[arg-type]
                index += 1
            call_ids = [c["id"] for c in message.tool_calls or [] if c.get("id")]
            answered = {m.tool_call_id for m in following} & set(call_ids)
            replay = None
            if not flatten_tools and len(answered) == len(call_ids):
                replay = _replayable_blocks(message, model_id)
            add(
                "assistant",
                replay or _assistant_turn(message, answered, flatten_tools),
            )
            add("user", _tool_results_turn(following, call_ids, flatten_tools))
        elif isinstance(message, ToolMessage):
            # No assistant turn precedes it: its request was cropped away.
            text = _text_of(message.content)
            add("user", [{"text": _tool_result_as_text(message.name, text)}])
        else:
            text = _text_of(message.content)
            if text.strip():
                add("user", [{"text": text}])

    if turns and turns[0]["role"] != "user":
        turns.insert(0, {"role": "user", "content": [{"text": LEADING_USER_TEXT}]})
    return system, turns


def _usage_metadata(usage: Any) -> Optional[Dict[str, Any]]:
    """Bedrock's usage object in LangChain's ``usage_metadata`` shape.

    Returns None when the reply reported no counts, so a usage recorder counts the
    call as unreported rather than as free.
    """
    if not isinstance(usage, dict):
        return None
    input_tokens, output_tokens = usage.get("inputTokens"), usage.get("outputTokens")
    if not isinstance(input_tokens, int) or not isinstance(output_tokens, int):
        return None
    metadata: Dict[str, Any] = {
        "input_tokens": input_tokens,
        "output_tokens": output_tokens,
        "total_tokens": input_tokens + output_tokens,
    }
    details = {
        name: usage[key]
        for name, key in (
            ("cache_read", "cacheReadInputTokens"),
            ("cache_creation", "cacheWriteInputTokens"),
        )
        if isinstance(usage.get(key), int) and usage[key] > 0
    }
    if details:
        metadata["input_token_details"] = details
    return metadata


def parse_converse_reply(payload: Dict[str, Any], model_id: str = "") -> AIMessage:
    """Turn a Converse reply into an ``AIMessage``.

    Text blocks become the content and ``toolUse`` blocks become tool calls. Reasoning
    stays out of the content: every consumer of ``content`` treats it as the answer.
    The raw blocks are kept under ``additional_kwargs`` for replay.
    """
    blocks = ((payload.get("output") or {}).get("message") or {}).get("content") or []
    text = "".join(block["text"] for block in blocks if "text" in block)
    # Inline reasoning is not part of the answer either; the raw blocks keep it.
    text = _INLINE_THINKING.sub("", text)
    tool_calls = [
        ToolCall(
            name=block["toolUse"].get("name", ""),
            args=block["toolUse"].get("input") or {},
            id=block["toolUse"].get("toolUseId"),
        )
        for block in blocks
        if "toolUse" in block
    ]
    response_metadata: Dict[str, Any] = {
        "model_name": model_id,
        "stop_reason": payload.get("stopReason"),
    }
    for key in ("usage", "metrics"):
        if payload.get(key) is not None:
            response_metadata[key] = payload[key]
    return AIMessage(
        content=text,
        tool_calls=tool_calls,
        additional_kwargs={STASH_KEY: {"model_id": model_id, "blocks": blocks}},
        response_metadata=response_metadata,
        usage_metadata=_usage_metadata(payload.get("usage")),  # type: ignore[arg-type]
    )


class HuitBedrockConverseChat(BaseChatModel):
    """LangChain chat model for HUIT's Bedrock Converse endpoint.

    It answers in one piece: there is no streaming method, so LangChain's stream
    calls fall back to a single whole reply.
    """

    model_id: str = Field(default="")
    base_url: str = Field(default=DEFAULT_HUIT_BEDROCK_CONVERSE_BASE_URL)
    api_key: str = Field(default="", repr=False)
    max_tokens: int = Field(default=4096)
    # None means "do not send": Claude 5.5 rejects `temperature` outright, so sampling
    # is opt-in per deployment rather than a default every model must accept.
    temperature: Optional[float] = Field(default=None)
    top_p: Optional[float] = Field(default=None)
    # float, as on huit_bedrock: an evaluator profile may declare a fractional timeout.
    request_timeout: float = Field(default=120)
    max_retries: int = Field(default=4)
    # Sent as Converse's `additionalModelRequestFields`: the place for a setting only
    # one vendor understands, such as turning a model's reasoning off.
    additional_model_request_fields: Optional[Dict[str, Any]] = Field(default=None)

    @property
    def _llm_type(self) -> str:
        return "huit_bedrock_converse"

    @property
    def _identifying_params(self) -> Dict[str, Any]:
        return {
            "model_id": self.model_id,
            "base_url": self.base_url,
            "max_tokens": self.max_tokens,
        }

    def _get_ls_params(
        self, stop: Optional[List[str]] = None, **kwargs: Any
    ) -> LangSmithParams:
        # LangChain names the model only from a `model` or `model_name` field, and
        # tracing (Phoenix's llm.model_name) reads that name (#846).
        params = super()._get_ls_params(stop=stop, **kwargs)
        if self.model_id:
            params["ls_model_name"] = self.model_id
        return params

    def bind_tools(
        self,
        tools: Sequence[Union[Dict[str, Any], Type, Callable, BaseTool]],
        *,
        tool_choice: Optional[Union[str, Dict[str, Any]]] = None,
        **kwargs: Any,
    ) -> Runnable[LanguageModelInput, AIMessage]:
        """Bind tools in Converse's shape.

        ``**kwargs`` is passed through because langchain-core's own
        ``with_structured_output`` sends ``ls_structured_output_format`` with the
        tools; rejecting an unknown keyword would refuse that call.
        """
        if tool_choice is not None:
            kwargs["tool_choice"] = to_converse_tool_choice(tool_choice)
        return self.bind(tools=[to_converse_tool(tool) for tool in tools], **kwargs)

    # LangChain's default counts with a GPT-2 tokenizer that `transformers` loads
    # from Hugging Face files; when that load fails, BaseReActAgent does not trim the
    # history. Count with the in-loop context bound's estimator instead (#848): no
    # network, no download, and the same count in every container.
    def get_num_tokens_from_messages(
        self, messages: List[BaseMessage], tools: Optional[Sequence] = None
    ) -> int:
        return count_tokens_approximately(
            messages, tools=list(tools) if tools else None
        )

    def get_num_tokens(self, text: str) -> int:
        return math.ceil(len(text) / CHARS_PER_TOKEN)

    def _generate(
        self,
        messages: List[BaseMessage],
        stop: Optional[List[str]] = None,
        run_manager: Optional[CallbackManagerForLLMRun] = None,
        **kwargs: Any,
    ) -> ChatResult:
        if not self.api_key:
            raise ValueError(
                f"{API_KEY_ENV} is not set; cannot call HUIT Bedrock Converse."
            )

        tools = kwargs.get("tools")
        system, turns = build_converse_messages(
            messages, flatten_tools=not tools, model_id=self.model_id
        )
        inference: Dict[str, Any] = {"maxTokens": self.max_tokens}
        if self.temperature is not None:
            inference["temperature"] = self.temperature
        if self.top_p is not None:
            inference["topP"] = self.top_p
        if stop:
            inference["stopSequences"] = stop
        body: Dict[str, Any] = {"messages": turns, "inferenceConfig": inference}
        if system:
            body["system"] = system
        if self.additional_model_request_fields:
            body["additionalModelRequestFields"] = self.additional_model_request_fields
        if tools:
            body["toolConfig"] = {"tools": tools}
            if kwargs.get("tool_choice") is not None:
                body["toolConfig"]["toolChoice"] = kwargs["tool_choice"]

        message = parse_converse_reply(self._post(body), self.model_id)
        return ChatResult(generations=[ChatGeneration(message=message)])

    def _post(self, body: Dict[str, Any]) -> Dict[str, Any]:
        """POST one Converse request, retrying throttled and transient failures.

        A dropped connection or a timeout is retried on the same budget as a
        throttle: a golden-set run makes several hundred calls, and one reset must
        not cost a question.
        """
        url = f"{self.base_url.rstrip('/')}/model/{self.model_id}/converse"
        headers = {"x-api-key": self.api_key, "Content-Type": "application/json"}
        data = json.dumps(body)
        attempt = 0
        while True:
            try:
                response = requests.post(
                    url, headers=headers, data=data, timeout=self.request_timeout
                )
            except (requests.ConnectionError, requests.Timeout) as exc:
                if attempt >= self.max_retries:
                    raise
                problem = type(exc).__name__
            else:
                if response.status_code == 200:
                    return response.json()
                if (
                    response.status_code not in RETRY_STATUSES
                    or attempt >= self.max_retries
                ):
                    raise self._error(response)
                problem = f"HTTP {response.status_code}"
            delay = min(2.0**attempt, MAX_BACKOFF_SECONDS)
            attempt += 1
            logger.warning(
                "HUIT Bedrock Converse %s for %s; retry %d of %d in %.0fs",
                problem,
                self.model_id,
                attempt,
                self.max_retries,
                delay,
            )
            time.sleep(delay)

    def _error(self, response: Any) -> RuntimeError:
        """The exception for a failed response. Never carries the key."""
        detail = str(getattr(response, "text", "") or "")[:500]
        if self.api_key:
            detail = detail.replace(self.api_key, "***")
        message = (
            f"HUIT Bedrock Converse request failed for {self.model_id}: "
            f"HTTP {response.status_code} — {detail}"
        )
        lowered = detail.lower()
        if response.status_code == 400 and any(m in lowered for m in OVERFLOW_MARKERS):
            return HuitBedrockContextOverflowError(message)
        return RuntimeError(message)


class HuitBedrockConverseProvider(BaseProvider):
    """Provider for any Bedrock model behind HUIT's Converse endpoint."""

    provider_type = ProviderType.HUIT_BEDROCK_CONVERSE
    display_name = "Harvard HUIT Bedrock (Converse)"

    def __init__(self, config: Optional[ProviderConfig] = None):
        if config is None:
            config = ProviderConfig(
                provider_type=ProviderType.HUIT_BEDROCK_CONVERSE,
                api_key_env=API_KEY_ENV,
                base_url=DEFAULT_HUIT_BEDROCK_CONVERSE_BASE_URL,
                models=DEFAULT_HUIT_BEDROCK_CONVERSE_MODELS,
            )
        if not config.api_key_env:
            config.api_key_env = API_KEY_ENV
        super().__init__(config)

    def get_chat_model(self, model_name: str, **kwargs: Any) -> HuitBedrockConverseChat:
        # `timeout` is the name callers pass (evaluator profiles, most LangChain
        # code); the transport field is `request_timeout`, which wins when both are set.
        if "timeout" in kwargs and "request_timeout" not in kwargs:
            kwargs["request_timeout"] = kwargs["timeout"]

        chat_kwargs: Dict[str, Any] = {
            "model_id": model_name,
            "base_url": self.config.base_url or DEFAULT_HUIT_BEDROCK_CONVERSE_BASE_URL,
            "api_key": self._api_key or "",
        }
        for key in CHAT_MODEL_SETTINGS:
            if key in self.config.extra_kwargs:
                chat_kwargs[key] = self.config.extra_kwargs[key]
            if key in kwargs:
                chat_kwargs[key] = kwargs[key]
        return HuitBedrockConverseChat(**chat_kwargs)

    def list_models(self) -> List[ModelInfo]:
        return self.config.models or DEFAULT_HUIT_BEDROCK_CONVERSE_MODELS
