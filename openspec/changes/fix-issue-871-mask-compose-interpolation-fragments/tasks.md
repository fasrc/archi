# Tasks — fix-issue-871-mask-compose-interpolation-fragments

## 0. Read first (no checkbox)

- **Design of record:** `design.md` (D1-D5, O1-O3) and `specs/cli-secret-masking/spec.md` in
  this folder. Issue #871 is the source. Do not reopen the decisions. Do NOT fix O1 (the
  message of `${NAME:?message}`), O2 (`create` and `evaluate` take their values from
  `SecretsManager`) or O3 (compose changes a value that holds `$` at run time): they are out of
  scope and go to a human as candidate follow-ups.
- **The patches are the change.** `patches/A-redaction.diff` (code and tests) and
  `patches/B-docs.diff` (docs) are the exact diffs that Loop 1 built and ran on a detached
  worktree of `origin/dev` `5ad9afb2`. Apply each one with `git apply -p1` from the repository
  root. Do not retype them, do not edit them, and do not run `black` or `isort` on any other
  file (the patched files are already clean). Check their SHA-256 sums against "Measured" at
  the end of this file before you apply them.
- **Scope.** The patches touch only `src/cli/utils/redaction.py`, 1 new test file
  `tests/unit/test_redaction_compose_fragments.py`, and `docs/docs/cli_reference.md`. Besides
  those, edit only this `tasks.md`. Do NOT edit an existing test file (the issue forbids a
  change to `tests/unit/test_cli_secret_masking.py` and
  `tests/unit/test_cli_delete_secret_masking.py`), `src/cli/cli_main.py`,
  `src/cli/managers/`, `deploy/`, `config/`, `.github/`, any requirements file, or
  `proposal.md`, `design.md` or `spec.md` (except under a "## Measurement" heading at the end
  of `design.md`, see below).
- **Loop image gap (#776).** The `archi-loop` image can lack `slack_sdk`. The new test file
  does not need it, but the full gate can. At the start of each turn, run
  `python -c "import slack_sdk"`. If it fails, run `pip install slack_sdk==3.45.0` before any
  test or commit. Do not edit a requirements file.
- **Run a test file:** `python -m pytest -q -o addopts="" <file> ...` from the repository root.
  The last line is the total. Compare it with the total that the task gives.
- **If a total, an error or a `git apply` differs** from what a task says, STOP: do not commit,
  put the tree back (`git checkout -- src docs` and delete
  `tests/unit/test_redaction_compose_fragments.py`), write what you saw (the command and its
  last lines) under a "## Measurement" heading at the end of `design.md`, write the question in
  `docs/questions.md`, and exit.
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

- [x] 1.1 Red then green for the literal form and the names after a `$`, in ONE commit
      (design D1-D4). Check the SHA-256 sum of the patch against "Measured". The patch is
      `openspec/changes/fix-issue-871-mask-compose-interpolation-fragments/patches/A-redaction.diff`
      (`<p>` below).
      1. `git apply --check -p1 <p>`, then `git apply -p1 --include='tests/*' <p>` (the test
         half only). Run `tests/unit/test_redaction_compose_fragments.py` with `-rf`:
         `6 failed, 3 passed`. The 6 failures are
         `test_masked_text_holds_no_form_of_a_dollar_value[compose-warning]`,
         `[invalid-template]`, `test_each_env_value_is_kept_literal_and_interpolated`,
         `test_a_braced_name_of_8_or_more_characters_is_kept`,
         `test_a_key_with_no_value_gives_no_name` and
         `test_restart_masks_the_name_that_compose_quotes`, and each one is an
         `AssertionError`. The 3 that pass are `[interpolated]`,
         `test_a_name_shorter_than_8_characters_is_not_masked` and
         `test_a_value_without_a_dollar_is_kept_once`: they pin the behavior that must not
         change, so they pass before and after. If a failure is of another kind (an import or
         setup error), STOP (see section 0).
      2. `git apply -p1 --exclude='tests/*' <p>` (the code half). Run the same file:
         `9 passed`. Run the 6 existing masking files and the new file:
         `python -m pytest -q -o addopts="" tests/unit/test_cli_redaction.py tests/unit/test_cli_redaction_review.py tests/unit/test_cli_secret_masking.py tests/unit/test_cli_delete_secret_masking.py tests/unit/test_deployment_manager_redaction.py tests/unit/test_command_runner_redaction.py tests/unit/test_redaction_compose_fragments.py`:
         `82 passed`. Run every test file that uses `cli_main`
         (`python -m pytest -q -o addopts="" $(grep -l cli_main tests/unit/*.py)`, 21 files).
         On the host Loop 1 measured `568 passed, 1 skipped`. If your total differs, it is
         still correct when the last line has no `failed` and no `error`, and when the passed
         count is exactly 9 more than the same command gives with the patch removed
         (`git stash -u`, run, `git stash pop`). Else STOP (see section 0).
      3. Run `grep -n "interpolate=False" src/cli/utils/redaction.py`: exactly 1 line, `117:`.
         Put its output in the commit body.

      Tick this box, `git add src/cli/utils/redaction.py tests/unit/test_redaction_compose_fragments.py`
      and this `tasks.md`, and commit through the hook. Put the red and green totals and the
      grep output in the commit body. Message first line:
      `fix(cli): mask the name that compose quotes after a $ in a .env value (#871)`.

- [x] 1.2 The docs note (design D5). Check the SHA-256 sum of
      `openspec/changes/fix-issue-871-mask-compose-interpolation-fragments/patches/B-docs.diff`
      against "Measured", run `git apply --check -p1` on it, then `git apply -p1` on it. It
      changes only `docs/docs/cli_reference.md`: 1 line under "Secret values in output" of
      `archi create`. If `command -v mkdocs` finds it, run
      `mkdocs build --strict -f docs/mkdocs.yml -d /tmp/site-871` and confirm that no line
      starts with `WARNING`; then `rm -rf /tmp/site-871`. If `mkdocs` is not found, skip the
      build (Loop 1 built it on the host with no WARNING line). Tick this box,
      `git add docs/docs/cli_reference.md` and this `tasks.md`, and commit through the hook.
      Message first line: `docs(cli): say which parts after a $ the secret mask covers (#871)`.

## 2. Verify, push, and open the PR

- [ ] 2.1 Publish. Do not run the gate on its own; the hook commit below runs it.
      1. If `command -v openspec` finds the CLI, run
         `openspec validate fix-issue-871-mask-compose-interpolation-fragments --strict` and
         confirm that it passes; if not, skip it (Loop 1 validated the change on the host).
      2. Run `git diff origin/dev --stat`. It must list only `src/cli/utils/redaction.py`,
         `tests/unit/test_redaction_compose_fragments.py`, `docs/docs/cli_reference.md`, and
         the files of this change folder. Remove any other file from the branch (for example a
         `docs/pr-body-*.md` file or a new entry in `docs/questions.md`).
      3. Tick this box, commit the tick through the hook (message
         `chore(#871): tick the publish task`), and confirm that `git status --porcelain`
         prints nothing.
      4. Push: `git push -u origin fix/issue-871-mask-compose-interpolation-fragments`.
      5. Write the PR body to `/tmp/pr-body-871.md` (outside the repository; never under
         `docs/`). Title:
         `fix(cli): mask the name that compose quotes after a $ in a .env value (#871)`.
         If `gh pr list --repo fasrc/archi --head fix/issue-871-mask-compose-interpolation-fragments --state open`
         shows a PR (the harness can open one with a placeholder body), run
         `gh pr edit <number> --repo fasrc/archi --title "<title>" --body-file /tmp/pr-body-871.md`.
         Else run `gh pr create --repo fasrc/archi --base dev --head
         fix/issue-871-mask-compose-interpolation-fragments --title "<title>" --body-file /tmp/pr-body-871.md`.
      6. The body must hold, in this order: `Closes #871` on a line of its own; what changed
         (proposal "What Changes"); the acceptance criteria of #871 with the proof of each
         (design "Test oracle"), with the red and green totals and the grep output of task
         1.1; the guard mutants table (design "Guard mutants"); why the restart test asserts
         on the raised error and not on `[REDACTED]` in `result.output` (design D3); the
         three out-of-scope observations O1, O2 and O3 (design "Observations"), O1 and O2
         each marked as a candidate follow-up issue for a human; design "Risks / Trade-offs".
         No `Co-Authored-By` trailer. Do not merge.
      7. Confirm the link: `gh pr view <number> --repo fasrc/archi --json closingIssuesReferences
         -q '.closingIssuesReferences[].number'` prints `871`. If it does not, fix the body
         with `gh pr edit` and check again.

## Measured (Loop 1, 2026-12-20, `origin/dev` `5ad9afb2`)

SHA-256 sums of the patches:

```
947bcd47c7d45e614017d054ce57e2e3e460ad99988ddf147e84222d79d3605c  A-redaction.diff
3330af3b797c9fcce31a685a75cf31235ffa1efc370381de0e2144d0c3b1b763  B-docs.diff
```

On a fresh detached worktree of `origin/dev`: `git apply --check -p1` passed for both patches,
in order. The test half of A gave `6 failed, 3 passed` (all `AssertionError`), all of A gave
`9 passed`, and the result with B was byte-equal to the tree that the guard mutants ran on.
The 6 existing masking files gave `73 passed` before and after (`82 passed` with the new
file). The 21 `cli_main` test files gave `568 passed, 1 skipped`. `black --check` and
`isort --check-only` were clean on both files of A. `diff-cover` against `origin/dev`:
`src/cli/utils/redaction.py (100%)`, 11 lines, 0 missing. `mkdocs build --strict` with B: no
WARNING line.
