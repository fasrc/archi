## Why

Issue #862 (PR #865, merged 2026-12-18 as `32b80f91`) made `archi create`, `restart`, `evaluate` and the `--force` teardown mask known secret values in compose output. Its issue body said not to change `archi delete`, and its design (D7) recorded that gap. Issue #864 closes it. On `origin/dev` `32b80f91`:

- `src/cli/cli_main.py:431` `delete` builds `DeploymentManager(use_podman=podman)` with no secret values (`:468`), and `:508` calls `delete_deployment` on it.
- `src/cli/managers/deployment_manager.py:184` `delete_deployment` calls `stop_deployment` (`:205`), which runs `compose down`. On a non-zero exit, `:123` logs `f"Warning output:\n{stderr}"` at WARNING, which the default verbosity shows. `compose down` reads the deployment's `.env`, so a compose error (for example an interpolation error on a value that holds `$`) can quote a value. With no values, the manager masks nothing.
- `delete`'s `except` block (`cli_main.py:515-517`) runs `traceback.print_exc()` at every verbosity and raises `click.ClickException(str(e))`, so the text of any exception shows twice, unmasked.

Measured on a scratch copy of `origin/dev`: with `compose down` failing and quoting two fake values from the deployment's `.env` and `secrets/git_token.txt`, `archi delete --name smoke` prints both values in its output.

## What Changes

- `cli_main.py` `delete`: after `name = name.strip()`, read the values of the deployment's own `.env` and `secrets/*.txt` files with `deployment_secret_values` (from #862), from the same directory that `delete_deployment` stops and removes, and build the `DeploymentManager` that runs `delete_deployment` with `secret_values=`. Set `secret_values = ()` before the `try`, so the `except` block also works for a failure before the name is known.
- `delete`'s `except` block: print `mask_secret_values(traceback.format_exc(), secret_values)` with `click.echo(..., err=True, nl=False)` in place of `traceback.print_exc()`, and mask `str(e)` in the `ClickException`. The traceback still prints at every verbosity, as before.
- `--list` and the missing-`--name` path are not changed: they end before the name is known, read no secret file, and use the manager with no values (design D3).
- Docs: one "Secret values in output" paragraph under `archi delete` in `docs/docs/cli_reference.md` (design D4).
- Tests: 1 new file, `tests/unit/test_cli_delete_secret_masking.py` (5 items). No existing test changes.

Out of scope (the issue's list, kept): `src/cli/utils/redaction.py`, `CommandRunner`, and the `DeploymentManager` mask; `deploy/scripts/redeploy.sh:31-32`; the `.env` file format and one `.env` for every service; credential rotation and log cleanup. Also out of scope: `archi delete --list` and `archi delete` with no `--name` fail on `origin/dev` with `AttributeError: 'DeploymentManager' object has no attribute 'list_deployments'` (no such method has ever existed on `DeploymentManager`). This change keeps that path as it is, as the issue says (design D3); issue #869 tracks the fix.

## Capabilities

### New Capabilities

None.

### Modified Capabilities

- `cli-secret-masking`: `archi delete` also masks the deployment's own secret values in the compose output that it logs and in its error message and traceback. The capability is still in the unarchived #862 change (`openspec/specs/cli-secret-masking/` does not exist on `origin/dev`), so the delta is one `ADDED` requirement with a name distinct from #862's three.

## Impact

- Code: `src/cli/cli_main.py` (`delete` only: 1 value read, 1 manager build, the `except` block).
- Tests: `tests/unit/test_cli_delete_secret_masking.py` (5 items).
- Docs: 1 paragraph in `docs/docs/cli_reference.md`.
- Behavior: `archi delete --name <n>` shows `[REDACTED]` where a value of 8 or more characters from the deployment's `.env` or `secrets/*.txt` occurred in compose output, in a warning, in the error message, or in the traceback. All other output stays the same.
