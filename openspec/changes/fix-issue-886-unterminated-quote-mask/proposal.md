## Why

Issue #886 comes from round 2 of the Codex adversarial review of PR #885 (issue #882). The secret mask of the archi CLI collects the values of a deployment's `.env` file with python-dotenv. For a statement whose quoted value has no closing quote, python-dotenv 1.2.2 gives an error statement with no key and no value (`dotenv/parser.py`, `parse_binding`). Docker Compose refuses the same file and prints the first line of that value in its error. On `origin/dev` `802ca38d`:

- `src/cli/utils/redaction.py:152` `deployment_secret_values(deployment_dir)` reads `<deployment_dir>/.env` with `dotenv_values(env_file)`, `DotEnv(env_file, interpolate=False, encoding="utf-8").parse()` and `_colon_assignment_values(...)` (`:170-175`). None of the three gives a value for `B="unterm12345678`.
- Measured on the host, 2026-12-22: for a `.env` file with `A=first12345678`, `B="unterm12345678` and `C=ok`, `deployment_secret_values` returns `('first12345678',)`, and `mask_secret_values('failed to read .env: line 2: unterminated quoted value "unterm12345678', values)` returns the text unchanged.
- Docker Compose 5.6.1 `docker compose config` with that file printed `failed to read <dir>/.env: line 4: unterminated quoted value "unterm12345678`. It printed the same form for 14 other line forms (design "Probe", rows 2-15), including `B: "unterm12345678` and `B:"unterm12345678`.
- Callers: `archi delete` (`src/cli/cli_main.py:535`), `archi restart` with no `--config` (`:749`), and the `--force` teardown of `archi create` and `archi evaluate` (`src/cli/utils/helpers.py:316`, `remove_existing_deployment`). Each one logs or returns compose stderr with the mask applied.

archi writes the deployment `.env` with `KEY=value` lines (`src/cli/managers/secrets_manager.py:220`, `write_env_file`), so an unclosed quote comes from a hand edit, or from a value that starts with a quote. The likelihood is low; the impact is a secret, or its first line, in CLI output.

## What Changes

- `src/cli/utils/redaction.py`: a new regex constant `_UNTERMINATED_QUOTE` and a new private helper `_unterminated_quote_values(text)`. The helper writes each `KEY: value` statement as `KEY=value` with the existing `_rewrite_colon_assignments`, reads the statements of the result with `dotenv.parser.parse_stream`, and for each error statement that starts as an assignment whose value opens with a quote, collects the text after that quote up to the end of the line (design D1-D3).
- The same file, `deployment_secret_values`: one more item in the existing list of `.env` values, `*_unterminated_quote_values(env_file.read_text(encoding="utf-8"))`, inside the same guarded block (design D4).
- Docs: one new sentence in the "Secret values in output" note under `archi create` in `docs/docs/cli_reference.md` (design D5).
- Tests: 4 new test functions (14 items) at the end of `tests/unit/test_redaction_compose_fragments.py`, one of them through `archi restart`. No existing test changes.

Out of scope, and recorded as an observation for a human (design "Observations"): a closed quote with more text after it on the same line (`B="closed12345678" trailing`), which compose reads as `closed12345678` and python-dotenv does not read at all (O1, older than this change).

## Capabilities

### New Capabilities

None.

### Modified Capabilities

- `cli-secret-masking`: the values that the CLI reads from a deployment's own `.env` file also cover the first line of each quoted value that has no closing quote. The capability is still only in the unarchived #862 change (`openspec/specs/cli-secret-masking/` does not exist on `origin/dev`), so the delta is one `ADDED` requirement with a name distinct from the requirements of #862, #864, #871, #872 and #882.

## Impact

- Code: `src/cli/utils/redaction.py` (1 regex constant, 1 private helper, 1 new line in `deployment_secret_values`). No new import and no new dependency.
- Tests: `tests/unit/test_redaction_compose_fragments.py` (14 new items; 44 in the file).
- Docs: 1 new sentence in `docs/docs/cli_reference.md`.
- Behavior: `archi restart`, `archi delete` and the `--force` teardown also show `[REDACTED]` where the first line of an unclosed quoted value of the deployment's `.env` file (8 or more characters) occurs in compose output, in a warning, or in an error message.
