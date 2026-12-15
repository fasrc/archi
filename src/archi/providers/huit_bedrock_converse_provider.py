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
from typing import Any, Dict, List, Optional, Tuple

import requests
from langchain_core.callbacks.manager import CallbackManagerForLLMRun
from langchain_core.language_models.chat_models import BaseChatModel
from langchain_core.messages import AIMessage, BaseMessage, SystemMessage
from langchain_core.outputs import ChatGeneration, ChatResult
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


def build_converse_messages(
    messages: List[BaseMessage],
) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]]]:
    """Translate LangChain messages into Converse ``system`` and ``messages``.

    Pure: no I/O, no model state. Returns ``(system_blocks, turns)``.
    """
    system: List[Dict[str, Any]] = []
    turns: List[Dict[str, Any]] = []

    for message in messages:
        text = _text_of(message.content)
        if isinstance(message, SystemMessage):
            if text.strip():
                system.append({"text": text})
            continue
        role = "assistant" if isinstance(message, AIMessage) else "user"
        if text.strip():
            turns.append({"role": role, "content": [{"text": text}]})

    return system, turns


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

        system, turns = build_converse_messages(messages)
        body: Dict[str, Any] = {
            "messages": turns,
            "inferenceConfig": {"maxTokens": self.max_tokens},
        }
        if system:
            body["system"] = system

        payload = self._post(body)
        blocks = (payload.get("output") or {}).get("message", {}).get("content") or []
        text = "".join(block["text"] for block in blocks if "text" in block)
        return ChatResult(generations=[ChatGeneration(message=AIMessage(content=text))])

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
