# huit-bedrock-converse-provider Specification

## Purpose
TBD - created by archiving change add-huit-bedrock-converse-provider. Update Purpose after archive.
## Requirements
### Requirement: Provider is selectable by name and keyed by HUIT_API_KEY
The system SHALL register a provider type `huit_bedrock_converse` whose chat model posts to
`{base_url}/model/{model_id}/converse` with the header `x-api-key` set from `HUIT_API_KEY`.
The base URL SHALL default to `https://go.apis.huit.harvard.edu/ais-bedrock-llm/v2` and be
overridable by provider config. The existing `huit_bedrock` provider SHALL be unchanged.

#### Scenario: Resolved by name
- **WHEN** `get_provider("huit_bedrock_converse")` is called with `HUIT_API_KEY` set
- **THEN** it returns a configured provider whose `get_chat_model("<id>")` returns a chat model bound to that model id

#### Scenario: Request goes to the converse path
- **WHEN** the chat model for `nvidia.nemotron-nano-3-30b` is invoked
- **THEN** one POST is sent to `.../v2/model/nvidia.nemotron-nano-3-30b/converse` with the `x-api-key` header and a JSON body containing `messages`

#### Scenario: Custom config still loads the key from the environment
- **WHEN** the provider is built from a config block that sets `base_url` but no `api_key_env`
- **THEN** the key is read from `HUIT_API_KEY`

#### Scenario: Missing key fails before any request
- **WHEN** the chat model is invoked with no key
- **THEN** it raises an error naming `HUIT_API_KEY` and sends no HTTP request

#### Scenario: Existing provider is untouched
- **WHEN** the `huit_bedrock` chat model is invoked without tools after this change
- **THEN** its request URL and body are identical to those before this change

### Requirement: Conversation is translated to Converse turns
The system SHALL translate LangChain messages into a Converse request: system messages into
the top-level `system` list, human messages into `user` turns, assistant messages into
`assistant` turns, and tool messages into `toolResult` blocks inside `user` turns.

#### Scenario: System text is separated
- **WHEN** the input is a system message followed by a human message
- **THEN** the body has `system: [{"text": <system text>}]` and `messages` holds one `user` turn with one text block

#### Scenario: No system message
- **WHEN** the input has no system message
- **THEN** the body has no `system` key

#### Scenario: List-form content is flattened to text
- **WHEN** a human message's content is a list of text parts
- **THEN** the user turn carries their text joined, as a single text block

### Requirement: Bound tools are sent and tool requests are returned as tool calls
The system SHALL send bound tools as `toolConfig.tools[].toolSpec` with `name`,
`description` and `inputSchema.json`, and SHALL return every `toolUse` block in a reply as an
entry in `AIMessage.tool_calls` with the block's name, input and `toolUseId`.

#### Scenario: Tool schema shape
- **WHEN** a tool with a `query: string` parameter is bound and the model is invoked
- **THEN** the body's `toolConfig.tools[0].toolSpec` has the tool's name and description, and its parameter schema under `inputSchema.json`

#### Scenario: Tool choice mapping
- **WHEN** tools are bound with `tool_choice` of `"auto"`, `"any"`, a tool name, or `None`
- **THEN** the body's `toolConfig.toolChoice` is `{"auto": {}}`, `{"any": {}}`, `{"tool": {"name": <name>}}`, or absent, respectively

#### Scenario: Tool request becomes a tool call
- **WHEN** the reply's content holds a `toolUse` block with `toolUseId: "t1"`, `name: "search_vectorstore_hybrid"`, `input: {"query": "gpu"}`
- **THEN** the returned message has one tool call with that id, name and args

#### Scenario: Text beside a tool request is kept
- **WHEN** the reply holds a text block and a `toolUse` block
- **THEN** the returned message's content is the text and its `tool_calls` has one entry

#### Scenario: No tools bound
- **WHEN** the model is invoked with no tools bound on a history with no tool blocks
- **THEN** the body has no `toolConfig` key

### Requirement: Multi-round tool history is sent in a form every model accepts
The system SHALL send an assistant message's tool calls back as `toolUse` blocks and each tool
message as a `toolResult` block with the matching `toolUseId`, and SHALL enforce these rules
on every request it builds: no text block is empty; all results answering one assistant turn
are in a single `user` turn; the first turn is a `user` turn.

#### Scenario: Second round carries the first round's request and result
- **WHEN** the input is human, assistant with one tool call `t1`, tool message for `t1`
- **THEN** `messages` is a user text turn, an assistant turn with a `toolUse` block `t1`, and a user turn with a `toolResult` block whose `toolUseId` is `t1`

#### Scenario: Forced first search with empty assistant text
- **WHEN** the assistant message has content `""` and one tool call
- **THEN** its assistant turn holds only the `toolUse` block and no text block

#### Scenario: Parallel tool calls
- **WHEN** an assistant message has tool calls `a1` and `a2` followed by two tool messages
- **THEN** both `toolResult` blocks are in one `user` turn, in call order

#### Scenario: Blank tool result
- **WHEN** a tool message's content is empty
- **THEN** its `toolResult` carries a non-empty placeholder text

#### Scenario: History that starts with an assistant turn
- **WHEN** the first non-system message is an assistant message
- **THEN** a `user` turn with fixed placeholder text precedes it in `messages`

#### Scenario: Assistant message with nothing to send
- **WHEN** an assistant message has blank content and no tool calls
- **THEN** no turn is emitted for it

#### Scenario: Tool result whose request was cropped away
- **WHEN** the history holds a tool message whose tool call id is not in the assistant turn before it
- **THEN** it is sent as a text block in a `user` turn, not as a `toolResult` block

#### Scenario: Tool request whose result was cropped away
- **WHEN** an assistant message has a tool call with no tool message following it
- **THEN** that call is sent as text in the assistant turn, not as a `toolUse` block

#### Scenario: Three rounds
- **WHEN** a faked transport returns a tool request, then a second tool request, then a text answer, and the caller appends a tool message after each request
- **THEN** three requests are sent, each one's `messages` extends the previous one's, and the final message's content is the text answer

### Requirement: Tool history without bound tools is still sendable
The system SHALL NOT send a request that contains `toolUse` or `toolResult` blocks without a
`toolConfig`. When no tools are bound and the history contains tool calls or tool messages,
the system SHALL render those as plain text in their turns.

#### Scenario: Summary call over a tool history
- **WHEN** the model is invoked with no tools bound on a history holding an assistant tool call and its tool message
- **THEN** the body has no `toolConfig`, contains no `toolUse` or `toolResult` block, and the tool name, arguments and result text appear as text blocks

### Requirement: Reasoning blocks are preserved for replay and kept out of the answer
The system SHALL store a reply's raw content blocks on the returned message, SHALL exclude
`reasoningContent` from the message's `content`, and SHALL send the stored blocks back
unchanged when that message is included in a later request to the same model and has not been
modified.

#### Scenario: Reasoning is not shown
- **WHEN** the reply holds a `reasoningContent` block and a text block
- **THEN** the returned message's content equals the text block alone

#### Scenario: Inline thinking text is removed from the answer
- **WHEN** a reply's text holds a `<thinking>…</thinking>` span followed by the answer
- **THEN** the returned message's content is the answer without the span, and the stored raw blocks still hold the original text

#### Scenario: Reasoning is replayed verbatim
- **WHEN** a reply holding a `reasoningContent` block and a `toolUse` block is returned, and the caller sends that message back followed by a tool message
- **THEN** the assistant turn in the next request equals the reply's content blocks exactly, including the reasoning block

#### Scenario: Replay survives an edit to an earlier tool result
- **WHEN** an earlier tool message's content is replaced before a returned message is sent back unmodified
- **THEN** the returned message's assistant turn still equals its stored content blocks exactly

#### Scenario: Blank text in a stored reply is not sent back
- **WHEN** a reply holds a reasoning block, an empty text block and a `toolUse` block, and that message is sent back unmodified
- **THEN** its assistant turn holds the reasoning block and the `toolUse` block, and no text block

#### Scenario: Reply without reasoning is rebuilt
- **WHEN** a returned message whose stored blocks hold no reasoning block is sent back
- **THEN** its assistant turn is rebuilt from the message's content and tool calls

#### Scenario: Edited message falls back to a rebuild
- **WHEN** a returned message's tool calls or content were changed before it is sent back
- **THEN** the assistant turn is rebuilt from the message's content and tool calls, without reasoning blocks

#### Scenario: Blocks from another model are not replayed
- **WHEN** a message carrying stored blocks from model A is sent to model B
- **THEN** the assistant turn is rebuilt from the message's content and tool calls

### Requirement: Sampling parameters are sent only when configured
The system SHALL include `temperature`, `topP` and `stopSequences` in `inferenceConfig` only
when a value was configured or passed, and SHALL always include `maxTokens`.

#### Scenario: Default request
- **WHEN** the chat model is built with no sampling settings and invoked
- **THEN** `inferenceConfig` holds `maxTokens` and no `temperature` key

#### Scenario: Configured temperature
- **WHEN** the provider's `extra_kwargs` set `temperature: 0.3`
- **THEN** `inferenceConfig.temperature` is `0.3`

#### Scenario: Model-specific request fields
- **WHEN** the provider's `extra_kwargs` set `additional_model_request_fields`
- **THEN** the body carries them unchanged as `additionalModelRequestFields`, and the key is absent when none are set

#### Scenario: Timeout alias
- **WHEN** `get_chat_model` receives `timeout=300` and no `request_timeout`
- **THEN** the chat model's request timeout is 300 seconds

### Requirement: Every reply reports Bedrock's token counts
The system SHALL set `usage_metadata` on the returned message from the reply's `usage`
object, including cache read and cache write counts when present, and SHALL put the
unmodified `usage` object, the model id and the stop reason in `response_metadata`.

#### Scenario: Plain usage
- **WHEN** the reply's usage is `inputTokens: 443, outputTokens: 58, totalTokens: 501`
- **THEN** `usage_metadata` is `input_tokens: 443, output_tokens: 58, total_tokens: 501` and `response_metadata.usage` equals the reply's usage object

#### Scenario: Cache counts
- **WHEN** the reply's usage includes `cacheReadInputTokens: 300` and `cacheWriteInputTokens: 50`
- **THEN** `usage_metadata.input_token_details` is `cache_read: 300, cache_creation: 50`

#### Scenario: Usage missing
- **WHEN** the reply has no `usage` object
- **THEN** `usage_metadata` is unset, so a usage recorder counts the call as unreported

#### Scenario: Recorded by the usage recorder
- **WHEN** the chat model is invoked with a `UsageRecorder` callback on a reply with usage
- **THEN** the recorder's snapshot shows one call with that reply's input and output counts under the reply's model id

### Requirement: Failures are raised in forms the agent already handles
The system SHALL raise an exception whose type name contains `ContextOverflow` when the
proxy rejects a request because the input exceeds the model's context window, SHALL retry
throttled and transient responses a bounded number of times, and SHALL raise an error
carrying the HTTP status and a truncated body for any other failure. No error message SHALL
contain the API key.

#### Scenario: Over-long prompt
- **WHEN** the proxy returns HTTP 400 with Bedrock's too-long message
- **THEN** the raised exception makes `BaseReactAgent._is_context_overflow_error` return true

#### Scenario: Throttle then success
- **WHEN** the proxy returns HTTP 429 once and then HTTP 200
- **THEN** two requests are sent and the reply is returned

#### Scenario: Throttling persists
- **WHEN** the proxy returns HTTP 429 on every attempt with `max_retries: 2`
- **THEN** three requests are sent and an error naming status 429 is raised

#### Scenario: Dropped connection then success
- **WHEN** the first attempt raises a connection error or a timeout and the second returns HTTP 200
- **THEN** two requests are sent and the reply is returned

#### Scenario: Other client error is not retried
- **WHEN** the proxy returns HTTP 400 with a message that is not a too-long message
- **THEN** one request is sent and the error carries the status and at most 500 characters of the body

#### Scenario: Key never appears in an error
- **WHEN** any request fails
- **THEN** the exception text does not contain the key value

### Requirement: Deployment and benchmark wiring recognise the provider
The system SHALL require the `HUIT_API_KEY` secret when a benchmark config names
`huit_bedrock_converse` as its answering provider, and SHALL list the trial's pilot models
with a context window each.

#### Scenario: Secret is required
- **WHEN** a benchmark config sets `services.benchmarking.provider: huit_bedrock_converse`
- **THEN** the required model secrets include `HUIT_API_KEY`

#### Scenario: Pilot models are listed as tool-capable
- **WHEN** `list_models()` is called on the default provider
- **THEN** each of the six pilot model ids is present with `supports_tools` true, `supports_streaming` false and a positive context window

