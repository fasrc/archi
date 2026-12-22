## Context

Issue #887 is the source. Its plan step 1 gives a recommended rule, and its acceptance criteria fix the behavior, so no design decision is open. The issue's other options (an explicit unique `name:` in the template, a name rule of `[a-z0-9][a-z0-9_-]*` only) change existing deployments, and the issue says not to take them without a human decision. PR #884 (#880) is merged, so the "branch after PR #884 merges" constraint holds. Line numbers are on `origin/dev` `802ca38d` unless a line says "patched".

The change `fix-issue-880-deployment-name-whitespace` is not archived. It introduces the capability `cli-deployment-names`, so this change ADDs to the same capability, as the issue asks.

## Goals / Non-Goals

**Goals:**
- `archi create`, `delete`, `restart` and `evaluate` never run compose for a deployment whose project name is also the project name of another directory under `ARCHI_DIR`.
- The refusal names both directories, so the operator can see which ones collide.
- A `--name` can not be a path alias of another directory (`/`, NUL).

**Non-Goals:**
- A `name:` key in `base-compose.yaml` or a `-p` flag on the compose commands. Either one changes the project of a running deployment and orphans its containers (issue constraint).
- A stricter name rule such as `[a-z0-9][a-z0-9_-]*`. It refuses names of existing deployments (for example `Alpha`); the issue lists it as an option for a human.
- `archi list-deployments` and `archi delete --list`: they list directories, and their output is fixed by earlier specs.
- `archi sources build`: its `--name` only prints an `archi create` hint, and that `create` gets the check. It gets the `/` and NUL rule from the shared callback.
- A way for `archi delete` to remove a colliding or legacy directory. The docs note (D5) gives the manual steps.

## Decisions

### D1. The compose rule lives in `deployment_name.py`

`normalize_project_name(directory_name)` is the rule of Docker Compose 5.6.1: lowercase, remove each character outside `[-_a-z0-9]`, then remove leading `-` and `_` (measured on 2026-12-22 with `docker compose config`: `-archi-alpha`, `_archi-alpha` and `ARCHI-alpha` all give `archi-alpha`). podman-compose 1.4.0 lowercases and applies `norm_re = re.compile("[^-_a-z0-9]")` (`podman_compose.py:90`, `:2611`) but does not remove leading characters. An `archi-<name>` directory never starts with `-` or `_`, so the two tools agree on every deployment directory. For another directory, the Docker rule finds the larger set, which is the safe side.

`compose_project_name(name)` is `normalize_project_name(f"archi-{name}")`, the issue's recommended helper.

`colliding_deployment_dirs(archi_dir, name)` scans every directory under `archi_dir`, not only the `archi-*` ones, and keeps each one whose normalized name equals `compose_project_name(name)`, except `archi-<name>` itself. It skips files, and a missing `archi_dir` gives `[]`. The result is sorted, so the message is stable. A scan of only `archi-*` was the other option, but `ARCHI-alpha` is the same compose project, and a scan of all directories needs no prefix guard.

`refuse_project_collision(archi_dir, name)` raises `click.ClickException`:
`the deployment 'Alpha' ('<ARCHI_DIR>/archi-Alpha') has the compose project name 'archi-alpha', and so does '<ARCHI_DIR>/archi-alpha'. A compose command for 'Alpha' would act on the containers of that directory too. See "Deployment names" in the archi CLI reference.`
Each directory is shown with `repr()`, so a trailing space or a no-break space is visible (`'.../archi-alpha '`, `'.../archi-alpha\xa0'`).

The logic stays out of `cli_main.py` (issue constraint); `cli_main.py` gets one call per command.

### D2. `/` and NUL are refused by the `--name` callback

The issue's plan step 1 says to refuse a `--name` that holds `/` or a NUL. `validate_deployment_name` keeps the #880 check first (an empty or whitespace-edged name still gets `NAME_RULE`, so the #880 requirement text stays true), then refuses a name that holds `/` or `\x00` with `PATH_RULE = "a deployment name must not hold '/' or a NUL character"`, exit 2, `(got '<repr>')`. So `delete --name "alpha\u00a0/."` exits 2 before the body runs (issue acceptance criterion 2). A separate message was chosen over a longer `NAME_RULE`, because the #880 spec fixes the exact `NAME_RULE` text.

`is_valid_deployment_name` and `display_deployment_name` do not change: a directory name can not hold `/` or NUL, so `delete --list` is not affected. `Alpha` and `alpha.` stay valid names; only a collision refuses them.

### D3. Four call sites, each right after the deployment directory is known

| Command | Patched line | Before which work |
|---|---|---|
| `create` | `cli_main.py:207` | `handle_existing_deployment`, the config load, the `--force` teardown and `compose up` (also `--dry`) |
| `delete` | `cli_main.py:526` | the `--rmv` prompt, the secret read, `delete_deployment` (`compose down`, `rmtree`) |
| `restart` | `cli_main.py:628` | the `compose.yaml` read and `compose up -d <service>` |
| `evaluate` | `cli_main.py:954` | `arm_divergence_refusal`, the config load, the `--force` teardown and `compose up` |

The objective of the issue names `create`, `delete` and `restart`; its plan step 1 names `create` and `delete`. `evaluate` makes `archi-<name>` and runs `compose up` and the `--force` teardown in the same way (`:945`, `:1052`, `:1077`), so the same defect is there; it gets the same one-line call. Each command passes the same `ARCHI_DIR` that it uses for the deployment path: the module constant in `create`, `restart` and `evaluate`, the environment in `delete` (its `archi_dir` lookup moves up from `:532-534` to patched `:522-524`).

In `create` and `restart` the `ClickException` exits 1 with `Error: <message>`. `delete` wraps every error (`:548-554`): it prints a traceback and raises a `ClickException` with the same text, as for its other refusals. `evaluate` wraps it as `Failed due to the following exception: <message>`. All four exit 1, and the message holds both directories.

### D4. The legacy whitespace directory now blocks `delete --name alpha`

With `archi-alpha` and `archi-alpha ` present (a legacy directory that an older `create` made, #880), both are the project `archi-alpha`, so `compose down` for `alpha` also removes the containers that compose made from `archi-alpha ` (for example `archi-alpha-grader-1`). The issue's rule ("refuse the command when another directory under `ARCHI_DIR` gives the same project name") refuses it, and the acceptance control says "with only `archi-alpha` present".

So the control half of the #880 test `test_delete_with_a_whitespace_name_never_deletes_the_stripped_deployment` now removes `archi-alpha ` before it runs `delete --name alpha` (patch A). Its refusal half does not change. The #880 spec scenario "delete with a trailing space never selects the stripped deployment" gets the same edit in its last line (patch B, so that it lands with the code that makes it true). `fix-issue-880-deployment-name-whitespace` still passes `openspec validate --strict` with the edit (measured). The new test `test_delete_refuses_a_valid_name_while_a_legacy_directory_shares_its_project` holds the new behavior.

### D5. One docs paragraph

`docs/docs/cli_reference.md` gets one paragraph "**Compose project names:**" after the "**Deployment names:**" note under `archi delete`: the compose rule with the three example directories, the four commands, the legacy-directory case, the `/` and NUL rule, and what to do (keep one directory; remove the other and its containers with the steps of the note above, which list each container with its directory label). It adds no link. The "**Deployment names:**" line itself does not change, so `test_the_docs_remove_a_legacy_deployment_by_its_directory_label` still reads it.

## Test oracle

| Issue acceptance criterion | Proof |
|---|---|
| With `archi-alpha` present, `archi create --name Alpha` exits non-zero and the compose runner recorder stays empty | `test_create_refuses_a_name_whose_project_is_another_deployments` (`--dry`, and `--force --podman`): exit 1, both directories in the output, the `ConfigurationManager` spy and the `_run_streaming` recorder empty, no `archi-Alpha` |
| With `archi-alpha` (and `archi-Alpha`) present, `archi delete --name Alpha` exits non-zero and the `delete_deployment` recorder stays empty | `test_delete_refuses_a_name_whose_project_is_another_deployments`: exit 1, both directories in the output, both recorders empty, both directories still there |
| `archi delete --name "alpha\u00a0/."` exits 2 with the name rule in the output | `test_delete_refuses_a_path_alias_of_another_deployment`: exit 2, `PATH_RULE` and `(got 'alpha\xa0/.')` in the output, both recorders empty |
| `archi delete --name alpha` with only `archi-alpha` present still calls `delete_deployment("alpha", ...)` | `test_delete_still_deletes_a_deployment_with_no_collision` (`archi-alpha` and a non-colliding `archi-beta`): exit 0, recorder `["alpha"]` |
| The gate exits 0 | the hook commit of task 1.1 |

Each spy has a control: `test_create_runs_past_the_check_with_no_collision`, `test_restart_still_restarts_a_deployment_with_no_collision` and `test_evaluate_runs_past_the_check_with_no_collision` show that the spy or recorder is on the path of each command, so a "not called" result is not hollow.

## Guard mutants

Run on the patched stage (A then B) against the new file, `test_cli_deployment_name_whitespace.py`, `test_cli_delete_list.py` and `test_cli_delete_secret_masking.py` (108 items). Each mutant fails at least one named test:

| Mutant | Result | A test that fails |
|---|---|---|
| M1 `create` without the call | 2 failed | `test_create_refuses_a_name_whose_project_is_another_deployments` |
| M2 `delete` without the call | 2 failed | `test_delete_refuses_a_name_whose_project_is_another_deployments` |
| M3 `restart` without the call | 1 failed | `test_restart_refuses_a_name_whose_project_is_another_deployments` |
| M4 `evaluate` without the call | 1 failed | `test_evaluate_refuses_a_name_whose_project_is_another_deployments` |
| M5 no lowercase | 12 failed | `test_compose_project_name` |
| M6 no character filter | 6 failed | `test_delete_refuses_a_valid_name_while_a_legacy_directory_shares_its_project` |
| M7 no leading `-`/`_` removal | 3 failed | `test_normalize_project_name_obeys_docker_compose` |
| M8 `archi-<name>` itself not excluded | 10 failed | `test_delete_still_deletes_a_deployment_with_no_collision` |
| M9 a file counts as a directory | 1 failed | `test_colliding_deployment_dirs_lists_only_the_other_directories` |
| M10 no missing-`ARCHI_DIR` guard | 1 failed | `test_colliding_deployment_dirs_without_the_archi_dir` |
| M11 no `/` and NUL rule | 7 failed | `test_delete_refuses_a_path_alias_of_another_deployment` |
| M12 NUL not refused | 1 failed | `test_validate_refuses_a_path_character[a\x00b]` |
| M13 message without the other directories | 7 failed | `test_refuse_project_collision_names_both_directories` |
| M14 message without the own directory | 7 failed | `test_refuse_project_collision_names_both_directories` |

## Risks / Trade-offs

- **A legacy or accidental duplicate directory now blocks `archi delete` of the valid deployment.** That is the issue's rule (D4): `compose down` there would also remove the other directory's containers. The operator removes one directory by hand (docs note, D5), then archi works again. The message names both directories and points to the note.
- **A non-archi directory under `ARCHI_DIR` can refuse a name.** Only when its name normalizes to `archi-<name>` (for example `ARCHI-alpha`). Compose treats it as the same project, so the refusal is correct, and the message names it.
- **A name with `/` that an older `create` accepted** made a nested directory (`archi-a/b` is `b` inside `archi-a`). `--name a/b` is now refused everywhere. archi never listed such a deployment under its own name (`delete --list` shows `a`), so no listed name changes.
- **A case-insensitive filesystem** (macOS): `archi-Alpha` and `archi-alpha` are one directory, `iterdir` returns its real name, and `create --name Alpha` is refused while `archi-alpha` exists. That is the safe answer: on such a filesystem the `--force` teardown of `archi-Alpha` removes `alpha`.
- **`COMPOSE_PROJECT_NAME`** in the environment overrides the directory name for both tools. archi does not set it, and the check does not model it.
