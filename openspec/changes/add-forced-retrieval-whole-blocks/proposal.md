## Why

The forced first search shows the model one 1,200-character passage per result. Gemma 4 answers from that
search without searching again on 33 or 34 of 35 questions, so what it is shown there is nearly all it sees.
A per-claim check found it uses 70 to 73% of the reference facts it is shown but finds only 18 to 19% of the
facts it is not shown. Showing the whole parent block of the same five results raised its reference coverage
beyond noise in two scored runs (31B +0.115 ± 0.049 and +0.144; 26B +0.088 ± 0.043 and +0.128), to about the
level of Qwen 3.6. Those runs patched archi from a script, so the result cannot be run as a standard benchmark
arm, and Gemma 4 is the one candidate that can also be hosted locally (#883, #867).

## What Changes

- A new setting, `services.chat_app.forced_retrieval_whole_blocks` (boolean, off unless declared `true`).
- When on, the forced first search of `FASRCDocsAgent` renders each result's whole parent block
  (`Document.page_content`) in place of its matched passage, without the 1,200-character body limit or the
  8,000-character result ceiling. A 100,000-character safety ceiling still applies.
- The model's own `search_vectorstore_hybrid` tool is unchanged in both cases.
- `create_retriever_tool` and `_format_documents_for_llm` gain a `whole_blocks` argument, default `False`.
- The base config template emits the key only when declared, like `force_initial_retrieval`.

## Capabilities

### New Capabilities

- `forced-retrieval-whole-blocks`: an opt-in setting that makes the forced first search show whole parent
  blocks.

### Modified Capabilities

None. The default rendering described by `retriever-tool-rendering` and the keys covered by
`chat-agent-config-render` are unchanged; the new behaviour is additive and off by default.

## Impact

- Code: `src/archi/pipelines/agents/tools/retriever.py`, `src/archi/pipelines/agents/fasrc_docs_agent.py`,
  `src/cli/templates/base-config.yaml`.
- Cost when on: about three times the input tokens of the first model call and about one second more per
  question, measured on Gemma 4. No effect measured on Mistral Large 3 or Amazon Ergo 1.0, so this is a
  per-deployment choice, not a new default.
- Small context windows: five whole blocks are roughly 45,000 characters. A model with a 32,768-token window
  may not fit them with a second search; the setting should stay off there.
- `CMSCompOpsAgent` is not changed.
