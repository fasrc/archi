# Tasks — fix-issue-897-explicit-compose-project

## 0. Read first (no checkbox)

- **Design of record:** `design.md` (D1-D5) and `specs/cli-deployment-names/spec.md` in this
  folder. Issue #897 is the source. Do not reopen the decisions. Do NOT add a `name:` key to
  `src/cli/templates/base-compose.yaml`, do NOT quote or move `-f <file>`, do NOT add a lock
  for concurrent commands (design "Non-Goals"), and do not comment on the issue.
- **The patches are the change.** `patches/A-tests.diff` and
  `patches/B-pass-the-project-name.diff` are the exact diffs that Loop 1 built and ran in a
  scratch worktree of `origin/dev` `efa94a31`. Apply them with `git apply -p1` from the
  repository root, A first, then B. Do not retype them, do not edit them, and do not run
  `black` or `isort` on any other file (the patched files are already clean). Check their
  SHA-256 sums against "Measured" at the end of this file before you apply them.
- **Scope.** The patches touch only these 5 files: `src/cli/managers/deployment_manager.py`,
  `src/cli/utils/deployment_name.py` (docstring only),
  `tests/unit/test_deployment_manager_compose_project.py` (new),
  `tests/unit/test_deployment_manager_remove_images.py` and `docs/docs/cli_reference.md`.
  Besides those, edit only this `tasks.md`. Do NOT edit another test file, `deploy/`,
  `config/`, `.github/`, any requirements file, the `fix-issue-887-*` change folder, or
  `proposal.md`, `design.md` or `spec.md` of this change (except under a "## Measurement"
  heading at the end of `design.md`, see below).
- **Loop image gap (#776).** The `archi-loop` image can lack `slack_sdk`. The new test file
  does not need it, but the full gate can. At the start of each turn, run
  `python -c "import slack_sdk"`. If it fails, run `pip install slack_sdk==3.45.0` before any
  test or commit. Do not edit a requirements file.
- **Run a test file:** `python -m pytest -q -o addopts="" <file> ...` from the repository root.
  The last line is the total. Compare it with the total that the task gives.
- **If a total, an error or a `git apply` differs** from what a task says, STOP: do not commit,
  put the tree back (`git checkout -- src tests docs` and delete
  `tests/unit/test_deployment_manager_compose_project.py`), write what you saw (the command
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

## 1. Name the compose project in every DeploymentManager command

- [ ] 1.1 Red then green for `-p`, in ONE commit (design D1-D5). Check the SHA-256 sums of
      both patches against "Measured". Call them `<A>` =
      `openspec/changes/fix-issue-897-explicit-compose-project/patches/A-tests.diff` and
      `<B>` =
      `openspec/changes/fix-issue-897-explicit-compose-project/patches/B-pass-the-project-name.diff`.
      1. `git apply --check -p1 <A>`, then `git apply -p1 <A>` (the new test file and the
         `-p archi-smoke` prefix in 2 tests of `test_deployment_manager_remove_images.py`,
         design D4). Run
         `tests/unit/test_deployment_manager_compose_project.py tests/unit/test_deployment_manager_remove_images.py`
         with `-rf`: `37 failed, 8 passed`. The 37 failures are all 34 items of the new file
         and these 3 items: `test_delete_reads_the_image_ids_before_compose_down` and the 2
         items of `test_a_failed_image_lookup_still_stops_the_deployment`. Each failure is an
         `AssertionError`. If a failure is of another kind (an import or setup error), STOP
         (see section 0).
      2. `git apply --check -p1 <B>`, then `git apply -p1 <B>` (the `_compose` helper and its 4
         call sites, the docstring of `deployment_name.py`, the docs sentences). Run the same
         2 files: `45 passed`. Run every test file that names the touched code
         (`python -m pytest -q -o addopts="" $(grep -l "cli_main\|deployment_name\|DeploymentManager\|deployment_manager" tests/unit/*.py)`,
         30 files with the new one): `842 passed, 1 skipped` on the host. It must show
         `0 failed`; if only the skipped count differs in the loop image, go on and write the
         total in the commit body.
      3. Run these commands and put their output in the commit body:
         - `grep -rn "compose_tool} -f" src/cli/managers/deployment_manager.py`: exactly 1
           line, `68:` (the helper), and it holds `-p {project}`.
         - `grep -c "_compose(deployment_dir)" src/cli/managers/deployment_manager.py`: `4`.
         - If `command -v openspec` finds the CLI:
           `openspec validate fix-issue-897-explicit-compose-project --strict`: `is valid`.

      Tick this box, `git add src/cli/managers/deployment_manager.py
      src/cli/utils/deployment_name.py tests/unit/test_deployment_manager_compose_project.py
      tests/unit/test_deployment_manager_remove_images.py docs/docs/cli_reference.md` and this
      `tasks.md`, and commit through the hook. Put the red and green totals and the grep output
      in the commit body. Message first line:
      `fix(cli): pass the compose project name with -p in every deployment command (#897)`.

## 2. Verify, push, and open the PR

- [ ] 2.1 Publish. Do not run the gate on its own; the hook commit below runs it.
      1. If `command -v openspec` finds the CLI, run
         `openspec validate fix-issue-897-explicit-compose-project --strict` and confirm
         that it passes; if not, skip it (Loop 1 validated the change on the host).
      2. Run `git diff origin/dev --stat`. It must list only the 5 files of task 1.1 and the
         files of this change folder. Remove any other file from the branch (for example a
         `docs/pr-body-*.md` file or a new entry in `docs/questions.md`).
      3. Tick this box, commit the tick through the hook (message
         `chore(#897): tick the publish task`), and confirm that `git status --porcelain`
         prints nothing.
      4. Push: `git push -u origin fix/issue-897-explicit-compose-project`.
      5. Write the PR body to `/tmp/pr-body-897.md` (outside the repository; never under
         `docs/`). Title:
         `fix(cli): pass the compose project name with -p in every deployment command (#897)`.
         If `gh pr list --repo fasrc/archi --head fix/issue-897-explicit-compose-project --state open`
         shows a PR (the harness can open one with a placeholder body), run
         `gh pr edit <number> --repo fasrc/archi --title "<title>" --body-file /tmp/pr-body-897.md`.
         Else run `gh pr create --repo fasrc/archi --base dev --head
         fix/issue-897-explicit-compose-project --title "<title>" --body-file /tmp/pr-body-897.md`.
      6. The body must hold, in this order: `Closes #897` on a line of its own; what changed
         (proposal "What Changes"); the acceptance criteria of #897 with the proof of each
         (design "Test oracle"), with the red and green totals and the grep output of task
         1.1; the guard mutants table (design "Guard mutants"); for a human to weigh: the
         fourth command (`images -q`) that the issue did not name (design "Context"), the #887
         Non-Goal that this change supersedes (proposal "Impact"), the issue's out-of-scope
         items (design "Non-Goals") and "Risks / Trade-offs". No `Co-Authored-By` trailer. Do
         not merge.
      7. Confirm the link: `gh pr view <number> --repo fasrc/archi --json closingIssuesReferences
         -q '.closingIssuesReferences[].number'` prints `897`. If it does not, fix the body
         with `gh pr edit` and check again.

## Measured (Loop 1, 2026-12-23, `origin/dev` `efa94a31`)

SHA-256 sums of the patches:

```
931fe6a5038f01b0a600160ca0b92da8376049b0135556b18f97f563860187b1  A-tests.diff
fe2ec91777af57804e93ef624cc6a13e5a1fe5383990bceb799ceaa1a2e05870  B-pass-the-project-name.diff
```

On a fresh `git worktree add --detach <dir> origin/dev`: `git apply --check -p1` passed for A,
then for B on top, and the 5 patched files were byte-equal to the stage that the 8 guard
mutants ran on (all 8 killed, design "Guard mutants"). After A the 2 files gave
`37 failed, 8 passed` (37 `AssertionError`); after B they gave `45 passed`. `black --check`
and `isort --check-only` were clean on the 4 Python files. The 30 related test files gave
`842 passed, 1 skipped` (the 29 old files on `origin/dev`: `808 passed, 1 skipped`), and
diff-cover on the 2 test files was 100 % (9 lines) for `src/cli/managers/deployment_manager.py`.
