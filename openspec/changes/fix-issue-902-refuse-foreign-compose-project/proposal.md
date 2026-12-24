## Why

Issue #902 is a deferred finding of the 2026-12-23 nightly review of PR #901 (#897; round 1, synchronous adversarial review, finding 1). PR #901 merged on 2026-12-23 (`2c1c9787`), so `DeploymentManager._compose` is on `dev` and the branch base is `origin/dev`. Line numbers are on `origin/dev` `2c1c9787` unless a line says "patched".

- Since #897, each compose command of `DeploymentManager` passes `-p <normalize_project_name(deployment_dir.name)>` (`src/cli/managers/deployment_manager.py:55-68`).
- An older archi did not pass `-p`. So `COMPOSE_PROJECT_NAME` (shell or the deployment's `.env`), a top-level `name:` key, or (with podman-compose) a symlinked directory could put the containers of a deployment in another project.
- For such a deployment, `delete_deployment` (`:209`) runs `images -q` and `down` with the canonical `-p`, finds no container, and then removes the directory (`shutil.rmtree`, `:260`). The containers continue to run. The issue measured this with Docker Compose 5.6.1.
- `archi create --force` and `archi evaluate --force` reach the same code: `remove_existing_deployment` (`src/cli/utils/helpers.py:316`) calls `delete_deployment(remove_files=True)` and catches every exception as a warning (`:354-355`). The new `up` then meets the old containers.

## What Changes

- `DeploymentManager.foreign_project_containers(deployment_dir)` (new, patched `deployment_manager.py:131-173`): for each directory of `lookup_directories(deployment_dir)` (the absolute path and, if it differs, the real path; patched `:33`), it runs `container_lookup_command(tool, directory)` (patched `:47`) = `<docker|podman> ps -a --filter label=com.docker.compose.project.working_dir=<dir> --format '{{.Names}} {{.Label "com.docker.compose.project"}}'`. It reads the output raw (`raw_stdout=True`, the #872 pattern) and returns each `(name, project)` whose project is not `normalize_project_name(deployment_dir.name)`. A lookup that fails (non-zero exit or exception) logs a masked WARNING and gives no container; the other lookup still runs (design D3).
- `foreign_containers_message(action, deployment_dir, containers, use_podman)` (new, patched `:54-84`) builds one refusal text that names each container and its project and gives the listing command. Each caller masks it with the deployment's secret values (design D4).
- `delete_deployment` calls the lookup first, before `_image_ids` and `stop_deployment`, and raises `DeploymentError` (exit code 1, masked text) if it finds a container. Nothing is stopped or removed (design D1).
- `handle_existing_deployment(base_dir, name, force, use_podman=False)` (`helpers.py:299`) gets a 4th parameter. Under `--force`, with an existing directory, it calls the lookup with `deployment_secret_values(base_dir)` and raises `click.ClickException` with the masked message. `create` (`cli_main.py:208`) and `evaluate` (`:988`) pass `other_flags.get("podman", False)`. This is the non-destructive phase: `create` writes no file before it (design D2).
- Tests: 1 new file `tests/unit/test_deployment_manager_foreign_project.py` (33 items). 4 existing files get the lookup in their expected command lists or their fakes (design D5).
- Docs: the "**Compose project names:**" note of `docs/docs/cli_reference.md:119` says that the commands now refuse, keeps the measured podman-compose sentence, and keeps the listing and `rm -f` procedure as the remedy.

Out of scope (design Non-Goals): `archi restart`; a change of the project of any deployment; a removal of the foreign containers by archi. A refusal that the `--force` teardown raises after the early lookup failed stops the command (design "Risks / Trade-offs", M1).

## Capabilities

### New Capabilities

None.

### Modified Capabilities

None in `openspec/specs/`. This change ADDs one requirement to the capability `cli-deployment-names`, which the unarchived changes `fix-issue-880-deployment-name-whitespace`, `fix-issue-887-compose-project-collision` and `fix-issue-897-explicit-compose-project` introduce. So the delta uses `ADDED`.

## Impact

- Code: `src/cli/managers/deployment_manager.py` (3 constants, 3 module functions, 1 method, 1 refusal in `delete_deployment`), `src/cli/utils/helpers.py` (`handle_existing_deployment`; `remove_existing_deployment` lets the refusal through), `src/cli/cli_main.py` (2 call sites). The refusal is the exception class `ForeignProjectError`, a `DeploymentError` (PR #904 review).
- Tests: `tests/unit/test_deployment_manager_foreign_project.py` and `tests/unit/test_force_teardown_foreign_refusal.py` (new); `tests/unit/test_deployment_manager_compose_project.py`, `tests/unit/test_deployment_manager_remove_images.py`, `tests/unit/test_cli_delete_secret_masking.py` and `tests/unit/test_cli_secret_masking.py` (expected command lists, and fakes that answer the lookup).
- Docs: `docs/docs/cli_reference.md` (the "Compose project names" note).
- Behavior: `archi delete` runs the lookup (one `ps -a` for a plain directory, two for a symlinked one) before it does anything else to an existing deployment. `archi create --force` (also with `--dry`) and `archi evaluate --force` run it in the early check, and a non-dry run runs it again inside the teardown (`delete_deployment`). Each command refuses if a container that compose made from the deployment directory is in another project. If the container engine does not answer, it logs a WARNING and continues as before.
- 41 existing unit tests (create and evaluate with `--force` on an existing directory) now run a real `docker ps` or `podman ps` lookup, because they patch `delete_deployment` and not `CommandRunner.run_streaming`. The lookup is read-only. Measured on 2026-12-24: they pass with the engines on `PATH`, and they pass with no `docker` and no `podman` on `PATH` (the lookup then warns). See design "Risks / Trade-offs".
