## Context

Line numbers are on `origin/dev` `2e9f7279`. In `src/interfaces/chat_app/app.py`,
`FlaskAppWrapper.__init__` starts at `:2774`, reads `self.chat_app_config` at `:2781`, sets
`SESSION_COOKIE_SAMESITE = "Lax"` at `:2796`, reads the auth flags at `:2828-2831`, and
registers the routes with `self.add_endpoint(...)` inside `__init__`: `/chat` at `:2912`,
`/api/get_chat_response` at `:2913-2918`, `/api/get_chat_response_stream` at `:2919-2924`,
`/terms` at `:2925`. `require_auth` is at `:3574`; it returns a 302 to `url_for("login")` for
a browser and a 401 JSON body when `is_api_request()` is true (`:3604`). The handlers `index`
and `terms` are at `:5002` and `:5010`. `is_api_request` is imported from `src.utils.rbac`
(`:121`) and lives at `src/utils/rbac/decorators.py:52`. `app.py` is black-clean and
isort-clean on `origin/dev` (checked by Loop 1 with black 24.10.0).

`tests/unit/test_require_auth.py` imports `app.py`, builds a bare wrapper with
`object.__new__(FlaskAppWrapper)` (`:41-51`), mounts the decorators on a minimal Flask app
(`:54-81`), and reads the `add_endpoint` calls with `ast` (`:246-300`). Its
`_guard_name` names the OUTERMOST call of the handler argument, so
`self.require_auth(self.require_terms(self.index))` still reads as `"require_auth"` and the
`/chat` and `/terms` checks in `TestGuardedPagesAreRegisteredThroughTheDecorators` pass with
no edits. Its `TestNoUnreachableStatementRemains` walks every function named
`decorated_function` in `app.py`; the new decorator must have no statement after an
unconditional `return`.

The `__init__` body is not run by any unit test (the real constructor needs a pipeline and a
database). New lines there are not covered; the tests below pin them by reading the source
with `ast` instead, and the logic they call is in `terms_gate.py`, which is fully covered.

## Goals / Non-Goals

**Goals:** with `services.chat_app.terms.require_acceptance: true`, the chat page and the two
chat API routes refuse a caller who has not accepted the current `terms.version`;
`POST /terms/accept` records acceptance in the session; `/terms` shows the configured
disclaimer and contact; a bad `terms` block stops the service at start; with no `terms`
block nothing changes.

**Non-Goals:** per-user acceptance in Postgres; a gate on `/v1` or on bearer-token clients;
`/terms` readable before sign-in; the welcome text in `script.js`; any other route (for
example `/api/like`); turning the gate on for FASRC.

## Decisions

### D1. `TermsSettings` and its validation (`terms_gate.py`)

```python
@dataclass(frozen=True)
class TermsSettings:
    require_acceptance: bool = False
    version: str | None = None
    disclaimer: str | None = None
    contact: str | None = None

    @classmethod
    def from_chat_app_config(cls, cfg: Mapping | None) -> "TermsSettings": ...
```

Rules, in this order (each error is a `ValueError` whose message contains the full key path):

1. `cfg` is `None`, or has no `terms` key, or `terms` is `None` → `TermsSettings()` (gate
   off, no disclaimer, no contact).
2. `terms` is not a `Mapping` → error naming `services.chat_app.terms`.
3. `require_acceptance`: absent or `None` → `False`; a `bool` → itself; anything else → error
   naming `services.chat_app.terms.require_acceptance`. A string `"true"` is truthy, so
   accepting it would turn the gate on by accident, and `"false"` would turn it on too.
4. `disclaimer`, `contact`: absent or `None` → `None`; a `str` → `value.strip()` or `None`
   when that is empty; anything else → error naming `services.chat_app.terms.disclaimer` (or
   `.contact`). The values are stored stripped.
5. `version`: when `require_acceptance` is `True`, a value that is absent, `None`, not a
   `str`, or empty after `strip()` → error naming `services.chat_app.terms.version`. A valid
   value is stored stripped. When `require_acceptance` is `False`, a string `version` is
   stored stripped (or `None` when blank) and a non-string is ignored as `None`; it has no
   effect.

Unknown keys inside `terms` are ignored (the same as the rest of `chat_app`).

### D2. Acceptance in the session (`terms_gate.py`)

```python
ACCEPTED_VERSION_KEY = "terms_accepted_version"

def has_accepted(session, settings) -> bool:
    if not settings.require_acceptance:
        return True
    return session.get(ACCEPTED_VERSION_KEY) == settings.version

def record_acceptance(session, settings) -> None:
    session[ACCEPTED_VERSION_KEY] = settings.version
```

A changed `version` makes `has_accepted` false for every earlier acceptance, so every user
is asked again. `session` is any mutable mapping; the app passes `flask.session`.

### D3. The refusal and the decorator

`terms_gate.terms_refusal(session, settings)` returns `None` when `has_accepted` is true.
Else, in a request context: when `is_api_request()` is true, it returns
`(jsonify({"error": "TermsNotAccepted", "message": "Accept the terms at /terms before you chat"}), 403)`;
otherwise `redirect(url_for("terms"))` (a 302). Import `is_api_request` from
`src.utils.rbac` (the same import `app.py` uses).

`app.py` gets a decorator method next to `require_auth`, the same shape:

```python
def require_terms(self, f):
    """Refuse a chat route until the caller accepts the current terms (#861)."""

    @wraps(f)
    def decorated_function(*args, **kwargs):
        refusal = terms_refusal(session, self.terms_settings)
        if refusal is not None:
            return refusal
        return f(*args, **kwargs)

    return decorated_function
```

`self.terms_settings` is read at request time, not captured at registration. The three chat
routes in `__init__` become `self.require_auth(self.require_terms(self.index))`,
`self.require_auth(self.require_terms(self.get_chat_response))` and
`self.require_auth(self.require_terms(self.get_chat_response_stream))`. `require_auth` is the
outer call, so it runs first: with auth on, a signed-out caller gets `/login` (or a 401) and
never the terms refusal.

### D4. Startup

In `__init__`, directly after `self.chat_app_config = ...` (`:2781`):

```python
self.terms_settings = TermsSettings.from_chat_app_config(self.chat_app_config)
```

A `ValueError` from it propagates out of the constructor, so `service_chat.py` stops at start
with a message that names the key. This line runs before any route is registered.

### D5. The accept route and the terms page

`terms_gate.accept_response(session, settings)`: when `settings.require_acceptance` is
false, `abort(404)`; when the posted form's `version` field is missing or differs from `settings.version`, return `redirect(url_for("terms"))` and record nothing (a form rendered for version A and posted after a redeploy to B must not accept B, which the user never saw; found by the post-PR review); else `record_acceptance(...)` and return `redirect(url_for("index"))`
(the `/chat` endpoint is named `"index"`). `app.py`:

```python
def terms_accept(self):
    return accept_response(session, self.terms_settings, request.form.get("version"))
```

registered in `__init__` directly after `/terms`:
`self.add_endpoint("/terms/accept", "terms_accept", self.require_auth(self.terms_accept), methods=["POST"])`.

`terms_gate.terms_page_context(session, settings)` returns exactly these keys:
`terms_disclaimer` (`settings.disclaimer`), `terms_contact` (`settings.contact`),
`terms_version` (`settings.version`), `terms_show_accept_form` (`settings.require_acceptance and not has_accepted(...)`). The
`terms` handler becomes
`return render_template("terms.html", **terms_page_context(session, self.terms_settings))`.

`terms.html`:

- After `<h1>`, `{% if terms_disclaimer %}` a section `<h3>Disclaimer</h3><p>{{ terms_disclaimer }}</p>` `{% endif %}`.
- Section 6: `please contact us at {{ terms_contact or "archi@mit.edu" }}.`
- At the end, before `</body>`, `{% if terms_show_accept_form %}` a
  `<form method="post" action="/terms/accept">` with a hidden field
  `<input type="hidden" name="version" value="{{ terms_version }}">`, the disclaimer again above the button when
  set (the issue: "shown on /terms and above the accept button"), and
  `<button type="submit">I accept the terms</button>` `{% endif %}`. The literal action
  matches `login.html:39` (`action="/login"`).
- No `|safe`. Flask autoescapes `.html` templates, so `<script>` in a value renders as
  `&lt;script&gt;`.

With no `terms` block the context is `None`, `None`, `None`, `False`: the page shows no disclaimer
section and no form, and section 6 still says `archi@mit.edu`.

### D6. Base-config render

In `src/cli/templates/base-config.yaml`, after the `max_tool_calls_per_turn` block
(`:214-217`), the same shape and the same 4-space indent as its neighbours:

```jinja
    {#- #861: the terms gate. Emitted only when declared, so an undeclared block keeps the gate off. #}
    {% if services.chat_app.terms is defined and services.chat_app.terms is not none %}
    terms: {{ services.chat_app.terms | tojson }}
    {% endif %}
```

`tojson` keeps `require_acceptance` a boolean and escapes `'`, `<`, `>` and `&` as `\u00XX`,
which a YAML double-quoted scalar decodes back to the same text.

### D7. Tests pin the wiring with `ast`

Because `__init__` does not run in unit tests, `tests/unit/test_terms_gate.py` reads
`app.py` with `ast` and asserts:

- each of `/chat`, `/api/get_chat_response`, `/api/get_chat_response_stream` is registered
  with a handler of the exact shape `self.require_auth(self.require_terms(self.<handler>))`
  (`index`, `get_chat_response`, `get_chat_response_stream`);
- `/terms/accept` is registered with `self.require_auth(self.terms_accept)` and
  `methods=["POST"]`;
- `/terms` is NOT wrapped in `require_terms` (a caller must be able to read the terms);
- `FlaskAppWrapper.__init__` assigns `self.terms_settings` from a call to
  `TermsSettings.from_chat_app_config(self.chat_app_config)`, and that assignment comes
  before the first `add_endpoint` call.

Each `ast` test gets a twin that feeds it a mutated source string and asserts it fails, so
the check cannot pass vacuously (the pattern of `test_an_undecorated_page_would_be_caught`,
`test_require_auth.py:296-300`).

## Risks / Trade-offs

- **Session lifetime.** Acceptance lasts as long as the Flask session cookie. `app.py` does
  not set `session.permanent`, so on `origin/dev` the cookie is a browser-session cookie: a
  user can be asked again after the browser closes. The issue's decision 2 ("once for each
  session") accepts this; this change does not alter session lifetime.
- **CSRF on `POST /terms/accept`.** `SESSION_COOKIE_SAMESITE = "Lax"` (`:2796`) means a
  cross-site POST carries no session cookie, so a third-party page cannot accept for a user.
  The worst case of a forged accept would be one skipped click; there is no CSRF token.
- **Auth off.** With auth off and the gate on, the gate still works: Flask gives an anonymous
  caller a signed session cookie. `/terms` and `/terms/accept` are behind `require_auth`,
  which lets everyone through when auth is off.
- **Text that contradicts the gate.** With the gate on, the page's last paragraph still says
  continued use counts as acceptance. Changing the upstream text is out of the issue's scope;
  the disclaimer section is the configurable part.
- **Config takes effect only after a redeploy** (the running config lives in Postgres). The
  docs section says so.
