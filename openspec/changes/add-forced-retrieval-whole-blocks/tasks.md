## 1. Tests first

- [x] 1.1 Failing tests for `create_retriever_tool(..., whole_blocks=True)`: whole blocks, no default limits, `max_documents` honoured, safety ceiling
- [x] 1.2 Failing test that default output is unchanged by the new argument
- [x] 1.3 Failing tests that `FASRCDocsAgent` applies the setting to the forced tool only
- [x] 1.4 Failing tests that the base config template emits the key only when declared

## 2. Implementation

- [x] 2.1 `whole_blocks` in `_format_documents_for_llm` and `create_retriever_tool`, with `WHOLE_BLOCK_RESULT_CHARS`
- [x] 2.2 `FASRCDocsAgent` reads `services.chat_app.forced_retrieval_whole_blocks` for `_forced_vector_tool`
- [x] 2.3 `base-config.yaml` emits the key when declared
- [x] 2.4 Note on the feature evidence page naming the setting

## 3. Verification

- [x] 3.1 `bash scripts/gate.sh` passes
- [ ] 3.2 Draft PR to `fasrc/archi:dev` referencing #883 and #867
- [x] 3.3 Two Gemma 4 standard arms run from the branch on the 35 questions; input tokens at least double
- [x] 3.4 Judge bundles staged and scored; results in the evidence page (PR link posted on #883 with the PR)
