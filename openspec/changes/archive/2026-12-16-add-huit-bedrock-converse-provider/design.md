## Context

archi's agent is a LangChain `create_agent` loop (`src/archi/pipelines/agents/base_react.py`).
It gets a chat model from a provider (`get_provider(name).get_chat_model(model)`), binds the
search tools, and calls the model repeatedly: the model asks for a search, archi runs it and
appends a `ToolMessage`, and the model answers or searches again. For `fasrc-docs` the first
search is forced: archi itself appends an assistant turn with a tool call and its result
before the model's first call (`fasrc_docs_agent.py:314-337`).

The provider's whole job is translation between LangChain messages and one HTTP API. The API
here is Bedrock Converse through HUIT's proxy:

```
POST https://go.apis.huit.harvard.edu/ais-bedrock-llm/v2/model/{modelId}/converse
x-api-key: <HUIT_API_KEY>

{ "system": [{"text": ...}],
  "messages": [{"role": "user"|"assistant", "content": [ <block>, ... ]}],
  "toolConfig": {"tools": [{"toolSpec": {"name", "description", "inputSchema": {"json": {...}}}}],
                 "toolChoice": {"auto": {}} },
  "inferenceConfig": {"maxTokens", "temperature", "topP", "stopSequences"} }

-> { "output": {"message": {"role": "assistant", "content": [ <block>, ... ]}},
     "stopReason": "end_turn"|"tool_use"|"max_tokens"|...,
     "usage": {"inputTokens", "outputTokens", "totalTokens", "cacheReadInputTokens", "cacheWriteInputTokens", ...} }
```

Content blocks are single-key objects: `{"text": ...}`, `{"toolUse": {"toolUseId", "name",
"input"}}`, `{"toolResult": {"toolUseId", "content": [{"text": ...}], "status"}}`,
`{"reasoningContent": {...}}`.

What is known from live calls, not from documentation:

| Rule | Evidence (2026-12-15 probe, six pilot models) |
|---|---|
| An empty text block is rejected | Claude Haiku 5.5 and Sonnet 5.5: HTTP 400 "text content blocks must be non-empty". The other four accept it. |
| Results for one assistant turn must share one user turn | All six: HTTP 400 "Expected toolResult blocks at messages.2.content for the following Ids". |
| Tool blocks in history require `toolConfig` | All six: HTTP 400 "The toolConfig field must be defined when using toolUse and toolResult content blocks." |
| First turn must be a user turn | Nova 2 Lite: HTTP 400 "A conversation must start with a user message". The other five accept assistant-first. |
| Two user turns in a row | Accepted by all six. |
| `temperature` | Claude Haiku 5.5 and Sonnet 5.5: HTTP 400 "`temperature` is deprecated for this model". The other four accept 0.3. |
| Reasoning | Both Claude models return `reasoningContent` blocks by default; the other four return none. |
| Cache counts | Only the Claude models report `cacheReadInputTokens` / `cacheWriteInputTokens`. |
| archi's forced-search id (`forced_search_` + 32 hex) | Accepted as a `toolUseId` by all six. |
| Claude reasoning replay | Haiku 5.5 and Sonnet 5.5 each returned `reasoningContent` + `toolUse`; the next request was accepted with that turn replayed unchanged, replayed after an **earlier** tool result's text was replaced, and with the reasoning block removed. |

Probe scripts and raw output on the lab share, under
`bench-runs/hosted-model-screen-2026-12/`: `converse_shapes.py` → `shapes_out.json`, and
`reasoning_replay.py` → `reasoning_replay_out.json`.

Constraints: the gate needs 80% patch coverage, and new lines in large existing files get
reflowed by black and counted against it, so logic belongs in the new module. `HUIT_API_KEY`
must never reach a log line or an exception message.

## Goals / Non-Goals

**Goals:**

- Any Bedrock model HUIT serves can run archi's agent loop, including the forced first search
  and more than one search round, selected by config alone.
- A request the proxy would reject for its shape is never sent: the four history rules above
  hold for every request the provider builds.
- Every reply carries the token counts Bedrock reported.
- The existing `huit_bedrock` provider and the judge traffic on it are unchanged.

**Non-Goals:**

- Streaming (`/converse-stream`). LangChain falls back to one whole reply when a model has no
  streaming method, so the chat page still works; it shows the answer when complete.
- Images, documents, guardrails, prompt caching controls, and structured-output helpers.
- Persisting answering-model usage into the benchmark result file (separate change, needed
  before the pilots).
- Moving the RAGAS judge to Converse.
- A live catalog lookup. Models are named by config.

## Decisions

### 1. A new provider type, not a mode on `huit_bedrock`

`ProviderType.HUIT_BEDROCK_CONVERSE = "huit_bedrock_converse"`, class
`HuitBedrockConverseProvider`, chat model `HuitBedrockConverseChat`, all in
`src/archi/providers/huit_bedrock_converse_provider.py`.

*Why not a flag on the existing provider:* `huit_bedrock` is the RAGAS judge's route and its
unbound requests are pinned byte-for-byte by `test_huit_bedrock_tool_calling.py`. A flag puts
a branch inside that pinned path, and every benchmark artifact that names `huit_bedrock`
would then be ambiguous about which API answered. A separate name keeps old artifacts
truthful and makes a trial arm's route readable from its config.

*Why not replace the old provider:* inline RAGAS runs and QA evaluator profiles name
`huit_bedrock` and their recorded judge identity includes the provider; moving them to a
different API is a judge change, which is its own decision and not needed here.

The cost is a few small wiring edits outside the new module (Decision 9).

### 2. Raw `requests`, no AWS SDK

HUIT's proxy authenticates with an API key header, not AWS request signing, and the key is
the only credential this project may use for Bedrock. `langchain-aws`'s `ChatBedrockConverse`
is built on `boto3` and expects AWS credentials; pointing it at the proxy would mean
disabling signing through undocumented hooks and adding two dependencies. The translation
itself is about 300 lines and is the part worth owning and testing.

### 3. History is rebuilt by one pure function

`build_converse_messages(messages) -> (system_blocks, converse_messages)` is a pure function
with no I/O, tested directly. Rules, in order:

1. `SystemMessage` text is collected into `system` (one text block each, empty ones dropped).
2. `HumanMessage` → user turn with a text block.
3. `AIMessage` → assistant turn: the stored raw blocks if present and still consistent
   (Decision 4), otherwise a text block when the content is non-blank followed by one
   `toolUse` block per tool call.
4. `ToolMessage` → a `toolResult` block. **Consecutive `ToolMessage`s merge into one user
   turn**, which satisfies the one-turn rule for parallel tool calls.
5. A `ToolMessage` whose tool call is not in the turn before it, and a tool call with no
   `ToolMessage` after it, are rendered as text in their own turns (same wording as the
   flatten path in Decision 5). archi's last-resort history crop (`base_react.py`, keep the
   last four messages, then drop from the front) can cut a call from its result, and Converse
   rejects an unpaired block.
6. Blank text is never emitted. An assistant turn that would have no blocks at all is dropped.
   A `toolResult` whose text is blank carries the placeholder `"(no content)"`, so no model
   sees an empty block.
7. If the first turn is not a user turn, a user turn with the text `"(conversation
   continues)"` is put in front. archi's history compression produces an assistant-first
   history (`_compress_history` prepends a summary `AIMessage`), and Nova rejects that.

Message content that is a list of parts (LangChain allows it) is flattened to its text parts.

*Alternative considered:* fix only the forced-search case in the agent. Rejected: the rules
are properties of the API, so any caller would hit them; the provider is the one place that
can guarantee them.

### 4. Reasoning blocks: keep verbatim, replay verbatim, never show

Claude 5.5 thinks by default and returns `reasoningContent` blocks carrying a signature.
Anthropic's rule is that those blocks go back unchanged on the next request of the same
conversation; a modified or missing block can fail the request.

- On a reply, the full raw content list is stored at
  `AIMessage.additional_kwargs["converse_content"]`. Text blocks are joined into `content`;
  `toolUse` blocks become `tool_calls`; reasoning text goes nowhere else.
- On the next request, an `AIMessage` with stored raw blocks is sent as those exact blocks
  **if** they hold a reasoning block (a reply without one is simply rebuilt), the `toolUse`
  ids in them equal the ids in the message's `tool_calls` and the stored text equals
  `content`. A blank text block the model returned is left out of the replay. If anything edited the message in between (context editing replaces
  old tool results, not assistant turns, but the check is cheap), the provider falls back to
  rebuilding from `content` and `tool_calls`, without the reasoning blocks.
- Stored blocks from another model are not replayed: the stash records the model id, and a
  mismatch takes the rebuild path.

archi's context bound rewrites older tool results in the middle of a loop
(`context_editing`, `keep: 1` in the trial configs), which edits the conversation the
reasoning was produced in. The 2026-12-15 probe shows HUIT's Bedrock accepts the replay after
such an edit, and also accepts the turn with reasoning removed, on both Claude models. So
replay is the default and the rebuild is a working fallback. Anthropic documents that this
check may be enforced per account, so a rejection here is a run-time signal to act on, not
something to design around today: the provider's error for it carries Bedrock's message
unchanged. The direct probe is the evidence for the edited-history case. The smoke script
(Decision 10) shows replay across real agent rounds, but its short run does not reach the
context bound, so it does not repeat the edit.

Two smaller pieces follow from the trial plan. Nova writes reasoning into its answer text
as `<thinking>…</thinking>`; that span is removed from `content` for the same reason
(the raw blocks keep it). And `additional_model_request_fields` in `extra_kwargs` is passed
through as Converse's `additionalModelRequestFields`, which is where a vendor-specific
switch such as "reasoning off" goes for a model that has one. Claude 5.5 has none.

*Alternative considered:* put reasoning into `content` as typed parts. Rejected: every
consumer of `content` in archi (the chat page, the benchmark answer, the judge bundle)
treats it as the answer, so reasoning would leak into scored answers.

### 5. A request with tool history always carries tools

When tools are bound they go in `toolConfig`. When none are bound but the history contains
tool blocks, Converse rejects the request, so the provider **flattens** those blocks to text
before sending: a `toolUse` becomes `[called <name> with <json args>]` and a `toolResult`
becomes its text. This keeps one-off calls (summaries, wrap-up answers) working on any
history without inventing a tool list.

`tool_choice` maps `"auto"` → `{"auto": {}}`, `"any"` → `{"any": {}}`, a tool name →
`{"tool": {"name": ...}}`; `None` omits it. Tool schemas go through
`convert_to_openai_tool`, the same normaliser `huit_bedrock` uses, then
`parameters` → `inputSchema.json`.

### 6. Sampling parameters are opt-in

`temperature`, `top_p` and `stop` are sent only when set in the provider's `extra_kwargs` or
on the call. The model field defaults to `None`, not `0.0`. `max_tokens` defaults to 4096 and
is always sent, because a missing limit lets the model's own default (small on some models)
truncate answers, and a reasoning model spends part of the limit on reasoning.

Consequence for the trial: the Claude arms run at the model default sampling while the Qwen
reference ran at 0.3. That is a property of the models, recorded in the trial plan.

### 7. Usage goes on every message, raw and normalised

```
usage_metadata   = {"input_tokens", "output_tokens", "total_tokens",
                    "input_token_details": {"cache_read", "cache_creation"}}   # details only when reported
response_metadata = {"model_name": <modelId>, "stop_reason": <stopReason>,
                     "usage": <Bedrock's usage object, unmodified>,
                     "metrics": <Bedrock's metrics object, if any>}
```

`usage_metadata` is what `base_react._extract_usage_from_message`, `llm_usage.message_usage`
and the tracing layer already read. The raw block is kept because cache reads and writes are
priced differently from plain input and the trial computes actual cost.

A reply with no usage object leaves `usage_metadata` unset rather than writing zeros, so
`UsageRecorder` counts it as unreported instead of as free.

### 8. Errors

- **Missing key:** `ValueError` before any request, naming `HUIT_API_KEY`.
- **Over-long prompt:** HTTP 400 whose message matches Bedrock's too-long wording raises
  `HuitBedrockContextOverflowError`. The agent's check matches the substring
  `ContextOverflow` in the exception type name (`base_react.py:2146-2160`), so the existing
  graceful-degrade path runs with no agent edit. The exact wording per model is pinned from a
  live probe in the tasks, not from memory; the matcher is a short list of lowercase
  substrings in one constant.
- **Throttling and transient failures:** HTTP 429, 500, 502, 503, 504, a dropped
  connection and a timeout are retried with exponential backoff, at most `max_retries`
  (default 4) extra attempts. A golden-set run
  makes several hundred calls; one throttle must not cost a question.
- **Everything else:** `RuntimeError` with the status and the first 500 characters of the
  body, the same shape `huit_bedrock` raises. The key is never interpolated.
- **`stopReason: max_tokens` with an incomplete tool request:** returned as-is with the stop
  reason in `response_metadata`; the agent sees a turn with no tool call and ends, which is
  the existing behaviour for a truncated reply.

### 9. Wiring for the new name

| Place | Edit | Why |
|---|---|---|
| `providers/base.py` | add the enum member | name resolves |
| `providers/__init__.py` | register the class; `HUIT_API_KEY` in the key-default map | key loads from env for a custom config |
| `cli/managers/secrets_manager.py:142` | match either HUIT provider name | otherwise the benchmark container gets no `HUIT_API_KEY` secret |

Corrected during implementation: an earlier draft also edited the `match` at
`bin/service_benchmark.py:265`. That function is `ragas_judge_effective_identity`; it
records the **judge's** identity from `evaluator_provider`, not the answering model's, and
using Converse as a judge is a non-goal. The answering provider and model are already
recorded in the artifact's `running_configuration`. `get_provider_by_name` also resolves
the new name without a name-map entry, because it falls back to the enum value.

The secrets edit is one expression; its test lives with the existing secrets-scan tests. No template change: `services.chat_app.providers.<name>` already passes any
provider block through to `_build_provider_config`, which is how `extra_kwargs`
(`temperature`, `max_tokens`, `request_timeout`, `max_retries`) reach the provider.

Model list: `DEFAULT_HUIT_BEDROCK_CONVERSE_MODELS` names the six pilot ids with
`supports_tools=True`, `supports_streaming=False`. Context windows are the ones the proxy
itself reported or accepted in the 2026-12-15 overflow probe (stronger evidence than a
model card); Sonnet 5.5 was not probed and takes Anthropic's published window. A config's `models` list overrides the
defaults, and `context_editing.context_windows` remains the operator's way to declare a
window for any id.

### 10. A live smoke script is part of the change

`scripts/benchmarking/converse_agent_smoke.py --model <id> [--model ...]` builds the real
`fasrc-docs` agent with `default_provider="huit_bedrock_converse"`, asks one fixed question
against whatever retrieval stack is configured, and prints per model: rounds, tool calls,
stop reasons, reply block kinds, token counts, and pass/fail. The forced first search alone
proves little, because the model can answer on its first call and no model-written turn is
ever sent back (asking the model in the question to search again did not reliably change
that). So each model runs twice. The `forced` pass keeps the forced search on and needs a
non-empty answer with no failed request: it proves archi's own forced turn is accepted. The
`own-search` pass turns the forced search off and also needs a tool call issued by the
model, a further model call after that tool's result, and, for a model that returned
reasoning, a `reasoningContent` block present in a later request. It is not a unit test and is not run by the gate. It exists because
the 2026-12-11 tool test replayed the model's own raw reply, while the provider rebuilds
history from LangChain messages; only the real loop exercises that.

## Risks / Trade-offs

- **A model applies a history rule the six pilots did not show** → the builder already
  enforces the strictest rule seen for each case (non-empty, merged, user-first, tools
  present); the smoke script is the check for any model added later.
- **Reasoning replay is dropped by the fallback path and Claude rejects the request** → the
  fallback only triggers when a message was edited; the smoke script runs both Claude models
  for two rounds. If a rejection appears, the task list says to stop and revise Decision 4
  rather than strip reasoning silently.
- **Too-long wording differs by model and the matcher misses one** → the miss is loud (a
  plain `RuntimeError`, question marked failed), not silent; the context bound in the
  benchmark config keeps prompts under the window in normal operation.
- **Retries hide sustained throttling and stretch a run** → retries are capped and each one
  logs a warning with the attempt number; the cap is configurable.
- **`temperature` silently differs across arms** → sampling is whatever the arm's config
  sets and nothing else, so the config is the record; the trial plan states the difference.
- **No streaming makes the chat page feel slower on these models** → accepted for the trial;
  `/converse-stream` is a follow-up if one of these models is adopted for dev chat.
- **Two HUIT providers confuse operators** → the docs state the rule in one line: `huit_bedrock`
  is the Claude-only judge route, `huit_bedrock_converse` is the agent route for any model.

## Migration Plan

Nothing migrates. The provider is inert until a config names it. Rollback is removing the
name from the config; the code can stay.

Order of use after merge: run the smoke script on the six pilot ids → land the benchmark
usage-persistence change → 30-question pilots.

## Open Questions

- **Exact too-long error text per model.** Resolved by a task (one oversized request to the
  cheapest model of each vendor), before the matcher is written.
- **Whether Nemotron or Mistral ever return `reasoningContent`.** Not seen in the probe at
  20 output tokens. The verbatim-replay path handles it if they do; the smoke script reports
  block kinds so it will be visible.
- **Context windows for the six ids.** Filled from AWS model cards in a task; not blocking,
  because benchmark configs declare windows explicitly.
