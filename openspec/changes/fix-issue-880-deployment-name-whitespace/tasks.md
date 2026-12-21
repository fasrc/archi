# Tasks — fix-issue-880-deployment-name-whitespace

## 0. Read first (no checkbox)

- **Design of record:** `design.md` (D1-D6) and `specs/cli-deployment-names/spec.md` in this
  folder. Issue #880 is the source. Do not reopen the decisions. Do NOT add a way for
  `archi delete` to remove a legacy whitespace directory, do NOT change
  `archi list-deployments` (design "Non-Goals"), and do not comment on the issue.
- **The patches are the change.** `patches/A-tests-and-name-rule.diff` and
  `patches/B-wire-the-rule.diff` are the exact diffs that Loop 1 built and ran in scratch
  worktrees of `origin/dev` `858fb007`. Apply them with `git apply -p1` from the repository
  root, A first, then B. Do not retype them, do not edit them, and do not run `black` or
  `isort` on any other file (the patched files are already clean). Check their SHA-256 sums
  against "Measured" at the end of this file before you apply them.
- **Scope.** The patches touch only these 7 files: `src/cli/utils/deployment_name.py` (new),
  `tests/unit/test_cli_deployment_name_whitespace.py` (new),
  `tests/unit/test_cli_delete_secret_masking.py`, `src/cli/cli_main.py`,
  `docs/docs/cli_reference.md`,
  `openspec/changes/fix-issue-864-delete-secret-masking/specs/cli-secret-masking/spec.md` and
  `openspec/changes/fix-issue-869-delete-list/specs/cli-deployment-listing/spec.md`. Besides
  those, edit only this `tasks.md`. Do NOT edit another test file, `deploy/`, `config/`,
  `.github/`, any requirements file, or `proposal.md`, `design.md` or `spec.md` of this
  change (except under a "## Measurement" heading at the end of `design.md`, see below).
- **Loop image gap (#776).** The `archi-loop` image can lack `slack_sdk`. The new test file
  does not need it, but the full gate can. At the start of each turn, run
  `python -c "import slack_sdk"`. If it fails, run `pip install slack_sdk==3.45.0` before any
  test or commit. Do not edit a requirements file.
- **Run a test file:** `python -m pytest -q -o addopts="" <file> ...` from the repository root.
  The last line is the total. Compare it with the total that the task gives.
- **If a total, an error or a `git apply` differs** from what a task says, STOP: do not commit,
  put the tree back (`git checkout -- src tests docs openspec/changes/fix-issue-864-delete-secret-masking openspec/changes/fix-issue-869-delete-list`
  and delete `src/cli/utils/deployment_name.py` and
  `tests/unit/test_cli_deployment_name_whitespace.py`), write what you saw (the command and
  its last lines) under a "## Measurement" heading at the end of `design.md`, write the
  question in `docs/questions.md`, and exit.
- **The gate runs ONCE per task, in the hook.** Do NOT run `bash scripts/gate.sh` before you
  commit: the pre-commit hook runs the full gate (about 4-5 min). On 2026-12-18 the #861 loop
  ran the gate and then the hook, two or three gates per task, and four turns died at the
  1200 s limit. Run `git commit -F <file>` in the foreground with the Bash tool timeout at
  600000 ms, and wait for its exit status. Never end a turn while it runs. Never start a
  second `git commit` or gate while one runs. If the tool moves the commit to the
  background, block on its output until it ends; do not end the turn. Never use
  `--no-verify`. If the hook fails, read the failure, fix only what it names, and commit
  again.
- **Stage before any gate.** `git add` both new files before the commit, so that the gate's
  diff coverage sees them.
- **After each commit,** `git status --porcelain` must print nothing.
- **Commit messages:** short, lowercase, no `Co-Authored-By` trailer, no AI attribution. Write
  the message to a file under `/tmp` (outside the repository) and use `git commit -F <file>`.
- **One checkbox = one commit, suite green.** Tick each box in the same commit as its work.

## 1. Refuse a whitespace name at every --name option

- [x] 1.1 Red then green for the name rule, in ONE commit (design D1-D6). Check the SHA-256
      sums of both patches against "Measured". Call them `<A>` =
      `openspec/changes/fix-issue-880-deployment-name-whitespace/patches/A-tests-and-name-rule.diff`
      and `<B>` =
      `openspec/changes/fix-issue-880-deployment-name-whitespace/patches/B-wire-the-rule.diff`.
      1. `git apply --check -p1 <A>`, then `git apply -p1 <A>` (the new module, the new test
         file, and the `" smoke "` case removed from the #864 test). Run
         `tests/unit/test_cli_deployment_name_whitespace.py` with `-rf`:
         `25 failed, 22 passed`. Every failure is an `AssertionError`. The 25 failures are the
         20 items of `test_each_command_refuses_a_bad_name_before_its_body_runs`,
         `test_delete_with_a_whitespace_name_never_deletes_the_stripped_deployment` (issue test
         (a): `assert 0 == 2`), `test_create_with_a_whitespace_name_refuses_before_any_work`
         (issue test (b)), `test_delete_list_shows_a_bad_name_with_repr` (issue test (c)),
         `test_delete_without_a_name_shows_a_bad_name_with_repr` and
         `test_every_name_option_of_the_cli_obeys_the_rule`. The 22 that pass are the 17 unit
         tests of `deployment_name.py` and the 5 items of
         `test_each_command_runs_its_body_for_a_valid_name`. If a failure is of another kind
         (an import or setup error), STOP (see section 0).
      2. `git apply --check -p1 <B>`, then `git apply -p1 <B>` (the wiring in `cli_main.py`,
         the docs note, the two spec edits). Run the same file: `47 passed`. Run
         `tests/unit/test_cli_deployment_name_whitespace.py tests/unit/test_cli_delete_list.py
         tests/unit/test_cli_delete_secret_masking.py`: `68 passed`. Run every test file that
         names the touched code
         (`python -m pytest -q -o addopts="" $(grep -l "cli_main\|sources_build\|deployment_name\|DeploymentManager" tests/unit/*.py)`,
         29 files with the new one): `821 passed, 1 skipped` on the host. It must show
         `0 failed`; if only the skipped count differs in the loop image, go on and write the
         total in the commit body.
      3. Run these commands and put their output in the commit body:
         - `grep -n 'name = name.strip()' src/cli/cli_main.py`: no output, exit 1 (issue
           acceptance criterion 1).
         - `grep -n "callback=validate_deployment_name" src/cli/cli_main.py`: exactly 5 lines,
           `78:`, `425:`, `563:`, `854:` and `1195:`.
         - If `command -v openspec` finds the CLI:
           `openspec validate fix-issue-864-delete-secret-masking --strict` and
           `openspec validate fix-issue-869-delete-list --strict`: each prints `is valid`.

      Tick this box, `git add src/cli/utils/deployment_name.py src/cli/cli_main.py
      tests/unit/test_cli_deployment_name_whitespace.py
      tests/unit/test_cli_delete_secret_masking.py docs/docs/cli_reference.md
      openspec/changes/fix-issue-864-delete-secret-masking/specs/cli-secret-masking/spec.md
      openspec/changes/fix-issue-869-delete-list/specs/cli-deployment-listing/spec.md` and
      this `tasks.md`, and commit through the hook. Put the red and green totals and the grep
      output in the commit body. Message first line:
      `fix(cli): refuse a deployment name with surrounding whitespace (#880)`.

## 2. Verify, push, and open the PR

- [ ] 2.1 Publish. Do not run the gate on its own; the hook commit below runs it.
      1. If `command -v openspec` finds the CLI, run
         `openspec validate fix-issue-880-deployment-name-whitespace --strict` and confirm
         that it passes; if not, skip it (Loop 1 validated the change on the host).
      2. Run `git diff origin/dev --stat`. It must list only the 7 files of task 1.1 and the
         files of this change folder. Remove any other file from the branch (for example a
         `docs/pr-body-*.md` file or a new entry in `docs/questions.md`).
      3. Tick this box, commit the tick through the hook (message
         `chore(#880): tick the publish task`), and confirm that `git status --porcelain`
         prints nothing.
      4. Push: `git push -u origin fix/issue-880-deployment-name-whitespace`.
      5. Write the PR body to `/tmp/pr-body-880.md` (outside the repository; never under
         `docs/`). Title:
         `fix(cli): refuse a deployment name with surrounding whitespace (#880)`.
         If `gh pr list --repo fasrc/archi --head fix/issue-880-deployment-name-whitespace --state open`
         shows a PR (the harness can open one with a placeholder body), run
         `gh pr edit <number> --repo fasrc/archi --title "<title>" --body-file /tmp/pr-body-880.md`.
         Else run `gh pr create --repo fasrc/archi --base dev --head
         fix/issue-880-deployment-name-whitespace --title "<title>" --body-file /tmp/pr-body-880.md`.
      6. The body must hold, in this order: `Closes #880` on a line of its own; what changed
         (proposal "What Changes"); the acceptance criteria of #880 with the proof of each
         (design "Test oracle"), with the red and green totals and the grep output of task
         1.1; the guard mutants table (design "Guard mutants"); the edits to the unarchived
         #864 and #869 spec deltas (design D6) and the legacy-directory limit (design
         "Non-Goals" and "Risks / Trade-offs"), for a human to weigh. No `Co-Authored-By`
         trailer. Do not merge.
      7. Confirm the link: `gh pr view <number> --repo fasrc/archi --json closingIssuesReferences
         -q '.closingIssuesReferences[].number'` prints `880`. If it does not, fix the body
         with `gh pr edit` and check again.

## Measured (Loop 1, 2026-12-21, `origin/dev` `858fb007`)

SHA-256 sums of the patches:

```
b0b8a24797a598f4e18cfe8c6c3532e832f6f79a5921497d181e1423de2a796a  A-tests-and-name-rule.diff
f89ebf7dbdc7491df207c886a9cea6720e41605bb47c6f6617403eb06acb7ecb  B-wire-the-rule.diff
```

On a fresh `git worktree add --detach <dir> origin/dev`: `git apply --check -p1` passed for A,
then for B on top. After A the new file gave `25 failed, 22 passed` (all `AssertionError`);
after B `47 passed`. The 7 patched files were byte-equal to the stage that the 13 guard
mutants ran on (12 killed; M13 is the dead strip, caught by the grep). `black --check` and
`isort --check-only` were clean on the 4 Python files. The 29 related test files gave
`821 passed, 1 skipped` (the 28 old files on `origin/dev`: `775 passed, 1 skipped`), and
diff-cover on them was 100 % (15 lines) for `src/cli/cli_main.py` and
`src/cli/utils/deployment_name.py`.
