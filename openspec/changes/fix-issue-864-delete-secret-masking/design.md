## Context

Issue #864 is the follow-up of #862 for the one command that #862 left out on purpose: `archi delete`. #862 (PR #865, `origin/dev` `32b80f91`) added `src/cli/utils/redaction.py` and a `secret_values=` keyword on `DeploymentManager`, and gave values to `create`, `restart`, `evaluate` and the `--force` teardown. Its design D7 recorded the `delete` gap. The design of record for the mask itself is `openspec/changes/fix-issue-862-mask-secret-values/design.md` (D1-D7); this change uses that module and that keyword and changes neither.

Line numbers below are on `origin/dev` `32b80f91`.

## Goals / Non-Goals

**Goals:** `archi delete --name <n>` never prints a value of 8 or more characters from the deployment's own `.env` or `secrets/*.txt` files: not in the `compose down` warning, not in another warning that quotes a masked `DeploymentError`, not in the error message, and not in the traceback.

**Non-Goals:** any change to `src/cli/utils/redaction.py`, `CommandRunner`, or `DeploymentManager` (the issue forbids it); a fix for `--list` (D3); `deploy/scripts/redeploy.sh`; the `.env` format; credential rotation.

## Decisions

### D1. The value source: the deployment's own files, from the directory that `delete_deployment` uses

`compose down` reads the deployment's `.env` and its compose secrets, so those are the values to mask, the same as `restart` (#862 D6) and the `--force` teardown (#862 D7). `deployment_secret_values(deployment_dir)` reads them; an absent or unreadable file gives no values and never stops the caller.

The directory must be the one that `delete_deployment` stops and removes. `delete_deployment` (`deployment_manager.py:197-200`) reads `os.environ.get("ARCHI_DIR", ~/.archi)` at call time, while `cli_main` has a module constant `ARCHI_DIR` (`:53`) that is read at import. The two are equal in a real run. `delete` uses the same `os.environ.get` expression as `delete_deployment`, as the issue's plan says, so the two can never point at different directories. The value read occurs after `name = name.strip()`, because `delete_deployment` gets the stripped name; a test with `--name " smoke "` holds this (mutant M2 below). It also occurs after the `--rmv` confirmation, just before `compose down`, so that a secret file that changes while the prompt waits is masked too (review round 1; mutant M7 below).

### D2. A second `DeploymentManager` for the delete, values set before the `try`

The first manager (`cli_main.py:468`) is built before the name is known, because the same object serves `--list` and the missing-name message. After the name is known, `delete` builds a new `DeploymentManager(use_podman=podman, secret_values=secret_values)` and calls `delete_deployment` on it. This keeps `--list` as it is (D3) and needs no new helper and no change in `deployment_manager.py`.

`secret_values = ()` is set before the `try`, so the `except` block works for a failure before the name is known. Without it, `--list` (which fails on `origin/dev`, see D3) raises `UnboundLocalError` from the `except` block (mutant M1).

The `except` block prints `mask_secret_values(traceback.format_exc(), secret_values)` with `click.echo(..., err=True, nl=False)` in place of `traceback.print_exc()`, and raises `click.ClickException(mask_secret_values(str(e), secret_values))`. This is the shape of `create` (`:401-408`), except that `delete` prints the traceback at every verbosity, as it did before; the issue's plan step 4 keeps that.

### D3. `--list` and the missing-name path stay as they are, including a bug that is already on `origin/dev`

`archi delete --list` and `archi delete` with no `--name` call `deployment_manager.list_deployments()` (`:472`, `:483`). `DeploymentManager` has no such method, and `git log -S "def list_deployments" -- src/cli/managers/deployment_manager.py` finds none in its history. So on `origin/dev` both paths exit 1 with `Error: 'DeploymentManager' object has no attribute 'list_deployments'` (measured). The issue says "Keep `--list` as it is", and its acceptance criteria say the `--list` output is unchanged, so this change does not fix it. Issue #869 tracks the fix, ordered after this change.

The acceptance criterion "`archi delete --list` output is unchanged (an existing or new test proves it)" is met in two parts:
- The test `test_delete_without_a_name_reads_no_secret_file` (for `--list` and for no arguments) proves that the path reads no secret file, builds exactly one manager with no values, and ends in `SystemExit` or with no exception, never in an `UnboundLocalError`. It does not assert the `AttributeError` text: a test that pins that text would fail when someone fixes `--list`, and the rule "do not edit an existing test" would then block the fix.
- Measured by Loop 1: the full `delete --list` output on `origin/dev` and on the patched tree differ only in the traceback line number of `delete` (`line 472` before, `line 475` after) and in the scratch path. The exit code (1) and the last line (`Error: 'DeploymentManager' object has no attribute 'list_deployments'`) are the same.

### D4. One docs paragraph (beyond the issue's plan)

The "Secret values in output" note under `archi create` in `docs/docs/cli_reference.md` names the commands that mask. After this change `delete` also masks, so one paragraph under `archi delete` says so and refers to the `archi create` note for the rules (8-character minimum, and so on). It claims only what the code does: the compose output that `delete` logs goes through `DeploymentManager._run_streaming` (masked log lines and returned text) and the `stop_deployment` warning; the error message and the traceback go through `mask_secret_values`. It does not claim that volume removal (`VolumeManager`) masks anything. `mkdocs build --strict` printed no WARNING with the paragraph.

## Risks / Trade-offs

- A value of the deployment's `.env` that is not a secret (for example a long host name) is also masked in `delete` output. This is the same trade-off as `restart` (#862 D6).
- `deployment_secret_values` reads the deployment's files before `delete_deployment` removes them. An unreadable file gives a warning that names the file and no values; the delete still runs.
- The value read comes after the `--rmv` confirmation, so a user who declines causes no read. A file that changes in the short time between the read and `compose down` is not masked; `create` and `restart` (#862) have the same window.
- The `-v 4` debug lines of `CommandRunner` for `compose down` are masked by the manager's `redact` values (#862 D3).

## Test oracle

| Acceptance criterion (#864) | Proof |
|---|---|
| The new test file fails before plan steps 3-4 with an `AssertionError` on the fake value, and passes after | `tests/unit/test_cli_delete_secret_masking.py`: red `3 failed, 2 passed` (each failure is `AssertionError: ... assert 'sk-test-FAKE-0123456789' not in ...`), green `5 passed` |
| The manager that runs `delete_deployment` gets `secret_values=` | `grep -n "secret_values=" src/cli/cli_main.py` shows `520:            use_podman=podman, secret_values=secret_values` (the `DeploymentManager(` at `:519`) |
| No `traceback.print_exc()` in `delete` | `grep -n "traceback.print_exc()" src/cli/cli_main.py` prints nothing (exit 1); on `origin/dev` it printed `516:` |
| `archi delete --list` output is unchanged | `test_delete_without_a_name_reads_no_secret_file[list]` and `[no-name]` assert the exit code and the output lines of `delete`, with a stub `list_deployments` (#869); the same two tests pass on `origin/dev` `32b80f91`. `test_delete_without_a_name_on_the_real_manager_reads_no_secret_file[list]` and `[no-name]` run the same paths with no stub (today the `AttributeError` of #869) and hold the no-read and no-`UnboundLocalError` invariants, not the error text, so the fix of #869 does not make them fail; they also pass on `origin/dev` (review round 2). Also the measurement in D3 |
| The gate is green through the hook | the task 1.1 and 2.1 commits |

Also: `test_delete_masks_the_deployment_secrets_in_compose_down_output[smoke]` and `[ smoke ]` prove that the `compose down` warning holds `[REDACTED]` twice and neither fake value, that exactly one command ran and it ends in ` down`, and that the deployment directory is still removed. `test_delete_masks_an_exception_text_and_its_traceback` proves that the error line and the traceback hold `unexpected failure near [REDACTED]` and not the value.

### Guard mutants (Loop 1, on a scratch copy of the green tree)

Each mutant fails at least one named test of the new file:

| Mutant | Failing tests |
|---|---|
| M1: no `secret_values = ()` before the `try` | `test_delete_without_a_name_reads_no_secret_file[no-name]`, `test_delete_without_a_name_on_the_real_manager_reads_no_secret_file[list]`, `[no-name]` |
| M2: read the values before `name = name.strip()` | `test_delete_masks_the_deployment_secrets_in_compose_down_output[ smoke ]` |
| M3: keep `traceback.print_exc()` | `test_delete_masks_an_exception_text_and_its_traceback` |
| M4: `ClickException(str(e))` without the mask | `test_delete_masks_an_exception_text_and_its_traceback` |
| M5: build the delete manager without `secret_values=` | `test_delete_masks_the_deployment_secrets_in_compose_down_output[smoke]`, `[ smoke ]`, `test_delete_masks_a_secret_that_changes_while_rmv_waits_for_confirmation` |
| M6: read the values before the `try` (also for `--list`) | `test_delete_without_a_name_reads_no_secret_file[list]`, `[no-name]`, `test_delete_without_a_name_on_the_real_manager_reads_no_secret_file[list]`, `[no-name]` |
| M7: read the values before the `--rmv` confirmation | `test_delete_masks_a_secret_that_changes_while_rmv_waits_for_confirmation` |

A mutant that uses the module constant `ARCHI_DIR` in place of the `os.environ.get` expression is not detected, because the `archi_home` fixture sets both to the same directory. In a real run the two are equal (D1).

### Measured by Loop 1 (2026-12-19, `origin/dev` `32b80f91`)

- The 19 existing test files that use `cli_main` (`grep -l cli_main tests/unit/*.py`): `551 passed, 1 skipped` on `origin/dev`; `556 passed, 1 skipped` with patch A and the new file. No existing file changed its result.
- `tests/unit/test_cli_secret_masking.py tests/unit/test_cli_delete_secret_masking.py`: `15 passed`.
