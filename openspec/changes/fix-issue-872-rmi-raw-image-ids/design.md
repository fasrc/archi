## Context

Issue #872 is a deferred finding from round 2 of the review of PR #870 (issue #864, `archi delete` masking). #862 (PR #865) added the mask: `src/cli/utils/redaction.py`, a `redact=` keyword on `CommandRunner`, and a `secret_values=` keyword on `DeploymentManager`. Its design (`openspec/changes/fix-issue-862-mask-secret-values/design.md`, D1-D7) is the design of record for the mask. #864 gave values to the `delete` manager. This change fixes the one place where the mask changes a command argument.

Line numbers are on `origin/dev` `5ad9afb2` unless a line says "patched".

## Goals / Non-Goals

**Goals:**
- `_remove_images` passes the raw image ID to `rmi`, also when a known value occurs inside the ID.
- No log line of `_remove_images`, and no log line that `CommandRunner` writes for its commands, holds a known value.
- A failed `rmi` is no longer silent.

**Non-Goals:**
- `compose down --rmi all` in place of `images -q` plus `rmi`. The issue's plan step 4 says to keep the approach in the PR. That command removes the images without an ID list, so it can make the raw output unnecessary. But it also changes the order of `down` and image removal, and Loop 1 did not check its support in `podman compose`. A human can weigh it on the issue.
- `CommandRunner.run_simple`, the other `DeploymentManager` methods, `redaction.py`, and `cli_main.py`.
- A different exit code or message for `archi delete` when an image stays. The issue asks for a WARNING only.

## Decisions

### D1. One keyword, `raw_stdout`, on both runners; default `False`

The issue's plan step 2 names this way: "add a keyword to `CommandRunner.run_streaming` that keeps the masked log lines but returns the raw stdout, and use it only in `_remove_images`."

- `CommandRunner.run_streaming(..., *, redact=(), raw_stdout=False)`: with `True`, it skips the mask on the returned stdout only (patched `command_runner.py:130-132`). The logged command (`:63`), each logged output line (`:84`), and the returned stderr keep the mask.
- `DeploymentManager._run_streaming(command, cwd, *, raw_stdout=False)`: it always passes `raw_stdout=raw_stdout` to `CommandRunner.run_streaming`, and with `True` it returns the stdout without its own second mask (patched `deployment_manager.py:36-52`; `:36-45` on `origin/dev`). The returned stderr keeps the mask.

Both layers mask stdout today, so a fix in one layer alone leaves the ID masked. The keyword is keyword-only, so no positional caller can set it by accident. Every existing fake of `run_streaming` in `tests/unit/` takes `**kwargs` (checked with `grep -rn "def _run_streaming" tests/unit`), so the new keyword does not break them. Only `deployment_manager.py` calls `CommandRunner.run_streaming` in `src/`.

A new raw-output helper only for `images -q` was the other option. It would copy the streaming code. The keyword keeps one code path.

### D2. Only `images -q` asks for raw stdout; the `rmi` call does not

The raw stdout is used only to build the `rmi` argument. It is never logged, printed, or put into an exception. The `rmi` call itself keeps the default, because its stdout is not used. A test pins the `raw_stdout` value of each call (`[True, False, False]`), so a later caller that asks for raw stdout without need fails a test.

Each ID is stripped once, and the stripped ID is the argument. A blank line is skipped, as on `origin/dev` (`if image_id.strip():`). The patched code uses `if not image_id: continue`, and a test with a blank line between two IDs covers it (mutant M14).

### D3. Check the exit code of each `rmi`; log masked text only

On a non-zero exit, `_remove_images` logs one WARNING: `Could not remove image <masked ID> (exit code <n>): <masked stderr, stripped>`. The ID goes through `self._mask`. The stderr comes from `_run_streaming`, which masks it. On exit 0, it logs `Removing image with id: <masked ID>`, with the same text as before. The issue lists "logs `Removing image with id: ...` in each case" as part of the defect, so a failed ID gets the WARNING only, not both lines. The loop goes on to the next ID after a failure, as before.

### D4. Mask the `Could not remove images` exception text

The raw IDs are now in local scope while the loop runs. The issue's acceptance criteria say that no log line of `_remove_images` holds a secret value, and the `except` warning is one of those lines. So it logs `self._mask(str(e))`. On `origin/dev` the text came from masked IDs only, so this line did not need a mask before this change.

### D5. No docs change

`docs/docs/cli_reference.md:115` says that `archi delete` masks the deployment's values "in the compose output that it logs (for example the `compose down` warning) and in its error message and traceback". This stays true. The `--rmi` row (`:100`) says "Also remove container images", which this change makes true for an ID that holds a value. The new WARNING is ordinary log output, so no page needs to list it.

### D6. Read the image IDs before `compose down` (PR #879 review, 2026-12-20)

`delete_deployment` ran `compose down` first and `images -q` after it. `compose images` lists only the images of containers that exist, so on Docker the lookup found no IDs and `--rmi` removed nothing whenever `down` succeeded. This order is older than #872, but it made D1-D4 inert on the normal path. A live probe on Docker Compose 5.6.1 (one `FROM scratch` image, `compose create`) printed the image ID before `down` and nothing, exit 0, after it.

`_image_ids` now holds the `images -q` call. `delete_deployment` calls it before `stop_deployment` and gives the IDs to `_remove_images` after it. A failed lookup gives no IDs and one masked WARNING, so `compose down` still runs: an exception logs the same `Could not remove images` WARNING as before, and a non-zero exit logs `Could not list images (exit code N): <masked stderr>` (round 2; on `origin/dev` a non-zero exit was silent). `archi delete --rmi` still exits 0 when the lookup or an `rmi` fails, and after `down` no compose command can find the IDs again; that is the O2 follow-up. `_remove_images` with no IDs still calls `_image_ids` itself, so its direct callers keep their behavior. The tests model compose: `images -q` prints the ID only until `down` runs.

## Risks / Trade-offs

- The raw stdout of `images -q` lives in a local variable. A later edit that logs it leaks a value. The docstrings of both `_run_streaming` methods say "never log it", and the tests assert on every log record of `_remove_images` (with a positive check that a masked line exists).
- A failed `rmi` now prints a WARNING at the default verbosity. Before, it was silent. This is the purpose of plan step 3.
- `archi delete --rmi` still exits 0 when an image stays (Non-Goals).
- `CommandRunner` logs each output line of `rmi` at DEBUG level, masked. Docker prints `Deleted: sha256:...` there, so at `-v 4` the log shows the ID masked, not raw. This is the intended side of the trade: the log never holds the value.

## Test oracle

| Acceptance criterion (#872) | Proof |
|---|---|
| The step-1 test fails before step 2 with `[REDACTED]` in the recorded `rmi` command, and passes after | `test_rmi_gets_the_raw_image_id[docker]` and `[podman]`: on `origin/dev` each fails with `AssertionError: assert ['docker rmi ...EDACTED]cdef', ...] == [...]`; after the patch both pass |
| The step-3 test fails if the exit code check is removed | `test_a_failed_rmi_logs_a_masked_warning` (mutant M8) |
| No log line of `_remove_images` holds a secret value (assert on `caplog`) | `test_a_removed_image_logs_only_masked_lines`, `test_a_failed_rmi_logs_a_masked_warning`, `test_an_exception_text_is_masked` (each also asserts that a masked line exists, so an empty capture cannot pass); `test_command_runner_raw_stdout_masks_the_log_and_stderr` for the `CommandRunner` log lines, with a real child process |
| `bash scripts/gate.sh` passes through the hook | the task 1.1 commit |

The tests call `_remove_images` directly, not through `CliRunner`, because `setup_cli_logging` removes the `caplog` handler (`logging.basicConfig(force=True)`).

The fake runner in the new file masks the returned stdout unless the caller passes `raw_stdout=True`, the same as the real runner. So a manager that does not pass the keyword on (mutant M3) still gets a masked ID and fails the test.

### Guard mutants (Loop 1, on a scratch copy of the green tree)

The three files `test_deployment_manager_remove_images.py`, `test_deployment_manager_redaction.py` and `test_command_runner_redaction.py` give `32 passed` on the green tree. Each mutant fails at least one named test of the new file:

| Mutant | Failing tests |
|---|---|
| M1: `images -q` without `raw_stdout=True` | `test_rmi_gets_the_raw_image_id[docker]`, `[podman]` |
| M2: the manager masks stdout also when `raw_stdout` | `test_rmi_gets_the_raw_image_id[docker]`, `[podman]`, `test_manager_raw_stdout_keeps_stderr_masked` |
| M3: the manager does not pass `raw_stdout` on | `test_rmi_gets_the_raw_image_id[docker]`, `[podman]`, `test_manager_raw_stdout_keeps_stderr_masked` |
| M4: the manager's raw path returns raw stderr | `test_manager_raw_stdout_keeps_stderr_masked` |
| M5: `CommandRunner` ignores `raw_stdout` | `test_command_runner_raw_stdout_masks_the_log_and_stderr` |
| M6: `CommandRunner`'s raw path returns raw stderr | `test_command_runner_raw_stdout_masks_the_log_and_stderr` |
| M7: `CommandRunner`'s raw path logs raw output lines | `test_command_runner_raw_stdout_masks_the_log_and_stderr` |
| M8: no `rmi` exit code check | `test_a_failed_rmi_logs_a_masked_warning` |
| M9: the WARNING shows the raw ID | `test_a_failed_rmi_logs_a_masked_warning` |
| M10: the `Removing image with id` line shows the raw ID | `test_a_removed_image_logs_only_masked_lines` |
| M11: the `Could not remove images` text is not masked | `test_an_exception_text_is_masked` |
| M12: the `Removing image with id` line also after a failure | `test_a_failed_rmi_logs_a_masked_warning` |
| M13: the `rmi` call also asks for raw stdout | `test_rmi_gets_the_raw_image_id[docker]`, `[podman]` |
| M14: no blank-line skip | `test_rmi_gets_the_raw_image_id[docker]`, `[podman]` |

### Measured by Loop 1 (2026-12-20, `origin/dev` `5ad9afb2`)

- The new file on `origin/dev` (test half of patch A only): `6 failed, 1 passed`. The test that passes is `test_a_removed_image_logs_only_masked_lines`: on `origin/dev` the `Removing image with id` line already shows the masked ID, so it guards against a regression (M10). With the whole patch: `7 passed`.
- The 24 test files that name `deployment_manager`, `command_runner`, `cli_main`, `DeploymentManager` or `CommandRunner` (`grep -l ... tests/unit/*.py`), in the real checkout: `645 passed, 1 skipped` on `origin/dev`; with patch A, the same 24 files plus the new file: `652 passed, 1 skipped`.
- Line coverage of the changed source lines: every changed line runs in the new file, except patched `command_runner.py:132` (the masked-stdout branch), which the existing `test_command_runner_redaction.py` runs.
- `black 24.10.0 --check` and `isort 6.0.1 --check-only`: clean on the three files.
