"""The Converse chat model counts tokens without the GPT-2 fallback (#848).

``BaseReActAgent`` trims history with ``agent_llm.get_num_tokens_from_messages``.
LangChain's default loads a GPT-2 tokenizer through ``transformers``; when that
fails, the agent logs "Token trimming skipped" at debug level and does not trim.
The Converse model now counts with ``count_tokens_approximately``, the estimator
the in-loop context bound uses.

Nothing here calls HUIT.
"""

import sys

import pytest
from langchain_core.language_models import base as lm_base
from langchain_core.messages import AIMessage, HumanMessage, SystemMessage
from langchain_core.messages.utils import count_tokens_approximately
from langchain_core.tools import tool

from src.archi.providers.huit_bedrock_converse_provider import HuitBedrockConverseChat


@tool
def search_docs(query: str) -> str:
    """Search the documentation."""
    return query


@pytest.fixture
def no_gpt2(monkeypatch):
    """No `transformers`, and LangChain's GPT-2 path fails if anything reaches it.

    The GPT-2 tokenizer is cached after its first load, so hiding the module alone
    does not prove the path is unused.
    """
    monkeypatch.setitem(sys.modules, "transformers", None)

    def gpt2(text):
        raise AssertionError("the GPT-2 fallback tokenizer was used")

    monkeypatch.setattr(lm_base, "_get_token_ids_default_method", gpt2)


def _model() -> HuitBedrockConverseChat:
    return HuitBedrockConverseChat(model_id="nvidia.nemotron-nano-3-30b", api_key="k")


def _history(turns: int):
    messages = [SystemMessage("You answer questions about the cluster.")]
    for n in range(turns):
        messages.append(HumanMessage(f"Question {n}: how do I submit a job to Cannon?"))
        messages.append(AIMessage(f"Answer {n}: use sbatch with a job script."))
    return messages


def test_messages_are_counted_without_transformers(no_gpt2):
    count = _model().get_num_tokens_from_messages(_history(2))

    assert isinstance(count, int)
    assert count > 0


def test_a_longer_history_counts_more(no_gpt2):
    model = _model()

    assert model.get_num_tokens_from_messages(
        _history(6)
    ) > model.get_num_tokens_from_messages(_history(2))


def test_the_count_is_the_in_loop_estimate(no_gpt2):
    """One way to count, the same as the context bound's."""
    messages = _history(3)

    assert _model().get_num_tokens_from_messages(
        messages
    ) == count_tokens_approximately(messages)
    assert _model().get_num_tokens_from_messages(
        messages, tools=[search_docs]
    ) == count_tokens_approximately(messages, tools=[search_docs])


def test_text_is_counted_without_transformers(no_gpt2):
    model = _model()

    assert model.get_num_tokens("") == 0
    assert model.get_num_tokens("abcd") == 1
    assert model.get_num_tokens("abcde") == 2
    assert model.get_num_tokens("word " * 100) > model.get_num_tokens("word " * 10)


def test_counting_gives_no_gpt2_warning(no_gpt2, recwarn):
    model = _model()
    model.get_num_tokens_from_messages(_history(1))
    model.get_num_tokens("text")

    assert not [w for w in recwarn if "GPT-2" in str(w.message)]
