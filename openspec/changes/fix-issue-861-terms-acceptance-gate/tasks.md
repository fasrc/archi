# Tasks — fix-issue-861-terms-acceptance-gate

## 0. Read first (no checkbox)

- **Design of record:** `design.md` (D1-D7) in this folder, and the requirements in
  `specs/chat-terms-acceptance/spec.md`. Issue #861 is the source; its "Decisions" are
  closed. Do not reopen them.
- **Scope.** Edit only these files:
  - `src/interfaces/chat_app/terms_gate.py` (new)
  - `src/interfaces/chat_app/app.py` (thin call sites only, design D3-D5)
  - `src/interfaces/chat_app/templates/terms.html`
  - `src/cli/templates/base-config.yaml`
  - `docs/docs/configuration.md`
  - `tests/unit/test_terms_gate.py` (new)
  - `tests/unit/test_base_config_terms_render.py` (new)
  - this `tasks.md`

  Do NOT edit `tests/unit/test_require_auth.py` (an acceptance criterion says it passes with
  no edits), `script.js`, `landing.html`, `/v1` or API-token code, `deploy/`, `config/`,
  `.github/`, any requirements file, or `proposal.md`, `design.md` or `spec.md` of this change.
- **Test harness for the chat app.** `tests/unit/test_require_auth.py:41-81` shows the
  pattern: `object.__new__(FlaskAppWrapper)` with only the attributes the code reads, and a
  minimal `Flask` app that mounts the decorators. Build the test app as
  `Flask(app_module.__name__)` (where `import src.interfaces.chat_app.app as app_module`):
  its root path is `src/interfaces/chat_app`, so `render_template("terms.html")` finds the
  real template (Loop 1 checked this). The CLAUDE.md line "`app.py` is not imported by unit
  tests" is out of date; `test_require_auth.py` imports it. Test the `app.py` call sites.
- **Run one test file:** `python -m pytest tests/unit/test_terms_gate.py -q` (and the other
  new file) from the repository root.
- **Gate.** Run `bash scripts/gate.sh` in the foreground, with no pipe, no redirect and no
  `&`, and wait for its exit status. Never end a turn while it or `git commit` runs. The
  pre-commit hook runs the same gate; commit only through the hook, never with `--no-verify`.
  `diff-cover` needs 80% patch coverage of `src/` lines. The new lines in
  `FlaskAppWrapper.__init__` are not run by any unit test; that is expected (design D7), and
  everything in `terms_gate.py` and in the `app.py` methods must be covered.
- **TDD.** Each checkbox below is ONE commit with the suite green. Write the tests first and
  run them to see them fail; then write the code; then run them to see them pass. The failing
  tests and the code that makes them pass go in the SAME commit; put the red run's failing
  test count (and one failing test name) and the green count in the commit body. Tick the box
  in the same commit as its work.
- Commit messages: short, lowercase, no `Co-Authored-By` trailer, no AI attribution. Use
  `git commit -F <file>` for a multi-line body, with the file OUTSIDE the repository
  (under `/tmp`).
- **If a step does not behave as a task says** (for example `test_require_auth.py` fails, or
  an `ast` check cannot find a call the design names), STOP: do not commit, put the tree back
  (`git checkout -- src tests docs`, and delete new untracked files you made), write what
  you saw under a "## Measurement" heading at the end of `design.md`, write the question in
  `docs/questions.md`, and exit.

## 1. Settings and acceptance (`terms_gate.py`)

- [x] 1.1 Red then green in one task. In the new `tests/unit/test_terms_gate.py`, write tests
      for design D1 and D2, and run them to see them fail (the module does not exist yet):
      - `test_absent_block_is_disabled`: `from_chat_app_config({})`, `({"terms": None})` and
        `(None)` each give `TermsSettings()` with `require_acceptance is False`, and
        `has_accepted({}, settings)` is `True`.
      - an enabled block `{"require_acceptance": True, "version": " 2026-12 ", "disclaimer":
        " D ", "contact": " C "}` gives `version == "2026-12"`, `disclaimer == "D"`,
        `contact == "C"`.
      - parametrized `ValueError` cases, each asserting the full key path is in
        `str(exc)`: `{"require_acceptance": True}`, `version: None`, `version: ""`,
        `version: "   "`, `version: 2026` (not a string) → `services.chat_app.terms.version`;
        `terms: "yes"` and `terms: ["a"]` → `services.chat_app.terms`;
        `require_acceptance: "true"` and `require_acceptance: 1` (with a valid version) →
        `services.chat_app.terms.require_acceptance`; `disclaimer: 5` →
        `services.chat_app.terms.disclaimer`; `contact: ["x"]` →
        `services.chat_app.terms.contact`. Match the path with
        `pytest.raises(ValueError, match=re.escape(path))`, and for `services.chat_app.terms`
        also assert that none of the four sub-key paths (`services.chat_app.terms.version`,
        `.require_acceptance`, `.disclaimer`, `.contact`) is in the message, so the cases
        cannot pass on the same message.
      - `require_acceptance: False` with no `version` is valid and disabled;
        `disclaimer: "   "` gives `disclaimer is None`.
      - `has_accepted`: `False` for an empty session when enabled; `True` after
        `record_acceptance(session, settings)` on a plain `dict`, which sets
        `session["terms_accepted_version"] == settings.version`; `False` for a session that
        holds `"A"` when the version is `"B"`.
      Then create `src/interfaces/chat_app/terms_gate.py` with a module docstring that names
      #861, `ACCEPTED_VERSION_KEY = "terms_accepted_version"`, the frozen dataclass
      `TermsSettings` and `from_chat_app_config` exactly as design D1 says (the rule order
      matters), and `has_accepted` and `record_acceptance` as design D2 says. Run the file
      green. Tick this box. Run `bash scripts/gate.sh` in the foreground and wait for exit 0.
      Commit only when the gate is green. Message first line:
      `feat(chat): terms gate settings and session acceptance (#861)`.

## 2. The gate on the three chat routes

- [x] 2.1 Red then green in one task. Add to `tests/unit/test_terms_gate.py`, run, see them
      fail, then write the code (design D3, D4, D7):
      - A `_wrapper(settings, auth_enabled=True)` helper (`object.__new__(FlaskAppWrapper)`,
        `auth_enabled`, `sso_enabled = False`, `terms_settings = settings`) and an `_app`
        helper on `Flask(app_module.__name__)` with `secret_key` set that registers
        `/login` (endpoint `login`), `/chat` (endpoint `index`),
        `POST /api/get_chat_response` and `POST /api/get_chat_response_stream`, each chat
        route as `wrapper.require_auth(wrapper.require_terms(<view>))`, and a stub `/terms`
        (endpoint `terms`, returns `("terms page", 200)`) so `url_for("terms")` resolves.
        Make each chat view record that it ran (for example append to a list).
      - Gate off (`TermsSettings()`), signed in: `GET /chat` is 200; both API routes,
        posted with `json={}`, are 200 and never 403.
      - Gate on, signed in, not accepted: `GET /chat` is 302 with `Location` ending `/terms`;
        each API route is 403 with `get_json()` equal to
        `{"error": "TermsNotAccepted", "message": "Accept the terms at /terms before you chat"}`,
        and its view did not run.
      - Gate on, auth on, signed out: `GET /chat` is 302 with `Location` ending `/login`.
        Gate on, auth on, signed out, `POST /api/get_chat_response` with `json={}` is 401
        (the `require_auth` answer, not the terms 403).
      - Gate on, session `terms_accepted_version` set to the version: `GET /chat` is 200.
        Set to `"A"` with version `"B"`: 302 to `/terms`.
      - Gate on, auth OFF, not accepted: `GET /chat` is 302 to `/terms` (the gate does not
        depend on auth).
      - `ast` checks on `Path(app_module.__file__).read_text()`, comparing
        `ast.unparse(<handler argument>)`: `/chat` →
        `self.require_auth(self.require_terms(self.index))`; `/api/get_chat_response` →
        `self.require_auth(self.require_terms(self.get_chat_response))`;
        `/api/get_chat_response_stream` →
        `self.require_auth(self.require_terms(self.get_chat_response_stream))`; `/terms` →
        `self.require_auth(self.terms)` (it stays readable before acceptance). Give the
        check a twin that feeds it
        `self.add_endpoint("/chat", "index", self.require_auth(self.index))` and asserts the
        check fails (`pytest.raises(AssertionError)` around a helper that asserts).
      - `ast` check on `FlaskAppWrapper.__init__`: the line number of the assignment to
        `self.chat_app_config` < the line number of the assignment
        `self.terms_settings = TermsSettings.from_chat_app_config(self.chat_app_config)`
        (compare with `ast.unparse`) < the line number of the first `add_endpoint` call in
        `__init__`. Give it a twin on a small source string with the order swapped.
      - `assert app_module.TermsSettings is terms_gate.TermsSettings` (`__init__` does not
        run in tests, so this is the only check that the import exists).
      Then: in `terms_gate.py` add `terms_refusal(session, settings)` (design D3; import
      `is_api_request` from `src.utils.rbac`, and `jsonify`, `redirect`, `url_for` from
      `flask`). In `app.py`, import `TermsSettings` and `terms_refusal` from
      `src.interfaces.chat_app.terms_gate`; add the line of design D4 directly after
      `self.chat_app_config = ...` (`:2781`); add the method `require_terms` directly after
      `require_auth` (design D3; its inner function is named `decorated_function` and has no
      statement after an unconditional `return`); wrap the three chat routes as design D3
      says. Run `python -m pytest tests/unit/test_terms_gate.py tests/unit/test_require_auth.py -q`
      green, with `test_require_auth.py` unedited. Tick this box. Run
      `bash scripts/gate.sh` in the foreground and wait for exit 0. Commit only when the gate
      is green. Message first line: `feat(chat): gate the chat routes on terms acceptance (#861)`.

## 3. The accept route and the terms page

- [x] 3.1 Red then green in one task. Add to `tests/unit/test_terms_gate.py`, run, see them
      fail, then write the code (design D5):
      - In `_app`, replace the stub `/terms` with `wrapper.require_auth(wrapper.terms)` and
        register `POST /terms/accept` (endpoint `terms_accept`) as
        `wrapper.require_auth(wrapper.terms_accept)`. Keep the task 2.1 tests green.
      - Gate on (version `"2026-12"`), signed in: `POST /terms/accept` is 302 with
        `Location` ending `/chat`; the session (read with `client.session_transaction()`)
        holds `terms_accepted_version == "2026-12"`; the next `GET /chat` is 200.
      - Gate off: `POST /terms/accept` is 404 and the session has no
        `terms_accepted_version`.
      - `GET /terms` with gate off and no disclaimer or contact: the body contains
        `archi@mit.edu` and the section 5 text `for informational purposes only`, and does
        not contain `/terms/accept` and does not contain `<form`.
      - Gate on, not accepted: the body contains `action="/terms/accept"` and
        `method="post"`. After `POST /terms/accept`, `GET /terms` does not contain
        `/terms/accept`.
      - `disclaimer` and `contact` both `"<script>alert(1)</script>"` (gate on, not
        accepted, so the disclaimer renders twice): the body contains
        `&lt;script&gt;alert(1)&lt;/script&gt;`, does not contain
        `<script>alert(1)</script>`, and does not contain `archi@mit.edu`.
      - A plain disclaimer `"Archi is a supplemental source of information."` (gate off):
        the body contains it once and contains no form.
      - `terms_page_context` unit test: returns exactly the keys `terms_disclaimer`,
        `terms_contact`, `terms_show_accept_form`.
      - `ast` check: `/terms/accept` is registered with
        `self.require_auth(self.terms_accept)` and the keyword `methods` whose
        `ast.unparse` is `['POST']`.
      - Search `src/interfaces/chat_app/templates/terms.html` text: it does not contain
        `|safe` or `| safe`.
      Then: add `terms_page_context` and `accept_response` to `terms_gate.py` (import
      `abort` from `flask`); in `app.py`, import them, change the `terms` handler and add
      the `terms_accept` handler directly after it (design D5), and register
      `/terms/accept` directly after `/terms`; change `terms.html` as design D5 says. Run
      `python -m pytest tests/unit/test_terms_gate.py tests/unit/test_require_auth.py -q`
      green. Tick this box. Run `bash scripts/gate.sh` in the foreground and wait for exit
      0. Commit only when the gate is green. Message first line:
      `feat(chat): accept route and configurable disclaimer on the terms page (#861)`.

## 4. Config render and docs

- [ ] 4.1 Red then green in one task. Create `tests/unit/test_base_config_terms_render.py`
      with the `_render(chat_app)` helper copied from
      `tests/unit/test_base_config_chat_agent_knobs_render.py:22-31` and these tests; run,
      see the round-trip test fail:
      - `terms` declared as
        `{"require_acceptance": True, "version": "2026-12", "disclaimer": "It's <b>a</b> & \"b\": c", "contact": "help@example.org"}`
        renders to an equal mapping, and `require_acceptance is True`.
      - `{"recursion_limit": 50}` (undeclared) and `{"terms": None}` both render with no
        `terms` key.
      Then add the block of design D6 to `src/cli/templates/base-config.yaml` directly after
      the `max_tool_calls_per_turn` block (`:214-217`). Run the new file and
      `tests/unit/test_base_config_chat_agent_knobs_render.py` green. Tick this box. Run
      `bash scripts/gate.sh` in the foreground and wait for exit 0. Commit only when the gate
      is green. Message first line: `feat(config): render services.chat_app.terms (#861)`.

- [ ] 4.2 Docs. In `docs/docs/configuration.md`, section `### services.chat_app` (`:298`),
      add one table row after `auth.enabled`: `terms.require_acceptance` | bool | `false` |
      Ask users to accept the terms before they chat (see below). Then add a section
      `#### services.chat_app.terms` directly before `#### services.chat_app.auth` that
      gives: the YAML shape from issue #861 ("Config shape"); what the gate does (the three
      routes, the 302 to `/terms` for a browser, the 403 `TermsNotAccepted` JSON body for an
      API caller, auth first); that acceptance lives in the session as
      `terms_accepted_version` and that a new `version` asks every user again; that
      `disclaimer` and `contact` show on `/terms` when set and the page keeps its current
      text when they are not; the start-up refusals with their key paths (spec requirement
      "refuse to start"); that the gate does not cover `/v1` or API-token clients; and that
      a change takes effect only after a redeploy, because the running config lives in
      Postgres. Write each claim only if a test or the code in this branch shows it. Tick
      this box. Run `bash scripts/gate.sh` in the foreground and wait for exit 0. Commit
      only when the gate is green. Message first line:
      `docs(config): document services.chat_app.terms (#861)`.

## 5. Verify, push, and open the PR

- [ ] 5.1 Run `python -m pytest tests/unit/test_terms_gate.py tests/unit/test_base_config_terms_render.py tests/unit/test_require_auth.py -q`
      and confirm it passes. Run `git diff origin/dev...HEAD --stat` (three dots) and
      confirm it lists ONLY the files in section 0 "Scope" and files under
      `openspec/changes/fix-issue-861-terms-acceptance-gate/`; it must NOT list
      `tests/unit/test_require_auth.py`. Remove any other file this branch added (nothing
      under `docs/` except `docs/docs/configuration.md`). If `command -v openspec` finds the
      CLI, run `openspec validate fix-issue-861-terms-acceptance-gate --strict` and confirm
      it passes; if not, skip it (Loop 1 validated the change on the host). Tick this box,
      commit the tick through the hook (message: `mark #861 tasks complete`), then push and
      open the PR, so the push carries every commit. Push with
      `git push -u origin fix/issue-861-terms-acceptance-gate`. Open the PR with
      `gh pr create --repo fasrc/archi --base dev --head fix/issue-861-terms-acceptance-gate`,
      the title `feat(chat): opt-in terms acceptance gate with a configurable disclaimer (#861)`,
      and `Closes #861` in the BODY (not the title). Pass the body with a file under `/tmp`;
      do NOT commit a PR-body file to the repository. In the body: each acceptance criterion
      of #861 with the test that proves it; the "Additions beyond the issue text" from
      `proposal.md`; the design "Risks / Trade-offs"; the note that the new lines in
      `FlaskAppWrapper.__init__` are pinned by `ast` tests, not run; and the operator step
      after merge (turn the gate on in the deployment config, then redeploy). No
      `Co-Authored-By` trailer. Do not merge.
