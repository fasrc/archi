## Context

Issue #862 (PR #865) added `src/cli/utils/redaction.py`, and issue #864 (PR #870) gave its values to `archi delete`. The design of record for the mask is `openspec/changes/fix-issue-862-mask-secret-values/design.md`. This change keeps `mask_secret_values` and `secret_values_to_mask` as they are, and changes only the values that `deployment_secret_values` collects from a deployment's `.env` file.

Line numbers below are on `origin/dev` `5ad9afb2`.

## Goals / Non-Goals

**Goals:** for each caller of `deployment_secret_values` (`archi restart`, `archi delete`, the `--force` teardown), mask the name of 8 or more characters that compose quotes after a `$` in a `.env` value (gap 1), and mask the literal form of each `.env` value as well as its interpolated form (gap 2).

**Non-Goals:** a change to `mask_secret_values`, `secret_values_to_mask`, `CommandRunner` or `DeploymentManager`; the `--env-file` values of `create` and `evaluate` (O2); the run-time change of a secret that holds `$` (O3); the `.env` format.

## Decisions

### D1. Collect both dotenv forms, in the existing guarded block

`deployment_secret_values` reads the `.env` file twice: `dotenv_values(env_file)` (interpolated) and `dotenv_values(env_file, interpolate=False)` (literal). Both reads are inside the existing `try` (`redaction.py:96-102`), so an unreadable file still gives no `.env` values and one warning that names the file. The existing test `test_an_unreadable_env_file_is_skipped_with_a_warning` (`tests/unit/test_cli_redaction.py`) patches `dotenv_values` to raise, and it stays green without a change. `secret_values_to_mask` already removes duplicates, so a value without `$` is kept once (test `test_a_value_without_a_dollar_is_kept_once`).

The cost is one more read of a small local file, on a path that runs once for each CLI command. The issue accepts it.

### D2. Collect each name after a `$`, and let the existing filter apply the 8-character minimum

A new private helper `_compose_variable_names(values)` returns each match of `\$\{?([A-Za-z_][A-Za-z0-9_]*)` in each string value. It skips a value that is not a string: `dotenv_values` gives `None` for a key with no `=` (`KEY_ONLY`), and `re.findall(None)` raises `TypeError` (mutant M3). The helper runs over both forms. The literal form holds every name; the interpolated form adds nothing that the literal form does not have in the measured cases, but it costs nothing and needs no reason to be removed.

The names go into the same list as the values, and `secret_values_to_mask` drops each one shorter than 8 characters. So `UNSET_X` (7 characters) is not masked, and the issue's constraint "Keep the 8-character minimum" holds with no new filter.

Accepted cost: a `.env` value that refers to another variable (for example `DATABASE_URL=postgres://u:${PG_PASSWORD_1}@db`) makes the name `PG_PASSWORD_1` a masked value, so output that names that variable shows `[REDACTED]`. A variable name is not a secret, but compose output that names it is rare, and the issue's plan (step 3) asks for this rule. The `$$` escape also matches: for `E=$$escaped12345678` the helper collects `escaped12345678`. Compose passes `$escaped12345678` to the container, so the mask covers a part of the real value, which is correct.

The type of the helper's return is the built-in `list[str]`. The module keeps its `typing` imports for the existing functions.

### D3. The caller test asserts on the raised error, not on `[REDACTED]` in `result.output`

Issue step 4 says: assert that `result.output` holds `[REDACTED]` and not `word12345678`. Measured on `origin/dev`: `archi restart` does not catch the `DeploymentError` of a failed `compose restart`, so the click test runner keeps it in `result.exception`, and `result.output` is only `[archi] Restarting service 'chatbot'\n`. An assertion of `[REDACTED]` in `result.output` fails with the fix in place. The existing pattern test `test_restart_without_env_file_masks_the_deployment_secrets` (`tests/unit/test_cli_secret_masking.py:191`) asserts on the error for the same reason.

So `test_restart_masks_the_name_that_compose_quotes` asserts that `result.exception` is a `DeploymentError`, that `word12345678` is in none of `result.output`, `str(error)` and `error.stderr`, and that `error.stderr` holds the masked compose warning `The \"[REDACTED]\" variable is not set`. It fails when step 3 (D2) is removed (mutant M2), which is the issue's acceptance criterion for this test.

### D4. One new test file; no existing test changes

The new file `tests/unit/test_redaction_compose_fragments.py` matches the issue's command glob `tests/unit/test_redaction*.py`. It imports the `archi_home` fixture from `tests/unit/test_cli_create_dev_smoke.py`, as `tests/unit/test_cli_secret_masking.py` does. No test in `tests/unit/test_cli_secret_masking.py` or `tests/unit/test_cli_delete_secret_masking.py` changes (the issue's acceptance criterion).

### D5. The docs say which commands get the new coverage, and what still shows

The note under `archi create` in `docs/docs/cli_reference.md` ends today with "A value that compose reads or prints in another form, for example a value that holds `$` or quotes, can still show in part." The patch replaces that sentence with three sentences: the deployment's own `.env` values (`restart`, the `--force` teardown and `archi delete`) also cover the literal form of each value and each name of 8 or more characters after a `$`; an example with `pa$word12345678`; and the forms that can still show (O1 and O2). The note does not claim the new coverage for `create` and `evaluate`, because their values do not come from `deployment_secret_values` (O2, measured). `mkdocs build --strict -f docs/mkdocs.yml` gave no WARNING line.

### D6. The literal read keeps every assignment, also an overridden one (PR #877 review, 2026-12-20)

`dotenv_values` returns a dict, so for a key that two lines set it keeps only the last value. Compose reads every line. A probe on Docker Compose 5.6.1 with `B=pa$word12345678` and then `B=secondvalue99999` printed `The "word12345678" variable is not set.`; with `B=first${bad tail12345` first, it printed `Invalid template: "first${bad tail12345"`. D1 collected only `secondvalue99999`. The literal read now uses `DotEnv(env_file, interpolate=False, encoding="utf-8").parse()`, the generator that `dotenv_values` itself reads (python-dotenv 1.2.2), which gives each assignment in file order. The names of D2 come from these values too. archi writes the deployment `.env` with one line per key (`SecretsManager.write_env_file`), so a duplicate key comes from a hand edit or a value with a newline.

## Observations (out of scope; candidate follow-up issues for a human)

- **O1. The message of `${NAME:?message}`.** For `D=x${REQ_VAR:?missingmsg12345}`, Docker Compose 5.6.1 fails with `failed to read .../.env: required variable REQ_VAR is missing a value: missingmsg12345`. `missingmsg12345` is a part of the value, and it is neither the whole value nor a name, so this change does not mask it. A fix needs a rule for the text after `:?` and `?`, which the issue does not give.
- **O2. `archi create` and `archi evaluate` do not use `deployment_secret_values`.** Their values are `tuple(secrets_manager.secrets.values())` (`cli_main.py:215`, `:931`): the interpolated `--env-file` values only. `SecretsManager.write_env_file` (`src/cli/managers/secrets_manager.py:220-229`) writes each value unquoted into the deployment's `.env`, and `compose up` reads that file. Measured with this change applied, through `cli_main.create` with compose stubbed and `OPENAI_API_KEY=pa$word12345678` in the `--env-file` file: `result.output` and the `DeploymentError` stderr both hold `word12345678`. A fix gives `create` and `evaluate` the same name rule, which changes `cli_main.py`; the issue limits this change to the helper.
- **O3. The run-time change of a value that holds `$`** (the issue's "Related, not in scope"). Compose substitutes `$word12345678` with an empty string, so the container receives `pa`, not `pa$word12345678`. The PR body says so.

## Test oracle (measured on a detached worktree of `origin/dev` `5ad9afb2`)

- Red (the test half of patch A only): `6 failed, 3 passed`. Each failure is an `AssertionError`: `[compose-warning]`, `[invalid-template]`, `test_each_env_value_is_kept_literal_and_interpolated`, `test_a_braced_name_of_8_or_more_characters_is_kept`, `test_a_key_with_no_value_gives_no_name`, `test_restart_masks_the_name_that_compose_quotes`. The 3 that pass before and after are `[interpolated]`, `test_a_name_shorter_than_8_characters_is_not_masked` and `test_a_value_without_a_dollar_is_kept_once`: they pin the behavior that must not change.
- Green (all of patch A): `9 passed`.
- The 6 existing masking files (`tests/unit/test_cli_redaction.py`, `test_cli_redaction_review.py`, `test_cli_secret_masking.py`, `test_cli_delete_secret_masking.py`, `test_deployment_manager_redaction.py`, `test_command_runner_redaction.py`): `73 passed` before, `73 passed` after; with the new file, `82 passed`.
- The 21 test files that use `cli_main` (the 20 on `origin/dev` and the new file): `568 passed, 1 skipped`.
- `grep -n "interpolate=False" src/cli/utils/redaction.py`: exactly 1 line, `117:`.
- `black --check` and `isort --check-only` are clean on both files of patch A. `diff-cover` against `origin/dev`: `src/cli/utils/redaction.py (100%)`, 11 lines, 0 missing.
- `mkdocs build --strict -f docs/mkdocs.yml` with patch B: no WARNING line.

## Guard mutants (each run against the 9 new tests)

| Mutant | Change | Failed tests |
|---|---|---|
| M1 | remove the `interpolate=False` read (no literal form) | 3: `[invalid-template]`, `kept_literal_and_interpolated`, `braced_name` |
| M2 | remove `values.extend(_compose_variable_names(env_values))` (no names) | 4: `[compose-warning]`, `braced_name`, `key_with_no_value`, `restart_masks_the_name` |
| M3 | remove the `isinstance(value, str)` check | 1: `key_with_no_value` (`TypeError`) |
| M4 | regex without `\{?` (`$NAME` only) | 1: `braced_name` |
| M5 | names from the interpolated form only | 1: `braced_name` |

## Risks / Trade-offs

- Over-mask of variable names of 8 or more characters that a `.env` value refers to (D2). Low impact: a name is not a secret, and compose output rarely holds one.
- A second read of the `.env` file (D1). Negligible.
- O1 and O2 stay open: a value can still show in part in those two forms. The docs say so (D5).
