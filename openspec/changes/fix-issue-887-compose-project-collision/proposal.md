## Why

Issue #887 is a deferred finding from the Codex adversarial pass on PR #884 (round 2, #880). PR #884 merged on 2026-12-21 (`c527ff1b`), so `src/cli/utils/deployment_name.py` and the `--name` callback are on `dev`. Line numbers are on `origin/dev` `802ca38d`.

- archi sets no compose project name. `src/cli/templates/base-compose.yaml` has no top-level `name:`, and `src/cli/managers/deployment_manager.py:88`, `:120` and `:169` run `<compose> -f <dir>/compose.yaml up|down` with no `-p`. So compose takes the project name from the directory `archi-<name>` (`deployment_manager.py:207`; `cli_main.py:204`, `:621`, `:945`; `delete` reads `ARCHI_DIR` at `:532`).
- Compose normalizes that name. Loop 1 measured Docker Compose 5.6.1 `docker compose config` on 2026-12-22: `archi-alpha`, `archi-Alpha`, `archi-alpha.` and `archi-alpha` + a no-break space all give `name: archi-alpha`; `archi-a b` gives `archi-ab`; `-archi-alpha`, `_archi-alpha` and `ARCHI-alpha` give `archi-alpha`. podman-compose 1.4.0 lowercases, then removes each character that matches `norm_re = [^-_a-z0-9]` (`podman_compose.py:90`, `:2611`).
- So `Alpha`, `alpha.` and `"alpha\u00a0/."` (pathlib removes the trailing `/.`) select the compose project of the deployment `alpha`. With `archi-Alpha` present, `archi delete --name Alpha` runs `compose down` for the project `archi-alpha`. `archi create --name Alpha` runs `compose up` in the same project. `archi restart` and `archi evaluate` do the same (`:751`, `:1077`).
- `grader` and `mattermost` have no `container_name`, so compose names their containers from the project (`archi-alpha-grader-1`).

## What Changes

- `src/cli/utils/deployment_name.py` gets the compose rule (design D1): `normalize_project_name(directory_name)` (lowercase, remove each character outside `[-_a-z0-9]`, remove a leading `-` or `_`), `compose_project_name(name)` (`archi-<name>` normalized), `colliding_deployment_dirs(archi_dir, name)` (each other directory under `ARCHI_DIR` with that project name, sorted) and `refuse_project_collision(archi_dir, name)` (raises `click.ClickException` that names the directory of `name` and each other directory).
- `validate_deployment_name`, the callback of every `--name` option, also refuses a name that holds `/` or a NUL character, with the new message `PATH_RULE` (exit 2) (design D2).
- `archi create`, `archi delete`, `archi restart` and `archi evaluate` call `refuse_project_collision` right after they compute the deployment directory, before any other work (design D3). In `delete`, the `archi_dir` lookup moves up from `:532` to the call, so the check comes before the `--rmv` prompt.
- Tests: 1 new file `tests/unit/test_cli_compose_project_collision.py` (39 items). In `tests/unit/test_cli_deployment_name_whitespace.py`, the control half of the #880 test (a) removes the legacy directory `archi-alpha ` first, because the new rule refuses `delete --name alpha` while it exists (design D4).
- Docs: one "**Compose project names:**" paragraph after the "**Deployment names:**" note in `docs/docs/cli_reference.md` (design D5).
- The unarchived #880 delta `fix-issue-880-deployment-name-whitespace/specs/cli-deployment-names/spec.md` gets the same control change in one scenario line (design D4).

Out of scope (design Non-Goals): an explicit `name:` in the compose template or a `-p` flag (it changes the project of every running deployment; the issue says it needs an operator decision); a stricter name rule such as `[a-z0-9][a-z0-9_-]*`; `archi list-deployments`; `archi sources build` (its `--name` only prints a hint; it gets the `/` rule from the callback); a way for `archi delete` to remove a legacy or colliding directory.

## Capabilities

### New Capabilities

None.

### Modified Capabilities

None in `openspec/specs/`. This change ADDs two requirements to the capability `cli-deployment-names`, which the unarchived change `fix-issue-880-deployment-name-whitespace` introduces (the issue asks for `ADDED`). One scenario line of that unarchived delta is edited in place (design D4).

## Impact

- Code: `src/cli/utils/deployment_name.py` (+4 functions, +1 rule, the callback), `src/cli/cli_main.py` (1 import, 4 one-line call sites, 4 comment lines, the `archi_dir` lookup moved in `delete`).
- Tests: `tests/unit/test_cli_compose_project_collision.py` (new), `tests/unit/test_cli_deployment_name_whitespace.py` (the control half of one test).
- Behavior: `archi create`, `delete`, `restart` and `evaluate` exit 1 with `the deployment '<name>' ('<dir>') has the compose project name 'archi-<x>', and so does '<other dir>'. ...` when another directory under `ARCHI_DIR` gives the same project name. Every `--name` option exits 2 with `a deployment name must not hold '/' or a NUL character (got '<name>').` for such a name. While a legacy directory such as `archi-alpha ` exists, `archi delete --name alpha` refuses too; the docs give the manual steps. Every other name behaves as before.
