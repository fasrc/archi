Every numbered section is one test-first turn and ends green and committed: write the
failing test, watch it fail for the right reason, write the least code that passes, run
`bash scripts/gate.sh`, commit (short lowercase message, no trailers). Never `--no-verify`.

Standing rules:

- Interpreter: `PATH=/home/a2rchi/miniforge3/envs/archi/bin:$PATH`. Focused run:
  `python -m pytest tests/unit/test_huit_bedrock_converse_provider.py -q`.
- Unit tests fake the transport by patching `requests.post` in the new module. No live calls
  in the suite.
- All logic goes in `src/archi/providers/huit_bedrock_converse_provider.py`. The four edits
  to existing files (section 9) are one-line wiring; if one seems to need more, stop and
  revise the design.
- `src/archi/providers/huit_bedrock_provider.py` is not edited. `test_huit_bedrock_tool_calling.py`
  must stay green after every section.
- Never print, log or interpolate `HUIT_API_KEY`.
- Pilot model ids: `us.anthropic.claude-haiku-5-5`, `us.anthropic.claude-sonnet-5-5`,
  `nvidia.nemotron-super-3-120b`, `nvidia.nemotron-nano-3-30b`,
  `mistral.mistral-large-3-675b-instruct`, `us.amazon.nova-2-lite-v1:0`.

## 1. Skeleton: provider resolves and posts to /converse

- [x] 1.1 Test: `get_provider("huit_bedrock_converse")` with `HUIT_API_KEY` set returns a configured provider; `get_chat_model("nvidia.nemotron-nano-3-30b").invoke("hi")` against a faked 200 reply sends one POST to `.../v2/model/nvidia.nemotron-nano-3-30b/converse` with the `x-api-key` header, and returns the reply's text. Watch it fail on the unknown provider type.
- [x] 1.2 Add `ProviderType.HUIT_BEDROCK_CONVERSE`, the new module with `HuitBedrockConverseChat` (`_generate` only) and `HuitBedrockConverseProvider`, the registry line, and the `HUIT_API_KEY` entry in `_DEFAULT_API_KEY_ENV_BY_PROVIDER`.
- [x] 1.3 Tests: missing key raises naming `HUIT_API_KEY` and sends nothing; a custom config with only `base_url` still loads the key from the environment; `base_url` override is used in the URL.
- [x] 1.4 Gate, commit.

## 2. Plain conversation translation

- [x] 2.1 Tests for `build_converse_messages`: system text goes to `system`; no system message means no `system` key; human → user text turn; assistant text → assistant text turn; list-form content flattens to joined text.
- [x] 2.2 Implement `build_converse_messages` as a pure function and use it in `_generate`.
- [x] 2.3 Gate, commit.

## 3. Tools out, tool calls in

- [x] 3.1 Tests: a bound dict-schema tool and a bound Pydantic tool both arrive as `toolConfig.tools[].toolSpec` with `inputSchema.json`; `tool_choice` maps `"auto"`, `"any"`, a name and `None` as the spec says; unknown `bind_tools` keywords are tolerated; no tools bound means no `toolConfig`.
- [x] 3.2 Tests: a reply's `toolUse` block becomes one `tool_calls` entry (id, name, args); text beside it is kept as content.
- [x] 3.3 Implement `bind_tools`, the tool conversion (via `convert_to_openai_tool`), and the reply parser.
- [x] 3.4 Gate, commit.

## 4. Multi-round history rules

- [x] 4.1 Tests, one per spec scenario: second round carries `toolUse` + matching `toolResult`; empty assistant text emits no text block; two tool messages after a two-call assistant turn merge into one user turn in call order; blank tool result gets placeholder text; assistant-first history gets a leading user turn; an assistant message with nothing to send emits no turn; a tool message with no matching call and a tool call with no result are each rendered as text.
- [x] 4.2 Test: three-round loop against a faked transport (tool request, tool request, answer); assert three requests, each extending the last, final content is the answer.
- [x] 4.3 Implement the rules in `build_converse_messages`.
- [x] 4.4 Gate, commit.

## 5. Tool history with no tools bound

- [x] 5.1 Test: invoke with no tools on a history holding a tool call and its tool message; assert no `toolConfig`, no `toolUse`/`toolResult` blocks, and the tool name, args and result present as text.
- [x] 5.2 Implement the flatten path (a `flatten_tools` flag on the builder, set when no tools are bound).
- [x] 5.3 Gate, commit.

## 6. Reasoning blocks

- [x] 6.1 Tests: reply with `reasoningContent` + text → content is the text only, raw blocks stored under `additional_kwargs["converse_content"]` with the model id; sending that message back unchanged replays the exact blocks; changing its tool calls or content triggers the rebuild path with no reasoning block; stored blocks from another model id are not replayed; replacing an earlier tool message's content does not disturb the replay.
- [x] 6.2 Implement the stash on reply and the consistency check on replay.
- [x] 6.3 Gate, commit.

## 7. Sampling, limits, timeout

- [x] 7.1 Tests: default request has `inferenceConfig.maxTokens` and no `temperature`; `extra_kwargs: {temperature: 0.3}` sends 0.3; `stop` becomes `stopSequences`; `timeout` is honoured as an alias for `request_timeout`, and an explicit `request_timeout` wins; a fractional timeout is accepted.
- [x] 7.2 Implement the optional fields and the `get_chat_model` keyword handling (`max_tokens`, `temperature`, `top_p`, `request_timeout`, `max_retries`).
- [x] 7.3 Gate, commit.

## 8. Usage and errors

- [x] 8.1 Tests: plain usage maps to `usage_metadata`; cache counts map to `input_token_details`; missing usage leaves `usage_metadata` unset; `response_metadata` holds the raw usage, `model_name` and `stop_reason`; a `UsageRecorder` callback records one call with the right counts under the model id.
- [x] 8.2 Live probe, not a test: send one request that exceeds the window to the cheapest model of each vendor (`us.anthropic.claude-haiku-5-5`, `nvidia.nemotron-nano-3-30b`, `mistral.mistral-large-3-675b-instruct`, `us.amazon.nova-2-lite-v1:0`), record status and message text in `bench-runs/hosted-model-screen-2026-12/overflow_probe.json` on the lab share, and paste the four messages into a comment above the matcher constant. If a model's window makes the probe cost more than about a dollar, skip that model and say so in the comment.
- [x] 8.3 Tests: each recorded too-long message raises `HuitBedrockContextOverflowError` and `BaseReactAgent._is_context_overflow_error` returns true for it; 429 then 200 sends two requests and returns the reply; persistent 429 with `max_retries: 2` sends three and raises naming 429; a non-overflow 400 sends one request and the error carries the status and at most 500 body characters; no exception text contains the key. Patch `time.sleep` so the suite stays fast.
- [x] 8.4 Implement usage mapping, the overflow matcher, the retry loop with capped exponential backoff, and the error shapes.
- [x] 8.5 Gate, commit.

## 9. Wiring outside the module

- [x] 9.1 Test (with the existing secrets-manager tests, or a new small module if none cover this scan): a config with `services.benchmarking.provider: huit_bedrock_converse` adds `HUIT_API_KEY` to the required model secrets. Edit the match at `src/cli/managers/secrets_manager.py:142`.
- [x] 9.2 Dropped, with the design corrected: `src/bin/service_benchmark.py:265` is the judge's identity (`ragas_judge_effective_identity`), not the answering model's, so no edit belongs there.
- [x] 9.3 Test: `get_provider_by_name("huit_bedrock_converse")` resolves. It does so through the enum fallback, so no name-map entry was added.
- [x] 9.4 Fill `DEFAULT_HUIT_BEDROCK_CONVERSE_MODELS` with the six pilot ids (`supports_tools=True`, `supports_streaming=False`); take each context window from what the proxy reported or accepted in the overflow probe and cite it in a comment (Sonnet 5.5, not probed, takes Anthropic's published window). Test: all six are listed and tool-capable.
- [x] 9.5 Checked `black --check` and `isort --check` on the edited existing files before editing: all were already clean, so in-place edits are safe.
- [x] 9.6 Gate, commit.

## 10. Docs

- [x] 10.1 `docs/docs/models_providers.md`: add the provider, its config block (`base_url`, `models`, `extra_kwargs`), the one-line rule for which HUIT provider to use, that sampling is opt-in and Claude 5.5 rejects `temperature`, and that it does not stream.
- [x] 10.2 `docs/docs/benchmarking.md`: how to name it as a benchmark's answering provider, and that `HUIT_API_KEY` is then required.
- [x] 10.3 Gate, commit.

## 11. Live smoke test through the real agent loop

- [x] 11.1 Write `scripts/benchmarking/converse_agent_smoke.py`: builds the `fasrc-docs` agent with `default_provider="huit_bedrock_converse"` and the given `--model` ids, with the trial's context bound (`keep: 1`) on, and asks one fixed question in two passes per model. `forced`: archi's forced first search on; passes on a non-empty answer with no failed request. `own-search`: forced search off; passes when the model also issued a tool call, was called again after its result, and (if it returned reasoning) a `reasoningContent` block was present in a later request body. Prints rounds, tool calls, reply block kinds, stop reasons and tokens; exits non-zero if any pass fails. The two-pass form replaced the single pass in the first draft: with the forced search on, most models answer on their first call, so no model-written turn is ever sent back. The verdict logic is unit-tested in `tests/unit/test_converse_agent_smoke_script.py`.
- [x] 11.2 Ran it for the six pilot ids against the frozen reference stack (postgres 5434) on 2026-12-15. Output saved on the lab share under `bench-runs/hosted-model-screen-2026-12/`: `converse_agent_smoke-2026-12-15.json` and `converse_agent_smoke-2026-12-15-nemotron-nudged.json`.
- [x] 11.3 No history-shape or reasoning-replay rejection on any model; no HTTP 400 in 16 passes. Claude Haiku 5.5 and Sonnet 5.5 replayed reasoning across three model calls. Both Nemotron models failed `own-search` with the default question because they answered from memory without calling the tool at all (one model call, no tool call): a model behaviour under the `fasrc-docs` prompt, not a provider defect. With the question telling them to search first, both passed (Super made three tool calls over four model calls). Trial runs keep the forced first search on, so they are not affected.
- [x] 11.4 Record the six results in the PR description and in the trial plan doc's test-plan item for the Converse provider.

## 12. Finish

- [x] 12.1 `openspec validate add-huit-bedrock-converse-provider --strict` passes.
- [x] 12.2 Full gate green on the branch tip; confirm `tests/unit/test_huit_bedrock_tool_calling.py` unchanged and passing.
- [x] 12.3 Ask before pushing; then `gh pr create --repo fasrc/archi --base dev`, print the PR URL, and post `@codex review`.
- [x] 12.4 File the follow-up issue: persist per-question answering-model usage in the benchmark result file (needed by the Bedrock and OpenRouter arms before the pilots).
