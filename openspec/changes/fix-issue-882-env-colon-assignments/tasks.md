# Tasks — fix-issue-882-env-colon-assignments

## 0. Read first (no checkbox)

- **Design of record:** `design.md` (D1-D6, O1-O2) and `specs/cli-secret-masking/spec.md` in
  this folder. Issue #882 is the source. Do not reopen the decisions. Do NOT fix O1 (a key
  with `#`) or O2 (the forms that #871 left open): they are out of scope and go to a human as
  candidate follow-ups. Do not comment on the issue.
- **The patches are the change.** `patches/A-redaction.diff` (code and tests) and
  `patches/B-docs.diff` (docs) are the exact diffs that Loop 1 built and ran on a detached
  worktree of `origin/dev` `858fb007`. Apply each one with `git apply -p1` from the repository
  root. Do not retype them, do not edit them, and do not run `black` or `isort` on any other
  file (the patched files are already clean). Check their SHA-256 sums against "Measured" at
  the end of this file before you apply them.
- **Scope.** The patches touch only `src/cli/utils/redaction.py`,
  `tests/unit/test_redaction_compose_fragments.py` (17 new items at the end of the file), and
  `docs/docs/cli_reference.md`. Besides those, edit only this `tasks.md`. Do NOT edit another
  test file, `src/cli/cli_main.py`, `src/cli/managers/`, `deploy/`, `config/`, `.github/`, any
  requirements file, or `proposal.md`, `design.md` or `spec.md` (except under a
  "## Measurement" heading at the end of `design.md`, see below).
- **Loop image gap (#776).** The `archi-loop` image can lack `slack_sdk`. The test file does
  not need it, but the full gate can. At the start of each turn, run
  `python -c "import slack_sdk"`. If it fails, run `pip install slack_sdk==3.45.0` before any
  test or commit. Do not edit a requirements file.
- **Run a test file:** `python -m pytest -q -o addopts="" <file> ...` from the repository root.
  The last line is the total. Compare it with the total that the task gives.
- **If a total, an error or a `git apply` differs** from what a task says, STOP: do not commit,
  put the tree back (`git checkout -- src tests docs`), write what you saw (the command and its
  last lines) under a "## Measurement" heading at the end of `design.md`, write the question
  in `docs/questions.md`, and exit.
- **The gate runs ONCE per task, in the hook.** Do NOT run `bash scripts/gate.sh` before you
  commit: the pre-commit hook runs the full gate (about 4-5 min). Run `git commit -F <file>`
  in the foreground with the Bash tool timeout at 600000 ms, and wait for its exit status.
  Never end a turn while it runs. Never start a second `git commit` or gate while one runs.
  If the tool moves the commit to the background, block on its output until it ends; do not
  end the turn. Never use `--no-verify`. If the hook fails, read the failure, fix only what it
  names, and commit again.
- **Stage before any gate.** `git add` the changed files before the commit, so that the
  gate's diff coverage sees them.
- **After each commit,** `git status --porcelain` must print nothing.
- **Commit messages:** short, lowercase, no `Co-Authored-By` trailer, no AI attribution. Write
  the message to a file under `/tmp` (outside the repository) and use `git commit -F <file>`.
- **One checkbox = one commit, suite green.** Tick each box in the same commit as its work.

## 1. The fix

- [x] 1.1 Red then green for the `KEY: value` lines, in ONE commit (design D1-D4, D6). Check
      the SHA-256 sum of the patch against "Measured". The patch is
      `openspec/changes/fix-issue-882-env-colon-assignments/patches/A-redaction.diff`
      (`<p>` below).
      1. `git apply --check -p1 <p>`, then `git apply -p1 --include='tests/*' <p>` (the test
         half only). Run `tests/unit/test_redaction_compose_fragments.py` with `-rf`:
         `15 failed, 13 passed`. The 15 failures are the 11 items of
         `test_a_colon_line_gives_the_value_that_compose_reads`,
         `test_a_colon_line_masks_the_name_that_compose_quotes`,
         `test_a_colon_line_keeps_the_literal_and_interpolated_forms`,
         `test_a_colon_line_that_compose_rejects_is_masked_in_its_error` and
         `test_restart_masks_the_name_from_a_colon_line`, and each one is an
         `AssertionError`. The 13 that pass are the 11 tests of #871 and the 2 items of
         `test_a_colon_that_starts_no_assignment_adds_no_value`: they pin the behavior that
         must not change, so they pass before and after. If a failure is of another kind (an
         import or setup error), STOP (see section 0).
      2. `git apply -p1 --exclude='tests/*' <p>` (the code half). Run the same file:
         `28 passed`. Run the 6 existing masking files and this file:
         `python -m pytest -q -o addopts="" tests/unit/test_cli_redaction.py tests/unit/test_cli_redaction_review.py tests/unit/test_cli_secret_masking.py tests/unit/test_cli_delete_secret_masking.py tests/unit/test_deployment_manager_redaction.py tests/unit/test_command_runner_redaction.py tests/unit/test_redaction_compose_fragments.py`:
         `101 passed`. Run every test file that uses `cli_main`
         (`python -m pytest -q -o addopts="" $(grep -l cli_main tests/unit/*.py)`, 22 files).
         On the host Loop 1 measured `601 passed, 1 skipped`. If your total differs, it is
         still correct when the last line has no `failed` and no `error`, and when the passed
         count is exactly 17 more than the same command gives with the patch removed
         (`git stash`, run, `git stash pop`). Else STOP (see section 0).
      3. Run `grep -n "_colon_assignment_values" src/cli/utils/redaction.py`: exactly 2 lines,
         `110:` and `150:`. Run
         `grep '^def test_' tests/unit/test_redaction_compose_fragments.py | sort | uniq -d | wc -l`:
         `0`. Put both outputs in the commit body.

      Tick this box, `git add src/cli/utils/redaction.py tests/unit/test_redaction_compose_fragments.py`
      and this `tasks.md`, and commit through the hook. Put the red and green totals and the
      grep outputs in the commit body. Message first line:
      `fix(cli): mask the values of KEY: value lines in a deployment .env (#882)`.

- [x] 1.2 The docs note (design D5). Check the SHA-256 sum of
      `openspec/changes/fix-issue-882-env-colon-assignments/patches/B-docs.diff` against
      "Measured", run `git apply --check -p1` on it, then `git apply -p1` on it. It changes
      only `docs/docs/cli_reference.md`: 1 line under "Secret values in output" of
      `archi create`. If `command -v mkdocs` finds it, run
      `mkdocs build --strict -f docs/mkdocs.yml -d /tmp/site-882` and confirm that no line
      starts with `WARNING`; then `rm -rf /tmp/site-882`. If `mkdocs` is not found, skip the
      build (Loop 1 built it on the host with no WARNING line). Tick this box,
      `git add docs/docs/cli_reference.md` and this `tasks.md`, and commit through the hook.
      Message first line: `docs(cli): say that the secret mask reads KEY: value lines (#882)`.

## 2. Verify, push, and open the PR

- [ ] 2.1 Publish. Do not run the gate on its own; the hook commit below runs it.
      1. If `command -v openspec` finds the CLI, run
         `openspec validate fix-issue-882-env-colon-assignments --strict` and confirm that it
         passes; if not, skip it (Loop 1 validated the change on the host).
      2. Run `git diff origin/dev --stat`. It must list only `src/cli/utils/redaction.py`,
         `tests/unit/test_redaction_compose_fragments.py`, `docs/docs/cli_reference.md`, and
         the files of this change folder. Remove any other file from the branch (for example a
         `docs/pr-body-*.md` file or a new entry in `docs/questions.md`).
      3. Tick this box, commit the tick through the hook (message
         `chore(#882): tick the publish task`), and confirm that `git status --porcelain`
         prints nothing.
      4. Push: `git push -u origin fix/issue-882-env-colon-assignments`.
      5. Write the PR body to `/tmp/pr-body-882.md` (outside the repository; never under
         `docs/`). Title:
         `fix(cli): mask the values of KEY: value lines in a deployment .env (#882)`.
         If `gh pr list --repo fasrc/archi --head fix/issue-882-env-colon-assignments --state open`
         shows a PR (the harness can open one with a placeholder body), run
         `gh pr edit <number> --repo fasrc/archi --title "<title>" --body-file /tmp/pr-body-882.md`.
         Else run `gh pr create --repo fasrc/archi --base dev --head
         fix/issue-882-env-colon-assignments --title "<title>" --body-file /tmp/pr-body-882.md`.
      6. The body must hold, in this order: `Closes #882` on a line of its own; what changed
         (proposal "What Changes"); the probe table of design "Probe" (the issue's plan step 2
         asks for what compose prints for each form); the acceptance criteria of #882 with the
         proof of each (design "Test oracle"), with the red and green totals and the grep
         outputs of task 1.1; the guard mutants table (design "Guard mutants"); why the key
         rule is wider than the rule of compose (design D2); the two observations O1 and O2
         (design "Observations"), each marked as a candidate follow-up issue for a human;
         design "Risks / Trade-offs". No `Co-Authored-By` trailer. Do not merge.
      7. Confirm the link: `gh pr view <number> --repo fasrc/archi --json closingIssuesReferences
         -q '.closingIssuesReferences[].number'` prints `882`. If it does not, fix the body
         with `gh pr edit` and check again.

## Measured (Loop 1, 2026-12-21, `origin/dev` `858fb007`)

SHA-256 sums of the patches:

```
88d6f73c1e7d70e63fd1d43da8f77b5bb7f88e575fc4c463ab0b250a39c3f9d5  A-redaction.diff
fa0104e17a3676c4b600c00b5b9f8f5d9127cab9b0c690cf63c24254117688ce  B-docs.diff
```

On a fresh detached worktree of `origin/dev`: `git apply --check -p1` passed for both patches,
in order. The test half of A gave `15 failed, 13 passed` (all `AssertionError`), all of A
gave `28 passed`, and the result with B was byte-equal to the tree that the guard mutants ran
on. The 6 existing masking files and the test file gave `84 passed` before and `101 passed`
after. The 22 `cli_main` test files gave `584 passed, 1 skipped` before and
`601 passed, 1 skipped` after. `black --check` and `isort --check-only` were clean on both
files of A. `diff-cover` against `origin/dev`: `src/cli/utils/redaction.py (100%)`, 8 lines,
0 missing. `mkdocs build --strict` with B: exit 0, no WARNING line.
