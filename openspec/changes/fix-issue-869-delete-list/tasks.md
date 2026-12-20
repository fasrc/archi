# Tasks — fix-issue-869-delete-list

## 0. Read first (no checkbox)

- **Design of record:** `design.md` (D1-D5, O1-O2) and `specs/cli-deployment-listing/spec.md`
  in this folder. Issue #869 is the source. Do not reopen the decisions. Do NOT fix O1 (the
  traceback before the missing-name message) or O2 (the `replace("archi-", "")` name rule of
  `archi list-deployments`): the issue keeps them out of scope.
- **Do NOT remove or edit the first `deployment_manager = DeploymentManager(use_podman=podman)`
  line in `delete`** (`src/cli/cli_main.py:471`). After the patch no path uses it, but four
  existing tests in `tests/unit/test_cli_delete_secret_masking.py` assert that exactly one
  manager is built, and fail without it (design D4, mutant M7).
- **The patch is the change.** `patches/A-delete-list.diff` is the exact diff that Loop 1
  built and ran on a detached worktree of `origin/dev` `5ad9afb2`. Apply it with
  `git apply -p1` from the repository root. Do not retype it, do not edit it, and do not run
  `black` or `isort` on any other file (the patched files are already clean). Check its
  SHA-256 sum against "Measured" at the end of this file before you apply it.
- **Scope.** The patch touches only `src/cli/cli_main.py` and 1 new test file
  `tests/unit/test_cli_delete_list.py`. Besides those, edit only this `tasks.md`. Do NOT edit
  an existing test file, `src/cli/managers/deployment_manager.py`,
  `src/cli/utils/redaction.py`, `src/cli/utils/command_runner.py`, `docs/`, `deploy/`,
  `config/`, `.github/`, any requirements file, or `proposal.md`, `design.md` or `spec.md`
  (except under a "## Measurement" heading at the end of `design.md`, see below).
- **Loop image gap (#776).** The `archi-loop` image can lack `slack_sdk`. The new test file
  does not need it, but the full gate can. At the start of each turn, run
  `python -c "import slack_sdk"`. If it fails, run `pip install slack_sdk==3.45.0` before any
  test or commit. Do not edit a requirements file.
- **Run a test file:** `python -m pytest -q -o addopts="" <file> ...` from the repository root.
  The last line is the total. Compare it with the total that the task gives.
- **If a total, an error or a `git apply` differs** from what a task says, STOP: do not commit,
  put the tree back (`git checkout -- src` and delete `tests/unit/test_cli_delete_list.py`),
  write what you saw (the command and its last lines) under a "## Measurement" heading at the
  end of `design.md`, write the question in `docs/questions.md`, and exit.
- **The gate runs ONCE per task, in the hook.** Do NOT run `bash scripts/gate.sh` before you
  commit: the pre-commit hook runs the full gate (about 4-5 min). Run `git commit -F <file>`
  in the foreground with the Bash tool timeout at 600000 ms, and wait for its exit status.
  Never end a turn while it runs. Never start a second `git commit` or gate while one runs.
  If the tool moves the commit to the background, block on its output until it ends; do not
  end the turn. Never use `--no-verify`. If the hook fails, read the failure, fix only what it
  names, and commit again.
- **Stage before any gate.** `git add` the new test file before the commit, so that the
  gate's diff coverage sees it.
- **After each commit,** `git status --porcelain` must print nothing.
- **Commit messages:** short, lowercase, no `Co-Authored-By` trailer, no AI attribution. Write
  the message to a file under `/tmp` (outside the repository) and use `git commit -F <file>`.
- **One checkbox = one commit, suite green.** Tick each box in the same commit as its work.

## 1. The fix

- [x] 1.1 Red then green for `archi delete --list` and a missing `--name`, in ONE commit
      (design D1-D4). Check the SHA-256 sum of the patch against "Measured". The patch is
      `openspec/changes/fix-issue-869-delete-list/patches/A-delete-list.diff` (`<p>` below).
      1. `git apply --check -p1 <p>`, then `git apply -p1 --include='tests/*' <p>` (the test
         half only). Run `tests/unit/test_cli_delete_list.py` with `-rf`:
         `7 failed, 3 passed`. The 7 failures are
         `test_delete_list_names_each_deployment_in_sorted_order`,
         `test_delete_list_with_no_deployments[no-dir]`, `[empty-dir]`,
         `test_delete_without_a_name_names_the_deployments`,
         `test_delete_without_a_name_and_no_deployments`,
         `test_delete_list_reads_archi_dir_from_the_environment` and
         `test_a_listed_name_is_a_name_that_delete_finds`, and the output of each holds
         `'DeploymentManager' object has no attribute 'list_deployments'`. The 3 that pass are
         `test_list_deployments_with_no_deployments[no-dir]`, `[empty-dir]` and
         `test_list_deployments_output_is_unchanged`: they pin the `archi list-deployments`
         output, which must stay the same, so they pass before and after (design D3). If a
         failure is of another kind (an import or setup error), STOP (see section 0).
      2. `git apply -p1 --exclude='tests/*' <p>` (the code half). Run the same file:
         `10 passed`. Run
         `tests/unit/test_cli_delete_list.py tests/unit/test_cli_delete_secret_masking.py`:
         `18 passed`. Run every test file that uses `cli_main`
         (`python -m pytest -q -o addopts="" $(grep -l cli_main tests/unit/*.py)`, 21 files).
         On the host Loop 1 measured `569 passed, 1 skipped` (and `559 passed, 1 skipped` for
         the 20 files before the patch). If your total differs, it is still correct when the
         last line has no `failed` and no `error`, and when the passed count is exactly 10
         more than the same command gives with the patch removed (`git stash -u`, run,
         `git stash pop`). Else STOP (see section 0).
      3. Run these three commands and put their output in the commit body:
         - `grep -n "deployment_manager.list_deployments" src/cli/cli_main.py`: no output
           (exit 1).
         - `grep -n "_deployment_names()\|_deployment_dirs(" src/cli/cli_main.py`: exactly 6
           lines, `475:`, `486:`, `769:`, `782:`, `794:` and `802:`.
         - `grep -n "DeploymentManager(" src/cli/cli_main.py`: exactly 5 lines, `374:`,
           `471:`, `519:`, `725:` and `1044:`. Line `471:` is the first manager of `delete`,
           which stays (design D4).

      Tick this box, `git add src/cli/cli_main.py tests/unit/test_cli_delete_list.py` and this
      `tasks.md`, and commit through the hook. Put the red and green totals and the grep
      output in the commit body. Message first line:
      `fix(cli): make archi delete --list and a missing --name work (#869)`.

## 2. Verify, push, and open the PR

- [ ] 2.1 Publish. Do not run the gate on its own; the hook commit below runs it.
      1. If `command -v openspec` finds the CLI, run
         `openspec validate fix-issue-869-delete-list --strict` and confirm that it passes; if
         not, skip it (Loop 1 validated the change on the host).
      2. Run `git diff origin/dev --stat`. It must list only `src/cli/cli_main.py`,
         `tests/unit/test_cli_delete_list.py`, and the files of this change folder. Remove any
         other file from the branch (for example a `docs/pr-body-*.md` file or a new entry in
         `docs/questions.md`).
      3. Tick this box, commit the tick through the hook (message
         `chore(#869): tick the publish task`), and confirm that `git status --porcelain`
         prints nothing.
      4. Push: `git push -u origin fix/issue-869-delete-list`.
      5. Write the PR body to `/tmp/pr-body-869.md` (outside the repository; never under
         `docs/`). Title: `fix(cli): make archi delete --list and a missing --name work (#869)`.
         If `gh pr list --repo fasrc/archi --head fix/issue-869-delete-list --state open`
         shows a PR (the harness can open one with a placeholder body), run
         `gh pr edit <number> --repo fasrc/archi --title "<title>" --body-file /tmp/pr-body-869.md`.
         Else run `gh pr create --repo fasrc/archi --base dev --head
         fix/issue-869-delete-list --title "<title>" --body-file /tmp/pr-body-869.md`.
      6. The body must hold, in this order: `Closes #869` on a line of its own; what changed
         (proposal "What Changes"); the acceptance criteria of #869 with the proof of each
         (design "Test oracle"), with the red and green totals and the grep output of task
         1.1; the guard mutants table (design "Guard mutants"); why the first
         `DeploymentManager` of `delete` stays (design D4); the two out-of-scope observations
         O1 and O2 (design "Observations"), each marked as a candidate follow-up issue for a
         human; design "Risks / Trade-offs". No `Co-Authored-By` trailer. Do not merge.
      7. Confirm the link: `gh pr view <number> --repo fasrc/archi --json closingIssuesReferences
         -q '.closingIssuesReferences[].number'` prints `869`. If it does not, fix the body
         with `gh pr edit` and check again.

## Measured (Loop 1, 2026-12-20, `origin/dev` `5ad9afb2`)

SHA-256 sum of the patch:

```
a2abaecf18984e0054edde0bc66fa1f7c0d7feaa9cf411c5c2d5bd90eee38b05  A-delete-list.diff
```

On a fresh detached worktree of `origin/dev`: `git apply --check -p1` passed. The test half
gave `7 failed, 3 passed`, the code half `10 passed` (`18 passed` with
`tests/unit/test_cli_delete_secret_masking.py`), and the result was byte-equal to the tree
that the guard mutants ran on. The 21 `cli_main` test files gave `569 passed, 1 skipped`
(the 20 files on `origin/dev`: `559 passed, 1 skipped`). `black --check` and
`isort --check-only` were clean on both patched files. `diff-cover` against `origin/dev`:
`src/cli/cli_main.py (100%)`, 10 lines, 0 missing.
