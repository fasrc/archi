# Tasks — fix-issue-886-unterminated-quote-mask

## 0. Read first (no checkbox)

- **Design of record:** `design.md` (D1-D6, O1) and `specs/cli-secret-masking/spec.md` in
  this folder. Issue #886 is the source. Do not reopen the decisions. Do NOT fix O1 (a closed
  quote with more text after it): it is out of scope and goes to a human as a candidate
  follow-up. Do not comment on the issue.
- **The patches are the change.** `patches/A-redaction.diff` (code and tests) and
  `patches/B-docs.diff` (docs) are the exact diffs that Loop 1 built and ran on a detached
  worktree of `origin/dev` `802ca38d`. Apply each one with `git apply -p1` from the repository
  root. Do not retype them, do not edit them, and do not run `black` or `isort` on any other
  file (the patched files are already clean). Check their SHA-256 sums against "Measured" at
  the end of this file before you apply them.
- **Scope.** The patches touch only `src/cli/utils/redaction.py`,
  `tests/unit/test_redaction_compose_fragments.py` (14 new items at the end of the file), and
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

- [x] 1.1 Red then green for the unterminated quoted values, in ONE commit (design D1-D4,
      D6). Check the SHA-256 sum of the patch against "Measured". The patch is
      `openspec/changes/fix-issue-886-unterminated-quote-mask/patches/A-redaction.diff`
      (`<p>` below).
      1. `git apply --check -p1 <p>`, then `git apply -p1 --include='tests/*' <p>` (the test
         half only). Run `tests/unit/test_redaction_compose_fragments.py` with `-rf`:
         `11 failed, 33 passed`. The 11 failures are the 9 items of
         `test_an_unterminated_quoted_value_is_masked_in_the_compose_error`,
         `test_an_unterminated_value_with_a_key_that_compose_rejects_is_masked` and
         `test_restart_masks_an_unterminated_quoted_value`, and each one is an
         `AssertionError`. The 33 that pass are the 30 tests that the file holds on
         `origin/dev` and the 3 items of
         `test_a_closed_or_short_quoted_value_gives_the_values_of_today`: they pin the
         behavior that must not change, so they pass before and after. If a failure is of
         another kind (an import or setup error), STOP (see section 0).
      2. `git apply -p1 --exclude='tests/*' <p>` (the code half). Run the same file:
         `44 passed`. Run the 6 existing masking files and this file:
         `python -m pytest -q -o addopts="" tests/unit/test_cli_redaction.py tests/unit/test_cli_redaction_review.py tests/unit/test_cli_secret_masking.py tests/unit/test_cli_delete_secret_masking.py tests/unit/test_deployment_manager_redaction.py tests/unit/test_command_runner_redaction.py tests/unit/test_redaction_compose_fragments.py`:
         `116 passed`. Run every test file that uses `cli_main`
         (`python -m pytest -q -o addopts="" $(grep -l cli_main tests/unit/*.py)`, 23 files).
         On the host Loop 1 measured `664 passed, 1 skipped`. If your total differs, it is
         still correct when the last line has no `failed` and no `error`, and when the passed
         count is exactly 14 more than the same command gives with the patch removed
         (`git stash`, run, `git stash pop`). Else STOP (see section 0).
      3. Run `grep -n "_unterminated_quote_values" src/cli/utils/redaction.py`: exactly 2
         lines, `161:` and `202:`. Run
         `grep '^def test_' tests/unit/test_redaction_compose_fragments.py | sort | uniq -d | wc -l`:
         `0`. Put both outputs in the commit body.

      Tick this box, `git add src/cli/utils/redaction.py tests/unit/test_redaction_compose_fragments.py`
      and this `tasks.md`, and commit through the hook. Put the red and green totals and the
      grep outputs in the commit body. Message first line:
      `fix(cli): mask the first line of an unterminated quoted .env value (#886)`.

- [x] 1.2 The docs note (design D5). Check the SHA-256 sum of
      `openspec/changes/fix-issue-886-unterminated-quote-mask/patches/B-docs.diff` against
      "Measured", run `git apply --check -p1` on it, then `git apply -p1` on it. It changes
      only `docs/docs/cli_reference.md`: 1 line under "Secret values in output" of
      `archi create`. If `command -v mkdocs` finds it, run
      `mkdocs build --strict -f docs/mkdocs.yml -d /tmp/site-886` and confirm that no line
      starts with `WARNING`; then `rm -rf /tmp/site-886`. If `mkdocs` is not found, skip the
      build (Loop 1 built it on the host with no WARNING line). Tick this box,
      `git add docs/docs/cli_reference.md` and this `tasks.md`, and commit through the hook.
      Message first line:
      `docs(cli): say that the secret mask covers an unterminated quoted value (#886)`.

## 2. Verify, push, and open the PR

- [ ] 2.1 Publish. Do not run the gate on its own; the hook commit below runs it.
      1. If `command -v openspec` finds the CLI, run
         `openspec validate fix-issue-886-unterminated-quote-mask --strict` and confirm that it
         passes; if not, skip it (Loop 1 validated the change on the host).
      2. Run `git diff origin/dev --stat`. It must list only `src/cli/utils/redaction.py`,
         `tests/unit/test_redaction_compose_fragments.py`, `docs/docs/cli_reference.md`, and
         the files of this change folder. Remove any other file from the branch (for example a
         `docs/pr-body-*.md` file or a new entry in `docs/questions.md`).
      3. Tick this box, commit the tick through the hook (message
         `chore(#886): tick the publish task`), and confirm that `git status --porcelain`
         prints nothing.
      4. Push: `git push -u origin fix/issue-886-unterminated-quote-mask`.
      5. Write the PR body to `/tmp/pr-body-886.md` (outside the repository; never under
         `docs/`). Title:
         `fix(cli): mask the first line of an unterminated quoted .env value (#886)`.
         If `gh pr list --repo fasrc/archi --head fix/issue-886-unterminated-quote-mask --state open`
         shows a PR (the harness can open one with a placeholder body), run
         `gh pr edit <number> --repo fasrc/archi --title "<title>" --body-file /tmp/pr-body-886.md`.
         Else run `gh pr create --repo fasrc/archi --base dev --head
         fix/issue-886-unterminated-quote-mask --title "<title>" --body-file /tmp/pr-body-886.md`.
      6. The body must hold, in this order: `Closes #886` on a line of its own; what changed
         (proposal "What Changes"); the probe table of design "Probe"; the acceptance criteria
         of #886 with the proof of each (design "Test oracle"), with the red and green totals
         and the grep outputs of task 1.1; the guard mutants table (design "Guard mutants");
         why the statements are read after the colon rewrite (design D2); the observation O1
         (design "Observations"), marked as a candidate follow-up issue for a human; design
         "Risks / Trade-offs". No `Co-Authored-By` trailer. Do not merge.
      7. Confirm the link: `gh pr view <number> --repo fasrc/archi --json closingIssuesReferences
         -q '.closingIssuesReferences[].number'` prints `886`. If it does not, fix the body
         with `gh pr edit` and check again.

## Measured (Loop 1, 2026-12-22, `origin/dev` `802ca38d`)

SHA-256 sums of the patches:

```
e1a4ae19aa6f2e4e459375cf9b4a2132fc5accb28c2abd266fbd6b6bef47b122  A-redaction.diff
1d65c89232e9469412fe6bb0173d8c53a72db3d84f2fce8a727244d42081ef77  B-docs.diff
```

On a fresh detached worktree of `origin/dev`: `git apply --check -p1` passed for both patches,
in order. The test half of A gave `11 failed, 33 passed` (all `AssertionError`), all of A
gave `44 passed`, and the result with B was byte-equal to the tree that the guard mutants ran
on. The 6 existing masking files and the test file gave `102 passed` before and `116 passed`
after. The 23 `cli_main` test files gave `650 passed, 1 skipped` before and
`664 passed, 1 skipped` after. `black --check` and `isort --check-only` were clean on both
files of A. `diff-cover` against `origin/dev`: `src/cli/utils/redaction.py (100%)`, 9 lines,
0 missing. `mkdocs build --strict` with B: exit 0, no WARNING line.
