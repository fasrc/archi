## Context

Line numbers are on `origin/dev` `2e9f7279` (PR #858 merged 2026-12-17). Issue #862 is a cold-start work order with a 5-step plan; the midnight triage labeled it `ultracode` because a missed path still leaks while every test stays green, and it found one path that the plan does not cover (`restart` without `--env-file`, D6).

Loop 1 built every stage of the plan in scratch copies of `origin/dev` and ran each one (the totals in `tasks.md` are measured). The five patches in `patches/` are the exact diffs of those stages. They apply in order to a fresh copy of `origin/dev` and give the final files byte for byte. Loop 1 then changed each guard alone (35 variants, "Test oracle" below), and each variant made at least one named test fail. Three independent refuters (assumptions against the code, failure modes, missed cases) reviewed the plan; the fixes they confirmed are in this design and in the patches.

## Goals / Non-Goals

**Goals:** `archi create`, `archi restart` and `archi evaluate` never print or log a known secret value through compose output, a `DeploymentError`, a `ClickException`, or a `-v 4` traceback. The same holds for the `--force` teardown inside `create` and `evaluate`. With no secret values given, every runner and the manager behave as today.

**Non-Goals:** the `.env` file format; per-service `env_file`; `deploy/`; `archi delete` (`cli_main.py:420-506`) and the Argilla export (`:1062`), which the issue says not to change; `VolumeManager` (volume commands only); `ClickException` text that archi's own validation writes (`create`'s `isinstance(e, click.ClickException): raise`); the `subprocess` calls in `base_image_preflight.py`, `git_diff_capture.py`, `source_version.py`, `templates_manager.py`, `local_file_stager.py` and `helpers.py:35` (image, git and docker probes, not compose output); secrets in `docker inspect` or `exec ... env` output.

## Decisions

### D1. Mask known values in free text

Compose output is free text, so a key-name filter (`redact_agent_config` at `src/evaluation/qa/redaction.py:158`, `_redact` at `src/interfaces/chat_app/config_fingerprint.py:69`) cannot find a secret in it. The new module `src/cli/utils/redaction.py` copies the model of `oracle.py:314` `bounded_diagnostic`: replace each known value with `[REDACTED]`. It finds every occurrence of every value in the original text first, merges occurrences that overlap or lie inside each other, and replaces each merged span once. A replacement of one value after another, longest first, leaks part of a value when two values overlap in part (`value=sk-test-FAKE-[REDACTED]`; found by the post-PR review). It is a new module, not a call to `bounded_diagnostic`, because `bounded_diagnostic` also truncates its text, and an error message must keep its full text.

### D2. The normalized value set

`secret_values_to_mask(values)` gives the values that the mask replaces:
- a value that is not a `str` is dropped (`None` from `dotenv_values`, an int, bytes);
- surrounding whitespace is stripped, because `.env` holds the raw value and compose and `dotenv` strip it on read;
- a value shorter than `MIN_SECRET_LENGTH = 8` after the strip is dropped (the issue's rule, so that `chatbot`, a port or `true` in normal output is not erased);
- each line of a multi-line value (a PEM key, for example) is also kept when it has 8 or more characters after the strip, because the runner logs and compose prints output one line at a time, so the full value never occurs in one log record;
- duplicates go; the order is longest first, ties by value, so the result is deterministic.

`mask_secret_values(text, values)` returns `text` unchanged when it is empty or `None` (a `DeploymentError.stderr` can be `None`), and when no value survives. The set is computed once per call, so `values` can be a one-shot iterator.

### D3. `CommandRunner`: keyword-only `redact=()`

Both runners compute the set once. They run the raw command (masking must never change what runs; `test_redact_never_changes_the_command_that_runs` passes a value as an argument and checks the child's argv) and mask the logged command (`:21`, `:43`), each logged line (`:64`), and the returned stdout and stderr. With `redact` empty, `mask_secret_values` returns its input, so the returned text and the log records are the same as today (`test_without_redact_*`).

### D4. `DeploymentManager`: `secret_values=()`, masked at every exit

`__init__` keeps `self.secret_values = secret_values_to_mask(secret_values)`. A private `_run_streaming(command, cwd)` passes `redact=self.secret_values` to `CommandRunner.run_streaming` and masks the returned stdout and stderr again, so the manager does not depend on the runner's mask (a patched runner, as in the issue's acceptance tests, returns raw text). Every compose call goes through it: `start_deployment` (`:54`), `stop_deployment` (`:86`), `restart_service` (`:135`), and `_remove_images` (`:231`, `:240`). The compose-failure errors (`:61`, `:142`) use the masked stderr, and their `.stderr` is masked too. `stop_deployment`'s warning (`:93`) logs the masked stderr.

The three `SubprocessError` paths (`:70`, `:98`, `:150`; `TimeoutExpired` quotes the command) and the two invalid-compose-file paths (`:46`, `:121`; PyYAML names the file) raise through a private `_error(message, exit_code)`. It masks the message. When the manager has secret values, it also sets `__suppress_context__` on the error, so an uncaught traceback (`restart` does not catch the error) does not print the raw exception that the error is raised from. A plain `raise` keeps that flag. With no values, the error keeps its full chain, as today (`test_without_secret_values_a_raised_error_keeps_its_chain`).

`_remove_images` parses the masked stdout of `compose images -q` as image IDs. A known value of 8 or more characters inside an image ID is not a real case. If it happened, `docker rmi [REDACTED]` fails, but `_remove_images` does not read the exit status of `rmi` (as today), so the image stays, the only record is the INFO line `Removing image with id: [REDACTED]`, and no warning shows.

### D5. `create` and `evaluate`: values from the `--env-file`, three exits masked

Both commands start with `secret_values = ()` before their `try`, and set `secret_values = tuple(secrets_manager.secrets.values())` right after the `SecretsManager` is built (`create` after its `FileNotFoundError` handler at `:201-210`; `evaluate` after `:890`). `secrets_manager.secrets` holds every non-empty value of the `--env-file` file (`secrets_manager.py:36-38`), a superset of what `write_env_file` writes. A failure before that point has no values to mask, and also has no compose output.

The values go to `DeploymentManager(compose_config.use_podman, secret_values=secret_values)` (`:369`, `:982`). The `except` blocks mask `str(e)` in the `ClickException` (`:397`, `:991`; the issue's "second guard", which also covers an exception that the manager did not build).

**Addition to the issue's plan:** the `-v 4` traceback (`:394`, `:990`) is printed as `click.echo(mask_secret_values(traceback.format_exc(), secret_values), err=True, nl=False)`. `traceback.print_exc()` writes the same text to stderr, so the output stays the same when no value occurs. Without this change, an exception that `DeploymentManager` did not build prints the value at `-v 4` even though its `ClickException` is masked. The issue's context names these two lines as a place that prints the exception text again; its objective is "never print or log a secret value".

### D6. `restart`: values from the deployment's own files

**Deviation from the issue's plan step 4**, which says to pass `secrets_manager.secrets.values()` at `:691` and an empty tuple where no `SecretsManager` exists. `restart` has three branches:
1. No `--config`: no `SecretsManager` at all. This is the common restart.
2. `--config` without `--env-file` (`:656-657`): `SecretsManager(None, config_manager)` loads `src/cli/managers/secrets_dummy.env` (`secrets_manager.py:18`), one dummy `PG_PASSWORD`, not the deployment's secrets.
3. `--config` with `--env-file` (`:644-650`): `write_secrets_to_files` rewrites the deployment's `.env` and `secrets/` before the restart.

The plan's source would mask nothing in branches 1 and 2, which still restart a container whose compose reads every secret. Compose reads the deployment's `.env` (`env_file:` in `base-compose.yaml`) and its `secrets/*.txt` files, so `restart` passes `deployment_secret_values(deployment_dir)`, read right before `DeploymentManager` is built (`:691`). That covers all three branches: in branch 3 the files already hold the new values (a variant that reads the files before the rewrite fails `test_restart_with_config_and_env_file_masks_the_new_values`). `deployment_secret_values` reads `.env` with `dotenv_values` and each `secrets/*.txt` file as UTF-8. A file that is absent gives no values. A file that cannot be read gives no values and a warning that names the file and the exception type, never the content: a mask that cannot read a file must not stop a restart that works today. A `secrets/*.txt` entry that is not a regular file (a named pipe, for example) is skipped with a warning and never read, because a read of a pipe with no writer blocks before any exception can be caught (`.env` has the same `is_file()` check).

### D7. The `--force` teardown, and the `archi delete` gap

`create --force` and `evaluate --force` call `remove_existing_deployment` (`cli_main.py:327`, `:960`), which builds `DeploymentManager(use_podman)` (`helpers.py:341`) and runs `delete_deployment` → `stop_deployment` → `compose down`. On a non-zero exit, `stop_deployment` logs compose's stderr at WARNING, which the default verbosity shows, and `compose down` reads the old deployment's `.env`. This is part of `archi create`, so the objective covers it: `remove_existing_deployment` passes `deployment_secret_values(base_dir)` (the old deployment's files, which `down` reads).

`archi delete` runs the same `stop_deployment` with no values (`cli_main.py:457`). The issue says "Do not change `:506` (delete) ... Neither of them prints compose output". That reason does not hold for `delete`: `stop_deployment` logs compose stderr. This change obeys the instruction and leaves `delete` as it is. Issue #864 tracks the gap; it starts after this change merges.

## Risks / Trade-offs

- **A value shorter than 8 characters leaks.** The issue's rule. The docs note says so. Most provider keys and tokens are much longer. The same rule applies to each line of a multi-line value.
- **A value that compose prints in another form can leak in part:** a value that compose escapes (`$$`) or truncates, or a value that `dotenv` parses differently from compose (quotes, `#`). The `.env` format is out of scope (the issue's first out-of-scope item). The docs note says so.
- **Masked text can hide a non-secret substring** that equals a known value of 8 or more characters. Accepted: the output shows `[REDACTED]`, never a wrong value.
- **With secret values set, a manager error hides its cause in an uncaught traceback** (D4). The masked message still holds the cause's text. The refuters disagreed about this path: one found no way today for a raw cause to reach a traceback, the other found it latent in `restart`, which does not catch the error. The change hides the chain only when values exist, so a run with no values keeps the full chain for debugging. A human can decide to drop it.
- **`archi delete` still logs raw `compose down` stderr** (D7, issue #864).
- **`docker inspect`, `docker compose config` and `exec ... env` show every value**, because each container receives the full `.env`. The docs note says so.

## Test oracle

| Acceptance criterion of #862 | Test |
|---|---|
| `mask_secret_values` replaces a value inside a longer line | `test_cli_redaction.py::test_masks_a_value_inside_a_line` |
| several values; an overlap longest-first | `::test_masks_several_values`, `::test_an_overlap_is_masked_longest_first` |
| ignores empty values and values shorter than 8 characters | `::test_ignores_empty_and_short_values`, `::test_a_value_of_exactly_eight_characters_is_masked` |
| with empty `values`, the text is unchanged | `::test_with_no_values_the_text_is_unchanged` |
| `run_streaming` with `redact`: no log record and no returned string holds the value | `test_command_runner_redaction.py::test_redact_masks_every_log_record`, `::test_redact_masks_the_returned_text`, `::test_run_streaming_logs_each_output_line_masked` |
| `run_streaming` with `redact` empty: returned text the same as today | `::test_without_redact_the_returned_text_is_unchanged`, `::test_without_redact_the_streamed_log_is_unchanged` |
| `start_deployment` with a patched runner: `DeploymentError` message and `.stderr` masked | `test_deployment_manager_redaction.py::test_start_deployment_masks_the_error_message_and_stderr` |
| the same for `restart_service` | `::test_restart_service_masks_the_error_message_and_stderr` |
| `cli_main` create: the `ClickException` of a failed deploy has no value | `test_cli_secret_masking.py::test_create_failed_deploy_message_hides_the_secret` |
| the same for `evaluate` | `::test_evaluate_failed_deploy_message_hides_the_secret` |
| D5 traceback, D6 restart (three branches), D7 teardown | `::test_create_masks_any_exception_text_and_its_traceback`, `::test_evaluate_masks_any_exception_text_and_its_traceback`, `::test_restart_without_env_file_masks_the_deployment_secrets`, `::test_restart_with_config_without_env_file_masks_the_deployment_values`, `::test_restart_with_config_and_env_file_masks_the_new_values`, `::test_force_teardown_masks_the_old_deployment_secrets` |
| D2 multi-line values, D3 raw command, D4 chain | `test_cli_redaction.py::test_each_long_line_of_a_multi_line_value_is_masked`, `test_command_runner_redaction.py::test_run_streaming_masks_each_line_of_a_multi_line_value`, `::test_redact_never_changes_the_command_that_runs`, `test_deployment_manager_redaction.py::test_a_subprocess_error_is_masked`, `::test_an_invalid_compose_file_error_is_masked` (both format the full traceback), `::test_without_secret_values_a_raised_error_keeps_its_chain` |

The CLI create and evaluate tests also record the `DeploymentError` that `start_deployment` raised and assert that it is masked, which proves that the command gave its values to the manager (the `ClickException` mask alone would also hide the value from the output).

**Guard variants (measured).** On the final stage, each of these 35 one-change variants made at least one named test fail:
- 6 in the helper: no strip, no length floor, shortest-first order, no per-line split, no `secrets/` files, no `.env`;
- 9 in the runners: raw logged command x2, raw logged line, raw stdout x2, raw stderr x2, and the masked command run in place of the raw command x2;
- 11 in the manager: no `redact` to the runner, raw stdout, raw stderr, raw `SubprocessError` text x3, raw invalid-compose text, `_error` with a raw message, a chain never hidden, a chain always hidden, and `_remove_images` not through `_run_streaming`;
- 9 at the call sites: no values for create, evaluate, restart and the teardown; restart values read before the `--env-file` rewrite; raw `ClickException` text for create and evaluate; raw traceback for create and evaluate.

**Measured on the stage.** The 22 unit-test files that use `cli_main`, `DeploymentManager` or `CommandRunner` (the 4 new files included) gave `625 passed, 1 skipped` on the final stage. `mkdocs build --strict` passed with the docs patch.
