## Why

Issue #864 (PR #870, merged 2026-12-19 as `3ba46186`) gave the deployment's secret values to the `DeploymentManager` of `archi delete`. That made `archi delete --rmi` the first caller that removes images with a mask on. Issue #872 records the defect that this exposes. On `origin/dev` `5ad9afb2`:

- `src/cli/managers/deployment_manager.py:36` `_run_streaming` calls `CommandRunner.run_streaming(command, cwd=cwd, redact=self.secret_values)` and masks the returned stdout and stderr again. `CommandRunner.run_streaming` (`src/cli/utils/command_runner.py:50`) also masks the stdout and stderr that it returns.
- `:252` `_remove_images` runs `<compose> -f compose.yaml images -q` through `_run_streaming`, splits the masked stdout into image IDs, and runs `<tool> rmi <id>` for each one (`:269-270`). It ignores the exit code of `rmi` and logs `Removing image with id: ...` in each case (`:271`).
- `src/cli/cli_main.py:518-526` builds the `delete` manager with `secret_values=` and calls `delete_deployment(..., remove_images=rmi)`. The `create --force` teardown passes `remove_images=False` (`src/cli/utils/helpers.py:350`), so it is not affected.

If a known value of 8 or more characters occurs inside an image ID, the `rmi` argument holds `[REDACTED]`, the removal fails, and `archi delete` still reports success. Image IDs are hex, so a real secret almost never matches, but a short hex or numeric value can. Measured on a scratch copy of `origin/dev`: with the value `0123456789ab` and the ID `sha256:0123456789abcdef`, the recorded command is `docker rmi sha256:[REDACTED]cdef`.

## What Changes

- `CommandRunner.run_streaming` gets a keyword-only `raw_stdout: bool = False`. With `True`, the returned stdout is not masked. The logged command, each logged output line, and the returned stderr stay masked. The default keeps every caller as it is (design D1).
- `DeploymentManager._run_streaming` gets the same keyword. It passes it on, and with `True` it does not mask the returned stdout again. The returned stderr stays masked (design D1).
- `_remove_images` asks for raw stdout for `images -q` only, and uses each raw, stripped ID as the `rmi` argument. A blank line is skipped, as before (design D2).
- `_remove_images` checks the exit code of each `rmi`. On a non-zero exit it logs one WARNING with the masked ID, the exit code and the masked stderr, and it does not log the `Removing image with id` line for that ID. On exit 0 it logs `Removing image with id: <masked ID>` (design D3).
- The `Could not remove images: <error>` warning masks the error text (design D4).
- Tests: 1 new file, `tests/unit/test_deployment_manager_remove_images.py` (7 items). No existing test changes.

Out of scope: `CommandRunner.run_simple`; every other `DeploymentManager` method; `src/cli/utils/redaction.py`; `cli_main.py`; a change from `rmi` to `compose down --rmi all` (the issue's plan step 4 says not to change the approach in the PR; design "Non-Goals"); docs (design D5).

## Capabilities

### New Capabilities

None.

### Modified Capabilities

- `cli-secret-masking`: image removal uses the raw image IDs and logs only masked text, and `CommandRunner.run_streaming` can return raw stdout for that one use. The capability is still in the unarchived #862 change (`openspec/specs/cli-secret-masking/` does not exist on `origin/dev`), so the delta is one `ADDED` requirement with a name distinct from those of #862 and #864.

## Impact

- Code: `src/cli/utils/command_runner.py` (`run_streaming`: 1 keyword, 3 lines), `src/cli/managers/deployment_manager.py` (`_run_streaming` and `_remove_images`).
- Tests: `tests/unit/test_deployment_manager_remove_images.py` (7 items).
- Behavior: `archi delete --rmi` removes an image whose ID holds a known value. A failed `rmi` now shows a WARNING at the default verbosity. The other output stays the same.
