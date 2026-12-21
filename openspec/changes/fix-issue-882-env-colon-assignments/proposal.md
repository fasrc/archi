## Why

Issue #882 comes from round 2 of the Codex adversarial review of PR #877 (issue #871). The secret mask of the archi CLI collects the values of a deployment's `.env` file with python-dotenv, and python-dotenv reads only `KEY=value` lines. Docker Compose also reads a `KEY: value` line. On `origin/dev` `858fb007`:

- `src/cli/utils/redaction.py:101` `deployment_secret_values(deployment_dir)` reads `<deployment_dir>/.env` with `dotenv_values(env_file)` and `DotEnv(env_file, interpolate=False, encoding="utf-8").parse()` (`:119-123`).
- For the line `B: pa$word12345678`, python-dotenv 1.2.2 logs `python-dotenv could not parse statement starting at line 1` and gives no value. For `B:value12345678` (no space), it gives the key `B:value12345678` with no value.
- Callers: `archi restart`, `archi delete`, and the `create --force` and `evaluate --force` teardown.

Measured on the host with Docker Compose 5.6.1 (2026-12-21), with a one-service `compose.yaml` that refers to `${B}`:

- For `B: pa$word12345678`, `docker compose -p probe config` printed `The "word12345678" variable is not set. Defaulting to a blank string.` (4 times). `deployment_secret_values` gives `()` for that file, so neither the value nor the name is masked.
- For `B/C: slash12345678`, compose refused the file and printed `failed to read .../.env: line 1: unexpected character "/" in variable name "B/C: slash12345678"`. That error holds the value too.

archi writes the deployment `.env` with `KEY=value` lines only (`src/cli/managers/secrets_manager.py`, `write_env_file`), so a colon line comes from a hand edit. The likelihood is low; the impact is a secret, or a part of one, in CLI output.

## What Changes

- `src/cli/utils/redaction.py`: a new regex constant `_COLON_ASSIGNMENT` and a new private helper `_colon_assignment_values(text)`. The helper writes each `KEY: value` line of the text as `KEY=value`, and then python-dotenv reads the changed text in the interpolated and the literal form (design D1, D2). With no colon line, it gives no values (design D3).
- The same file, `deployment_secret_values`: one more item in the existing list of `.env` values, `*_colon_assignment_values(env_file.read_text(encoding="utf-8"))`, inside the same guarded block. The existing `_compose_variable_names` then adds each name after a `$` (design D4).
- Docs: one new sentence in the "Secret values in output" note under `archi create` in `docs/docs/cli_reference.md` (design D5).
- Tests: 6 new test functions (17 items) at the end of `tests/unit/test_redaction_compose_fragments.py`, one of them through `archi restart`. No existing test changes.

Out of scope, and recorded as observations for a human (design "Observations"): a line with `#` in its key, which compose prints whole in its error for the `=` form and the colon form alike (O1, older than this change), and the forms that #871 already left open, which a colon line shares with a `=` line (O2).

## Capabilities

### New Capabilities

None.

### Modified Capabilities

- `cli-secret-masking`: the values that the CLI reads from a deployment's own `.env` file also cover each `KEY: value` line, which compose reads as `KEY=value`. The capability is still only in the unarchived #862 change (`openspec/specs/cli-secret-masking/` does not exist on `origin/dev`), so the delta is one `ADDED` requirement with a name distinct from the requirements of #862, #864, #871 and #872.

## Impact

- Code: `src/cli/utils/redaction.py` (1 import, 1 regex constant, 1 private helper, 1 new line in `deployment_secret_values`).
- Tests: `tests/unit/test_redaction_compose_fragments.py` (17 new items; 28 in the file).
- Docs: 1 new sentence in `docs/docs/cli_reference.md`.
- Behavior: `archi restart`, `archi delete` and the `--force` teardown also show `[REDACTED]` where the value of a `KEY: value` line of the deployment's `.env` file, its literal or interpolated form, or a name of 8 or more characters after a `$` in it, occurs in compose output, in a warning, or in an error message.
