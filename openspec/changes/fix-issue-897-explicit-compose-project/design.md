## Context

Issue #897 is the source. It gives the approach (`-p <compose_project_name(name)>` in every compose command of `DeploymentManager`), the tests and the acceptance criteria, so no design decision is open. PR #895 is merged, so the "branch from the #887 head" constraint does not apply: the branch base is `origin/dev`. Line numbers are on `origin/dev` `efa94a31` unless a line says "patched".

The midnight triage of 2026-12-23 (`.ralph/log/issue-triage-2026-12-23.md`, section "#897") found two points that the issue body does not state. This design takes both:

1. There are four compose commands, not three. `_image_ids` (`deployment_manager.py:274`) runs `images -q`, and `archi delete --rmi` gives its IDs to `rmi`.
2. `-p` must come before the subcommand. Both tools refuse it after (measured: `docker compose -f compose.yaml config -p archi-x` gives `unknown shorthand flag: 'p' in -p`; `podman-compose -f compose.yaml config -p archi-x` gives `unrecognized arguments: -p archi-x`). So a test that only checks that the string holds `-p archi-alpha` is not enough.

## Goals / Non-Goals

**Goals:**
- Each compose command that `DeploymentManager` runs holds `-p <compose_project_name(name)>` right after `-f <file>`.
- An environment value, a `name:` key or a symlinked directory cannot change the project of an archi compose command.
- The project of each deployment that archi made (with no override) does not change.

**Non-Goals:**
- A `name:` key in `src/cli/templates/base-compose.yaml`. `-p` has a higher precedence than `name:` for both tools, so it is not necessary.
- Two concurrent commands that both pass the #887 scan (for example `archi create --name alpha` and `archi create --name Alpha`). The issue keeps it out: two concurrent `archi create --name alpha` race in the same way on `dev`.
- A deployment path with a space. `CommandRunner.run_streaming` splits the command with `shlex.split` (`src/cli/utils/command_runner.py:68`), and `-f <path>` is not quoted, so such a path already breaks every compose command. The `-p` value holds only `[-_a-z0-9]`, so it adds no new case.
- The `docker rmi` and `podman rmi` commands and `VolumeManager`. They do not select a compose project.
- An edit of the #887 change folder. Its design lists `-p` as a Non-Goal; this change supersedes that line (proposal "Impact").

## Decisions

### D1. One helper builds the compose prefix

`DeploymentManager._compose(deployment_dir)` (patched `deployment_manager.py:55-68`) returns:

```python
compose_file = deployment_dir / "compose.yaml"
project = normalize_project_name(deployment_dir.name)
return f"{self.compose_tool} -f {compose_file} -p {project}"
```

The four call sites become `f"{self._compose(deployment_dir)} up -d {flags}"` (patched `:104`), `f"{self._compose(deployment_dir)} down"` (`:136`), `f"{self._compose(deployment_dir)} up -d {flags_str} {service_name}".strip()` (`:186`) and `f"{self._compose(deployment_dir)} images -q"` (`:292`). One helper puts `-p` in the same position in each command, and the issue's check `grep -rn "compose_tool} -f" src/cli/managers/deployment_manager.py` then finds only the helper line, which holds `-p`.

Each method still computes `compose_file` for its own `exists()` check and log line. The helper computes the same path again; that is one `Path` join.

### D2. The project comes from the directory name, not from its real path

The four methods take `deployment_dir`, not the deployment name. `normalize_project_name(deployment_dir.name)` uses `Path.name`, which does not resolve a symlink. So `ARCHI_DIR/archi-beta`, a symlink to `/srv/x/archi-alpha`, gives `-p archi-beta` (test `test_a_symlinked_directory_keeps_the_project_of_its_own_name`; mutant M3 uses `resolve()` and fails it).

`normalize_project_name` is the Docker Compose 5.6.1 rule (#887 design D1). podman-compose 1.4.0 does not normalize a `-p` value (`podman_compose.py:2094-2107` normalizes only the derived name), so archi passes the normalized value. The value holds only `a-z`, `0-9`, `-` and `_`, so it needs no quotes in the command string, and `shlex.split` keeps it as one token. It starts with `archi`, so it is never empty and it starts with a letter, as Docker Compose requires of a `-p` value.

### D3. The value equals today's derived name

Each caller passes `Path(ARCHI_DIR) / f"archi-{name}"`: `create` (`cli_main.py:205`), `restart` (`:626`), `evaluate` (`:952`) and `delete_deployment` (`deployment_manager.py:207`, also for the `--force` teardown in `helpers.py:348`). So `normalize_project_name(deployment_dir.name) == compose_project_name(name)`, which is the name that compose derives from the directory with no override (issue constraint "Do not change the project name of a deployment that archi made").

On 2026-12-23 Loop 1 read the six deployments under `~/.archi` on the dev host: none has a `COMPOSE_PROJECT_NAME` line in its `.env`, none has a top-level `name:` key in its `compose.yaml`, and none is a symlink. The Loop-1 shell has no `COMPOSE_PROJECT_NAME`. So no deployment on this host changes its project.

### D4. Tests

`tests/unit/test_deployment_manager_compose_project.py` patches `CommandRunner.run_streaming` with a recorder (each command succeeds, stdout empty) and sets `ARCHI_COMPOSE_UP_FLAGS=--build`, so each command string is exact. Each test asserts the full list of command strings, so the position of `-p` and the absence of other commands are both checked.

| Test | Items | What it proves |
|---|---|---|
| `test_start_names_the_project` | 6 | `start_deployment`: `<tool> -f <file> -p archi-alpha up -d --build` |
| `test_stop_names_the_project` | 6 | `stop_deployment`: `... -p archi-alpha down` |
| `test_restart_names_the_project` | 6 | `restart_service`: `... -p archi-alpha up -d --no-deps --build --force-recreate chatbot` |
| `test_image_lookup_names_the_project` | 6 | `_image_ids`: `... -p archi-alpha images -q` |
| `test_delete_names_the_project` | 6 | `delete_deployment(remove_images=True)`: `images -q`, then `down`, both with `-p` |
| `test_compose_project_name_in_the_environment_changes_nothing` | 2 | with `COMPOSE_PROJECT_NAME=archi-other`, all 4 commands start with `... -p archi-alpha ` and none holds `archi-other` |
| `test_a_symlinked_directory_keeps_the_project_of_its_own_name` | 2 | `ARCHI_DIR/archi-beta` -> `elsewhere/archi-alpha`: `delete --name beta` runs `-p archi-beta` |

The first five are parametrized over `docker compose` and `podman compose` and over the names `alpha`, `Alpha` and `alpha.`; each name must give `-p archi-alpha`, and the expected prefix is built with `compose_project_name(name)`.

`tests/unit/test_deployment_manager_remove_images.py` asserts the exact compose commands of `delete_deployment` in `test_delete_reads_the_image_ids_before_compose_down` (`:205`) and `test_a_failed_image_lookup_still_stops_the_deployment` (`:244`, 2 items). Their expected prefix gets `-p archi-smoke` (the fixture directory is `archi-smoke`). Their fakes match on `endswith(" images -q")` and `endswith(" down")`, which still hold. No other test file asserts a compose command string (`grep -rn "compose_tool\|compose -f" tests/unit/`).

### D5. Docs

The "**Compose project names:**" note (`docs/docs/cli_reference.md:119`) gets two sentences after the example directories: archi passes this project name to each compose command with `-p`, so `COMPOSE_PROJECT_NAME` (in the shell or in the deployment's `.env`), a `name:` key and a symlink in place of the deployment directory do not change the project of an archi command. The rest of the note does not change: a manual `docker compose` in the directory still derives the name, so the legacy-directory steps stay true. The module docstring of `src/cli/utils/deployment_name.py` said "archi sets no project name"; it now says that archi passes that name with `-p` (issue #897).

## Test oracle

| Issue acceptance criterion | Proof |
|---|---|
| Each compose command that `DeploymentManager` builds holds `-p <compose_project_name(name)>`; a test per command proves it, and each test fails before the change | the five per-command tests (30 items) and the 3 updated items; red stage `37 failed, 8 passed`, each an `AssertionError` (task 1.1) |
| With `COMPOSE_PROJECT_NAME=archi-other` in the environment of the test, the command still holds `-p archi-alpha` for `alpha` | `test_compose_project_name_in_the_environment_changes_nothing` (2 items; mutant M4 fails it) |
| `grep -rn "compose_tool} -f" src/cli/managers/deployment_manager.py` shows no command without `-p` | one line, patched `:68`, the helper, which holds `-p {project}` (task 1.1 step 3) |
| The gate exits 0 | the hook commit of task 1.1 |

## Guard mutants

Run on the patched stage (A then B) against `tests/unit/test_deployment_manager_compose_project.py` and `tests/unit/test_deployment_manager_remove_images.py` (45 items). Each mutant fails at least one test:

| Mutant | Result |
|---|---|
| M1 the helper has no `-p` | 37 failed, 8 passed |
| M2 `project = deployment_dir.name` (no normalization) | 20 failed, 25 passed |
| M3 `normalize_project_name(deployment_dir.resolve().name)` (real path) | 2 failed, 43 passed |
| M4 `COMPOSE_PROJECT_NAME` from the environment first | 2 failed, 43 passed |
| M5 `images -q` with `-p` after the subcommand | 23 failed, 22 passed |
| M6 `down` without the helper | 19 failed, 26 passed |
| M7 `up -d` of `start_deployment` without the helper | 8 failed, 37 passed |
| M8 `up -d <service>` of `restart_service` without the helper | 8 failed, 37 passed |

## Risks / Trade-offs

- **A deployment made under an override changes its project.** If an operator set `COMPOSE_PROJECT_NAME` (in the shell or in the deployment's `.env`) when archi created a deployment, or used a podman symlink, its containers are in the override's project. After this change, `archi delete` and `archi restart` act on `archi-<name>` and do not find those containers. That is the fix the issue asks for: the override was also able to select another deployment. archi renders no such override, and no deployment on the dev host has one (D3). The operator removes such containers by hand (`docker ps -a --filter label=com.docker.compose.project=<override>`).
- **A manual compose command still derives the name.** `docker compose` run by hand in `archi-<name>` with `COMPOSE_PROJECT_NAME` set selects the override's project. The docs note says "the project of an archi command".
- **Measured precedence, not measured runs.** The tests check the command strings. The precedence of `-p` over `COMPOSE_PROJECT_NAME`, `.env` and `name:` was measured with `docker compose config` (Docker Compose 5.6.1) and read in podman-compose 1.4.0 (issue body; triage 2026-12-23). No test in this change runs compose.
