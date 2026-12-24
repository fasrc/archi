# Tasks — fix-issue-902-refuse-foreign-compose-project

## 0. Read first (no checkbox)

- **Design of record:** `design.md` (D1-D6) and `specs/cli-deployment-names/spec.md` in this
  folder. Issue #902 is the source. Do not reopen the decisions. Do NOT change `archi restart`,
  do NOT change the project name of any deployment, do NOT make archi remove the foreign
  containers (design "Non-Goals"), and do not comment on the issue.
- **The patches are the change.** `patches/A-tests.diff` and
  `patches/B-refuse-foreign-containers.diff` are the exact diffs that Loop 1 built and ran in a
  scratch worktree of `origin/dev` `2c1c9787`. Apply them with `git apply -p1` from the
  repository root, A first, then B. Do not retype them, do not edit them, and do not run
  `black` or `isort` on any other file (the patched files are already clean). Check their
  SHA-256 sums against "Measured" at the end of this file before you apply them.
- **Scope.** The patches touch only these 9 files: `src/cli/managers/deployment_manager.py`,
  `src/cli/utils/helpers.py`, `src/cli/cli_main.py`, `docs/docs/cli_reference.md`,
  `tests/unit/test_deployment_manager_foreign_project.py` (new),
  `tests/unit/test_deployment_manager_compose_project.py`,
  `tests/unit/test_deployment_manager_remove_images.py`,
  `tests/unit/test_cli_delete_secret_masking.py` and `tests/unit/test_cli_secret_masking.py`.
  Besides those, edit only this `tasks.md`. Do
  NOT edit another test file, `deploy/`, `config/`, `.github/`, any requirements file, another
  change folder, or `proposal.md`, `design.md` or `spec.md` of this change (except under a
  "## Measurement" heading at the end of `design.md`, see below).
- **Loop image gap (#776).** The `archi-loop` image can lack `slack_sdk`. The new test file
  does not need it, but the full gate can. At the start of each turn, run
  `python -c "import slack_sdk"`. If it fails, run `pip install slack_sdk==3.45.0` before any
  test or commit. Do not edit a requirements file.
- **No container engine is needed.** The new tests patch `CommandRunner.run_streaming`. 41
  existing tests run a real, read-only `docker ps` or `podman ps` lookup; with no engine on
  `PATH` the lookup logs a WARNING and the tests still pass (measured, design "Risks").
- **Run a test file:** `python -m pytest -q -o addopts="" <file> ...` from the repository root.
  The last line is the total. Compare it with the total that the task gives.
- **If a total, an error or a `git apply` differs** from what a task says, STOP: do not commit,
  put the tree back (`git checkout -- src tests docs` and delete
  `tests/unit/test_deployment_manager_foreign_project.py`), write what you saw (the command
  and its last lines) under a "## Measurement" heading at the end of `design.md`, write the
  question in `docs/questions.md`, and exit.
- **The gate runs ONCE per task, in the hook.** Do NOT run `bash scripts/gate.sh` before you
  commit: the pre-commit hook runs the full gate (about 4-5 min). Run `git commit -F <file>`
  in the foreground with the Bash tool timeout at 600000 ms, and wait for its exit status.
  Never end a turn while it runs. Never start a second `git commit` or gate while one runs.
  If the tool moves the commit to the background, block on its output until it ends; do not
  end the turn. Never use `--no-verify`. If the hook fails, read the failure, fix only what
  it names, and commit again.
- **Stage before any gate.** `git add` the new test file before the commit, so that the
  gate's diff coverage sees it.
- **After each commit,** `git status --porcelain` must print nothing.
- **Commit messages:** short, lowercase, no `Co-Authored-By` trailer, no AI attribution. Write
  the message to a file under `/tmp` (outside the repository) and use `git commit -F <file>`.
- **One checkbox = one commit, suite green.** Tick each box in the same commit as its work.

## 1. Refuse a deployment whose containers are in another compose project

- [x] 1.1 Red then green for the refusal, in ONE commit (design D1-D6). Check the SHA-256 sums
      of both patches against "Measured". Call them `<A>` =
      `openspec/changes/fix-issue-902-refuse-foreign-compose-project/patches/A-tests.diff` and
      `<B>` =
      `openspec/changes/fix-issue-902-refuse-foreign-compose-project/patches/B-refuse-foreign-containers.diff`.
      Call `<FILES>` these 5 files:
      `tests/unit/test_deployment_manager_foreign_project.py tests/unit/test_deployment_manager_compose_project.py tests/unit/test_deployment_manager_remove_images.py tests/unit/test_cli_delete_secret_masking.py tests/unit/test_cli_secret_masking.py`.
      1. `git apply --check -p1 <A>`, then `git apply -p1 <A>` (the new test file and the
         lookup in 4 existing files, design D5). Run `<FILES>` with `-rf`:
         `45 failed, 50 passed`. The 45 failures are 31 items of the new file (all but
         `test_delete_of_a_missing_directory_runs_no_lookup` and
         `test_no_lookup_without_force_or_without_the_directory`) and 14 old items: 6 of
         `test_delete_names_the_project`, 2 of
         `test_compose_project_name_in_the_environment_changes_nothing`, 2 of
         `test_a_symlinked_directory_keeps_the_project_of_its_own_name`,
         `test_delete_reads_the_image_ids_before_compose_down`, 2 of
         `test_a_failed_image_lookup_still_stops_the_deployment` and
         `test_delete_masks_the_deployment_secrets_in_compose_down_output`. Their kinds:
         31 `AssertionError`, 9 `AttributeError` (no `foreign_project_containers`), 3
         `Failed: DID NOT RAISE` and 2 `TypeError` (`handle_existing_deployment` takes 3
         arguments). If a failure is of another kind (an import or setup error), STOP (see
         section 0).
      2. `git apply --check -p1 <B>`, then `git apply -p1 <B>` (the lookup, the message, the
         refusal in `delete_deployment` and in `handle_existing_deployment`, the 2 call sites
         in `cli_main.py`, the docs note). Run `<FILES>`: `95 passed`. Run every test file that
         names the touched code
         (`python -m pytest -q -o addopts="" $(grep -l "cli_main\|deployment_name\|DeploymentManager\|deployment_manager\|handle_existing_deployment" tests/unit/*.py)`,
         31 files with the new one): `875 passed, 1 skipped` on the host. It must show
         `0 failed`; if only the skipped count differs in the loop image, go on and write the
         total in the commit body.
      3. Run these commands and put their output in the commit body:
         - `grep -n "foreign_project_containers" src/cli/managers/deployment_manager.py src/cli/utils/helpers.py`:
           exactly 3 lines (the method `131:`, its call in `delete_deployment` `335:`, and the
           call in `helpers.py` `334:`).
         - `grep -c "cwd=deployment_dir, raw_stdout=True" src/cli/managers/deployment_manager.py`:
           `2` (the lookup and `_image_ids`).
         - `grep -c "handle_existing_deployment($" src/cli/cli_main.py`: `2` (both call
           sites pass `other_flags.get("podman", False)` on the next line).
         - If `command -v openspec` finds the CLI:
           `openspec validate fix-issue-902-refuse-foreign-compose-project --strict`: `is valid`.

      Tick this box, `git add src/cli/managers/deployment_manager.py src/cli/utils/helpers.py
      src/cli/cli_main.py docs/docs/cli_reference.md
      tests/unit/test_deployment_manager_foreign_project.py
      tests/unit/test_deployment_manager_compose_project.py
      tests/unit/test_deployment_manager_remove_images.py
      tests/unit/test_cli_delete_secret_masking.py tests/unit/test_cli_secret_masking.py` and
      this `tasks.md`, and commit through the
      hook. Put the red and green totals and the grep output in the commit body. Message first
      line:
      `fix(cli): refuse a deployment whose containers are in another compose project (#902)`.

## 2. Verify, push, and open the PR

- [x] 2.1 Publish. Do not run the gate on its own; the hook commit below runs it.
      1. If `command -v openspec` finds the CLI, run
         `openspec validate fix-issue-902-refuse-foreign-compose-project --strict` and confirm
         that it passes; if not, skip it (Loop 1 validated the change on the host).
      2. Run `git diff origin/dev --stat`. It must list only the 9 files of task 1.1 and the
         files of this change folder. Remove any other file from the branch (for example a
         `docs/pr-body-*.md` file or a new entry in `docs/questions.md`).
      3. Tick this box, commit the tick through the hook (message
         `chore(#902): tick the publish task`), and confirm that `git status --porcelain`
         prints nothing.
      4. Push: `git push -u origin fix/issue-902-refuse-foreign-compose-project`.
      5. Write the PR body to `/tmp/pr-body-902.md` (outside the repository; never under
         `docs/`). Title:
         `fix(cli): refuse a deployment whose containers are in another compose project (#902)`.
         If `gh pr list --repo fasrc/archi --head fix/issue-902-refuse-foreign-compose-project --state open`
         shows a PR (the harness can open one with a placeholder body), run
         `gh pr edit <number> --repo fasrc/archi --title "<title>" --body-file /tmp/pr-body-902.md`.
         Else run `gh pr create --repo fasrc/archi --base dev --head
         fix/issue-902-refuse-foreign-compose-project --title "<title>" --body-file /tmp/pr-body-902.md`.
      6. The body must hold, in this order: `Closes #902` on a line of its own; what changed
         (proposal "What Changes"); the acceptance criteria of #902 with the proof of each
         (design "Test oracle"), with the red and green totals and the grep output of task
         1.1; the guard mutants table (design "Guard mutants"); the plan review table
         (design "Plan review"); for a human to weigh: the 4 items of design "For a human to
         weigh", the `--dry` and `evaluate --force` coverage that the issue did not name
         (design D2), the other items of "Risks / Trade-offs", and the issue's out-of-scope
         items (design "Non-Goals"). No `Co-Authored-By` trailer. Do not merge.
      7. Confirm the link: `gh pr view <number> --repo fasrc/archi --json closingIssuesReferences
         -q '.closingIssuesReferences[].number'` prints `902`. If it does not, fix the body
         with `gh pr edit` and check again.

## 3. Close the post-PR verification findings (ultracode wrap-up, 2026-12-24)

- [x] 3.1 Close the post-PR findings O1, O2 and R1 in ONE commit, then push. Call `<C>` =
      `openspec/changes/fix-issue-902-refuse-foreign-compose-project/patches/C-post-pr-findings.diff`.
      Check its SHA-256 sum against "Measured". `<FILES>` is the list of task 1.1.
      1. `git apply --check -p1 <C>`, then `git apply -p1 <C>`. The patch changes no `src/`
         file. It adds 2 tests to `tests/unit/test_deployment_manager_foreign_project.py`:
         O1 `test_delete_refuses_with_each_combination_of_flags` (16 items: `--keep-files`
         and `--rmv` also refuse, with no `down`, no volume removal, the directory in place)
         and O2 `test_a_raised_lookup_of_one_path_does_not_hide_the_other` (1 item: a lookup
         that raises does not stop the real-path lookup). It also corrects one sentence of the
         "Compose project names" note in `docs/docs/cli_reference.md` (R1: an engine that
         accepts the connection but does not answer makes the command wait; it does not
         warn). The code is already correct, so the new tests pass at once; they kill the
         mutants M23-M25 in "Measured".
      2. Run `<FILES>`: `112 passed`. Run the 31 related files (the command of task 1.1 step
         2): `892 passed, 1 skipped` on the host. It must show `0 failed`; if only the skipped
         count differs in the loop image, go on and write the total in the commit body.
      3. Tick this box, `git add tests/unit/test_deployment_manager_foreign_project.py
         docs/docs/cli_reference.md` and this `tasks.md`, and commit through the hook.
         Message first line:
         `test(cli): pin the refusal for each delete flag and a raised lookup (#902)`. Put the
         two totals in the commit body.
      4. `git status --porcelain` must print nothing. Then push:
         `git push origin fix/issue-902-refuse-foreign-compose-project`. Do NOT edit the PR
         body or title; the wrap-up updates them.

## 4. Review fix (nightly review, 2026-12-24)

- [x] 4.1 Close the Codex adversarial-review finding (round 1, [high]) on the PR head
      `3ac70058`: the `--force` teardown swallowed a confirmed refusal (design M1). Red
      first: `tests/unit/test_force_teardown_foreign_refusal.py` (3 tests) gave `2 failed,
      1 passed` (`DID NOT RAISE ForeignProjectError`; `create --force` exited 0 and printed
      "created successfully" after the teardown refused). Then `delete_deployment` raises
      `ForeignProjectError` (a `DeploymentError`), and `remove_existing_deployment` lets it
      through and still logs each other teardown error. Mutants, each on the new file and
      `tests/unit/test_deployment_manager_foreign_project.py`: re-raise every
      `DeploymentError` gave `1 failed`; no re-raise gave `2 failed`; `delete_deployment`
      raises a plain `DeploymentError` gave `2 failed`. Commit through the hook.

## Measured (Loop 1, 2026-12-24, `origin/dev` `2c1c9787`)

SHA-256 sums of the patches:

```
2d882adef62c04f64017189a9d47274280144ad8629cec67abb5140ae62b7c57  A-tests.diff
a62bdfc5bb09ac4e4837f6c855365db1c0c1e1319c16cb4d5a2dcb54004dbfcd  B-refuse-foreign-containers.diff
```

On a fresh `git worktree add --detach <dir> origin/dev`: `git apply --check -p1` passed for A,
then for B on top, and the 9 patched files were byte-equal to the stage that the 22 guard
mutants ran on (all 22 killed, design "Guard mutants"). After A the 5 files gave
`45 failed, 50 passed` (31 `AssertionError`, 9 `AttributeError`, 3 `Failed: DID NOT RAISE`,
2 `TypeError`); after B they gave `95 passed`. `black --check` and `isort --check-only` were
clean on the 8 Python files. The 31 related test files gave `875 passed, 1 skipped`, also with
no `docker` and no `podman` on `PATH`. The full unit suite (`python -m pytest tests/unit/
--cov=src`) gave `8910 passed, 60 skipped, 1 xfailed`, and
`diff-cover coverage.xml --compare-branch=origin/dev` gave 100 % (54 lines: `cli_main.py`,
`deployment_manager.py`, `helpers.py`). The red and green runs made no new docker or podman
volume.


Patch C (ultracode wrap-up, 2026-12-24, on the PR head `3aa793b4`):

```
b314210a92aa23264e04e07912f739e0468a595314750df612a405926b4d2bb2  C-post-pr-findings.diff
```

On `git worktree add --detach <dir> 3aa793b4` with C applied: `<FILES>` gave `112 passed`
(95 + 17), the 31 related files gave `892 passed, 1 skipped`, and `black --check` and
`isort --check-only` were clean on the test file. Mutants of `deployment_manager.py`, each on
`<FILES>`: M23 `if foreign and remove_files:` gave `8 failed, 104 passed`; M24
`if foreign and (remove_images or remove_files):` gave `4 failed, 108 passed`; M25 the
exception branch of the lookup `continue` -> `return found` gave `1 failed, 111 passed`.
Without C, M23-M25 each gave `95 passed` (post-PR verification).
