## Context

Issue #905 is the source. It gives the approach (option A: fail-open with a time limit), the tests, the repro and the acceptance criteria. Its constraint "PR #904 merged" holds: `gh pr view 904` prints `MERGED`, merge commit `909f19ae` = `origin/dev`. Line numbers are on `origin/dev` `909f19ae` unless a line says "patched".

- The lookup: `foreign_project_containers` (`deployment_manager.py:139-181`) runs one `ps -a` per directory of `lookup_directories` (`:41`). An exception gives a masked WARNING and `continue` (`:165-170`); a non-zero exit gives a WARNING and `continue` (`:171-176`). This is design D3 of `openspec/changes/fix-issue-902-refuse-foreign-compose-project/design.md`.
- The callers: `delete_deployment` (`deployment_manager.py:322`, the lookup first) and `handle_existing_deployment` (`src/cli/utils/helpers.py`), which `create` (`cli_main.py:208`) and `evaluate` (`cli_main.py:990`) call under `--force`.
- The wait: `CommandRunner.run_streaming` (`command_runner.py:50-137`) calls `process.wait()` (`:113`). Its `KeyboardInterrupt` branch (`:117-128`) terminates, waits 5 s, then kills.

## Goals / Non-Goals

**Goals:**
- An engine that accepts the connection but never answers makes each lookup end in 15 seconds or less with a masked WARNING, and the command continues as for any failed lookup.
- `run_streaming` with no `timeout` behaves exactly as before, for every existing caller.
- The new error carries no raw secret value.

**Non-Goals:**
- A time limit on `compose images -q`, `compose down`, `compose up` or any other command. After the early check, a non-dry `--force` teardown and `archi delete` run them with no time limit, and they waited before PR #904 too (issue "Out of scope"). A slow but working `down` must not be stopped.
- A fixture that stubs the lookup in the 41 tests that run a real, read-only `docker ps` (finding F4 of #902, a separate decision). The time limit bounds each of them.
- Option B (fail-closed: refuse when the engine does not answer). It changes the D3 policy, and the issue says not to choose it without a human.
- A change of `run_simple`.

## Decisions

### D1. The time limit lives in `run_streaming`, the value in `deployment_manager.py`

`CommandRunner.run_streaming` gets a keyword-only `timeout: float | None = None` (patched `command_runner.py:66`). It calls `process.wait(timeout=timeout)` (patched `:129`); `Popen.wait(timeout=None)` is the same call as `Popen.wait()`, so `None` changes nothing. `DeploymentManager._run_streaming` gets the same keyword-only parameter and passes it on (patched `deployment_manager.py:110-137`). It always passes `timeout=timeout`, so each compose command passes `timeout=None` (test `test_delete_gives_the_time_limit_to_the_lookup_only`). `LOOKUP_TIMEOUT_SECONDS = 15` (patched `:25`) is a module constant, and `foreign_project_containers` passes `timeout=LOOKUP_TIMEOUT_SECONDS` (patched `:183`).

15 seconds is the issue's value: a working local engine answers `ps -a` in well under 1 s, and the repro must end in less than 25 s.

### D2. The raised error is masked and not chained

On `subprocess.TimeoutExpired` from `wait`, the patched branch (`command_runner.py:133-141`) stops the process (D3), joins the reader threads (1 s each, as the `KeyboardInterrupt` branch does), and raises `subprocess.TimeoutExpired(mask_secret_values(command_str, redact), timeout) from None`.

- The error of `Popen.wait` holds `process.args`, the raw command list. `run_streaming` masks the logged command and every output line, so a raw command in a new error would be a new leak path. The lookup masks `str(e)` again (`self._mask`), so its WARNING is safe either way, but another caller can print the error as it is.
- `from None` sets `__suppress_context__`, so a traceback does not print the raw error of `wait` (test `test_the_time_limit_error_masks_the_secret_values`).
- The text is `Command '<masked command>' timed out after <timeout> seconds` (the `subprocess.TimeoutExpired` format). The lookup WARNING is then `Could not list the containers of <dir>: Command '<masked command>' timed out after 15 seconds` (measured in the repro).

### D3. One stop sequence for the time limit and for an interrupt

`_stop(process, grace=5.0)` (patched `command_runner.py:14-21`) runs `terminate()`, `wait(timeout=grace)`, and on `TimeoutExpired` `kill()` and `wait()`. This is the sequence of the old `KeyboardInterrupt` branch (`:119-124`), moved, not changed. Both branches call it. Test `test_an_interrupt_still_stops_the_process` passes before and after the change, and it pins the interrupt branch. Test `test_a_process_that_ignores_terminate_is_killed` pins the kill after the 5 s grace with a fake process, so the suite does not wait 5 s.

### D4. The tests

- `tests/unit/test_command_runner_timeout.py` (new, 6 tests). Two tests start a real child (`<python> -c 'import time; time.sleep(30)'`, one process with no grandchild, so `terminate` closes its pipes) with `timeout=0.5`, and a recording `Popen` subclass gives the started process. The child must be stopped (`poll()` is not `None`) and the call must end in less than 10 s. Two tests use a fake `Popen` that records each call. Two tests run `echo ok` with and with no `timeout`.
- `tests/unit/test_deployment_manager_foreign_project.py`: the `runner` fake records the `timeout` of each command in `timeouts`. New: `test_each_lookup_has_a_time_limit_of_15_seconds` (a symlinked directory, 2 lookups, both with the limit, and the constant is 15), `test_delete_gives_the_time_limit_to_the_lookup_only` (the lookup has the limit; `images -q` and `down` have `None`), `test_a_timed_out_lookup_of_one_path_does_not_hide_the_other` (a copy of `test_a_raised_lookup_of_one_path_does_not_hide_the_other` with `subprocess.TimeoutExpired`, and a masked WARNING), and a third parameter `time-limit` of `test_a_failed_lookup_warns_and_delete_goes_on`.
- 8 fakes, in 4 files, with the strict signature `(command, cwd=None, *, redact=(), raw_stdout=False)` get `timeout=None`, because `_run_streaming` now passes `timeout` to every call: 3 in `test_deployment_manager_foreign_project.py`, 1 in `test_deployment_manager_compose_project.py`, 3 in `test_deployment_manager_remove_images.py`, 1 in `test_force_teardown_foreign_refusal.py`. The other fakes take `**kwargs` and do not change.
- Four tests pass before the change too, and pin behavior that must not change: `test_an_interrupt_still_stops_the_process`, `test_with_no_time_limit_the_call_is_unchanged`, `test_a_timed_out_lookup_of_one_path_does_not_hide_the_other` and the `time-limit` parameter (the `except Exception` branch of D3 of #902 already catches any error).

## Risks / Trade-offs

- **A slow engine.** An engine that answers after more than 15 s now gives a WARNING and the command continues as if no container were found. A foreign container is then not refused by that lookup. This is the D3 policy for a failed lookup (#902), and the issue chose it (option A). The non-dry teardown runs the lookup again.
- **Up to 30 s for a symlinked directory.** Two lookups, each up to 15 s. A non-dry `create --force` runs the lookup in the early check and again in the teardown, so up to 4 lookups before `compose images -q`.
- **The compose commands after the lookup can still wait.** With an engine that does not answer, `archi delete` warns after 15 s and then waits in `compose images -q` or `compose down`. The docs sentence says so, so it does not overclaim. A time limit there is a separate decision (issue "Out of scope").
- **No container engine in the loop image.** The `archi-loop` image has no `docker` and no `podman`, so the repro in the loop prints `returned` before and after the change (the lookup fails at once with `FileNotFoundError`). Only the host gives the red baseline. Loop 1 measured it on the host (see "Measured"); the unit tests and the guard mutants are the proof in the loop.
- **Reader threads after a stop.** If a command starts a grandchild that keeps the pipes open, the reader threads can stay after the 1 s join. The review of 2026-12-25 measured it: with `sh -c 'sleep 6 & sleep 30'` and `timeout=0.3`, the call raised after 2.3 s and Python exited after 30 s. With a time limit the reader threads are now daemon threads, so Python exits at once after the warning (test `test_a_child_that_holds_the_pipes_does_not_keep_python_open`). The grandchild itself is not stopped: `terminate` reaches only the process. With no time limit the threads are as before.
- **A value that shell quoting changes.** The review of 2026-12-25 (round 2) found that `shlex.quote` writes an apostrophe as `'"'"'`, so a mask of the quoted command string missed a secret value with an apostrophe in the directory, and the timeout WARNING showed it in a form that a reader can turn back. `run_streaming` now masks each parsed argument and quotes the command again (`_masked_command`), for the `TimeoutExpired` and for the DEBUG `Executing command:` line. The joined command is masked again, for a value with a space that spans two arguments. If no argument holds a value, the masked string is as before.
- **The whole WARNING is masked.** The review of 2026-12-25 found that the WARNING masked the error text but not the directory. Both WARNINGs of the lookup now mask the whole message (test `test_a_failed_lookup_masks_a_secret_value_in_the_directory`).

## Test oracle (issue acceptance criteria)

| # | Criterion | Proof (Loop 1, host, 2026-12-25) |
|---|---|---|
| 1 | repro prints `returned`, `exit=0`; before: `exit=124`, no `returned` | before (`909f19ae`): `exit=124`, 40.0 s, no `returned`; after (A+B): WARNING, `returned`, `exit=0` |
| 2 | repro under 25 s | 15.2 s |
| 3 | `grep -n "LOOKUP_TIMEOUT_SECONDS = 15"` = 1 line | `25:LOOKUP_TIMEOUT_SECONDS = 15` |
| 4 | `grep -n "timeout=LOOKUP_TIMEOUT_SECONDS"` = 1 line, in `foreign_project_containers` | `183:` (the method is `154-201`) |
| 5 | `grep -c "def run_streaming"` = `1`; `timeout: float \| None = None` after `*` | `1`; `66:` after `*` at `63:` |
| 6 | mutants: no `timeout=` in the lookup, and no raise in `run_streaming`, each fail a new test | M1 `2 failed`, M2 `3 failed` (table below) |
| 7 | targeted and related runs `0 failed`; gate exit 0 | 7 files `125 passed`; 35 related files `929 passed, 1 skipped`; full gate `8940 passed, 60 skipped, 1 xfailed`, diff coverage 100 % (16 lines), exit 0 |
| 8 | no docs sentence says the lookup has no time limit | `grep -c "has no time limit" docs/docs/cli_reference.md` = `0` |

## Guard mutants

Each mutant on the patched tree (A+B), run on the 7 files of task 1.1:

| Mutant | Result |
|---|---|
| M1 the lookup passes no `timeout` | killed, `2 failed, 123 passed` |
| M2 no raise after the stop (the call returns) | killed, `3 failed, 122 passed` |
| M3 `wait()` ignores `timeout` | killed, `3 failed, 122 passed` (61 s) |
| M4 the time-limit branch does not stop the process | killed, `2 failed, 123 passed` |
| M5 `_stop` never kills | killed, `1 failed, 124 passed` |
| M6 the raised command is not masked | killed, `1 failed, 124 passed` |
| M7 the raise keeps the raw context (no `from None`) | killed, `1 failed, 124 passed` |
| M8 `LOOKUP_TIMEOUT_SECONDS = 30` | killed, `1 failed, 124 passed` |
| M9 `_run_streaming` does not pass `timeout` on | killed, `2 failed, 123 passed` |
| M10 every compose command gets the limit | killed, `1 failed, 124 passed` |
| M11 the interrupt branch does not stop the process | killed, `1 failed, 124 passed` |
| M12 the grace is 1 s | killed, `2 failed, 123 passed` |

12 of 12 killed.

## Measured (Loop 1, 2026-12-25, `origin/dev` `909f19ae`, host)

Built in a detached scratch worktree of `origin/dev`. Docker 29.9.2, podman 6.1.4, Python 3.11.15, black 24.10.0.

```
acfa79618645d1ff298c93d0b7cc2f0f16c03af4d447fe7e64c3f9d9e437265a  A-tests.diff
9f05ba5d88ab7906e6589841c4624bc68c032e0a57e02112735df0c94f56964e  B-lookup-time-limit.diff
```

- After A only, the 7 files of task 1.1 gave `6 failed, 119 passed`: 4 `TypeError: CommandRunner.run_streaming() got an unexpected keyword argument 'timeout'` (`test_a_command_that_outlives_the_limit_is_stopped_and_raises`, `test_the_time_limit_error_masks_the_secret_values`, `test_a_process_that_ignores_terminate_is_killed`, `test_a_command_that_ends_in_time_returns_its_output`) and 2 `AttributeError: module 'src.cli.managers.deployment_manager' has no attribute 'LOOKUP_TIMEOUT_SECONDS'` (`test_each_lookup_has_a_time_limit_of_15_seconds`, `test_delete_gives_the_time_limit_to_the_lookup_only`).
- After A and B: `125 passed`. The 35 test files that name the touched code gave `929 passed, 1 skipped`. `black --check` and `isort --check-only` were clean on the 7 Python files.
- The full gate on the staged A+B tree: `8940 passed, 60 skipped, 1 xfailed`; diff coverage 100 % (16 lines, `command_runner.py` and `deployment_manager.py`); exit 0.
- The repro (issue "Commands", with `timeout 40` and `python -u`): before, `exit=124` after 40.0 s; after, the WARNING `Could not list the containers of <tmp>/archi/archi-alpha: Command 'docker ps -a --filter label=com.docker.compose.project.working_dir=<tmp>/archi/archi-alpha --format '{{.Names}} {{.Label "com.docker.compose.project"}}'' timed out after 15 seconds`, then `returned`, `exit=0`, 15.2 s.
