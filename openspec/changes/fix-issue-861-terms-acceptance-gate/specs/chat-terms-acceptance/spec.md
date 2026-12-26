## ADDED Requirements

### Requirement: With no `services.chat_app.terms` block the chat app SHALL behave exactly as it did before the terms gate existed

When `services.chat_app.terms` is absent or null, every chat page and chat API response MUST be unchanged, the terms page MUST keep its current text (including the contact `archi@mit.edu`) and show no accept form, `POST /terms/accept` MUST return 404, and the rendered base config MUST contain no `terms` key.

#### Scenario: Signed-in user with no terms block

- **WHEN** auth is on, the user is signed in, and the config has no `terms` block
- **THEN** `GET /chat` returns 200
- **AND** `POST /api/get_chat_response` and `POST /api/get_chat_response_stream` never return 403

#### Scenario: Terms page and accept route with no terms block

- **WHEN** the config has no `terms` block
- **THEN** `GET /terms` contains `archi@mit.edu` and no form that posts to `/terms/accept`
- **AND** `POST /terms/accept` returns 404 and writes nothing to the session

#### Scenario: Rendered config with no terms block

- **WHEN** `base-config.yaml` renders with a `chat_app` block that declares no `terms`, or declares `terms: null`
- **THEN** the rendered `services.chat_app` has no `terms` key

### Requirement: When `services.chat_app.terms.require_acceptance` is true the chat page and the two chat API routes SHALL refuse a caller who has not accepted the current terms version

The gate MUST apply to `/chat`, `/api/get_chat_response` and `/api/get_chat_response_stream`, and to no other route. A browser request MUST get a 302 to `/terms`. An API request (`is_api_request()` true) MUST get a 403 with the JSON body `{"error": "TermsNotAccepted", "message": "Accept the terms at /terms before you chat"}`. Authentication MUST be checked first: with auth on, a signed-out caller MUST get the same response `require_auth` gives today and never the terms refusal. A caller has accepted when `session["terms_accepted_version"]` equals the configured `terms.version`.

#### Scenario: Browser request before acceptance

- **WHEN** the gate is on and the signed-in user has not accepted
- **THEN** `GET /chat` returns a 302 whose `Location` ends with `/terms`

#### Scenario: API requests before acceptance

- **WHEN** the gate is on and the signed-in user has not accepted
- **THEN** `POST /api/get_chat_response` and `POST /api/get_chat_response_stream` each return 403 with the JSON body `{"error": "TermsNotAccepted", "message": "Accept the terms at /terms before you chat"}`
- **AND** the route handler does not run

#### Scenario: Auth outranks terms

- **WHEN** the gate is on, auth is on, and the user is signed out
- **THEN** `GET /chat` returns a 302 whose `Location` ends with `/login`

#### Scenario: A new terms version asks again

- **WHEN** the session holds `terms_accepted_version` `"A"` and the configured version is `"B"`
- **THEN** `GET /chat` returns a 302 to `/terms`

#### Scenario: The routes are registered through the gate

- **WHEN** `app.py` is read
- **THEN** each of the three chat routes is registered with the handler `self.require_auth(self.require_terms(self.<handler>))`, and `/terms` is not wrapped in `require_terms`

### Requirement: `POST /terms/accept` SHALL record acceptance of the current terms version in the session when the gate is on

The route MUST be registered behind `require_auth` for the POST method only. The accept form MUST carry the `terms.version` that the page was rendered for, in a field named `version`. With the gate on and a posted `version` equal to the configured `terms.version`, it MUST set `session["terms_accepted_version"]` to that version and return a 302 to `/chat`; the next request to a gated route MUST then pass the gate. With the gate on and a posted `version` that is missing or different, it MUST NOT write the session and MUST return a 302 to `/terms`. With the gate off, it MUST return 404.

#### Scenario: Accept, then chat

- **WHEN** the gate is on with version `"2026-12"` and the signed-in user posts `version` `"2026-12"` to `/terms/accept`
- **THEN** the response is a 302 whose `Location` ends with `/chat`
- **AND** the session holds `terms_accepted_version` `"2026-12"`
- **AND** the next `GET /chat` returns 200

#### Scenario: A form rendered for an earlier version does not accept

- **WHEN** the gate is on with version `"2026-12"` and the signed-in user posts `version` `"2026-11"`, or no `version`, to `/terms/accept`
- **THEN** the response is a 302 whose `Location` ends with `/terms`
- **AND** the session holds no `terms_accepted_version`

### Requirement: The terms page SHALL show the configured disclaimer and contact escaped, and an accept form only to a caller who still has to accept

When `terms.disclaimer` is set, `/terms` MUST show it as its own section near the top, and again above the accept button when the form shows. When `terms.contact` is set, section 6 MUST show it in place of `archi@mit.edu`. Both values MUST be HTML-escaped; the template MUST NOT use `|safe`. The accept form (posting to `/terms/accept`) MUST show only when the gate is on and the caller has not accepted the current version.

#### Scenario: Script text in the disclaimer and contact

- **WHEN** `terms.disclaimer` and `terms.contact` each contain `<script>alert(1)</script>`
- **THEN** `/terms` contains `&lt;script&gt;alert(1)&lt;/script&gt;` and does not contain `<script>alert(1)</script>`

#### Scenario: The accept form

- **WHEN** the gate is on and the caller has not accepted
- **THEN** `/terms` contains a form that posts to `/terms/accept`
- **AND** after the caller accepts, `/terms` no longer contains that form

### Requirement: The chat app SHALL refuse to start on a `terms` block that is not valid

`TermsSettings.from_chat_app_config` MUST run in `FlaskAppWrapper.__init__` before any route is registered, and MUST raise a `ValueError` whose message names the full key path for each of these: `require_acceptance: true` with a `version` that is missing, null, not a string, or empty after trimming whitespace (`services.chat_app.terms.version`); a `terms` value that is not a mapping (`services.chat_app.terms`); a `require_acceptance` value that is not a boolean or null (`services.chat_app.terms.require_acceptance`); a `disclaimer` or `contact` value that is not a string or null (`services.chat_app.terms.disclaimer`, `services.chat_app.terms.contact`).

#### Scenario: Missing version

- **WHEN** `terms` is `{"require_acceptance": true}` or `{"require_acceptance": true, "version": "  "}`
- **THEN** `TermsSettings.from_chat_app_config` raises a `ValueError` whose message contains `services.chat_app.terms.version`

#### Scenario: String instead of a boolean

- **WHEN** `terms` is `{"require_acceptance": "true", "version": "1"}`
- **THEN** `TermsSettings.from_chat_app_config` raises a `ValueError` whose message contains `services.chat_app.terms.require_acceptance`

### Requirement: A declared `services.chat_app.terms` block SHALL reach the rendered base config unchanged

`base-config.yaml` MUST emit `terms` only when it is declared and not null, with `tojson`, so `require_acceptance` stays a boolean and string values keep every character.

#### Scenario: Declared block round-trips

- **WHEN** `base-config.yaml` renders with `terms` `{"require_acceptance": true, "version": "2026-12", "disclaimer": "It's <b>a</b> & \"b\": c", "contact": "help@example.org"}`
- **THEN** the rendered `services.chat_app.terms` equals that mapping, and `require_acceptance` is the boolean `true`
