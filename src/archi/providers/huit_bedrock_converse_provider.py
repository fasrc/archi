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
from langchain_core.language_models import LanguageModelInput
from langchain_core.language_models.chat_models import BaseChatModel
from langchain_core.messages import (
    AIMessage,
    BaseMessage,
    SystemMessage,
    ToolCall,
    ToolMessage,
)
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


DEFAULT_HUIT_BEDROCK_CONVERSE_BASE_URL = (
    "https://go.apis.huit.harvard.edu/ais-bedrock-llm/v2"
)
API_KEY_ENV = "HUIT_API_KEY"

DEFAULT_HUIT_BEDROCK_CONVERSE_MODELS: List[ModelInfo] = []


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
    messages: List[BaseMessage], *, flatten_tools: bool = False
) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]]]:
    """Translate LangChain messages into Converse ``system`` and ``messages``.

    Pure: no I/O, no model state. Returns ``(system_blocks, turns)``. With
    ``flatten_tools`` every tool call and tool result is rendered as text, for a
    request that carries no tool list.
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
            add("assistant", _assistant_turn(message, answered, flatten_tools))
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


def parse_converse_reply(payload: Dict[str, Any]) -> AIMessage:
    """Turn a Converse reply into an ``AIMessage``."""
    blocks = ((payload.get("output") or {}).get("message") or {}).get("content") or []
    text = "".join(block["text"] for block in blocks if "text" in block)
    tool_calls = [
        ToolCall(
            name=block["toolUse"].get("name", ""),
            args=block["toolUse"].get("input") or {},
            id=block["toolUse"].get("toolUseId"),
        )
        for block in blocks
        if "toolUse" in block
    ]
    return AIMessage(content=text, tool_calls=tool_calls)


class HuitBedrockConverseChat(BaseChatModel):
    """LangChain chat model for HUIT's Bedrock Converse endpoint.

    It answers in one piece: there is no streaming method, so LangChain's stream
    calls fall back to a single whole reply.
    """

    model_id: str = Field(default="")
    base_url: str = Field(default=DEFAULT_HUIT_BEDROCK_CONVERSE_BASE_URL)
    api_key: str = Field(default="", repr=False)
    max_tokens: int = Field(default=4096)
    request_timeout: float = Field(default=120)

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
        system, turns = build_converse_messages(messages, flatten_tools=not tools)
        body: Dict[str, Any] = {
            "messages": turns,
            "inferenceConfig": {"maxTokens": self.max_tokens},
        }
        if system:
            body["system"] = system
        if tools:
            body["toolConfig"] = {"tools": tools}
            if kwargs.get("tool_choice") is not None:
                body["toolConfig"]["toolChoice"] = kwargs["tool_choice"]

        message = parse_converse_reply(self._post(body))
        return ChatResult(generations=[ChatGeneration(message=message)])

    def _post(self, body: Dict[str, Any]) -> Dict[str, Any]:
        url = f"{self.base_url.rstrip('/')}/model/{self.model_id}/converse"
        headers = {"x-api-key": self.api_key, "Content-Type": "application/json"}
        response = requests.post(
            url, headers=headers, data=json.dumps(body), timeout=self.request_timeout
        )
        if response.status_code != 200:
            raise RuntimeError(
                "HUIT Bedrock Converse request failed: "
                f"HTTP {response.status_code} — {response.text[:500]}"
            )
        return response.json()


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
        base_url = self.config.base_url or DEFAULT_HUIT_BEDROCK_CONVERSE_BASE_URL
        return HuitBedrockConverseChat(
            model_id=model_name, base_url=base_url, api_key=self._api_key or ""
        )

    def list_models(self) -> List[ModelInfo]:
        return self.config.models or DEFAULT_HUIT_BEDROCK_CONVERSE_MODELS
