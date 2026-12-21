## Context

`create_retriever_tool` wraps a retriever as the `search_vectorstore_hybrid` tool. `FASRCDocsAgent` builds two
instances over the same retriever: the tool the model calls, and `_forced_vector_tool`, which
`_inject_forced_retrieval` runs once before the model's first turn. Both render through
`_format_documents_for_llm`, which shows each document's matched child passage cut at 1,200 characters inside
an 8,000-character result.

The hierarchical retriever returns parent blocks (about 2,048 tokens) as `page_content` and records the
matched child span in metadata. The whole block is therefore already in hand at render time.

## Goals / Non-Goals

**Goals:**

- Let a deployment show whole parent blocks in the forced first search by setting one config key.
- Leave default output byte-identical.
- Make the behaviour runnable as a standard benchmark arm.

**Non-Goals:**

- Changing the model's own search tool. The experiment applied whole blocks to every search; Gemma 4 rarely
  searches again, so nearly all of the measured effect came from the forced search, and limiting the change
  there keeps later searches cheap.
- Heading-based sections or centred windows (#873 found neither better than the whole block).
- Changing `CMSCompOpsAgent`, the retriever, or how many results are returned.

## Decisions

- **A `whole_blocks` flag on the existing tool factory, not a second formatter.** The header, score line and
  separator stay shared, so citations look the same in both modes. Alternative considered: passing very large
  `max_chars` and `max_result_chars`. Rejected because the body would still be the matched passage, not the
  block, and "large number means unlimited" hides the intent.
- **A separate 100,000-character ceiling when the flag is on.** The 8,000-character ceiling exists because
  metadata in the header is uncapped (#235). Five blocks are about 45,000 characters, so 100,000 never cuts a
  normal result and still bounds a pathological one. Alternative considered: no ceiling, as in the
  experiment. Rejected as an unbounded tool result.
- **The agent reads the key once, when it builds its tools.** That is where the forced tool is created and it
  matches how the retriever settings are read. The key is on only when it is exactly `true`, so a null or a
  string cannot switch it on.
- **The template emits the key only when declared.** Same rule as `force_initial_retrieval`, so the default
  keeps living in the agent.

## Risks / Trade-offs

- [Three times the first call's input tokens] → Off by default; documented as a per-model choice with the
  measured cost.
- [A small context window overflows] → Documented in the proposal and the evidence page; context editing
  still clears older tool results.
- [Standard-arm gain comes in under the experiment's, because later searches keep passages] → The two Gemma 4
  arms are the test; the draft PR merges only after an adopt decision on #883.

## Migration Plan

None. The key is additive. Rollback is removing the key from the deployment config and redeploying.
