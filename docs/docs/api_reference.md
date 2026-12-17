# API Reference

REST API endpoints for the Archi chat application. All endpoints are prefixed with `/api/`.

> **Note:** For the CLI reference, see [CLI Reference](cli_reference.md). For the configuration YAML schema, see [Configuration Reference](configuration.md).

## How to Read This Page

- Base URL is your running chat service (for example `http://localhost:7861`).
- Most `/api/*` endpoints require an authenticated session.
- Endpoints marked **Admin only** require an admin user.
- Authentication routes (`/login`, `/logout`, `/auth/user`) are not under `/api/`.
- **Lists of events, error statuses and failure modes describe categories and the cases you
  will meet — they are not closed enumerations.** The chat handler has behaviour that varies
  by pipeline and by provider, so this page documents the *mechanism* that decides an outcome
  and gives examples. Build clients that tolerate an event type or status they have not seen
  before, and prefer reading what the response reports over inferring it from the request.

---

## Chat

### `POST /api/get_chat_response`

Send a message and receive a complete response.

**Request body** (JSON). Both chat endpoints accept the same payload, but they do not
honour all of it — the last four fields are read only by the streaming endpoint. See
[Fields the non-streaming endpoint ignores](#fields-the-non-streaming-endpoint-ignores).

| Field | Type | Required | Description |
|-------|------|----------|-------------|
| `last_message` | list of `[sender, message]` pairs | yes | The user's turn. A list **containing** the pair, not the pair itself — see below. Only the first pair is read. A malformed value is rejected with **HTTP 400**. |
| `client_id` | string | yes | Identifies the calling client; the request is rejected without it. |
| `client_sent_msg_ts` | int (ms since epoch) | no | The time you send the request (milliseconds since epoch); used for latency accounting and as the start of the deadline window when `client_timeout` is also supplied. Generate this value at send time — a stale timestamp paired with a live `client_timeout` looks like an already-expired deadline. Omitting it costs you only the client→server half of the latency profile: the request is still timed and still recorded, but the `timing.client_sent_msg_ts` column stores `1970-01-01T00:00:00Z` as a sentinel meaning *"the client declared no send time"* ([`app.py:4770`][sentinel]). Exclude that value when computing client→server latency; every other milestone on the row is a real measurement. Send it as a JSON number of milliseconds naming a date the server can represent — years 1 through 9999; a date outside that window is rejected with **400** before the pipeline runs, rather than failing later at persistence. What happens to everything else is decided mechanically, not by type, and in this order. A JSON boolean is refused first: `true` and `false` both get a **400**, so `false` is *not* a way to omit the field. Of what survives that, any **falsey** value — `null`, `0`, `""`, `[]`, `{}` — is treated exactly like omitting the field, and any other value that cannot be divided by 1000 or that divides to a non-finite result — a non-empty string such as a *quoted* `"1700000000000"`, a non-empty array or object, or a non-finite literal (`Infinity`, `-Infinity`, `NaN`) — is rejected with **400**. A negative or fractional value does not need to be refused — within years 1-9999 it is a perfectly ordinary pre-1970 or sub-millisecond timestamp. |
| `client_timeout` | int (ms) | no | How long the client is willing to wait (milliseconds). Two deadlines read it. When both this and `client_sent_msg_ts` are supplied, the server rejects a request that *arrives* after the window has already elapsed with **408**. On the streaming endpoint it is additionally checked **as each event is produced**, measured server-side from the moment the stream opens — so supplying `client_timeout` alone, with no `client_sent_msg_ts`, still ends an over-long stream with the in-band 408 event even though the arrival check cannot run. The declared deadline ends the client's wait whether the stream is slow or the provider is silent — the bound is on client-visible latency; the server may still be occupied by the abandoned provider call after the 408. **Send it as a plain positive integer.** The same mechanical rule as `client_sent_msg_ts` decides acceptance, in the same order — a JSON boolean is refused first, so neither `true` nor `false` declares "no deadline"; both get a **400**. Of what survives that, falsey values (`null`, `0`, `""`, `[]`, `{}`) read as *no deadline declared*, and anything else that cannot be divided by 1000 is rejected with **400** — but there is no date range to satisfy here, because the value is only ever compared against an elapsed interval, so a large *finite* timeout is accepted and simply means no deadline in practice. Any non-finite literal (`Infinity`, `-Infinity`, `NaN`) is rejected with **400** too. A negative number expires the deadline immediately; send a plain positive integer. |
| `conversation_id` | int or `null` | no | Existing conversation to append to. `null` (or omitted) starts a new one. |
| `config_name` | string | no | Named configuration to answer under. |
| `is_refresh` | bool | no, but **needs a prior user turn** | Re-answer the previous turn instead of adding a new one. Not an independent switch — a refresh does not add your message to the conversation, so it needs an earlier turn to work from. If none survives (no `conversation_id` and no supplied history; a named conversation holding no turns; or a history of assistant turns only, which the refresh trim empties), the request is **rejected with `400`** ([`app.py:1695`][refreshguard]) and no conversation is created. |
| `provider` | string | stream only, **with `model`** | Override the LLM provider. Has no effect unless `model` is sent too — see [Overriding provider and model](#overriding-provider-and-model). Ignored entirely by `POST /api/get_chat_response`. |
| `model` | string | stream only, **with `provider`** | Override the model. Has no effect unless `provider` is sent too — see [Overriding provider and model](#overriding-provider-and-model). Ignored entirely by `POST /api/get_chat_response`. |
| `include_agent_steps` | bool | stream only | Include the incremental **answer text** — the `chunk` events ([`app.py:2438`][chunkgate]). Default `true`. Does **not** gate reasoning. Ignored by `POST /api/get_chat_response`. |
| `include_tool_steps` | bool | stream only | Include tool events (`tool_start`, `tool_output`, `tool_end`) **and reasoning events** (`thinking_start`, `thinking_end`, [`app.py:2418`][thinkgate]). Default `true`. Ignored by `POST /api/get_chat_response`. |

[streamerr]: https://github.com/fasrc/archi/blob/dev/src/interfaces/chat_app/app.py#L2085
[sentinel]: https://github.com/fasrc/archi/blob/dev/src/interfaces/chat_app/app.py#L4770

**`last_message` is nested.** It is a list whose first element is the
`[sender, message]` pair — `[["User", "How do I submit a job?"]]`, **not**
`["User", "How do I submit a job?"]`. The handler reads `last_message[0]` and unpacks
it as `(sender, content)`.

Both endpoints validate the shape before the request proceeds. A well-formed value is a
non-empty list or tuple whose first element is itself a list or tuple of exactly two strings.
Every other value — a flat list, an empty list, `null`, a non-pair first element, or non-string
members — is rejected with **HTTP 400** and an error body naming the expected shape, e.g.:

```json
{"error": "last_message must be a list containing a [sender, message] pair of two strings, e.g. [[\"User\", \"hello\"]]"}
```

The check exists because the flat form `["AI", "hello"]` is a two-character string sequence,
and without validation `tuple("AI")` yields `sender="A"`, `content="I"` — a request that
returns HTTP 200 while silently discarding the caller's message. Both endpoints now reject it
before the pipeline is invoked, so no conversation row is created for the rejected request.

**A request you can run.** Both timing fields are optional; when both are present,
`client_sent_msg_ts` must be generated at send time — a stale literal paired with a live
`client_timeout` is an already-expired deadline and returns **408**. This example computes
it rather than hard-coding one:

```bash
curl -sS http://localhost:7861/api/get_chat_response \
  -H 'Content-Type: application/json' \
  -d "$(jq -nc --argjson ts "$(date +%s000)" '{
        last_message: [["User", "How do I submit a job?"]],
        conversation_id: null,
        client_id: "web-3f2a91",
        client_sent_msg_ts: $ts,
        client_timeout: 600000
      }')"
```

!!! note "It runs as-is only where authentication is disabled"

    Every chat route is registered through `require_auth` ([`app.py:2806`][authwrap]), so with
    `services.chat_app.auth.enabled: true` this command gets `401` — or a `302` to the login
    page when SSO is on and anonymous access is blocked — instead of an answer. Nothing about
    the request body is wrong in that case; it never reaches the handler.

    Against a deployment with **basic auth** enabled, log in first and reuse the session
    cookie (`/login` accepts a form-encoded `username` and `password`,
    [`app.py:3290`][loginform], and exists only when auth is enabled):

    ```bash
    curl -sS -c jar.txt -X POST http://localhost:7861/login \
      -d 'username=<user>&password=<password>'
    curl -sS -b jar.txt http://localhost:7861/api/get_chat_response \
      -H 'Content-Type: application/json' -d '<body as above>'
    ```

    With **SSO** the login is a browser redirect flow that curl cannot complete; copy the
    session cookie out of an already-logged-in browser session instead.

[authwrap]: https://github.com/fasrc/archi/blob/dev/src/interfaces/chat_app/app.py#L2806
[loginform]: https://github.com/fasrc/archi/blob/dev/src/interfaces/chat_app/app.py#L3290

The body it builds has this shape. This is a **template, not valid JSON** — the placeholder
is deliberately unquoted so that pasting it unedited fails in your own JSON parser rather
than reaching the server, where a non-integer would surface as an opaque HTTP 500. Replace
it with the current time in milliseconds, as an integer:

```text
{
  "last_message": [["User", "How do I submit a job?"]],
  "conversation_id": null,
  "client_id": "web-3f2a91",
  "client_sent_msg_ts": <epoch ms at send time>,
  "client_timeout": 600000
}
```

#### Fields the non-streaming endpoint ignores

`provider`, `model`, `include_agent_steps` and `include_tool_steps` are accepted by both
endpoints but **only acted on by `POST /api/get_chat_response_stream`**. The non-streaming
handler never reads them off the parsed payload, so it cannot select a provider or model
and always applies the defaults for step inclusion. Sending them there is silently
ignored — no error, no warning.

To override the provider or model, or to control step inclusion, use the streaming
endpoint.

#### Overriding provider and model

`provider` and `model` are **jointly required**. The streaming path builds a request-local
pipeline only under `if provider and model` ([`app.py:2102`][override]), so sending one
without the other is not a partial override — it is no override at all, and the request is
answered by the default pipeline. This is silent: there is no error and no warning, and the
answer looks normal, so a caller who sends `model` alone can receive a reply from a model
they did not ask for.

| Sent | Effect |
|---|---|
| `provider` + `model` | override **attempted** for this request only — may still fall back, see below |
| `provider` alone | **ignored**, default pipeline answers |
| `model` alone | **ignored**, default pipeline answers |

Sending both is necessary but not sufficient. **Treat the override as a request, not a
setting**: the only reliable way to know which model answered is to read it back off the
`final` event's **`model_used`** field ([`app.py:2611`][modelused]). Note that `final` carries
*two* model fields — `model` comes from the pipeline output's metadata, while `model_used` is
the request-local identity that reflects whether the override actually took. Comparing against
`model` will not tell you that. Everything below is why it matters.

The override is applied only if the LLM is constructed *and* a request-local pipeline view is
built from it, under a guard that also requires the active pipeline to expose an `agent_llm`
([`app.py:2121`][ovrguard]). Failures divide into two kinds — those that let the **default
pipeline** answer, and those that **end the stream with no answer at all** — and how you find
out differs again:

| Do you still get an answer? | How you find out | Examples (not exhaustive) |
|---|---|---|
| **No** — the stream ends | `{"type": "error", "status": 400}` | a construction-time `ValueError` — overrides disabled, or a provider name that does not resolve ([`app.py:2112`][ovrreject]) |
| **No** — the stream ends mid-answer | in-band `{"type": "error", "status": 500}` | a model string the provider builds happily and rejects on use — `get_chat_model` does not check the provider's catalogue, so an unknown model ID for OpenAI or OpenRouter surfaces at invocation, not at construction ([`app.py:2645`][outerr]) |
| **Yes** — from the default pipeline | `{"type": "warning", "message": "Using default model: …"}` | most construction failures, and a failed request-local pipeline build ([`app.py:2118`][ovrwarn], [`:2138`][ovrwarn2]) |
| **Yes** — from the default pipeline | **nothing at all**: no `error`, no `warning` | an active pipeline with no `agent_llm` ([`app.py:2121`][ovrguard]) |

So "the override failed" does **not** imply "the default answered" — the first two rows
terminate rather than fall back, and a client that assumes an answer is always coming will wait
for a `final` event that never arrives.

Two more consequences worth designing for. **A silent fallback is a normal-looking success** —
the answer arrives, nothing is flagged, and only `model_used` differs from what you asked for.
And **`400` is not the failure mode for a bad model ID**; a typo'd model name typically reaches
the provider and comes back as an in-band `500` partway through the stream.

So do not infer the answering model from your own request. Read `final.model_used`, and treat a
`warning` event as "my override did not take".

[ovrreject]: https://github.com/fasrc/archi/blob/dev/src/interfaces/chat_app/app.py#L2112
[ovrwarn]: https://github.com/fasrc/archi/blob/dev/src/interfaces/chat_app/app.py#L2118
[ovrwarn2]: https://github.com/fasrc/archi/blob/dev/src/interfaces/chat_app/app.py#L2138
[ovrguard]: https://github.com/fasrc/archi/blob/dev/src/interfaces/chat_app/app.py#L2121
[modelused]: https://github.com/fasrc/archi/blob/dev/src/interfaces/chat_app/app.py#L2611
[outerr]: https://github.com/fasrc/archi/blob/dev/src/interfaces/chat_app/app.py#L2645
[legacygate]: https://github.com/fasrc/archi/blob/dev/src/interfaces/chat_app/app.py#L2459
[chunkyield]: https://github.com/fasrc/archi/blob/dev/src/interfaces/chat_app/app.py#L2441
[evmeta]: https://github.com/fasrc/archi/blob/dev/src/interfaces/chat_app/app.py#L4837
[evtoolstart]: https://github.com/fasrc/archi/blob/dev/src/interfaces/chat_app/app.py#L2372
[evtooloutput]: https://github.com/fasrc/archi/blob/dev/src/interfaces/chat_app/app.py#L2385
[evtoolend]: https://github.com/fasrc/archi/blob/dev/src/interfaces/chat_app/app.py#L2399
[evfinal]: https://github.com/fasrc/archi/blob/dev/src/interfaces/chat_app/app.py#L2596
[everror]: https://github.com/fasrc/archi/blob/dev/src/interfaces/chat_app/app.py#L2085
[traceusage]: https://github.com/fasrc/archi/blob/dev/src/interfaces/chat_app/app.py#L2572
[chunkyield2]: https://github.com/fasrc/archi/blob/dev/src/interfaces/chat_app/app.py#L2483
[traceevent]: https://github.com/fasrc/archi/blob/dev/src/interfaces/chat_app/app.py#L2450
[stepemit]: https://github.com/fasrc/archi/blob/dev/src/interfaces/chat_app/app.py#L1767
[refreshguard]: https://github.com/fasrc/archi/blob/dev/src/interfaces/chat_app/app.py#L1695

[override]: https://github.com/fasrc/archi/blob/dev/src/interfaces/chat_app/app.py#L2102

### `POST /api/get_chat_response_stream`

Send a message and receive a streaming response via NDJSON (`application/x-ndjson`).

Takes the same request body as `POST /api/get_chat_response` above, including the
nested `last_message` shape and the two optional timing fields.

This is the endpoint that honours `provider`, `model`, `include_agent_steps` and
`include_tool_steps`; the non-streaming one ignores all four. `provider` and `model` must
be sent [together](#overriding-provider-and-model) or neither takes effect.

!!! warning "Once the stream opens, failures arrive as events — not as status codes"

    This endpoint has **two** error channels. Which one you get depends on whether the
    failure happens before or after the response is constructed at
    [`app.py:4864`][streamopen] — not on the kind of error.

    **Before the stream opens — an ordinary HTTP status.** Check these as you would on any
    endpoint:

    | Failure | Status |
    |---|---|
    | Not authenticated, SSO on and anonymous access blocked | **302** redirect to login |
    | Not authenticated, otherwise | **401** `{"error": "Unauthorized"}` |
    | `client_id` missing ([`app.py:4820`][clientid]) | **400** `{"error": "client_id missing"}` |
    | Malformed `last_message` (not a nested pair of two strings) | **400** `{"error": "..."}` naming the expected shape |

    **After the stream opens — HTTP 200 plus an event.** The status line is already on the
    wire, so a failure inside the generator can only be reported in-band: the opening `meta`
    line, then

    ```json
    {"type": "error", "status": 408, "message": "..."}
    ```

    When both `client_sent_msg_ts` and `client_timeout` are supplied and the declared
    deadline has elapsed by the time the request is processed, the 408 rejection is in this
    second group — the check runs inside `_prepare_chat_context`, which runs after the
    response is constructed. **How that rejection reaches you differs by endpoint:** on
    `POST /api/get_chat_response` it is a real **HTTP 408** with `{"error": ...}`; here it
    arrives as **HTTP 200** followed by the in-band event
    `{"type": "error", "status": 408, "message": ...}` ([`app.py:2085`][streamerr]). A
    streaming client that checks only the HTTP status sees success and must inspect the
    events. The `400` for a refresh with nothing to refresh ([`app.py:1695`][refreshguard])
    follows the same pattern — also decided inside `_prepare_chat_context` — and is the
    clearest illustration of why this section exists: identical rejection, two different
    channels.

    Note that `400` appears in **both** groups on this endpoint, so the status alone does not
    tell you which one you are in: a malformed `last_message` is rejected in the route and
    arrives as a real HTTP `400`, while a refresh with nothing to refresh is decided inside the
    generator and arrives as an in-band event under HTTP `200`. What separates them is *where*
    the check runs, not the status it returns.

    A correct client therefore does **both**: check the HTTP status first, and — when it is
    `200` — still inspect the events for `type: "error"`, whose `status` field is the status of
    the **failed streaming operation**. Treating `200 OK` alone as success misses the second
    group; ignoring the status code misses the first.

    Read that `status` as this endpoint's own result, not as a prediction of what
    `POST /api/get_chat_response` would have done with the same body. Some failures exist only
    on this endpoint — an override rejected with an in-band `400` ([`app.py:2112`][ovrreject])
    has no counterpart there, because the non-streaming handler ignores `provider` and `model`
    altogether and would answer normally.

[streamopen]: https://github.com/fasrc/archi/blob/dev/src/interfaces/chat_app/app.py#L4864
[clientid]: https://github.com/fasrc/archi/blob/dev/src/interfaces/chat_app/app.py#L4820

Each line is a JSON object with a `type` field. Event types:

| Type | Description |
|------|-------------|
| Type | Gated by | Description |
|------|---|-------------|
| `meta` | — | Stream metadata, sent first; includes padding ([`app.py:4837`][evmeta]) |
| `chunk` | `include_agent_steps` | **The incremental answer text** — the event carrying the response as it is produced ([`app.py:2441`][chunkyield], [`:2483`][chunkyield2]) |
| `tool_start` | `include_tool_steps` | Agent is invoking a tool ([`:2372`][evtoolstart]) |
| `tool_output` | `include_tool_steps` | Tool result ([`:2385`][evtooloutput]) |
| `tool_end` | `include_tool_steps` | Tool invocation finished, with its completion status and duration ([`:2399`][evtoolend]) |
| `thinking_start` | `include_tool_steps` | Reasoning begins ([`:2412`][thinkgate]) |
| `thinking_end` | `include_tool_steps` | Reasoning ends ([`:2424`][thinkgate2]) |
| `step` | `include_tool_steps` | Legacy step event from a non-agent pipeline, carrying a `step_type` such as `tool_call` or `tool_result` ([`:1773`][stepemit]) |
| `final` | — | Final response with the full message and metadata ([`:2596`][evfinal]) |
| `warning` | — | The request continued, but not as asked — e.g. an override fell back to the default model ([`:2118`][ovrwarn]) |
| `error` | — | A failure, carrying its own `status` ([`:2085`][everror]) |

That table is **derived from the handler rather than maintained by hand** — it is every
`"type"` the streaming generator yields. To re-derive it after a change, list the yielded
dict literals and exclude the ones appended to `trace_events`:

```bash
grep -n '"type":' src/interfaces/chat_app/app.py
```

A match reaches the wire only if its dict is `yield`ed. Two cases the grep does not settle on
its own: a dict appended to `trace_events` is trace-only (`text`, `usage`), and a dict bound to
a variable first — `start_event = {...}` … `yield start_event` for `tool_start` — is on the
wire despite no `yield` on the matching line. Check the enclosing statement for each hit.

Even so, **ignore unknown `type` values rather than failing on them** — a pipeline may emit
something not listed here — while still handling `chunk`, which is where the answer arrives.

!!! note "`text` and `usage` are trace events, not stream events"

    Two types are recorded in the request trace and **never** emitted on the NDJSON stream, so
    you read them back through `GET /api/trace/<trace_id>` rather than by parsing the response:

    - `text` — the pipeline's *internal* output type. The dispatch converts it into the `chunk`
      event on the wire ([`app.py:2435-2441`][chunkyield]) and records `text` separately in the
      trace ([`:2450`][traceevent]).
    - `usage` — token accounting ([`:2572`][traceusage]).

    Earlier revisions of this table listed `text` and omitted `chunk`, which is the wrong way
    round for anyone parsing the stream. If you are matching the handler's
    `elif event_type == "text"` branch against this table, note that the branch names the
    *input* it consumes, not the event it emits.

!!! warning "The two step flags do not group events the way their names suggest"

    Read this before using either flag to filter the stream. The grouping is by
    **flag**, not by the sense of the flag's name:

    | Flag | Actually gates |
    |---|---|
    | `include_agent_steps` | the incremental answer text — `chunk` events ([`app.py:2438`][chunkgate], [`:2472`][chunkgate2]) |
    | `include_tool_steps` | tool activity (`tool_start`, `tool_output`, `tool_end`), reasoning (`thinking_start` / `thinking_end`, [`app.py:2418`][thinkgate], [`:2432`][thinkgate2]), **and** the legacy `step` events that non-agent pipelines emit ([`app.py:2459`][legacygate] → [`:1767`][stepemit]) |

    Those are the event types the streaming dispatch recognizes by name. Anything else falls
    through to legacy conversion ([`app.py:2459`][legacygate]), where what reaches you depends
    on the *shape* of the underlying message rather than on the category you would expect —
    that path is entered with `include_agent_steps=False`, and answer content in it is gated by
    `include_agent_steps` further down ([`:2472`][chunkgate2]).

    So do not treat either flag as a suppression guarantee for an event type not listed above.
    **If there is content you must not surface, filter on what you actually receive** rather
    than relying on a flag to have withheld it.

    So reasoning events are controlled by the **tool** flag. Setting
    `include_agent_steps: false` to suppress reasoning does the opposite of what you
    want twice over: the `thinking_*` events still arrive, and you silently stop
    receiving streamed answer text. The `final` event still carries the complete
    answer, so the loss shows up as an answer that appears all at once at the end
    rather than as an error.

    To suppress reasoning, set `include_tool_steps: false` — accepting that tool
    events go with it. The two are not separable through this API.

[chunkgate]: https://github.com/fasrc/archi/blob/dev/src/interfaces/chat_app/app.py#L2438
[chunkgate2]: https://github.com/fasrc/archi/blob/dev/src/interfaces/chat_app/app.py#L2472
[thinkgate]: https://github.com/fasrc/archi/blob/dev/src/interfaces/chat_app/app.py#L2418
[thinkgate2]: https://github.com/fasrc/archi/blob/dev/src/interfaces/chat_app/app.py#L2432

### `POST /api/cancel_stream`

Cancel an in-progress streaming response.

### `GET /api/trace/<trace_id>`

Retrieve the full trace of a previous request.

### `POST /api/ab/create`

Create an A/B comparison between two model responses.

---

## Authentication

Authentication routes are served at the application root (not under `/api/`).

### `GET|POST /login`

Authenticate with email and password. GET renders the login page; POST processes credentials.

### `GET /logout`

End the current session.

### `GET /auth/user`

Get the current authenticated user.

---

## User Management

### `GET /api/users/me`

Get or create the current user.

**Response:**
```json
{
  "id": "user_abc123",
  "display_name": "John Doe",
  "email": "john@example.com",
  "auth_provider": "basic",
  "theme": "dark",
  "preferred_model": "gpt-4o",
  "preferred_temperature": 0.7,
  "has_openrouter_key": true,
  "has_openai_key": false,
  "has_anthropic_key": false
}
```

### `PATCH /api/users/me/preferences`

Update user preferences (model, temperature, prompts, theme).

**Request:**
```json
{
  "theme": "light",
  "preferred_model": "claude-3-opus",
  "preferred_temperature": 0.5
}
```

### `PUT /api/users/me/api-keys/{provider}`

Set a BYOK API key. Provider: `openrouter`, `openai`, `anthropic`.

### `DELETE /api/users/me/api-keys/{provider}`

Delete a BYOK API key.

---

## Provider Keys (BYOK)

### `GET /api/providers/keys`

Get status of all provider API keys.

### `POST /api/providers/keys/set`

Set a session API key (validates before storing).

### `POST /api/providers/keys/clear`

Clear a session API key.

---

## Configuration

### `GET /api/config/static`

Get static (deploy-time) configuration.

**Response:**
```json
{
  "deployment_name": "my-archi",
  "embedding_model": "text-embedding-3-small",
  "available_pipelines": ["QAPipeline", "CMSCompOpsAgent"],
  "available_models": ["gpt-4o", "claude-3-opus"],
  "auth_enabled": true,
  "prompts_path": "/root/archi/data/prompts/"
}
```

### `GET /api/config/dynamic`

Get dynamic (runtime) configuration.

**Response:**
```json
{
  "active_pipeline": "QAPipeline",
  "active_model": "gpt-4o",
  "temperature": 0.7,
  "max_tokens": 4096,
  "top_p": 0.9,
  "top_k": 50,
  "num_documents_to_retrieve": 10,
  "verbosity": 3
}
```

### `PATCH /api/config/dynamic`

Update dynamic configuration. **Admin only.**

**Request:**
```json
{
  "active_model": "gpt-4o",
  "temperature": 0.8,
  "num_documents_to_retrieve": 5
}
```

### `GET /api/config/effective`

Get effective configuration for the current user (user preferences applied).

### `GET /api/config/audit`

Get configuration change audit log. **Admin only.**

**Query params:** `limit` (default: 100)

---

## Agents

### `GET /api/agents/list`

List all available agent specs.

### `GET /api/agents/spec`

Get a specific agent spec (name, tools, prompt). Pass `name` as a query parameter.

### `GET /api/agents/template`

Get the template for creating a new agent (available tools, defaults).

### `POST /api/agents`

Create or update an agent spec.

**Request:**
```json
{
  "name": "My Agent",
  "tools": ["search_vectorstore_hybrid", "fetch_catalog_document"],
  "prompt": "You are a helpful assistant..."
}
```

### `DELETE /api/agents`

Delete an agent spec. Pass `name` as a query parameter or in the request body.

### `POST /api/agents/active`

Set the active agent for the current session.

**Request:**
```json
{
  "agent_name": "CMS Comp Ops"
}
```

---

## Prompts

### `GET /api/prompts`

List all available prompts by type.

**Response:**
```json
{
  "condense": ["default", "concise"],
  "chat": ["default", "formal", "technical"],
  "system": ["default", "helpful"]
}
```

### `GET /api/prompts/{type}`

List prompts for a specific type.

### `GET /api/prompts/{type}/{name}`

Get prompt content.

### `POST /api/prompts/reload`

Reload prompt cache from disk. **Admin only.**

---

## Document Selection

Three-tier document selection: conversation override → user default → system default.

### `GET /api/documents/selection`

Get enabled documents. Query param: `conversation_id`.

### `PUT /api/documents/user-defaults`

Set user's default for a document.

**Request:**
```json
{
  "document_id": 42,
  "enabled": false
}
```

### `PUT /api/documents/conversation-override`

Set conversation-specific override.

### `DELETE /api/documents/conversation-override`

Clear conversation override (fall back to user default).

---

## Data Viewer

### `GET /api/data/documents`

List ingested documents with pagination and filtering.

**Query params:** `limit` (default: 100), `offset`, `search`, `source_type`

**Response:**
```json
{
  "documents": [
    {
      "hash": "5e90ca54526f3e11",
      "file_name": "readme.md",
      "source_type": "links",
      "chunk_count": 5,
      "enabled": true,
      "ingested_at": "2025-01-29T10:30:00Z"
    }
  ],
  "total": 42
}
```

### `GET /api/data/documents/<hash>/content`

Get document content and chunks.

### `POST /api/data/documents/<hash>/enable`

Enable a document for retrieval.

### `POST /api/data/documents/<hash>/disable`

Disable a document from retrieval.

### `POST /api/data/bulk-enable`

Enable multiple documents.

**Request:**
```json
{
  "hashes": ["5e90ca54526f3e11", "a1b2c3d4e5f67890"]
}
```

### `POST /api/data/bulk-disable`

Disable multiple documents.

### `GET /api/data/stats`

Get document statistics (total, enabled, disabled, by source type).

---

## Uploads

### `POST /api/upload/embed`

Trigger the vectorstore embed update from the chat app. Requires the `Upload.EMBED`
permission.

The request runs the update in the data manager, which takes the ingestion lock and
waits behind any running ingest or scheduled refresh before it starts. While the update
runs, the data manager's [`GET /api/ingestion/status`](#get-apiingestionstatus) reports
`step` as `"upload"`.

**200 answers:**

| Body field | Value | Meaning |
|------------|-------|---------|
| `success` | `true` | The update completed. |
| `message` | `"Embedding complete. Documents are now searchable."`, or `"<n> document(s) failed to process."` | Always present. The second form comes with `partial`; `<n>` is the number of entries in `failed`. |
| `partial` | `true` | Present when some files could not be embedded. |
| `failed` | `[{"file": "<name>", "error": "<reason>"}, ...]` | Present with `partial`; lists up to 20 failed files, newest first. |

**Error answers:**

| Status | Body | Meaning |
|--------|------|---------|
| 500 | `{"error": "<data manager detail>"}` | The data manager reported a failure; the error field carries the data manager's `detail` or `error` message. |
| 502 | `{"error": "Data manager authentication failed"}` | The data manager returned a redirect; check that `DM_API_TOKEN` is correct. |
| 502 | `{"error": "Data manager error (HTTP <code>)"}` | The data manager returned a non-JSON or unexpected response. |
| 503 | `{"error": "data_manager_unavailable"}` | The data manager could not be reached. |
| 504 | `{"error": "The data manager did not answer in time. The update can still be running: reload this page later to see the document status."}` | The read timed out. The update can still be running; `GET /api/ingestion/status` shows when it ends. |

---

## Analytics

### `GET /api/analytics/model-usage`

Get model usage statistics. Query params: `start_date`, `end_date`, `service`.

### `GET /api/analytics/ab-comparisons`

Get A/B comparison statistics with win rates. Query params: `model_a`, `model_b`, `start_date`, `end_date`.

---

## Data Manager

These endpoints are served by the Data Manager service (default port: 7871).

### `GET /api/ingestion/status`

Get current ingestion progress.

The response has seven keys:

| Key | Type | Description |
|-----|------|-------------|
| `state` | string | `pending`, `running`, `completed`, or `error`. |
| `step` | string or `null` | The current ingestion step, for example `Updating vectorstore`. |
| `error` | string or `null` | The error message when `state` is `error`. |
| `progress` | object or `null` | The embedding counter: `{"done": <int>, "total": <int or null>}`. |
| `run_id` | string or `null` | A UUID4 identifying the current visible run. |
| `started_at` | string or `null` | The run's start time, ISO 8601 UTC. |
| `finished_at` | string or `null` | The run's end time, ISO 8601 UTC. |

`progress` is `null` until the embedding loop starts, and each new ingest resets it
to `null`. After the embedding loop starts, `done` counts the files committed to the
vectorstore. The counter advances once per committed batch of 25 files. `done` can
end below `total`, because a file that a loader skips is never counted. After the
ingest ends, `progress` keeps its last value.

`run_id`, `started_at`, and `finished_at` are all `null` before the first run. A run
gets a new `run_id` and `started_at` (and `finished_at` becomes `null`) when `state`
becomes `running` from any other state. `finished_at` is set when `completed` or
`error` is published. A run that queues behind a running run shares its `run_id` and
`started_at`, so one span can cover several runs (scheduled refreshes and uploads
too). A queued run that gets the lock after an `error` gets a new `run_id`. A step
update inside a run changes none of the three.

**Scheduled refreshes and upload runs** also move through this endpoint. While a
scheduled source refresh is running, `state` is `running` and `step` is
`scheduled:<source>` (for example `scheduled:git`). A manual ingest through the
uploader (a file upload, a URL, a git repository, a JIRA project, or a git repository
removal) is reported with `step` `upload` from the start of its collection, before its
vectorstore update, until that update ends; the endpoint does not show `completed`
between the two. The collection takes no ingestion lock, so it never waits behind a
running ingest; only its vectorstore update does. A collection that fails ends the run
in `error` with the collection's message, even while an ingest runs; the next step that
ingest publishes shows `running` again, and an ingest that ends without a later step
keeps the `error`: `completed` never replaces a published failure. A failed vectorstore
update leaves `error` in place. An ingest that ends while an upload still collects leaves the endpoint at
`running` with `step` `upload` and `progress` `null`. The chat app's Process Documents
action (`POST /api/upload/embed`)
is reported with `step` `upload` while its update runs. In all cases `progress` is
`null` for the duration of the run. When the run ends, `state` becomes `completed` and `step` becomes `done`; on
failure, `state` becomes `error` and `step` becomes `failed`. A run whose vectorstore
sync could not add its documents also ends in `error`. If another run is queued for the
ingestion lock, the endpoint keeps reporting `running` instead of `completed`, and it
does not publish the step of a queued run, or of an upload's collection, over a
running one. A run that starts when no run
is reported as `running` publishes its step at once, so `completed` never stays visible
while that run waits for the lock. Any benchmark that
polls this endpoint to wait for an idle system will also wait during scheduled
refreshes and upload runs.

```json
{"state": "running", "step": "Updating vectorstore", "error": null,
 "progress": {"done": 150, "total": 412}, "run_id": "3c1f6b0e-9a2d-4e3b-8b7a-6b6c6a4e2d1f",
 "started_at": "2026-12-17T10:00:00+00:00", "finished_at": null}
```

### `POST /document_index/embed`

Run the tracked upload update synchronously.

**Auth:** With `services.data_manager.auth.enabled` false, the endpoint is open. With it
true, the request needs an admin session or the header
`Authorization: Bearer <DM_API_TOKEN>`, else the answer is a 302 redirect to `/login`.
Accepts POST only. While the update runs, `step` is `"upload"` on
`GET /api/ingestion/status`.

| Status | Body | Meaning |
|--------|------|---------|
| 200 | `{"status": "ok"}` | Update completed successfully. |
| 500 | `{"error": "embed_failed", "detail": "<message>"}` | The update raised an exception (`detail` has the message) or the vectorstore sync reported a failure. |
| 503 | `{"error": "embed_unavailable"}` | The data manager has no embed hook configured. |

### `POST /api/reload-schedules`

Trigger schedule reload from database.

### `GET /api/schedules`

Get current schedule status.

```json
{"jobs": [{"name": "links", "cron": "0 3 * * *",
           "next_run": "2026-10-14T03:00:00+00:00",
           "last_run": "2026-10-13T03:04:12+00:00", "state": "idle"}]}
```

`state` is the last state recorded for that source. A scheduled refresh writes it. A manual ingest through the uploader writes the same entry for `git`, `jira`, and `local_files`: the last writer wins.

A URL upload writes its status under `web`, not `links`. As a result, a URL upload does not change the `state` or `last_run` of the `links` job.

A manual ingest writes its status only after its vector update returns. If the update succeeds, it writes `idle` and a new `last_run`. If the update fails, it writes `error` and keeps the old `last_run`, and the uploader answers HTTP 500 with `{"error": "update_failed", "detail": "<message>"}`, not `{"status": "ok"}`. The same order applies to a git repository removal and to a URL upload (under `web`). A failed update does not undo the collection: new documents stay stored and removed documents stay deleted, but retrieval does not see the change until the next successful vector update. A later manual ingest or a scheduled refresh of any source runs that update.

| `state` | Meaning |
|---|---|
| `idle` | The last scheduled refresh or manual ingest completed, including its vector update. `last_run` is its completion time. This is also the value for a source that has not run; then `last_run` is `null`. |
| `running` | A refresh is in progress. |
| `error` | The last scheduled refresh failed, or the vector update after the last manual ingest failed. `last_run` keeps the time of the last success. The next scheduled run tries again. A later successful manual ingest of a shared key (`git`, `jira`, `local_files`) sets `idle` again. |

The cause of a failure is in the data-manager log. `GET /api/ingestion/status` also shows it, but only for a short time: that endpoint keeps one status in memory, so the next ingestion run or a service restart clears the error. The `error` state on this endpoint stays until a later write for that source.

---

## Health & Info

### `GET /api/health`

Health check with database connectivity status.

### `GET /api/info`

Get API version and available features.
