## Why

Issue #905 is finding R1 of the ultracode post-PR verification of PR #904 (#902), confirmed by 2 of 2 refuters on 2026-12-24. PR #904 merged on 2026-12-24 (`909f19ae`), so the lookup is on `dev` and the branch base is `origin/dev`. Line numbers are on `origin/dev` `909f19ae` unless a line says "patched".

- `DeploymentManager.foreign_project_containers` (`src/cli/managers/deployment_manager.py:139-181`) runs `docker ps -a` (or `podman ps -a`) through `self._run_streaming(command, cwd=deployment_dir, raw_stdout=True)` (`:162-164`).
- `CommandRunner.run_streaming` (`src/cli/utils/command_runner.py:50`) calls `process.wait()` with no time limit (`:113`).
- So a container engine that accepts the connection but never answers makes `archi delete`, `archi create --force` (also with `--dry`) and `archi evaluate --force` wait with no message. Before PR #904, `handle_existing_deployment` made no engine call, so `create --dry --force` did not wait.
- Measured on 2026-12-25 on the host (Docker 29.9.2), `origin/dev` `909f19ae`: the repro of the issue (a Unix socket that accepts and never answers, `DOCKER_HOST` at it, `handle_existing_deployment(..., force=True)`) gave `exit=124` after 40 s, with no `returned`.
- Design D3 of #902 says that a failed lookup logs a WARNING and the command continues. An engine that does not answer is the one failure that D3 does not reach.

## What Changes

- `CommandRunner.run_streaming` gets a keyword-only `timeout: float | None = None` (patched `command_runner.py:66`). With `None`, nothing changes. With a number, a command that has not ended in time is stopped (terminate, then kill after 5 s, as the `KeyboardInterrupt` branch does) and `subprocess.TimeoutExpired` is raised. The raised error holds the command with each `redact` value masked, and it does not chain the error of `Popen.wait`, which holds the raw command (design D2).
- A module function `_stop(process, grace=5.0)` (patched `command_runner.py:14-21`) holds the terminate-then-kill sequence. The `KeyboardInterrupt` branch and the new time-limit branch both call it (design D3).
- `DeploymentManager._run_streaming` gets the same keyword-only `timeout` (default `None`) and passes it on (patched `deployment_manager.py:110-137`).
- A module constant `LOOKUP_TIMEOUT_SECONDS = 15` (patched `deployment_manager.py:25`). `foreign_project_containers` passes `timeout=LOOKUP_TIMEOUT_SECONDS` (patched `:183`). Its `except Exception` branch then logs the masked WARNING `Could not list the containers of <dir>: Command '<masked command>' timed out after 15 seconds` and continues, as design D3 of #902 says for a failed lookup.
- Docs: in the "Compose project names" note of `docs/docs/cli_reference.md:119`, the sentence "The lookup has no time limit: ..." becomes: an engine that does not answer a lookup in 15 seconds gives a warning and the command continues; the compose commands after the lookup keep no time limit.
- Tests: 1 new file `tests/unit/test_command_runner_timeout.py` (6 tests). `tests/unit/test_deployment_manager_foreign_project.py` gets 3 tests and 1 new parameter, and its `runner` fake records the `timeout` of each command. 8 fakes with a strict signature, in this file and 3 others, accept the new `timeout` keyword.

Out of scope (design Non-Goals): a time limit on `compose images -q`, `compose down` or any other command; a fixture that stubs the lookup in the 41 tests that run a real `docker ps` (finding F4 of #902); a fail-closed policy (issue option B).

## Capabilities

### New Capabilities

None.

### Modified Capabilities

None in `openspec/specs/`. This change ADDs one requirement to the capability `cli-deployment-names`, which the unarchived changes `fix-issue-880-deployment-name-whitespace`, `fix-issue-887-compose-project-collision`, `fix-issue-897-explicit-compose-project` and `fix-issue-902-refuse-foreign-compose-project` introduce. So the delta uses `ADDED`.

## Impact

- Code: `src/cli/utils/command_runner.py` (1 parameter, 1 helper, 1 `except` branch), `src/cli/managers/deployment_manager.py` (1 constant, 1 parameter, 1 keyword argument in the lookup).
- Tests: `tests/unit/test_command_runner_timeout.py` (new); `tests/unit/test_deployment_manager_foreign_project.py`; the fake signatures of `tests/unit/test_deployment_manager_compose_project.py`, `tests/unit/test_deployment_manager_remove_images.py` and `tests/unit/test_force_teardown_foreign_refusal.py`.
- Docs: `docs/docs/cli_reference.md` (one sentence of the "Compose project names" note).
- Behavior: each lookup ends in 15 seconds or less. A symlinked deployment directory has 2 lookups, so up to 30 seconds. A non-dry `create --force` runs the lookup again in the teardown (`delete_deployment`), and then `compose images -q` and `compose down`, which can still wait for an engine that does not answer (they waited before PR #904 too). Every other caller of `run_streaming` passes no `timeout` and is unchanged.
