# Models & Providers

Archi uses a **provider-based architecture** for LLM access. Each provider wraps a specific LLM service and exposes a unified interface for model listing, connection validation, and chat model creation.

Settings tuned for one answering model do not always suit another. Before switching a deployment to a different model, or turning a retrieval or agent feature on for it, read [Which features help which models](feature_model_evidence.md): it records what has been measured, for which models, and with what evidence.

## Provider Architecture

All providers extend the `BaseProvider` abstract class and are registered in a global provider registry. The system supports six provider types:

| Provider | Type | API Key Env Var | Default Model | LangChain Backend |
|----------|------|----------------|---------------|-------------------|
| OpenAI | `openai` | `OPENAI_API_KEY` | `gpt-4o` | `ChatOpenAI` |
| Anthropic | `anthropic` | `ANTHROPIC_API_KEY` | `claude-sonnet-4-20250514` | `ChatAnthropic` |
| Google Gemini | `gemini` | `GOOGLE_API_KEY` | `gemini-2.0-flash` | `ChatGoogleGenerativeAI` |
| OpenRouter | `openrouter` | `OPENROUTER_API_KEY` | `anthropic/claude-3.5-sonnet` | `ChatOpenAI` (custom base URL) |
| CERN LiteLLM | `cern_litellm` | `CERN_LITELLM_API_KEY` | Configured via YAML | `ChatOpenAI` (CERN LLM Gateway) |
| Local (Ollama/vLLM) | `local` | N/A | Dynamic (fetched from server) | `ChatOllama` or `ChatOpenAI` |

### Key Concepts

- **`ProviderType`**: An enum of supported provider names (`OPENAI`, `ANTHROPIC`, `GEMINI`, `OPENROUTER`, `LOCAL`, `CERN_LITELLM`).
- **`ProviderConfig`**: A dataclass holding provider settings — type, API key, base URL, enabled state, models list, and extra kwargs.
- **`ModelInfo`**: Describes a model's capabilities — context window, tool support, streaming support, vision support, and max output tokens.
- **Provider Registry**: Providers are lazily registered at first use. Factory functions (`get_provider`, `get_model`) handle instantiation and caching.

---

## Configuring Providers

Providers are configured per-service in your deployment's configuration file. Each service can specify a default provider and model, plus provider-specific settings.

## Quick Start by Provider

Use this flow if you want to start with a provider other than Ollama:

1. Start from `examples/deployments/basic-ollama/config.yaml` and copy it to a new file.
2. Change `services.chat_app.default_provider` and `services.chat_app.default_model`.
3. If you are not using `local`, remove `services.chat_app.providers.local`.
4. Add provider-specific `services.chat_app.providers.<provider>` settings only when needed (for example `local` mode/base URL).
5. Put required secrets in your `.env` file.
6. Run `archi create --name my-archi --config <your-config>.yaml --podman --env-file .secrets.env --services chatbot`.

Minimal provider snippets for `services.chat_app`:

### OpenAI

```yaml
services:
  chat_app:
    default_provider: openai
    default_model: gpt-4o
```

Required secret: `OPENAI_API_KEY`

### Anthropic

```yaml
services:
  chat_app:
    default_provider: anthropic
    default_model: claude-sonnet-4-20250514
```

Required secret: `ANTHROPIC_API_KEY`

### Google Gemini

```yaml
services:
  chat_app:
    default_provider: gemini
    default_model: gemini-2.0-flash
    providers:
      gemini:
        enabled: true
```

Required secret: `GOOGLE_API_KEY`

### OpenRouter

OpenRouter uses an OpenAI-compatible API to access models from multiple providers.

```yaml
services:
  chat_app:
    default_provider: openrouter
    default_model: anthropic/claude-3.5-sonnet
```

Required secret: `OPENROUTER_API_KEY`

Optional secrets: `OPENROUTER_SITE_URL`, `OPENROUTER_APP_NAME`

#### Upstream errors inside a 200 response

OpenRouter streams, so it sends `200 OK` as soon as the upstream host accepts the
request. If that host then fails, for example because it is rate-limited, the error
arrives inside the stream (`{"code": 429, "message": "... is temporarily
rate-limited upstream ..."}`). `max_retries` does not retry it, because it retries
only HTTP error statuses. To retry these errors, set `upstream_retries`:

```yaml
services:
  chat_app:
    providers:
      openrouter:
        extra_kwargs:
          max_retries: 4        # HTTP error statuses (the openai SDK)
          upstream_retries: 3   # 429 or 5xx inside a 200 response (#843)
```

The retry happens only for code 429 or 5xx and only before the first chunk; an error
after part of the answer has streamed is raised. The wait between attempts grows from
1–2 s to at most 30 s, with jitter. When `upstream_retries` is not set (or is `0`),
the provider returns a plain `ChatOpenAI`, as before.

Limits:

- Each retry adds a wait. With `upstream_retries: 3`, a call that fails every time
  waits up to 14 s more before it raises. A chat request that times out does not
  stop the retries that are in progress, so keep the count low on a live chat.
- The retry log line gives the error code, the model and the attempt. It does not
  copy the upstream message, because that text comes from the provider. The final
  error, if every attempt fails, still carries the message.
- The retry covers the Chat Completions API only. `langchain_openai` uses the
  Responses API for model names that contain `gpt-5.2-pro` or `codex`, and when
  `extra_kwargs` sets `use_responses_api`, `reasoning`, `include` or `truncation`.
  On that API, a rate limit after the response starts can come back as an empty
  answer, with or without `upstream_retries`.

!!! note "A pinned host has only its own rate limit"
    OpenRouter's `provider` request field with one host in `order` and
    `allow_fallbacks: false` sends every request to that host. When that host is
    rate-limited, no other host can take the request, so a run depends on that one
    host's limit. In the 2026-12-16 pilot, `pilot-gpt5mini` (pinned to Azure) lost 11
    of 35 questions this way, and the rerun that allowed both `azure` and `openai`
    lost none. Allow a second host, or set `upstream_retries`, or both.

### Harvard HUIT Bedrock (Converse)

`huit_bedrock_converse` runs the chat agent on any Bedrock model that Harvard HUIT's proxy
serves: Claude, Nemotron, Mistral, Nova and others. It uses Bedrock's Converse API, which is
one request format for every model, including the tool calls the agent makes to search.

```yaml
services:
  chat_app:
    default_provider: huit_bedrock_converse
    default_model: us.anthropic.claude-haiku-5-5
    providers:
      huit_bedrock_converse:
        enabled: true
        # base_url: https://go.apis.huit.harvard.edu/ais-bedrock-llm/v2   (the default)
        extra_kwargs:
          max_tokens: 4096        # always sent; default 4096
          # temperature: 0.3      # sent only when set, see below
          # top_p: 0.9            # sent only when set
          # request_timeout: 120  # seconds
          # max_retries: 4        # extra attempts on HTTP 429, 5xx, timeouts, resets
```

Required secret: `HUIT_API_KEY`

Things to know:

- **Which HUIT provider.** `huit_bedrock_converse` is the agent route for any model.
  `huit_bedrock` is the older Claude-only route that the RAGAS judge uses; it cannot run the
  agent's search loop.
- **Sampling is opt-in.** `temperature` and `top_p` are sent only when you set them. Claude
  Haiku 5.5 and Sonnet 5.5 reject `temperature` with HTTP 400, so leave it unset for them.
- **No streaming.** The answer appears in the chat page when it is complete.
- **Reasoning is not shown.** Models that return their reasoning separately (Claude 5.5)
  have it kept out of the answer and sent back unchanged on the next step, as Bedrock
  expects. Reasoning a model writes into its answer as `<thinking>…</thinking>` (Nova) is
  removed from the answer.
- **Vendor-specific settings.** `extra_kwargs.additional_model_request_fields` is sent as
  Converse's `additionalModelRequestFields`, for a switch only one vendor understands.
- **Token counts.** Every reply carries Bedrock's input, output and cache token counts.
- **Context window.** Six models have a built-in window (measured against the proxy in
  December 2026). For any other model id, declare one under
  `services.chat_app.context_editing.context_windows`.

### Local Models (Ollama)

```yaml
services:
  chat_app:
    default_provider: local
    default_model: llama3.2
    providers:
      local:
        base_url: http://localhost:11434
        mode: ollama
        models:
          - llama3.2
```

### Local OpenAI-compatible server (vLLM, LM Studio, etc.)

```yaml
services:
  chat_app:
    default_provider: local
    default_model: my-model
    providers:
      local:
        base_url: http://localhost:8000/v1
        mode: openai_compat
        models:
          - my-model
```

Secret usually not required unless your local server enforces API auth.

The `local` provider supports two modes:

- **`ollama`** (default): Uses `ChatOllama`. Models are dynamically fetched from the Ollama server's `/api/tags` endpoint.
- **`openai_compat`**: Uses `ChatOpenAI` with a custom base URL. Suitable for vLLM, LM Studio, or other OpenAI-compatible servers.

The value is matched without regard to case or surrounding whitespace — `Ollama`, `OLLAMA`, and `  openai_compat  ` are all accepted. Any value other than `ollama` or `openai_compat` is rejected at startup with an error that names the valid values.

#### Local provider endpoint precedence

The two modes speak different dialects on different default ports, so each resolves its
endpoint from its own mode. The `OLLAMA_HOST` environment variable names an Ollama daemon,
so it applies in `ollama` mode only.

In **`ollama`** mode, in order:

1. `OLLAMA_HOST`, if set and non-empty — it overrides a configured `base_url`.
2. The configured `base_url`.
3. `http://localhost:11434`.

In **`openai_compat`** mode, in order:

1. The configured `base_url`. `OLLAMA_HOST` is ignored — pointing an OpenAI-dialect client
   at an Ollama daemon would send requests to a route it does not serve.
2. `http://localhost:8000/v1`.

A `base_url=` keyword on the model call beats every entry in both lists, in both modes.

An endpoint with no scheme gets `http://` prefixed in both modes, so `gpu-host:8000/v1`
resolves to `http://gpu-host:8000/v1`.

The mode is fixed when the provider is built, and the endpoint is resolved once from it.
Set `mode` in the provider config; it cannot be changed per request.

> **Note:** For GPU setup with local models, see [Advanced Setup & Deployment](advanced_setup_deploy.md#running-llms-locally-on-your-gpus).

---

## Embedding Models

Embeddings convert text into numerical vectors for semantic search. Configure these in the `data_manager` section:

### OpenAI Embeddings

```yaml
data_manager:
  embedding_name: OpenAIEmbeddings
  embedding_class_map:
    OpenAIEmbeddings:
      class: OpenAIEmbeddings
      kwargs:
        model: text-embedding-3-small
      similarity_score_reference: 0.0
```

`similarity_score_reference` is a minimum cosine similarity in the range `0..1`; `0.0` means cite everything retrieved. Requires `OPENAI_API_KEY` in your secrets file.

### HuggingFace Embeddings

```yaml
data_manager:
  embedding_name: HuggingFaceEmbeddings
  embedding_class_map:
    HuggingFaceEmbeddings:
      class: HuggingFaceEmbeddings
      kwargs:
        model_name: sentence-transformers/all-MiniLM-L6-v2
        model_kwargs:
          device: cpu
        encode_kwargs:
          normalize_embeddings: true
      similarity_score_reference: 0.0
```

`similarity_score_reference` is a minimum cosine similarity in the range `0..1`; `0.0` means cite everything retrieved. Uses HuggingFace models locally. Optionally requires `HUGGINGFACEHUB_API_TOKEN` for private models.

### Remote Embeddings (OpenAI-compatible server)

`RemoteEmbeddings` embeds through a model server you run, for example a GPU host that serves an embedding model behind an OpenAI-compatible `/embeddings` route. It is opt-in: the template renders this entry only when your config defines it.

```yaml
data_manager:
  embedding_name: RemoteEmbeddings
  embedding_class_map:
    RemoteEmbeddings:
      class: RemoteEmbeddings
      kwargs:
        base_url: http://gpu-host:8011/v1
        model: my-embedder-documents     # model name the server uses for documents
        query_model: my-embedder-queries # optional; defaults to `model`
        # api_key: ...                   # optional; sent as a Bearer token
        # batch_size: 32                 # texts per request
        # timeout: 120                   # seconds per request
      similarity_score_reference: 0.0
      dimensions: 1024                   # must equal the length the server returns
```

**Endpoint contract.** archi sends `POST {base_url}/embeddings` with `{"model": "<name>", "input": ["<text>", ...]}`, as plain text rather than token IDs. Document batches use `model` and search queries use `query_model`, so the server can apply each model's own document and query prompts. The server returns `{"data": [{"index": 0, "embedding": [...]}, ...]}`, one item per input; archi restores input order from `index`. A non-2xx response or a wrong number of vectors raises an error. There is no fallback to another embedder.

**Vector length.** Set `dimensions` to the exact length of the vectors the server returns:

- It sizes the `document_chunks.embedding` column when the database is first created. Left unset, the column is 384 long, and a vector of any other length fails the ingest.
- Keep it at 2,000 or below while the vector index is HNSW (the default): pgvector's HNSW index does not accept longer vectors. If the model's native vectors are longer, have the server shorten them.
- The column size is fixed at creation, so moving an existing deployment to a different vector length needs a new vector store and a full re-ingest.

Every container that embeds text (the data manager, the chat app and the benchmark runner) must be able to reach `base_url`.

---

## Bring Your Own Key (BYOK)

BYOK allows users to provide their own API keys for LLM providers at runtime, enabling cost attribution, provider flexibility, and privacy.

> **Supported Providers:** BYOK session keys work with all configured provider types (OpenAI, Anthropic, OpenRouter, Gemini, etc.). The Settings UI shows status indicators for each provider.

### Key Hierarchy

API keys are resolved in the following order (highest priority first):

1. **Session Storage**: User-provided keys via the Settings UI (BYOK)
2. **Environment Variables / Docker Secrets**: Admin-configured keys (e.g., `OPENAI_API_KEY` or keys mounted at `/run/secrets/`)

> **Note:** When a user provides a session key, it overrides any environment-level key for that user's requests. Environment keys serve as the default fallback for users who have not configured their own key.

### Using BYOK in the Chat Interface

1. Open the **Settings** modal (gear icon in the header)
2. Expand the **API Keys** section
3. Enter your API key for each provider you want to use
4. Click **Save** to store it in your session
5. Select your preferred **Provider** and **Model** from the dropdowns
6. Start chatting

**Status Indicators:**

| Icon | Meaning |
|------|---------|
| ✓ Env | Key configured via environment variable (cannot be changed) |
| ✓ Session | Key configured via your session |
| ○ | No key configured |

### BYOK API Endpoints

| Endpoint | Method | Description |
|----------|--------|-------------|
| `/api/providers/keys` | GET | Get status of all provider keys |
| `/api/providers/keys/set` | POST | Set a session API key (validates before storing) |
| `/api/providers/keys/clear` | POST | Clear a session API key |

### Security Considerations

- Keys are never logged or echoed
- Keys are session-scoped and cleared on logout or session expiry
- HTTPS is strongly recommended for production — see [HTTPS Configuration](advanced_setup_deploy.md#https-configuration-for-production)
