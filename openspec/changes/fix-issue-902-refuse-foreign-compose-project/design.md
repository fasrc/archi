## Context

Issue #902 is the source. It gives the approach (a label lookup before any `down`, in `delete_deployment` and in the non-destructive phase of `--force`), a recommended failure policy, the tests and the acceptance criteria. Its branch-base constraint resolves to `origin/dev`: PR #901 merged on 2026-12-23 (`2c1c9787`). Line numbers are on `origin/dev` `2c1c9787` unless a line says "patched".

The issue measured the defect with Docker Compose 5.6.1 and podman 6.1.4 / podman-compose 1.4.0:

- Docker Compose labels each container with `com.docker.compose.project` and `com.docker.compose.project.working_dir` (the absolute project directory, as given). podman-compose 1.4.0 sets the same labels, with `working_dir` = the real path (`podman_compose.py:2200-2207`).
- `docker ps -a --filter label=com.docker.compose.project.working_dir=<dir> --format '{{.Names}} {{.Label "com.docker.compose.project"}}'` works, and podman 6.1.4 accepts the same filter and format.
- With Docker Compose, `down -p <canonical>` leaves every container of the other project. podman-compose 1.4.0 `down` removes containers by name, so only the services with no fixed `container_name` (`grader`, `mattermost`) stay. The guard is correct for both tools, because it refuses before any `down`.

The plan had an ultracode review on 2026-12-24 (3 independent refuters, real Docker and podman probes). Section "Plan review" lists each finding and what this design did with it.

## Goals / Non-Goals

**Goals:**
- `archi delete` refuses, before it stops or removes anything, a deployment that has a container in another compose project, and names each such container and its project.
- `archi create --force` and `archi evaluate --force` refuse the same case before the teardown and before any new file is written.
- If the container engine does not answer, the commands behave as before (a masked WARNING).
- No deployment that has no foreign container is refused, also when a secret value of the deployment occurs in its project name.

**Non-Goals:**
- `archi restart`. `restart_service` runs `up -d <service>` with the canonical `-p`; with foreign containers that have a fixed `container_name`, `up` fails with a name conflict. That failure is loud, not silent, and the issue does not name `restart`.
- A change of the project name of any deployment. The guard only reads labels (issue constraint).
- A removal of the foreign containers by archi. The operator decides which containers belong to the deployment (docs).
- A container that compose makes between the lookup and `down` (a concurrent command). `dev` has the same race for two concurrent commands (#897 design Non-Goals).
- A change of `archi delete`'s error output. It prints the traceback, then `Error: <message>`, for every error (`cli_main.py:553-560`; `test_delete_masks_an_exception_text_and_its_traceback` asserts the traceback). The refusal follows that.
- A change of `remove_existing_deployment`'s catch-all for other teardown errors (`helpers.py`). It still logs them and goes on. Only the refusal goes through it (review fix of PR #904, see M1).

## Decisions

### D1. `delete_deployment` refuses first

In `delete_deployment`, inside `if deployment_dir.exists():` and before `_image_ids` (`:230`) and `stop_deployment` (`:234`), the patched code (`:333-347`) calls `self.foreign_project_containers(deployment_dir)`. If it returns a container, it raises `DeploymentError(self._mask(foreign_containers_message(...)), 1)`. So `images -q`, `down`, `rmi`, the volume removal and `shutil.rmtree` do not run. `archi delete` (`cli_main.py:546`) catches the exception and raises `click.ClickException` with its masked text (exit code 1), as for every `DeploymentError`. A missing directory runs no lookup (the existing "does not exist" branch).

### D2. `--force` refuses in `handle_existing_deployment`

`remove_existing_deployment` catches every exception as a warning (`helpers.py:354-355`), so the check can not rely on the refusal of `delete_deployment`. The patched `handle_existing_deployment(base_dir, name, force, use_podman=False)` (`helpers.py:299`) keeps its "already exists" refusal without `--force`, and adds (patched `:321-341`): under `--force`, with an existing directory, it builds `DeploymentManager(use_podman, secret_values=deployment_secret_values(base_dir))`, calls `foreign_project_containers(base_dir)`, and raises `click.ClickException(mask_secret_values(message, manager.secret_values))` if that returns a container.

- `create` calls it at `cli_main.py:208`, before `ConfigurationManager` and every file write. `evaluate` calls it at `:988`, after the config load and bank preflight, and before `SecretsManager`, the volumes and the teardown. Both now pass `other_flags.get("podman", False)`. The parameter has a default, so the other callers and tests that pass 3 arguments do not change.
- The check also runs under `create --dry --force`. The lookup is read-only, and a dry run then predicts the refusal of the real run. With `--dry` the Docker-availability check is skipped (`cli_main.py:180-188`), so a missing engine gives only the WARNING of D3.
- The secret values are those that the teardown masks (`helpers.py:344-346`), so `archi delete` and `archi create --force` print the same masked message. `deployment_secret_values` never raises (`redaction.py:179-233`).

### D3. The lookup

`lookup_directories(deployment_dir)` (patched `deployment_manager.py:33-44`) returns `[str(deployment_dir.absolute())]`, plus `os.path.realpath(deployment_dir)` if it differs. `container_lookup_command(tool, directory)` (patched `:47-51`) returns `<tool> ps -a --filter <label> --format <format>`, where `<label>` is `shlex.quote("label=com.docker.compose.project.working_dir=<dir>")` and `<format>` is `shlex.quote('{{.Names}} {{.Label "com.docker.compose.project"}}')`. `foreign_project_containers(deployment_dir)` (patched `:131-173`) runs that command for each directory through `self._run_streaming(command, cwd=deployment_dir, raw_stdout=True)`, with `<tool>` = `podman` with `use_podman`, else `docker`.

- **Both paths, both tools.** Docker Compose writes the path as given and podman-compose the real path, so one rule covers both tools. For a directory with no symlink the two paths are equal and one lookup runs.
- **Raw output (the #872 pattern of `_image_ids`).** `archi delete` and the teardown build the manager with every `.env` and `secrets/*.txt` value of the deployment. If one of them occurs in `archi-<name>`, a masked label reads `archi-[REDACTED]`, differs from the project, and refuses the deployment's own containers (plan review A0, measured with Docker Compose 5.6.1). So the comparison uses the raw label. The raw names and projects are returned, never logged; each message that holds them is masked (D4). The stderr in a WARNING is masked by `_run_streaming`; an exception text by `self._mask`.
- **Quoted filter.** `CommandRunner.run_streaming` splits with `shlex.split` (`command_runner.py:68`), so a path with a space stays one argument (test `test_a_directory_with_a_space_is_one_filter_argument`). With no shell-special character, `shlex.quote` adds no quotes and the command string is readable.
- **Parse.** Each non-empty line is `<name> <project>`; the first space splits it. Each `(name, project)` whose project is not `project` is returned once, in order. A container with no project label gives the project `''` and counts as foreign.
- **Failure policy (issue Plan step 2).** An exception logs `Could not list the containers of <dir>: <masked text>`; a non-zero exit logs `Could not list the containers of <dir> (exit code <n>): <masked stderr>`. That lookup gives no container, and the other lookup still runs, so a found container is never dropped (test `test_a_failed_lookup_of_one_path_does_not_hide_the_other`). With no engine on `PATH`, `Popen` raises `FileNotFoundError`, which is this case.

### D4. The message

`foreign_containers_message(action, deployment_dir, containers, use_podman)` (patched `:54-84`) returns, for `action` = `delete deployment 'alpha'` (D1) or `replace deployment 'alpha'` (D2):

```
Refusing to delete deployment 'alpha': compose made these containers from <dir> in another compose project than 'archi-alpha':
  old-chatbot (project 'nr-override')
archi runs compose with -p archi-alpha, so compose down can leave these containers running. Nothing was stopped or removed. List the containers with: <the lookup command of each directory, joined by " and "> . Make sure that each container belongs to this deployment, remove it with 'docker rm -f <name>', then run the command again. See 'Compose project names' in the CLI reference.
```

"can leave these containers running" is true for both tools: Docker Compose leaves all of them, podman-compose 1.4.0 those with no fixed `container_name` (plan review A2).

**Masking (plan review A1 and F2).** The issue names `COMPOSE_PROJECT_NAME` in the deployment's `.env` as one cause, and each `.env` value is a masked secret value (#864). In that case the project and each compose-generated name (`<override>-<service>-1`) print as `[REDACTED]`. This design keeps the #864 and #872 rule that no raw secret value is printed, and adds the listing command to the message, so the operator can see each name. Both commands mask the same way (D2). The alternative, to print the raw names and projects in this one message, is listed in "For a human to weigh".

### D5. Tests

`tests/unit/test_deployment_manager_foreign_project.py` patches `CommandRunner.run_streaming` with a fake engine: a `ps -a` command returns the stdout set for its working directory (parsed from argv item 4), and each compose command succeeds with no output. `DeploymentManager._run_streaming` masks the stdout of a call without `raw_stdout`, as in production, so the secret-value tests see the masking. Fixtures build directories under `tmp_path.resolve()`, so a directory with no symlink gives one lookup. The CLI tests replace the first call after the check (`ConfigurationManager` for `create`, `SecretsManager` for `evaluate`) with a spy that raises, so a run with no refusal stops before any volume, file or engine call (an earlier stage of this plan let a red `evaluate` run reach `VolumeManager` and make 3 empty podman volumes; they were removed).

| Test | Items | What it proves |
|---|---|---|
| `test_the_lookup_is_one_ps_command_per_directory` | 2 | exact command string and argv, docker and podman |
| `test_a_directory_with_a_space_is_one_filter_argument` | 1 | the filter value stays one argument |
| `test_only_the_containers_of_another_project_are_returned` | 2 | own project, empty line and no-label line handled |
| `test_a_symlinked_directory_is_also_looked_up_by_its_real_path` | 2 | link path, then real path; de-duplicated |
| `test_a_failed_lookup_of_one_path_does_not_hide_the_other` | 1 | D3 failure policy per lookup |
| `test_the_project_is_the_normalized_directory_name` | 1 | `archi-Alpha` owns project `archi-alpha` |
| `test_delete_refuses_a_container_of_another_project` | 2 | issue AC 1: `DeploymentError`, only the lookup ran, directory in place |
| `test_a_secret_value_in_the_project_does_not_refuse_the_deployment` | 2 | D3 raw output: secret `alphalong` in `archi-alphalong`, delete goes on |
| `test_the_refusal_masks_the_secret_values` | 1 | D4: `[REDACTED]-grader-1 (project '[REDACTED]')`, listing command, no raw value |
| `test_delete_goes_on_when_no_container_is_in_another_project` | 4 | issue AC 2: lookup, `images -q`, `down`, directory removed |
| `test_a_failed_lookup_warns_and_delete_goes_on` | 2 | issue AC 3: masked WARNING (exit code and exception), then `down` |
| `test_delete_of_a_missing_directory_runs_no_lookup` | 1 | no lookup without a directory |
| `test_force_refuses_a_container_of_another_project` | 2 | `handle_existing_deployment` refuses, docker and podman |
| `test_force_goes_on_with_no_container_of_another_project` | 1 | control |
| `test_no_lookup_without_force_or_without_the_directory` | 1 | "already exists" first; no directory, no lookup |
| `test_create_force_refuses_before_the_teardown` | 3 | issue AC 4: `--force`, `--force --dry`, `--force --podman`; no later call, marker intact |
| `test_create_force_masks_the_deployment_secrets_in_the_refusal` | 1 | D2: the `.env` value `nr-override-long` is masked in `create --force` too |
| `test_create_force_goes_past_the_check_with_no_foreign_container` | 1 | control: the spy is on the path |
| `test_evaluate_force_refuses_before_the_teardown` | 1 | `evaluate --force --podman` refuses before `SecretsManager` |
| `test_evaluate_force_goes_past_the_check_with_no_foreign_container` | 1 | control: the config reaches the spy |
| `test_delete_command_prints_the_refusal` | 1 | `archi delete` exits 1 and prints the message |

Each refusal test checks the container line, the directory, "Nothing was stopped or removed.", the exact listing command and the `rm -f` hint (`_assert_refusal`). The module also defines `lookup_command(tool, directory)` and `lookup_commands(tool, directory)` (path as given, then the real path if it differs). Four existing files change:

- `tests/unit/test_deployment_manager_compose_project.py` (imports `lookup_commands`): `test_delete_names_the_project` (6 items), `test_compose_project_name_in_the_environment_changes_nothing` (2; the 4 compose commands are now filtered from the 5 commands), `test_a_symlinked_directory_keeps_the_project_of_its_own_name` (2; two lookups, link then real path).
- `tests/unit/test_deployment_manager_remove_images.py` (imports `lookup_commands`): `_patch_compose` answers a `ps -a` command with no output (before, its `else` branch printed `Deleted: <id>`, which parses as a foreign container); `test_delete_reads_the_image_ids_before_compose_down` (1) and `test_a_failed_image_lookup_still_stops_the_deployment` (2).
- `tests/unit/test_cli_delete_secret_masking.py`: `test_delete_masks_the_deployment_secrets_in_compose_down_output` (1; 2 commands, lookup then `down`) and the fake of `test_delete_masks_a_secret_that_changes_while_rmv_waits_for_confirmation`.
- `tests/unit/test_cli_secret_masking.py`: the fake of `test_force_teardown_masks_the_old_deployment_secrets`.

The last two fakes answer every command with a secret on stderr and exit 1. Without the change to them, the lookup's masked WARNING alone satisfied their positive `[REDACTED]` assertions, so they no longer proved that `stop_deployment` logs the masked `down` stderr (plan review M0). Their fakes now answer a `ps -a` command with exit 0 and no output; mutant M22 proves they discriminate again.

### D6. Docs

In the "**Compose project names:**" note (`docs/docs/cli_reference.md:119`), the sentences after "the containers of that deployment are in another project." become: with Docker Compose, `compose down` does not find these containers; the measured podman-compose 1.4.0 sentence (kept); so `archi delete`, `archi create --force` (also with `--dry`) and `archi evaluate --force` first list the containers that compose made from the directory (the same `ps` command; absolute path, and the real path); if one is in another project, the command refuses and prints each with its project and the listing command; the message masks each secret value, so a `[REDACTED]` name is seen with the listing command; if the engine does not answer, it logs a warning and continues as before; then the check and `rm -f` remedy. The rest of the note does not change.

## Test oracle

| Issue acceptance criterion | Proof |
|---|---|
| lookup prints `old-chatbot nr-override` for `archi-alpha`: `delete_deployment` raises `DeploymentError` naming both, runs no `down` and no `images -q`, directory in place; fails before the change | `test_delete_refuses_a_container_of_another_project` (2 items; red: `DID NOT RAISE`) |
| lookup prints only `archi-alpha` containers or nothing: `images -q` and `down` as before | `test_delete_goes_on_when_no_container_is_in_another_project` (4 items) and `test_a_secret_value_in_the_project_does_not_refuse_the_deployment` (2) |
| lookup exits non-zero: WARNING, then continue | `test_a_failed_lookup_warns_and_delete_goes_on` (2 items: exit code, exception) |
| `archi create --force` refuses before `remove_existing_deployment` (no `down`, directory unchanged) | `test_create_force_refuses_before_the_teardown` (3 items) and its control |
| the podman path also filters on the real path of a symlinked directory | `test_a_symlinked_directory_is_also_looked_up_by_its_real_path` (2 items: podman and docker) |
| the gate exits 0 | the hook commit of task 1.1 |

## Guard mutants

Run on the patched stage (A then B) against the 5 test files of task 1.1 (95 items). Each mutant fails at least one test (script `/tmp/nl902-tools/mutants.py`, Loop 1, 2026-12-24):

| Mutant | Result |
|---|---|
| M1 `delete_deployment` does not refuse | 4 failed, 91 passed |
| M2 `images -q` runs before the refusal | 26 failed, 69 passed |
| M3 no real-path lookup | 5 failed, 90 passed |
| M4 real-path lookup only | 5 failed, 90 passed |
| M5 project = raw directory name (no normalization) | 1 failed, 94 passed |
| M6 a raised lookup is not caught | 1 failed, 94 passed |
| M7 a non-zero exit is not checked | 2 failed, 93 passed |
| M8 a failed lookup stops the other lookup | 1 failed, 94 passed |
| M9 no de-duplication | 2 failed, 93 passed |
| M10 an empty line counts as a container | 2 failed, 93 passed |
| M11 the filter value is not quoted | 1 failed, 94 passed |
| M12 the exception text is not masked | 1 failed, 94 passed |
| M13 the message has no project | 11 failed, 84 passed |
| M14 `--force` does not refuse | 7 failed, 88 passed |
| M15 `--force` ignores `--podman` | 5 failed, 90 passed |
| M16 `create` passes no `--podman` | 3 failed, 92 passed |
| M17 `evaluate` passes no `--podman` | 2 failed, 93 passed |
| M18 the lookup reads masked output (no `raw_stdout=True`) | 2 failed, 93 passed |
| M19 `--force` builds the manager with no secret values | 1 failed, 94 passed |
| M20 the `--force` message is not masked | 1 failed, 94 passed |
| M21 the message has no listing command | 11 failed, 84 passed |
| M22 (old guard) `stop_deployment` drops its stderr WARNING | 3 failed, 92 passed |

## Plan review (ultracode, 2026-12-24)

Three refuters (assumptions vs code, failure modes, missed cases) checked this plan with real Docker 29.9.2 / Compose 5.6.1 and podman 6.1.4 probes. They confirmed every measured number, SHA-256 sum, line cite and grep of the first version. Findings and what this design did:

| # | Finding | Disposition |
|---|---|---|
| A0 = F0 | The lookup compared masked output, so a secret value inside `archi-<name>` refused the deployment's own containers (`archi delete`, and silently in the `--force` teardown) | Fixed: raw output (D3); tests `test_a_secret_value_in_the_project_does_not_refuse_the_deployment`; mutant M18 |
| A1 = F2 | With `COMPOSE_PROJECT_NAME` in `.env`, `archi delete` masked the project and generated names; `create --force` printed them raw | Fixed in the #864 direction: the listing command is in the message, and both commands mask (D2, D4); tests `test_the_refusal_masks_the_secret_values`, `test_create_force_masks_the_deployment_secrets_in_the_refusal`; mutants M19-M21. The raw alternative is for a human to weigh |
| A2 | Docs and message said `compose down` can not remove the containers; podman-compose removes the fixed-name ones | Fixed: message "can leave these containers running"; the podman-compose docs sentence is kept (D4, D6) |
| A3 | The plan counted one or two `ps` calls; `--force` runs the lookup again in the teardown | Fixed in the text (proposal "Impact", "Risks") |
| M0 | The lookup WARNING hollowed the positive `[REDACTED]` assertion of 2 existing masking tests | Fixed: their fakes answer `ps -a` (D5); mutant M22 |
| F1 | A container made through another spelling of the directory (for example a symlinked `ARCHI_DIR` at create time, the real path now) is not found | Accepted gap (issue Plan step 1 prescribes the two-path lookup); see "Risks" |
| F3 | `archi delete` prints the refusal after a traceback | Existing behavior for every `archi delete` error (Non-Goals) |
| F4 | 41 existing tests run a real engine lookup with no timeout; a wedged daemon hangs the gate | Accepted; see "Risks" |
| M1 | If the early check fails open and the teardown lookup then refuses, `remove_existing_deployment` swallows it and `create` writes over the old directory | Fixed in the PR #904 review: `delete_deployment` raises `ForeignProjectError` (a `DeploymentError`), and `remove_existing_deployment` lets it through; tests in `tests/unit/test_force_teardown_foreign_refusal.py` |

## Risks / Trade-offs

- **Real engine lookups in existing tests (F4).** 41 existing tests (in `test_cli_create_dev_smoke.py`, `test_cli_input_list_inside_deployment.py`, `test_cli_missing_input_lists.py`, `test_render_preflight.py`, `test_render_preflight_review.py`) run `create --force` or `evaluate --force` on an existing directory with `delete_deployment` patched and `CommandRunner` not patched, so the check runs a real, read-only `docker ps` or `podman ps`. Measured on 2026-12-24: they pass with the engines on `PATH`, and with no `docker` and no `podman` on `PATH` (FileNotFoundError, WARNING). CI (`ci.yml`, `ubuntu-latest`) has Docker. The working directories are pytest temporary paths, so no real container matches. `CommandRunner.run_streaming` has no timeout, so a wedged daemon (not a slow one) would hang these tests; a slow engine adds 41 times its latency (measured: +123 s at 3 s per call).
- **Fail-open.** With the engine down, the commands warn and continue as today; `compose down` then fails too and `delete` warns "Could not stop deployment" (the issue's recommended policy).
- **A late refusal in the `--force` teardown (M1).** If the early lookup fails (a transient engine error) and the teardown's lookup then finds a foreign container, `delete_deployment` raises `ForeignProjectError` before it stops or removes anything. `remove_existing_deployment` lets that error through (it still logs each other teardown error and goes on), so `create` and `evaluate` exit with code 1 and print the refusal, and write no file. The first version of this change swallowed the refusal; the PR #904 review (Codex adversarial review, round 1) fixed it.
- **Another spelling of the directory (F1).** Docker Compose writes the path as given, and both filters match exactly (a trailing `/` matches nothing). If an override was in effect at create time and the path was spelled through a symlink that the current path does not use (for example `ARCHI_DIR` through a symlink then, the real path now), the lookup finds nothing and `delete` behaves as before #902. A full fix lists every compose container and compares real paths; that changes the issue's prescribed lookup.
- **A conservative refusal.** A container of another deployment that compose made from the same path (for example a symlink to another deployment's directory, whose real path matches) also causes a refusal. The message and the docs tell the operator to check each container.
- **Masked names (A1).** In the `.env` override case the message shows `[REDACTED]` for the project and generated names. The listing command in the message shows them.
- **Whitespace in a path.** `docker ps` trims a label filter value and podman does not, so a working directory that ends with whitespace never matches with Docker. The #880 rule refuses such a `--name`, so archi never selects that directory.

## For a human to weigh

- Masking (A1): keep the #864 masking in the refusal (this design) or print raw container names and projects in this one message.
- The test hermeticity (F4): stub the lookup for the 41 tests (a fixture) or give the lookup a timeout.
- The path-spelling gap (F1): accept it, or replace the two-path filter with a real-path comparison over all compose containers.
