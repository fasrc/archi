## Why

Issue #897 is a deferred finding of the 2026-12-22 nightly review of PR #895 (#887). PR #895 merged on 2026-12-22 (`4ab00f68`), so `compose_project_name` and `normalize_project_name` (`src/cli/utils/deployment_name.py:80`, `:91`) are on `dev`. Line numbers are on `origin/dev` `efa94a31` unless a line says "patched".

- `DeploymentManager` runs four compose commands, and none of them names the project: `up -d` (`src/cli/managers/deployment_manager.py:88`), `down` (`:120`), `up -d ... <service>` (`:169`) and `images -q` (`:274`). Each is `{compose_tool} -f {compose_file} <subcommand>`. The issue names three; the fourth (`images -q`) gives the image IDs that `archi delete --rmi` removes.
- Without `-p`, compose takes the project name from `COMPOSE_PROJECT_NAME`, then from a top-level `name:` key, then from the directory name. The issue measured this with Docker Compose 5.6.1, and the midnight triage measured it again on 2026-12-23: `COMPOSE_PROJECT_NAME=fromenv` gives `name: fromenv`, a `COMPOSE_PROJECT_NAME` line in the directory's `.env` gives that value, and `-p archi-beta` gives `name: archi-beta` in both cases. podman-compose 1.4.0 uses the same order (`podman_compose.py:2032-2107`).
- podman-compose takes the directory name from `os.path.realpath` (`podman_compose.py:2037-2038`). So with podman, a symlink `ARCHI_DIR/archi-beta` to `/srv/x/archi-alpha` gives the project `archi-alpha`.
- Result: `COMPOSE_PROJECT_NAME=archi-alpha` in the operator's shell or in a deployment's `.env`, or a symlinked deployment directory with podman, makes `archi delete --name beta` run `down` (and `images -q`, then `rmi`) on the project of `alpha`.

## What Changes

- `DeploymentManager` gets one helper, `_compose(deployment_dir)`. It returns `{compose_tool} -f <deployment_dir>/compose.yaml -p <normalize_project_name(deployment_dir.name)>`. The four commands use it, so `-p` always comes before the subcommand (design D1, D2).
- Each caller passes `ARCHI_DIR/archi-<name>` (`cli_main.py:205`, `:626`, `:952`; `deployment_manager.py:207`), so the `-p` value is `compose_project_name(name)`: the name that compose derives today from the directory. No deployment that archi made without an override changes its project (design D3).
- Tests: 1 new file `tests/unit/test_deployment_manager_compose_project.py` (34 items). In `tests/unit/test_deployment_manager_remove_images.py`, the expected compose prefix of 2 tests (3 items) gets `-p archi-smoke` (design D4).
- Docs: two sentences in the "**Compose project names:**" note of `docs/docs/cli_reference.md:119`. The module docstring of `src/cli/utils/deployment_name.py` loses the stale "archi sets no project name" (design D5).

Out of scope (design Non-Goals): a `name:` key in the compose template; two concurrent commands that both pass the #887 scan (issue: a separate race that `dev` also has); a deployment path with a space (`CommandRunner` splits the command with `shlex`, so a space in `-f <path>` already breaks every compose command; pre-existing); other `docker` and `podman` commands (`rmi`, `VolumeManager`), which do not select a compose project.

## Capabilities

### New Capabilities

None.

### Modified Capabilities

None in `openspec/specs/`. This change ADDs one requirement to the capability `cli-deployment-names`, which the unarchived changes `fix-issue-880-deployment-name-whitespace` and `fix-issue-887-compose-project-collision` introduce. So the delta uses `ADDED`.

## Impact

- Code: `src/cli/managers/deployment_manager.py` (1 import, 1 helper, 4 call sites), `src/cli/utils/deployment_name.py` (docstring only).
- Tests: `tests/unit/test_deployment_manager_compose_project.py` (new), `tests/unit/test_deployment_manager_remove_images.py` (the compose prefix of 2 tests).
- Docs: `docs/docs/cli_reference.md` (two sentences).
- Behavior: every compose command of `archi create`, `delete`, `restart` and `evaluate` holds `-p archi-<normalized name>` right after `-f <file>`. A deployment whose containers were made under an override (`COMPOSE_PROJECT_NAME`, a `name:` key, or a podman symlink) is no longer found by archi under that override; see design "Risks / Trade-offs".
- The #887 design lists "a `-p` flag on the compose commands" as a Non-Goal, with the reason that it "changes the project of a running deployment". This change takes it, because issue #897 asks for it and the `-p` value equals the derived name (design D3). The #887 change folder is not edited.
