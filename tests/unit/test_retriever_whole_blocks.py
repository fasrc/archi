"""Whole parent blocks in the forced first search (#883).

By default a search result shows the model the passage each document was ranked
for, cut at 1,200 characters, inside an 8,000-character result. With
``services.chat_app.forced_retrieval_whole_blocks: true`` the forced first search
shows the whole parent block of each result instead. The model's own search tool
is never changed, and with the key absent the output is what it was before.
"""

import pytest
import yaml
from jinja2 import ChainableUndefined, Environment, PackageLoader, select_autoescape
from langchain_core.documents import Document
from langchain_core.vectorstores import VectorStore

from src.archi.pipelines.agents.fasrc_docs_agent import FASRCDocsAgent
from src.archi.pipelines.agents.tools.result_limits import TRUNCATION_MARKER
from src.archi.pipelines.agents.tools.retriever import (
    DEFAULT_RETRIEVER_RESULT_CHARS,
    WHOLE_BLOCK_RESULT_CHARS,
    create_retriever_tool,
)

BLOCK_CHARS = 9000
PASSAGE = "The matched passage about fairshare."


def _block(index):
    """A parent block far longer than the default limits, with a matched span."""
    start = 4000
    text = "A" * start + PASSAGE + f" END-OF-BLOCK-{index} " + "B" * BLOCK_CHARS
    return Document(
        page_content=text,
        metadata={
            "title": f"Doc {index}",
            "url": f"https://example.org/{index}",
            "resource_hash": f"h{index}",
            "matched_start": start,
            "matched_end": start + len(PASSAGE),
        },
    )


class _FixedRetriever:
    def __init__(self, docs):
        self._docs = docs

    def invoke(self, query):
        return list(self._docs)


def _run(docs, **kwargs):
    tool = create_retriever_tool(_FixedRetriever(docs), name="search", **kwargs)
    return tool.invoke({"query": "fairshare"})


def test_whole_blocks_show_every_block_in_full():
    docs = [_block(i) for i in range(5)]

    out = _run(docs, whole_blocks=True)

    for doc in docs:
        assert doc.page_content in out
    assert TRUNCATION_MARKER not in out
    assert len(out) > 5 * BLOCK_CHARS


def test_whole_blocks_are_not_cut_at_the_default_limits():
    out = _run([_block(i) for i in range(5)], whole_blocks=True)

    assert len(out) > DEFAULT_RETRIEVER_RESULT_CHARS
    # The text after the matched passage is past both the 1,200-character body
    # limit and the matched span, so it appears only when the block is whole.
    assert all(f"END-OF-BLOCK-{i}" in out for i in range(5))


def test_whole_blocks_still_render_at_most_max_documents():
    out = _run([_block(i) for i in range(5)], whole_blocks=True, max_documents=2)

    assert "END-OF-BLOCK-1" in out
    assert "END-OF-BLOCK-2" not in out


def test_whole_blocks_keep_a_safety_ceiling():
    huge = Document(page_content="C" * (WHOLE_BLOCK_RESULT_CHARS + 5000), metadata={})

    out = _run([huge], whole_blocks=True)

    assert len(out) <= WHOLE_BLOCK_RESULT_CHARS
    assert out.endswith(TRUNCATION_MARKER)


def test_default_output_is_unchanged_by_the_new_argument():
    docs = [_block(i) for i in range(5)]

    assert _run(docs) == _run(docs, whole_blocks=False)
    out = _run(docs)
    assert len(out) <= DEFAULT_RETRIEVER_RESULT_CHARS
    assert PASSAGE in out
    assert "END-OF-BLOCK-0" not in out


# --- the agent wires the switch to the forced tool only ----------------------------


class _FakeStore(VectorStore):
    def hybrid_search(self, query, k, semantic_weight, bm25_weight):
        return []

    def similarity_search(self, query, k=4, **kwargs):  # pragma: no cover - stub
        return []

    @classmethod
    def from_texts(
        cls, texts, embedding, metadatas=None, **kwargs
    ):  # pragma: no cover - stub
        return cls()


def _agent(chat_app, docs):
    agent = object.__new__(FASRCDocsAgent)
    agent.enable_vector_tools = True
    agent.config = {"services": {"chat_app": chat_app}}
    agent.dm_config = {
        "retrievers": {
            "hybrid_retriever": {
                "num_documents_to_retrieve": 5,
                "bm25_weight": 0.6,
                "semantic_weight": 0.4,
            },
            "hierarchical_rerank": {"enabled": False},
        }
    }
    agent._store_documents = lambda *a, **k: None
    agent._store_tool_input = lambda *a, **k: None
    agent._consume_tool_budget = lambda *a, **k: None
    agent._update_vector_retrievers(_FakeStore())
    for retriever in agent._vector_retrievers:
        object.__setattr__(retriever, "invoke", lambda query: list(docs))
    return agent


@pytest.mark.parametrize(
    "chat_app",
    [{}, {"forced_retrieval_whole_blocks": False}],
    ids=["undeclared", "false"],
)
def test_forced_search_shows_passages_unless_switched_on(chat_app):
    agent = _agent(chat_app, [_block(i) for i in range(5)])

    out = agent._forced_vector_tool.invoke({"query": "fairshare"})

    assert len(out) <= DEFAULT_RETRIEVER_RESULT_CHARS
    assert "END-OF-BLOCK-0" not in out


def test_switch_changes_the_forced_search_only():
    docs = [_block(i) for i in range(5)]
    agent = _agent({"forced_retrieval_whole_blocks": True}, docs)

    forced = agent._forced_vector_tool.invoke({"query": "fairshare"})
    own = agent._vector_tools[0].invoke({"query": "fairshare"})

    assert all(doc.page_content in forced for doc in docs)
    assert len(own) <= DEFAULT_RETRIEVER_RESULT_CHARS
    assert "END-OF-BLOCK-0" not in own


# --- the key survives the base-config render ----------------------------------------


def _render(chat_app):
    env = Environment(
        loader=PackageLoader("src.cli"),
        autoescape=select_autoescape(),
        undefined=ChainableUndefined,
    )
    template = env.get_template("base-config.yaml")
    rendered = template.render(verbosity=0, services={"chat_app": chat_app})
    return yaml.safe_load(rendered)["services"]["chat_app"]


@pytest.mark.parametrize("value", [False, True])
def test_switch_survives_the_render_as_a_boolean(value):
    chat_app = _render({"forced_retrieval_whole_blocks": value})

    assert chat_app["forced_retrieval_whole_blocks"] is value


@pytest.mark.parametrize(
    "chat_app", [{"recursion_limit": 50}, {"forced_retrieval_whole_blocks": None}]
)
def test_switch_is_left_out_when_undeclared_or_null(chat_app):
    assert "forced_retrieval_whole_blocks" not in _render(chat_app)
