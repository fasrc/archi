## Why

`archi delete --list`, and `archi delete` with no `--name`, fail every time. On `origin/dev` `5ad9afb2`:

- `src/cli/cli_main.py:475` (`if list_deployments:`) and `:486` (`if not name:`) inside `def delete(...)` (`:431`) call `deployment_manager.list_deployments()`.
- `DeploymentManager` (`src/cli/managers/deployment_manager.py:25`) has no `list_deployments` method. `git log -S "def list_deployments" origin/dev -- src/cli/managers/deployment_manager.py` prints nothing, so the method never existed.
- The `except Exception` block of `delete` (`:531-537`) catches the `AttributeError`, prints the traceback, and raises a `ClickException`.

Measured on `origin/dev` `5ad9afb2` (`CliRunner().invoke(cli_main.delete, args)`): `args=["--list"]` and `args=[]` both exit 1 with the last line `Error: 'DeploymentManager' object has no attribute 'list_deployments'`. The user never sees the list, and never sees the intended "Please provide a deployment name using --name." message. `docs/docs/cli_reference.md:103` documents `--list` as "List all deployments".

The top-level command `archi list-deployments` (`cli_main.py:769-799`) scans the `archi-*` directories under `ARCHI_DIR` and works. Issue #869 asks for the same scan in `delete`.

## What Changes

- `cli_main.py`: a new module-level helper `_deployment_dirs(archi_dir: Path) -> List[Path]` holds the directory scan of `archi list-deployments` (a missing directory gives `[]`; each entry is a directory whose name starts with `archi-`; the order is the scan order).
- `cli_main.py`: a new module-level helper `_deployment_names() -> List[str]` reads `ARCHI_DIR` from the environment, the same way as `DeploymentManager.delete_deployment` (`deployment_manager.py:197-199`), and returns the sorted names with only the leading `archi-` removed (`str.removeprefix`). Each listed name is a name that `archi delete --name` finds (design D2).
- `delete`: the two calls `deployment_manager.list_deployments()` become `_deployment_names()`. The output lines (`Available deployments:`, `  - <name>`, `No deployments found`, and the two missing-name messages) do not change.
- `archi list-deployments`: it calls `_deployment_dirs(Path(ARCHI_DIR))`. Its output does not change (design D3). A new test pins that output.
- Tests: 1 new file, `tests/unit/test_cli_delete_list.py` (10 items). No existing test changes.

Out of scope: the secret masking of `delete` (the `secret_values` lines of #864), `src/cli/utils/redaction.py`, `CommandRunner`, and `DeploymentManager`. Also out of scope, and recorded in design "Observations": the traceback that `delete` prints before its missing-name message, and the `replace("archi-", "")` name rule of `archi list-deployments`.

## Capabilities

### New Capabilities

- `cli-deployment-listing`: `archi delete --list`, `archi delete` with no `--name`, and `archi list-deployments` list the deployments under `ARCHI_DIR`.

### Modified Capabilities

None. The `cli-secret-masking` requirement of #864 ("`--list` and a missing name read no secret file, and exactly one `DeploymentManager` is built, with no secret values") stays true (design D4).

## Impact

- Code: `src/cli/cli_main.py` (2 new helpers, 2 call sites in `delete`, the scan in `list_deployments`).
- Tests: `tests/unit/test_cli_delete_list.py` (10 items).
- Docs: none. `docs/docs/cli_reference.md:103` already says `--list` lists all deployments; after this change it does.
- Behavior: `archi delete --list` exits 0 and prints the sorted deployment names, or `No deployments found`. `archi delete` with no `--name` exits 1 with the intended message and the sorted names. `archi list-deployments` prints the same output as before.
