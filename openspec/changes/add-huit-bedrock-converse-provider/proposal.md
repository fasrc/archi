## Why

The V100s that serve Qwen 3.6 retire within a month, and the replacement trial has six
candidate models on HUIT's Bedrock proxy: Claude Haiku 5.5, Claude Sonnet 5.5, Nemotron 3
Super, Nemotron 3 Nano, Mistral Large 3 and Nova 2 Lite. None of them can answer as archi's
agent today, so none can be piloted or run on the golden set.

archi's only route to HUIT is `HuitBedrockChat`
(`src/archi/providers/huit_bedrock_provider.py`), and it cannot do the job for two reasons:

- **It speaks only Claude's format.** It posts to `/model/{id}/invoke` with an Anthropic body
  (`anthropic_version`, `system`, `messages`). Nemotron, Mistral and Nova each expect a
  different body on that path.
- **It cannot run a tool loop.** `_convert_messages` sends an assistant turn as plain text
  (`huit_bedrock_provider.py:140`), so the model's tool request is dropped on the way back
  and the tool result that follows refers to a request the model never sees. The earlier
  change `add-huit-bedrock-tool-calling` named this as its follow-up; this change replaces
  that follow-up rather than patching the Claude-only path.

Bedrock's Converse API fixes both at once: one request shape for every model, covering the
conversation, the tools, and the tool results. HUIT's proxy serves it at
`/v2/model/{id}/converse`. A two-round tool test through that path passed for all six
pilot models on 2026-12-11.

## What Changes

- **A new provider type, `huit_bedrock_converse`,** with its own chat model in a new module.
  It sends the conversation and bound tools to `/converse`, turns the model's tool requests
  into LangChain tool calls, sends tool results back, and repeats for as many rounds as the
  agent needs.
- **The existing `huit_bedrock` provider is not touched.** It carries the RAGAS judge's
  traffic and its requests are pinned byte-for-byte by tests; a second provider keeps that
  guarantee free.
- **History is rebuilt to Converse's rules,** each one confirmed against the live proxy on
  2026-12-15 (`shapes_out.json` in the trial's evidence folder):
  - no empty text block (Claude rejects one; archi's forced first search sends an assistant
    turn with empty text);
  - all results for one assistant turn's tool requests go in a single user turn (every
    model rejects them split);
  - a request whose history holds tool blocks always carries the tool list (every model
    rejects it otherwise);
  - the conversation starts with a user turn (Nova rejects an assistant-first history).
- **Reasoning blocks are kept and replayed.** Claude 5.5 returns its reasoning as separate
  signed blocks. The provider keeps them out of the answer text, stores them on the message,
  and sends them back unchanged on the next round.
- **`temperature` is sent only when configured.** Claude 5.5 rejects it outright
  ("`temperature` is deprecated for this model"); the other four accept it.
- **Token counts on every reply.** Bedrock's reported input, output and cache counts land in
  the message's `usage_metadata`, and the raw usage block plus the model id land in
  `response_metadata`.
- **Failures the agent already knows how to handle keep working:** an over-long prompt raises
  an error the agent's existing overflow check recognises, and throttling is retried a
  bounded number of times.
- **Wiring for the new name:** provider enum and registry, the `HUIT_API_KEY` default, the
  deploy-time secrets scan, and the benchmark's provider identity.
- **A live smoke script** that runs each pilot model through archi's real agent loop with the
  forced first search on. Unit tests fake the transport and cannot catch a history-shape
  rejection; this can.

Not in this change:

- **Streaming.** The provider answers in one piece; the chat page shows the answer when it is
  complete. Benchmarks do not need streaming.
- **Saving the answering model's token counts into the benchmark result file.** That file
  stores only the judge's usage today (`judge_usage`). The trial needs per-question answering
  usage for its actual-cost numbers, for the OpenRouter arms as much as the Bedrock ones, so
  it is a separate benchmark-side change that must land before the pilots. This change makes
  the counts available on every reply; it does not persist them.

## Capabilities

### New Capabilities

- `huit-bedrock-converse-provider`: archi's adapter for HUIT's Bedrock Converse endpoint —
  request and response translation, multi-round tool use, reasoning-block replay, sampling
  parameters, usage reporting, error handling, and how the provider is selected and keyed.

### Modified Capabilities

None. `huit_bedrock` keeps its behaviour; the unarchived `huit-bedrock-tool-calling` delta is
unaffected.

## Impact

- **New code:** `src/archi/providers/huit_bedrock_converse_provider.py`,
  `tests/unit/test_huit_bedrock_converse_provider.py`,
  `scripts/benchmarking/converse_agent_smoke.py`.
- **Edited code (small, each with a test):** `src/archi/providers/base.py` (enum),
  `src/archi/providers/__init__.py` (registry, key default, name map),
  `src/cli/managers/secrets_manager.py` (secrets scan), `src/bin/service_benchmark.py`
  (provider identity).
- **Docs:** the providers section of the user guide and `docs/docs/benchmarking.md`.
- **Config:** a benchmark or deployment opts in with `provider: huit_bedrock_converse` and a
  `services.chat_app.providers.huit_bedrock_converse` block. No default changes; nothing
  moves until a config names the provider.
- **Dependencies:** none added. The provider uses `requests`, as `huit_bedrock` does.
- **Cost:** HUIT bills AWS list price against the key's monthly budget. The smoke script costs
  cents per model.
- **Trial comparability:** the Qwen reference answered at `temperature: 0.3`. The two Claude
  arms cannot be given a temperature, so they run at the model default; the trial plan
  records that difference.
