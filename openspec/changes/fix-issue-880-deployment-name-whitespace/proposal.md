## Why

Issue #880 is a deferred finding from the Codex adversarial review of PR #876 (#869, `archi delete --list`). On `origin/dev` `858fb007`:

- `src/cli/cli_main.py:501` in `delete`: `name = name.strip()`. Then `delete` reads the secret values of `Path(archi_dir) / f"archi-{name}"` (`:518`) and calls `DeploymentManager.delete_deployment(name, ..., remove_files=not keep_files)` (`:524`), which runs `compose down` and `shutil.rmtree` on `archi-<name>` (`src/cli/managers/deployment_manager.py:207`).
- No other command strips the name. `create` (`:195`), `restart` (`:599`) and `evaluate` (`:915`) build `archi-{name}` from the name as given. So `archi create --name "alpha "` makes `archi-alpha ` (trailing space), and `archi delete --name "alpha "` then stops and removes `archi-alpha`, a different deployment.
- The issue measured it on `5ad9afb2`: with `archi-alpha` and `archi-alpha ` present, `delete --name "alpha "` called `delete_deployment('alpha', remove_files=True)` and exited 0. Loop 1 measured the same on `858fb007` (test (a) below, red).

PR #876 makes `archi delete --list` print the names again, and a name with trailing whitespace looks the same as the name without it.

## What Changes

- New module `src/cli/utils/deployment_name.py` holds the rule: a deployment name must not be empty and must not start or end with whitespace (`is_valid_deployment_name`). `validate_deployment_name` is a Click callback that refuses a bad name with `click.BadParameter` (exit 2) and passes `None` and a valid name through unchanged. `display_deployment_name` shows a bad name with `repr()` (design D1, D3).
- Every `--name` option in `cli_main.py` gets `callback=validate_deployment_name`: `create`, `delete`, `restart`, `evaluate` and `sources build` (design D2). The callback runs when Click parses the options, so a bad name is refused before the command body runs: no directory, no secret read, no `compose` command.
- `delete` loses `name = name.strip()` (`:500-501`) (design D2).
- `archi delete --list`, and the `Available deployments:` line of `archi delete` with no `--name`, show each name with `display_deployment_name`, so that a directory that an older `create` made with a whitespace name shows as `'alpha '` (design D3).
- Tests: 1 new file `tests/unit/test_cli_deployment_name_whitespace.py` (47 items). In `tests/unit/test_cli_delete_secret_masking.py`, the `" smoke "` case of the compose-down masking test goes, because that name is now refused (design D4).
- Docs: one "Deployment names" note in `docs/docs/cli_reference.md` under `archi delete` (design D5).
- The unarchived spec deltas of #864 and #869 lose the text that depends on the strip (design D6).

Out of scope: `archi list-deployments` (its output is fixed by the #869 spec; design Non-Goals); a way for `archi delete` to remove a legacy whitespace directory; other name rules (for example `/` in a name); `scripts/benchmarking/*` (their `--name` is not a deployment name).

## Capabilities

### New Capabilities

- `cli-deployment-names`: the rule for a deployment name, where the CLI enforces it, and how `archi delete` shows a name that breaks it.

### Modified Capabilities

None in `openspec/specs/`. The text of two unarchived changes is edited in place (design D6): `fix-issue-864-delete-secret-masking` (`cli-secret-masking`) and `fix-issue-869-delete-list` (`cli-deployment-listing`).

## Impact

- Code: `src/cli/utils/deployment_name.py` (new, 51 lines), `src/cli/cli_main.py` (1 import, 5 callbacks, 2 display calls, the strip removed, 1 docstring).
- Tests: `tests/unit/test_cli_deployment_name_whitespace.py` (new), `tests/unit/test_cli_delete_secret_masking.py` (1 parametrize case removed).
- Behavior: `archi create`, `delete`, `restart`, `evaluate` and `sources build` exit 2 with `Error: Invalid value for '--name' / '-n': a deployment name must not be empty and must not start or end with whitespace (got '<name>').` for such a name. Before, `delete` stripped it and the other commands used it as given. Every other name behaves as before.
