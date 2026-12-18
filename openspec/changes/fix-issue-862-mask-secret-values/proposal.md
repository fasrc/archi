## Why

On 2026-08-05 an operator ran the dev redeploy (`archi create --force`), and live LLM provider keys and access tokens showed in plain text in the terminal and then in a session log on disk (issue #862). Nobody recorded which command printed them. A code read of `origin/dev` `2e9f7279` finds no archi code that prints a secret directly. The values reach the output through compose output that archi passes on with no filter:

- `src/cli/managers/deployment_manager.py:54` runs `compose up` through `CommandRunner.run_streaming`. On a non-zero exit, `:61` copies all of compose's stderr into the `DeploymentError` message, and `restart_service` does the same at `:142`. `create` (`src/cli/cli_main.py:397`) and `evaluate` (`:991`) put that text into a `ClickException`; `restart` (`:692`) does not catch it, so Python prints it in a traceback. At `-v 4`, `traceback.print_exc()` (`:394`, `:990`) prints it again.
- `src/cli/utils/command_runner.py:43` logs the full command, and `:64` logs each output line at DEBUG; `-v 4` shows them. Both runners return raw stdout and stderr.
- `stop_deployment` logs compose's stderr at WARNING (`deployment_manager.py:93`), which the default verbosity shows. The `--force` teardown of `create` and `evaluate` (`src/cli/utils/helpers.py:316` `remove_existing_deployment`, `DeploymentManager(use_podman)` at `:341`) runs it with no secret values.
- Compose reads every secret: `secrets_manager.py:227` writes `NAME=value` into the deployment's `.env`, and `base-compose.yaml` loads that file into each service (`env_file:` at `:70`, `:114`, `:191`). A compose error, for example an interpolation error on a value that holds `$`, can quote a value.
- Nothing in `src/cli` masks anything. The model to copy is `src/evaluation/qa/oracle.py:314` `bounded_diagnostic`, which replaces known values in free text, longest first.

## What Changes

- New module `src/cli/utils/redaction.py`: `mask_secret_values(text, values)` replaces each known value with `[REDACTED]`, masks occurrences that overlap as one span, and skips values shorter than 8 characters after a strip; `secret_values_to_mask(values)` gives the normalized set, which also holds each line of 8 or more characters of a multi-line value; `deployment_secret_values(deployment_dir)` reads the values of a deployment's `.env` and `secrets/*.txt` files.
- `CommandRunner.run_simple` and `run_streaming` get a keyword-only `redact=()`. They mask the logged command, each logged line, and the returned stdout and stderr. The command that runs stays unmasked. With `redact` empty, the result is the same as today, byte for byte.
- `DeploymentManager.__init__` gets `secret_values=()`. Every compose call passes the values to `CommandRunner` and masks the returned text again, so each `DeploymentError` message and `.stderr`, and the `stop_deployment` warning, carry masked text only. With secret values set, an error that the manager raises from another exception hides that raw exception from an uncaught traceback (design D4).
- `cli_main.py`: `create` and `evaluate` give `secrets_manager.secrets.values()` to their `DeploymentManager` and mask the exception text in their `ClickException` and in their `-v 4` traceback. `restart` gives the values of the deployment's own `.env` and `secrets/` files (design D6: two of its three branches build no `SecretsManager` that holds the deployment's secrets).
- `helpers.py` `remove_existing_deployment` gives the old deployment's values to its `DeploymentManager`, so the `--force` teardown of `create` and `evaluate` masks the `compose down` stderr that it logs.
- Docs: a "Secret values in output" note under `archi create` in `docs/docs/cli_reference.md`.
- Tests: 4 new files, 53 items. No existing test changes.

Changes beyond the issue's plan, each in the design: the `-v 4` traceback mask (D5), the `restart` value source (D6), and the `--force` teardown (D7).

Out of scope (the issue's list, kept): the `.env` file format; one `.env` for every service; `deploy/scripts/redeploy.sh:31-32`; operator rotation and log cleanup. Also out of scope: `archi delete` (`cli_main.py:506`, the issue says not to change it; design D7 records the gap and issue #864 tracks it), the Argilla export (`:1062`), and `ClickException` messages that archi's own validation writes.

## Capabilities

### New Capabilities

- `cli-secret-masking`: the archi CLI masks known secret values in the compose output that it logs, returns or puts into an error message, for `create`, `restart`, `evaluate`, and the `--force` teardown.

### Modified Capabilities

None.

## Impact

- Code: 1 new module (`src/cli/utils/redaction.py`); `src/cli/utils/command_runner.py` (1 keyword argument on each runner); `src/cli/managers/deployment_manager.py` (1 keyword argument, 3 private helpers, every compose call and error); `src/cli/cli_main.py` (1 import, 3 commands); `src/cli/utils/helpers.py` (1 call).
- Tests: `tests/unit/test_cli_redaction.py` (18), `tests/unit/test_command_runner_redaction.py` (12), `tests/unit/test_deployment_manager_redaction.py` (13), `tests/unit/test_cli_secret_masking.py` (10).
- Docs: 1 page.
- Behavior: compose output, error messages and `-v 4` tracebacks of these commands show `[REDACTED]` where a known value of 8 or more characters occurred. All other output stays the same. `docker inspect` and `docker exec ... env` still show every value (the docs note says so).
