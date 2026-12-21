## Context

Issue #880 is the source. It gives a recommended rule (plan step 1) and three tests (plan step 3), so no design decision is open. PR #876 (#869, `archi delete --list`) is merged, so the issue's "branch from #876's head" clause does not apply. Line numbers are on `origin/dev` `858fb007` unless a line says "patched".

Two earlier changes on `dev` are not archived and touch the same code: `fix-issue-864-delete-secret-masking` (the masking in `delete`; its test has a `" smoke "` case that depends on the strip) and `fix-issue-869-delete-list` (the `--list` output).

## Goals / Non-Goals

**Goals:**
- `archi delete --name <n>` acts only on `archi-<n>`, the directory that `archi create --name <n>` made.
- A name with surrounding whitespace can not be created and can not select another deployment.
- A directory with such a name, made by an older `create`, is visible in `archi delete --list`.

**Non-Goals:**
- `archi list-deployments`. The #869 spec (requirement "archi list-deployments SHALL keep its output") fixes its output, and it also uses `replace("archi-", "")`. The issue asks only for `delete --list`.
- A way for `archi delete` to remove a legacy whitespace directory. The issue's recommended rule refuses such a name everywhere. The docs note (D5) gives the manual steps.
- Other name rules, for example `/` or a whitespace character inside a name (`"a b"` stays valid). The issue's rule is only about surrounding whitespace.
- `scripts/benchmarking/push_*_to_argilla.py`: their `--name` is an argparse option of a script, not a deployment name of the CLI.

## Decisions

### D1. One rule, one helper module, a Click callback

The rule is `bool(name) and name == name.strip()`, the issue's plan step 1 ("reject a `--name` that differs from its `.strip()` (or that is empty after the strip)"). An empty name is refused too: `create --name ""` made the directory `archi-`. `str.strip()` removes every character for which `str.isspace()` is true (space, tab, newline, and other Unicode whitespace), so the rule covers each of them.

The rule lives in a new module, `src/cli/utils/deployment_name.py`, as `is_valid_deployment_name`, with the Click callback `validate_deployment_name(ctx, param, value)` and the display helper `display_deployment_name` (D3). A callback runs while Click parses the options, before the command function is called. So a bad name is refused before any work: `create` prints no "Starting ARCHI deployment process...", makes no directory, and `delete` reads no secret file and runs no `compose` command. Click 8.1.7 (installed) calls the callback with `None` for an optional option that was not given; a probe on the host showed this, so `None` passes through and `delete --list` and `delete` with no name keep their own handling. A refused name exits 2 with `Error: Invalid value for '--name' / '-n': <rule> (got '<name>').` (probe and tests).

A check inside each command body was the other option. It would need five copies, and in `create` and `evaluate` it would come after the first `click.echo`. The new module also keeps the logic out of `cli_main.py`, which is large; `cli_main.py` gets only thin call sites.

### D2. All five `--name` options, and the strip goes

`grep -n '"--name"' src/cli/cli_main.py` on `858fb007` gives `create` (`:70`), `delete` (`:412`), `restart` (`:542`), `evaluate` (`:825`) and `sources build` (`:1161`). Each gets `callback=validate_deployment_name` (patched lines 78, 425, 563, 854, 1195). `sources build --name` is only used for the printed `archi create --name <n> ... --force` hint, but that hint would be refused by `create`, so the rule applies there too (the issue says "every other command with `--name`"). `src/cli/qa_eval.py` has no `--name` option.

`name = name.strip()` and its comment (`:500-501`) go. With the callback, a name that reaches that line already equals its strip, so the line is dead; the issue's acceptance criterion is that `grep -n 'name = name.strip()' src/cli/cli_main.py` prints nothing. A test can not see the strip (mutant M13 survives), so the grep is the check for it.

A structural test walks every Click command in `cli_main` (also the commands inside a group), and asserts that the commands with a `--name` option are exactly `build`, `create`, `delete`, `evaluate`, `restart`, and that each has this callback. A new command with `--name` and no callback fails it.

### D3. `delete` shows a bad name with `repr()`

`_deployment_names()` (`:782`) still returns the raw names, sorted, so that they stay the directory names. The two places that print them call `display_deployment_name`: the `--list` loop (`:478-479`) and the `Available deployments:` line of the missing-name error (`:488`). A valid name prints as before. A bad name prints with `repr()`: `'alpha '`, `' beta'`, `''` (the directory `archi-`), `'\talpha'`. The sort is on the raw names, so `alpha` comes before `'alpha '`. The docstring of `_deployment_names` changes, because a listed bad name is no longer a name that `delete --name` accepts.

### D4. The `" smoke "` case of the #864 masking test goes

`tests/unit/test_cli_delete_secret_masking.py:32` parametrizes `test_delete_masks_the_deployment_secrets_in_compose_down_output` with `["smoke", " smoke "]` and expects exit 0 and a removed directory for both. That case held the #864 rule "read the values after the strip" (its design, mutant M2). With no strip, the name that `delete` reads is the name that `delete_deployment` gets, so the case has nothing left to hold, and with the rule it exits 2. The test keeps `"smoke"` only. The new file holds the whitespace case: the command body never runs (the spy on `setup_cli_logging`, the first call of `delete`), so no secret file is read.

### D5. One docs note

`docs/docs/cli_reference.md` states no naming rule today (the issue's plan step 4 says to update it only "if it states a naming rule"). The behavior change is visible to an operator, so one paragraph "**Deployment names:**" goes under `archi delete`, after its "Secret values in output" note: the rule, the five commands, the quoted `--list` form, and the manual removal of a legacy directory. Each claim maps to a test or to D2 and D3.

The removal step must not run compose in the legacy directory (PR #884 review). Docker Compose 5.6.1 and podman-compose 1.4.0 remove the whitespace from the project name, so `archi-alpha ` and `archi-alpha` are the same project `archi-alpha`, and `compose down` there stops the deployment `alpha`. A deployment with a bad name can still own containers: `grader` and `mattermost` have no `container_name`, so compose names them from the project. The `working_dir` label of a container keeps the whitespace, but a `docker ps` filter on it did not match a directory with a trailing space (Docker 29.9.2). So the note lists the containers of the project with the label printed by `printf "%q"` (Docker 29.9.2 and Podman 6.1.4 both ran the format), and the operator removes only the containers whose directory shows the whitespace. `test_the_docs_remove_a_legacy_deployment_by_its_directory_label` holds the note to that method.

### D6. Edit the strip text of the unarchived #864 and #869 deltas

Neither `cli-secret-masking` nor `cli-deployment-listing` is in `openspec/specs/`, so a `MODIFIED` delta here is not possible. Their text would be false after this change:
- `fix-issue-864-delete-secret-masking/specs/cli-secret-masking/spec.md`: "after the name is stripped" goes, with a note on #880; the scenario "the name has surrounding whitespace" now says the command exits 2 before it reads a secret file or runs `compose down`, and the output holds neither value.
- `fix-issue-869-delete-list/specs/cli-deployment-listing/spec.md`: "Each name MUST be the directory name with only its leading `archi-` removed" gets the one exception (a bad name is shown with `repr()` and refused by `delete --name`).

Both changes still pass `openspec validate --strict` with the edits (measured). The edits are in patch B, so they land in the same commit as the code that makes them true.

## Test oracle

| Issue acceptance criterion | Proof |
|---|---|
| `grep -n 'name = name.strip()' src/cli/cli_main.py` prints nothing | the grep, exit 1 |
| The three tests of plan step 3 fail on `origin/dev` and pass on the branch | (a) `test_delete_with_a_whitespace_name_never_deletes_the_stripped_deployment`, (b) `test_create_with_a_whitespace_name_refuses_before_any_work`, (c) `test_delete_list_shows_a_bad_name_with_repr`: all three in the 25 red failures, all pass green |
| With `archi-alpha` and `archi-alpha ` present, `delete --name "alpha "` never calls `delete_deployment("alpha", ...)` | (a): exit 2, the rule in the output, the recorder empty, both directories still there; the control `--name alpha` records `["alpha"]` |
| `create --name "alpha "` exits non-zero and creates no `archi-alpha ` directory | (b): exit 2, no "Starting ARCHI deployment process", the body spy not called, `ARCHI_DIR` absent or empty |
| The gate exits 0 | the hook commit of task 1.1 |

The spy tests have a control each (`test_each_command_runs_its_body_for_a_valid_name`, 5 items): with `--name alpha` the spy is called once, so the spy is on the path of each command and a "not called" result is not hollow.

## Guard mutants

Run on the patched stage against the new file plus `test_cli_delete_list.py` and `test_cli_delete_secret_masking.py` (68 items):

| Mutant | Result |
|---|---|
| M1 `create` with no callback | 6 failed |
| M2 `delete` with no callback | 6 failed (with test (a)) |
| M3 `restart` with no callback | 5 failed |
| M4 `evaluate` with no callback | 5 failed |
| M5 `sources build` with no callback | 5 failed |
| M6 the rule uses `rstrip()` | 15 failed (the leading-whitespace cases) |
| M7 an empty name allowed | 8 failed |
| M8 `None` refused | 18 failed (`--list`, no name, the `None` unit case) |
| M9 `--list` with no display | 1 failed, test (c) |
| M10 the missing-name line with no display | 1 failed |
| M11 `repr()` for every name | 12 failed |
| M12 strip the name in place of a refusal | 29 failed |
| M13 `name = name.strip()` kept in `delete` | survives: dead after the callback; the acceptance grep catches it |

## Measured (Loop 1, 2026-12-21, `origin/dev` `858fb007`)

- Patch A (the new module, the new test file, the #864 test edit) on a fresh worktree: the new file gives `25 failed, 22 passed`, every failure an `AssertionError`. The 22 that pass are the 17 unit tests of the new module and the 5 controls.
- Patch B (the wiring, the docs note, the two spec edits) on top: `47 passed`.
- The 29 test files that name `cli_main`, `sources_build`, `deployment_name` or `DeploymentManager`: `821 passed, 1 skipped` (the 28 old files on `origin/dev`: `775 passed, 1 skipped`; 775 - 1 + 47 = 821).
- diff-cover on those files against `origin/dev`: `src/cli/cli_main.py` and `src/cli/utils/deployment_name.py` 100 %, 15 lines, 0 missing.
- `black --check` (24.10.0) and `isort --check-only` (6.0.1) clean on the four Python files. `openspec validate --strict` passes for #864 and #869 with the edits.
- The seven patched files after `git apply` were byte-equal to the stage that the mutants ran on.

## Risks / Trade-offs

- An operator with a legacy whitespace directory can no longer remove it with `archi delete`. Before, `delete` acted on the stripped name, which was the wrong directory, so it could not remove it safely either. The docs note gives the manual steps.
- A script that passed a name with surrounding whitespace to `create`, `restart` or `evaluate` now gets exit 2. Such a name made a directory that `delete` could not find, so the refusal is the intended change.
- `delete --name ""` now exits 2 with the rule. Before, it gave the "Please provide a deployment name" message with the list. `delete` with no `--name` keeps that message.
