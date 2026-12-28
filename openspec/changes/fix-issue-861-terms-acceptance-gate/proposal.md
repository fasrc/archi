## Why

Issue #861. An operator task from 2026-03-05 asks that archi users accept the terms before
they chat, and that the terms page say: "Archi is a supplemental source of information and
should not be treated as a replacement for a FASRC facilitator. Users should be encouraged to
validate responses by going to the original source."

On `origin/dev` `2e9f7279`, `src/interfaces/chat_app/templates/terms.html` is the upstream
page with no changes: section 5 says only "for informational purposes only", section 6 gives
`archi@mit.edu`, and the last paragraph says that continued use counts as acceptance. Nothing
records acceptance and nothing checks for it. `/chat` (`app.py:2912`),
`/api/get_chat_response` (`:2913-2918`) and `/api/get_chat_response_stream` (`:2919-2924`)
answer every signed-in caller (or every caller, with auth off). The disclaimer text is
FASRC-specific, so it must be config, not template text, and the gate must be off unless a
deployment turns it on.

## What Changes

- New module `src/interfaces/chat_app/terms_gate.py`:
  - `TermsSettings`, a frozen dataclass, and `TermsSettings.from_chat_app_config(cfg)`, which
    reads `services.chat_app.terms` and validates it at startup.
  - `has_accepted(session, settings)` and `record_acceptance(session, settings)`. Acceptance
    is `session["terms_accepted_version"]` in the Flask signed-cookie session.
  - `terms_refusal(session, settings)`: `None` when the caller can chat; else a 302 to
    `/terms` for a browser, or a 403 JSON body for an API caller (`is_api_request()`).
  - `terms_page_context(session, settings)`, the values `terms.html` renders.
  - `accept_response(session, settings)`: 404 when the gate is off; else it records the
    acceptance and sends a 302 to `/chat`.
- `src/interfaces/chat_app/app.py`, thin call sites only:
  - `__init__` sets `self.terms_settings` from `self.chat_app_config`, so a bad `terms` block
    stops the chat service at start with a `ValueError`.
  - A new decorator method `FlaskAppWrapper.require_terms`, the same shape as `require_auth`.
  - The three chat routes become `self.require_auth(self.require_terms(<handler>))`. Auth
    runs first, so a signed-out user still goes to `/login`.
  - New route `POST /terms/accept` (endpoint `terms_accept`) behind `require_auth`.
  - The `terms` handler passes `terms_page_context(...)` to `render_template`.
- `terms.html`: an optional disclaimer section near the top, an optional contact in section 6
  (default `archi@mit.edu`), and an accept form (posts to `/terms/accept`) that shows only
  when the gate is on and the caller has not accepted the current version. Autoescape stays
  on; no `|safe`.
- `src/cli/templates/base-config.yaml`: emit `terms` only when declared and not null, with
  `tojson`, the same as `max_tool_calls_per_turn` (`:214-217`).
- `docs/docs/configuration.md`: the `terms.*` rows in the `services.chat_app` table and a new
  `#### services.chat_app.terms` section.

**Additions beyond the issue text** (validation of the issue's own config shape, so that a
typo fails at start and does not silently leave the gate off or on):

1. A `terms` value that is not a mapping raises `ValueError` naming `services.chat_app.terms`.
2. A `require_acceptance` value that is not a boolean (for example the string `"true"`, which
   is truthy) raises `ValueError` naming `services.chat_app.terms.require_acceptance`. Absent
   or `null` means `false`.
3. A `version` that is not a string, or is only whitespace, counts as empty when
   `require_acceptance` is `true` (the issue's `ValueError` naming
   `services.chat_app.terms.version`).
4. `disclaimer` or `contact` that is not a string raises `ValueError` naming that key. An
   empty or whitespace-only string counts as unset, so the page keeps its current text.

**Deviation from the issue text:** the issue's "Commands" section names the branch
`feat/terms-acceptance-gate`; the nightly run uses `fix/issue-861-terms-acceptance-gate`.

## Capabilities

### New Capabilities

- `chat-terms-acceptance`: an opt-in terms gate in front of the chat page and the two chat
  API routes, with a configurable disclaimer and contact on the terms page.

### Modified Capabilities

(none)

## Impact

- Code: `src/interfaces/chat_app/terms_gate.py` (new), `src/interfaces/chat_app/app.py`
  (thin call sites), `src/interfaces/chat_app/templates/terms.html`,
  `src/cli/templates/base-config.yaml`.
- Tests: `tests/unit/test_terms_gate.py` (new), `tests/unit/test_base_config_terms_render.py`
  (new). `tests/unit/test_require_auth.py` passes with no edits.
- Docs: `docs/docs/configuration.md`.
- Behavior with no `terms` block: unchanged. Every page, every response and the rendered
  config stay as they are today.
- Not touched: `/v1`, the API-token routes, `script.js` (the welcome text), `deploy/`,
  `config/`, `.github/workflows/`. Turning the gate on for FASRC is an operator step in the
  private deployment config after the merge, and a redeploy, because the running config lives
  in Postgres.
