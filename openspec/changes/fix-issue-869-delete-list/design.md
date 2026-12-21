## Context

Issue #869 was found during the Loop-1 plan of #864 (`archi delete` secret masking, PR #870, merged 2026-12-19 as `3ba46186`). The #864 design (`openspec/changes/fix-issue-864-delete-secret-masking/design.md`, decision D3) kept `--list` as it was and recorded this bug. The issue's constraint "Ordered after #864" is clear: `gh pr list --repo fasrc/archi --search "864 in:body" --state open` gives `[]`.

Line numbers below are on `origin/dev` `5ad9afb2`, unless a line says "after the patch".

## Goals / Non-Goals

**Goals:** `archi delete --list` exits 0 and lists the deployments, or says that there are none. `archi delete` with no `--name` exits 1 with the intended message and the deployment names. Each listed name is a name that `archi delete --name` finds. `archi list-deployments` prints the same output as before.

**Non-Goals:** any change to the secret masking of `delete` (the `secret_values` lines of #864), `src/cli/utils/redaction.py`, `CommandRunner`, or `DeploymentManager`; any change to an existing test; the two observations at the end of this file.

## Decisions

### D1. Two helpers in `cli_main.py`, no new method on `DeploymentManager`

`DeploymentManager` runs compose commands. The deployment list is a scan of the `archi-*` directories under `ARCHI_DIR`, which `archi list-deployments` (`cli_main.py:769-799`) already does. The issue forbids a change to `DeploymentManager`'s masking and says "Do not change ... `CommandRunner`", and its plan step 3 proposes a module-level helper. So the scan moves out of `list_deployments` into `_deployment_dirs(archi_dir: Path) -> List[Path]`, and `_deployment_names() -> List[str]` builds the names for `delete` on top of it. Both are module-level functions in `cli_main.py`, next to `list_deployments`.

The helper names start with `_` and do not collide with the `delete` option variable `list_deployments` (a `bool` inside `delete`) or with the command function `list_deployments`, as the issue warns.

### D2. `_deployment_names` reads `ARCHI_DIR` from the environment, sorts, and removes only the leading `archi-`

- **Directory.** `DeploymentManager.delete_deployment` reads `os.environ.get("ARCHI_DIR", ~/.archi)` when it runs (`deployment_manager.py:197-199`). `cli_main.ARCHI_DIR` (`:53`) is read once, at import. In a real run the two are equal. `_deployment_names` uses the same `os.environ.get` expression as `delete_deployment`, as the issue's plan says, so the list and the delete can never read different directories. `test_delete_list_reads_archi_dir_from_the_environment` sets the two to different directories (the `archi_home` fixture sets both to the same one) and holds this (mutant M6).
- **Order.** `Path.iterdir` has no fixed order. The names are sorted, so the output is stable and the missing-name message reads `Available deployments: alpha, beta` (the issue's test). The test creates `gamma`, `alpha`, `beta` in that order: neither the creation order nor its reverse is sorted (mutant M1).
- **Name.** `archi create --name archi-dev` makes the directory `archi-archi-dev` (`cli_main.py:195`, `Path(ARCHI_DIR) / f"archi-{name}"`), and `delete_deployment` looks for `archi-{name}`. So the name is `d.name.removeprefix("archi-")`, not `d.name.replace("archi-", "")`. With `replace`, the list shows `dev`, and `archi delete --name dev` finds nothing. `test_a_listed_name_is_a_name_that_delete_finds` lists `archi-dev` and then deletes it by that name (mutant M2).

### D3. `archi list-deployments` uses the shared scan, with its output unchanged

`list_deployments` calls `_deployment_dirs(Path(ARCHI_DIR))`. The two `No deployments found` branches (no directory, and no `archi-*` directory) become one branch with the same text. The order (scan order), the name rule (`replace("archi-", "")`), and the `(incomplete)` suffix do not change. It keeps the module constant `ARCHI_DIR`, as before; the env read of D2 applies to `delete` only.

No test ran `archi list-deployments` on `origin/dev`. The new file adds three characterization tests: `test_list_deployments_with_no_deployments[no-dir]`, `[empty-dir]` (the exact output `No deployments found\n`), and `test_list_deployments_output_is_unchanged` (a complete deployment, an incomplete one, a file named `archi-notadir`, and a directory named `other`; the first line is `Existing deployments:` and the other lines, as a set, are `  alpha` and `  beta (incomplete)`). All three pass on `origin/dev` `5ad9afb2` with no code change, and after the patch. That proves the acceptance criterion "`archi list-deployments` output is unchanged".

### D4. The first `DeploymentManager(use_podman=podman)` in `delete` stays

After the patch, the manager that `delete` builds at `:471` is not used on any path: `--list` and the missing-name path no longer call it, and the `--name` path builds a second manager with secret values (#864 D2). But the #864 requirement "`--list` and a missing name read no secret file ... exactly one `DeploymentManager` is built, with no secret values" pins it, and so do four existing tests: `test_delete_without_a_name_reads_no_secret_file[list]`, `[no-name]`, `test_delete_without_a_name_on_the_real_manager_reads_no_secret_file[list]`, `[no-name]` (each asserts `built == [()]`). Measured: without that line, those four tests fail (mutant M7). The issue says "Do not edit an existing test", so the line stays, with no edit.

`test_delete_without_a_name_reads_no_secret_file` stubs `DeploymentManager.list_deployments` with `raising=False`. After the patch `delete` does not call the stub. The test still passes, because `_write_deployment(archi_home)` makes `archi-smoke`, so the real scan also gives `smoke`.

### D5. No docs change

`docs/docs/cli_reference.md:103` says `--list` lists all deployments, and `### archi list-deployments` (`:191`) says it lists all existing deployments. Both are true after the patch. The issue's plan has no docs step.

### D6. The list goes to stdout with `click.echo` (PR #876 review, 2026-12-20)

The `--list` branch wrote the list with `logger.info`. The CLI log handler writes to stderr with an `[archi] ` prefix, and at `--verbosity 2` it drops INFO lines. Measured on `cc8eeaa7` with two deployments: the default run gave an empty stdout and the list on stderr; `--verbosity 2` gave an empty stdout and an empty stderr, exit 0. The list is the result of the command, so it now goes to stdout with `click.echo`, as `archi list-deployments` does. Before #869 `--list` always failed, so no caller depends on the old stream. The test `test_delete_list_prints_to_stdout_at_any_verbosity` reads `result.stdout` with `mix_stderr=False`.

## Risks / Trade-offs

- `delete --list` and `archi list-deployments` can name a deployment differently: for the directory `archi-archi-dev`, `delete --list` prints `archi-dev` (the name that `--name` accepts) and `list-deployments` prints `dev` (Observation O2). The issue requires the `list-deployments` output to stay the same, so this change does not fix it.
- `delete --list` reads the environment and `list-deployments` reads the module constant. They differ only if `ARCHI_DIR` changes after `cli_main` is imported, which a CLI run does not do.
- `delete --list` lists a directory without `compose.yaml` with no `(incomplete)` suffix, as the issue's plan says. `archi delete --name` on such a directory still runs `delete_deployment`, which tries `compose down` and logs a warning if it fails.

## Observations (out of scope; not changed)

- **O1. A traceback before the missing-name message.** The `except Exception` block of `delete` (`:531-537`, from #864) also catches the `ClickException` that the missing-name path raises. So after the patch, `archi delete` with no `--name` prints a traceback that ends in `click.exceptions.ClickException: Please provide a deployment name using --name.` and then the same message as `Error: ...` (measured on the patched tree). `create` re-raises a `ClickException` (`:406-407`); `delete` does not. The issue's constraints forbid a change to the `delete` masking block and its acceptance criteria do not mention the traceback, so this change does not change it. An operator can file a follow-up issue.
- **O2. The `list-deployments` name rule.** `list_deployments` uses `deployment.name.replace("archi-", "")`, so `archi-archi-dev` shows as `dev`. The issue requires its output to stay the same, so this change keeps it.

## Test oracle

| Acceptance criterion (#869) | Proof |
|---|---|
| `tests/unit/test_cli_delete_list.py` fails on `origin/dev` with the `AttributeError` text and passes after the fix | Red (test half of patch A on `origin/dev` `5ad9afb2`): `7 failed, 3 passed`. Each of the 7 failures shows `'DeploymentManager' object has no attribute 'list_deployments'`. The 3 that pass are the `list-deployments` characterization tests (D3). Green: `10 passed` |
| `grep -n "deployment_manager.list_deployments" src/cli/cli_main.py` prints nothing | After the patch: no output, exit 1 |
| `archi delete --list` exits 0 with two deployments and with none | `test_delete_list_names_each_deployment_in_sorted_order` (three deployments, sorted, plus a file and a non-`archi-` directory that are not listed), `test_delete_list_with_no_deployments[no-dir]`, `[empty-dir]` |
| `archi delete` with no `--name` | `test_delete_without_a_name_names_the_deployments` (`Available deployments: alpha, beta`), `test_delete_without_a_name_and_no_deployments` (`No deployments found. Use 'archi create' to create one.`); neither output holds `AttributeError` |
| `archi list-deployments` output is unchanged | The three characterization tests of D3 pass on `origin/dev` and after the patch |
| Every test file that uses `cli_main` passes, with no edit to an existing test | `python -m pytest -q -o addopts="" $(grep -l cli_main tests/unit/*.py)`: `559 passed, 1 skipped` on `origin/dev` (20 files); `569 passed, 1 skipped` after the patch (21 files) |
| `bash scripts/gate.sh` is green through the pre-commit hook | the task 1.1 and 2.1 commits |

### Guard mutants (Loop 1, on a detached `origin/dev` worktree with patch A)

Each mutant ran `tests/unit/test_cli_delete_list.py` and `tests/unit/test_cli_delete_secret_masking.py` (18 items):

| Mutant | Result | Failing tests |
|---|---|---|
| M1: `list(...)` in place of `sorted(...)` in `_deployment_names` | `1 failed, 17 passed` | `test_delete_list_names_each_deployment_in_sorted_order` |
| M2: `replace("archi-", "")` in place of `removeprefix("archi-")` | `1 failed, 17 passed` | `test_a_listed_name_is_a_name_that_delete_finds` |
| M3: no `d.is_dir()` filter | `2 failed, 16 passed` | `test_delete_list_names_each_deployment_in_sorted_order`, `test_list_deployments_output_is_unchanged` |
| M4: no `startswith("archi-")` filter | `2 failed, 16 passed` | `test_delete_list_names_each_deployment_in_sorted_order`, `test_list_deployments_output_is_unchanged` |
| M5: no `if not archi_dir.exists(): return []` | `3 failed, 15 passed` | `test_delete_list_with_no_deployments[no-dir]`, `test_delete_without_a_name_and_no_deployments`, `test_list_deployments_with_no_deployments[no-dir]` |
| M6: the module constant `ARCHI_DIR` in place of `os.environ.get(...)` | `1 failed, 17 passed` | `test_delete_list_reads_archi_dir_from_the_environment` |
| M7: remove the first `DeploymentManager(use_podman=podman)` in `delete` (D4) | `4 failed, 14 passed` | the four `test_delete_without_a_name_*` tests of `test_cli_delete_secret_masking.py` |

M1 depends on the scan order of the test's temporary directory. On this host the scan order of `gamma`, `alpha`, `beta` is not sorted, so M1 fails. The test passes with the fix on any file system, because the fix sorts.

### Measured by Loop 1 (2026-12-20, `origin/dev` `5ad9afb2`)

- Patch A: `git apply --check -p1` passed on a fresh detached worktree. The test half (`--include='tests/*'`) gave `7 failed, 3 passed`; the code half (`--exclude='tests/*'`) then gave `18 passed` for the new file plus `tests/unit/test_cli_delete_secret_masking.py`. The result was byte-equal to the tree that the mutants ran on.
- `black --check` (24.10.0) and `isort --check-only` (6.0.1) are clean on `src/cli/cli_main.py` and the new test file.
- `diff-cover` against `origin/dev`, with the two test files above: `src/cli/cli_main.py (100%)`, 10 lines, 0 missing.
