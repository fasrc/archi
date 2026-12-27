# Tasks — fix-issue-912-masked-command-span

## 0. Read first (no checkbox)

- **Design of record:** `design.md` (D1-D4) and `specs/cli-secret-masking/spec.md` in this
  folder. Issue #912 is the source. Do not reopen the decisions. Do NOT change
  `mask_secret_values` or any file under `src/` other than `src/cli/utils/command_runner.py`,
  do NOT change `run_simple`, do NOT add the escaped spellings of issue #913, and do not
  comment on the issue.
- **The patches are the change.** `patches/A-tests.diff` and `patches/B-masked-command.diff`
  are the exact diffs that Loop 1 built and ran in a scratch worktree of `origin/dev`
  `91ea50cd`. Apply them with `git apply -p1` from the repository root, A first, then B. Do not
  retype them, do not edit them, and do not run `black` or `isort` on any other file (the
  patched files are already clean). Check their SHA-256 sums against "Measured" in `design.md`
  before you apply them.
- **Scope.** The patches touch only these 2 files: `src/cli/utils/command_runner.py` and
  `tests/unit/test_command_runner_masked_command.py` (new). Besides those, edit only this
  `tasks.md`. Do NOT edit another test file, `docs/`, `deploy/`, `config/`, `.github/`, any
  requirements file, another change folder, or `proposal.md`, `design.md` or `spec.md` of this
  change (except under a "## Loop 2 measurement" heading at the end of `design.md`, see below).
- **Loop image gap (#776).** The `archi-loop` image can lack `slack_sdk`. The new test file
  does not need it, but the full gate can. At the start of each turn, run
  `python -c "import slack_sdk"`. If it fails, run `pip install slack_sdk==3.45.0` before any
  test or commit. Do not edit a requirements file.
- **Run a test file:** `python -m pytest -q -o addopts="" <file> ...` from the repository root.
  The last line is the total. Compare it with the total that the task gives.
- **If a total, an error or a `git apply` differs** from what a task says, STOP: do not commit,
  put the tree back (`git checkout -- src tests` and delete
  `tests/unit/test_command_runner_masked_command.py`), write what you saw (the command and its
  last lines) under a "## Loop 2 measurement" heading at the end of `design.md`, write the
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

## 1. Mask a secret value that spans two arguments in the logged command

- [x] 1.1 Red then green for the masked command, in ONE commit (design D1-D4). Check the
      SHA-256 sums of both patches against "Measured" in `design.md`. Call them `<A>` =
      `openspec/changes/fix-issue-912-masked-command-span/patches/A-tests.diff` and `<B>` =
      `openspec/changes/fix-issue-912-masked-command-span/patches/B-masked-command.diff`.
      Call `<FILES>` these 3 files:
      `tests/unit/test_command_runner_masked_command.py tests/unit/test_command_runner_timeout.py tests/unit/test_command_runner_redaction.py`.
      1. `git apply --check -p1 <A>`, then `git apply -p1 <A>` (the new test file, design D4).
         Run `<FILES>` with `-rf`: `8 failed, 26 passed`. All 8 failures are `AssertionError`
         in `test_command_runner_masked_command.py`: both parameters of
         `test_the_logged_command_masks_a_value_across_two_arguments`,
         `test_the_time_limit_error_masks_a_value_across_two_arguments`,
         `test_each_part_of_a_value_across_arguments_becomes_a_marker`, both parameters of
         `test_a_value_whose_space_is_not_one_space_is_masked`,
         `test_a_quoted_value_and_a_value_across_arguments_are_both_masked`, and
         `test_a_value_that_shell_syntax_changes_fails_closed`. The other 5 tests of the new file
         pass before the change too (design D4). If a failure is of another kind (an import or
         setup error), STOP (see section 0).
      2. `git apply --check -p1 <B>`, then `git apply -p1 <B>` (`_masked_arguments`, the new
         body of `_masked_command`, 2 constants, 2 import edits). Check
         `sha256sum src/cli/utils/command_runner.py` against "Measured" in `design.md`. Run
         `<FILES>`: `34 passed`. Run every test file that names the touched code
         (`python -m pytest -q -o addopts="" $(grep -l "CommandRunner\|command_runner\|DeploymentManager\|deployment_manager\|redaction\|mask_secret_values" tests/unit/*.py)`,
         23 files with the new one): `631 passed` on the host. It must show `0 failed`; if only
         a skipped count differs in the loop image, go on and write the total in the commit
         body.
      3. Run these commands and put their output in the commit body:
         - `grep -n "def _masked_arguments\|def _masked_command\|return REDACTED" src/cli/utils/command_runner.py`:
           exactly 3 lines (`36:`, `74:`, `95:`).
         - `git diff origin/dev --stat -- src/cli/utils/redaction.py`: no output (`mask_secret_values` does
           not change).
         - `grep -c "^def test_" tests/unit/test_command_runner_masked_command.py`: `10`.
         - If `command -v openspec` finds the CLI:
           `openspec validate fix-issue-912-masked-command-span --strict`: `is valid`.

      Tick this box, `git add src/cli/utils/command_runner.py
      tests/unit/test_command_runner_masked_command.py` and this `tasks.md`, and commit through
      the hook. Put the red and green totals and the grep output in the commit body. Message
      first line: `fix(cli): mask a secret value that spans two arguments in the logged command (#912)`.

## 2. Verify, push, and open the PR

- [x] 2.1 Publish. Do not run the gate on its own; the hook commit below runs it.
      1. If `command -v openspec` finds the CLI, run
         `openspec validate fix-issue-912-masked-command-span --strict` and confirm that it
         passes; if not, skip it (Loop 1 validated the change on the host).
      2. Run `git diff origin/dev --stat`. It must list only the 2 files of task 1.1 and the
         files of this change folder. Remove any other file from the branch (for example a
         `docs/pr-body-*.md` file or a new entry in `docs/questions.md`).
      3. Tick this box, commit the tick through the hook (message
         `chore(#912): tick the publish task`), and confirm that `git status --porcelain`
         prints nothing.
      4. Push: `git push -u origin fix/issue-912-masked-command-span`.
      5. Write the PR body to `/tmp/pr-body-912.md` (outside the repository; never under
         `docs/`). Title:
         `fix(cli): mask a secret value that spans two arguments in the logged command (#912)`.
         If `gh pr list --repo fasrc/archi --head fix/issue-912-masked-command-span --state open`
         shows a PR (the harness can open one with a placeholder body), run
         `gh pr edit <number> --repo fasrc/archi --title "<title>" --body-file /tmp/pr-body-912.md`.
         Else run `gh pr create --repo fasrc/archi --base dev --head
         fix/issue-912-masked-command-span --title "<title>" --body-file /tmp/pr-body-912.md`.
      6. The body must hold, in this order: `Closes #912` on line 1, on a line of its own; what
         changed (proposal "What Changes"); the acceptance criteria of #912 with the proof of
         each (design "Test oracle"), with the red and green totals and the grep output of
         task 1.1; the two more leaks that Loop 1 found (design "Measured"); the guard mutants
         table (design "Guard mutants"); for a human to weigh: the items of design "Risks /
         Trade-offs" (D3 hides the whole command in a rare case) and the out-of-scope items
         (design "Non-Goals", issue #913). No `Co-Authored-By` trailer. Do not merge.
      7. Confirm the link: `gh pr view <number> --repo fasrc/archi --json closingIssuesReferences
         -q '.closingIssuesReferences[].number'` prints `912`. If it does not, fix the body
         with `gh pr edit` and check again.

## 3. Close the post-PR verification findings (ultracode wrap-up, 2026-12-27)

- [x] 3.1 Close the post-PR findings P1-P4 (design "Post-PR review") in ONE commit, then push.
      Call `<C>` =
      `openspec/changes/fix-issue-912-masked-command-span/patches/C-post-pr-findings.diff`.
      Check its SHA-256 sum against design "Post-PR review". `<FILES>` is the list of task 1.1.
      1. `git apply --check -p1 <C>`, then `git apply -p1 <C>`. The patch adds 3 test
         functions (5 tests) to `tests/unit/test_command_runner_masked_command.py`:
         `test_a_value_with_a_quote_fails_closed` (P1, 2 parameters),
         `test_a_value_whose_space_is_a_line_break_is_masked` (P2, 2 parameters) and
         `test_overlapping_occurrences_of_a_value_are_all_masked` (P3). It also changes 3 lines
         of the `_masked_command` docstring in `src/cli/utils/command_runner.py` (P4). It
         changes no code statement. The code is already correct, so the new tests pass at
         once; they kill the mutants M10-M12 in design "Post-PR review". Check
         `sha256sum src/cli/utils/command_runner.py tests/unit/test_command_runner_masked_command.py`
         against design "Post-PR review".
      2. Run `<FILES>`: `39 passed`. Run the 23 related files (the command of task 1.1 step
         2): `636 passed` on the host. It must show `0 failed`; if only a skipped count
         differs in the loop image, go on and write the total in the commit body.
      3. `grep -c "^def test_" tests/unit/test_command_runner_masked_command.py`: `13`.
      4. Tick this box, `git add src/cli/utils/command_runner.py
         tests/unit/test_command_runner_masked_command.py` and this `tasks.md`, and commit
         through the hook. Message first line:
         `test(cli): pin the quote, line-break and overlap rules of the masked command (#912)`.
         Put the two totals in the commit body.
      5. `git status --porcelain` must print nothing. Then push:
         `git push origin fix/issue-912-masked-command-span`. Do NOT edit the PR body or
         title; the wrap-up updates them.

## 4. Close the nightly review finding (4AM, 2026-12-27)

- [x] 4.1 Mask a value with a quoted part across arguments (design "Nightly review", the
      [high] finding). Done by the 4AM review run in ONE commit, red then green: the 4
      cases of `test_a_value_with_a_quoted_part_across_arguments_is_masked` and
      `test_the_logged_command_masks_a_value_with_a_quoted_part` gave `5 failed, 18 passed`
      before the fix; the 3 runner test files give `44 passed` after it.
- [x] 4.2 Mask a value with quoted and unquoted whitespace, or with an empty argument
      between its parts (design "Nightly review", round 2). Done by the 4AM review run in
      ONE commit, red then green: the 3 cases of
      `test_a_value_with_quoted_and_unquoted_whitespace_is_masked` and
      `test_the_time_limit_error_masks_a_value_with_quoted_and_unquoted_whitespace` gave
      `4 failed, 23 passed` before the fix; the 3 runner test files give `48 passed` after it.
