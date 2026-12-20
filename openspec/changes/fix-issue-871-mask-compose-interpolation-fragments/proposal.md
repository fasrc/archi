## Why

Issue #871 comes from round 2 of the review of PR #870 (issue #864). The secret mask of the archi CLI replaces each **whole** known value with `[REDACTED]`. Docker Compose interpolates `$NAME` and `${NAME}` inside a `.env` value, and its warning for an unset name quotes that name, which is a part of the value. On `origin/dev` `5ad9afb2`:

- `src/cli/utils/redaction.py:83` `deployment_secret_values(deployment_dir)` reads `<deployment_dir>/.env` with `dotenv_values(env_file)` (`:98`), which interpolates. It collects only the interpolated form of each value.
- `:26` `secret_values_to_mask` keeps each value of 8 or more characters (`MIN_SECRET_LENGTH = 8`, `:23`), and `:45` `mask_secret_values` replaces whole values only.
- Callers: `archi restart` (`src/cli/cli_main.py:727`), `archi delete` (`:518`), and the `create --force` and `evaluate --force` teardown (`src/cli/utils/helpers.py:345`).

Measured on the host with Docker Compose 5.6.1 and python-dotenv 1.2.2:

- **Gap 1.** For a `.env` file that holds `B=pa$word12345678`, `docker compose config` prints `The "word12345678" variable is not set. Defaulting to a blank string.` `word12345678` is 12 of the 15 characters of the value, and the mask does not replace it.
- **Gap 2.** For `C=raw${UNSET_X}tail12345`, `dotenv_values` gives `rawtail12345`, and `dotenv_values(path, interpolate=False)` gives `raw${UNSET_X}tail12345`. Only the first form is collected, so a message that quotes the literal value (for example compose's `Invalid template: "..."`) is not masked.

## What Changes

- `src/cli/utils/redaction.py` `deployment_secret_values`: collect the values of `dotenv_values(env_file)` and of `dotenv_values(env_file, interpolate=False)`, inside the same guarded block as before (design D1).
- The same function: for each collected `.env` value, also collect each name that compose interpolates, the identifier after `$` or `${` (regex `\$\{?([A-Za-z_][A-Za-z0-9_]*)`), through a new private helper `_compose_variable_names`. The existing `secret_values_to_mask` drops a name shorter than 8 characters, so the 8-character minimum stays (design D2).
- Docs: the "Secret values in output" note under `archi create` in `docs/docs/cli_reference.md` says which parts after a `$` are masked, for which commands, and which forms can still show (design D5).
- Tests: 1 new file, `tests/unit/test_redaction_compose_fragments.py` (9 items, one of them through `archi restart`). No existing test changes.

Out of scope (the issue's list, kept): compose changes a secret that holds `$` at run time, so the container receives a changed value. Also out of scope, and recorded as candidate follow-ups for a human (design "Observations"): the message part of a `${NAME:?message}` value (O1), and the `--env-file` values of `archi create` and `archi evaluate`, which do not come from `deployment_secret_values` (O2).

## Capabilities

### New Capabilities

None.

### Modified Capabilities

- `cli-secret-masking`: the values that the CLI reads from a deployment's own `.env` file also cover the literal form of each value and each name of 8 or more characters that compose reads after a `$`. The capability is still in the unarchived #862 change (`openspec/specs/cli-secret-masking/` does not exist on `origin/dev`), so the delta is one `ADDED` requirement with a name distinct from the requirements of #862 and #864.

## Impact

- Code: `src/cli/utils/redaction.py` (1 import, 1 regex constant, 1 private helper, 1 changed block in `deployment_secret_values`).
- Tests: `tests/unit/test_redaction_compose_fragments.py` (9 items).
- Docs: 1 changed sentence, and 2 new sentences, in `docs/docs/cli_reference.md`.
- Behavior: `archi restart`, `archi delete` and the `--force` teardown also show `[REDACTED]` where the literal form of a `.env` value, or a name of 8 or more characters after a `$` in a `.env` value, occurs in compose output, in a warning, or in an error message. A variable name of 8 or more characters that a `.env` value refers to (for example `PG_PASSWORD_1` in `${PG_PASSWORD_1}`) is masked too, wherever it occurs (design D2).
