# Tasks — fix-issue-913-mask-escaped-spellings

## 0. Read first (no checkbox)

- **Design of record:** `design.md` (D1-D6) and `specs/cli-secret-masking/spec.md` in this
  folder. Issue #913 is the source. Do not reopen the decisions. Do NOT use `json.dumps` or
  `repr` to make the spellings (design D1), do NOT add a regular expression, do NOT change
  `secret_values_to_mask`, `deployment_secret_values`, `command_runner.py` or
  `deployment_manager.py` (design D2, D5), and do not comment on an issue or on another PR.
- **The patches are the change.** `patches/A-tests.diff` and
  `patches/B-escaped-spellings.diff` are the exact diffs that Loop 1 built and ran in a scratch
  worktree of `origin/dev` `91ea50cd`, and that three refuters checked. Apply them with
  `git apply -p1` from the repository root, A first, then B. Do not retype them, do not edit
  them, and do not run `black` or `isort` on any other file (the patched files are already
  clean). Check their SHA-256 sums against "Measured" in `design.md` before you apply them.
- **Scope.** The patches touch only these 3 files: `src/cli/utils/redaction.py`,
  `docs/docs/cli_reference.md` and `tests/unit/test_redaction_escaped_spellings.py` (new).
  Besides those, edit only this `tasks.md`. Do NOT edit another test file (design D3: the
  existing test files must pass with no change), `deploy/`, `config/`, `.github/`, any
  requirements file, another change folder, or `proposal.md`, `design.md` or `spec.md` of
  this change (except under a "## Loop 2 measurement" heading at the end of `design.md`, see
  below).
- **No Docker in the loop.** The row-3 test uses a stub `docker` script on `PATH`, so it
  runs in the `archi-loop` image. Do not run a real `docker` or `docker compose` command.
- **Loop image gap (#776).** The `archi-loop` image can lack `slack_sdk`. The patched tests do
  not need it, but the full gate can. At the start of each turn, run
  `python -c "import slack_sdk"`. If it fails, run `pip install slack_sdk==3.45.0` before any
  test or commit. Do not edit a requirements file.
- **Run a test file:** `python -m pytest -q -o addopts="" <file> ...` from the repository root.
  The last line is the total. Compare it with the total that the task gives.
- **If a total, an error or a `git apply` differs** from what a task says (except where the
  task says that only a failure or an error counts), STOP: do not commit, put the tree back
  (`git checkout -- src docs` and `rm -f tests/unit/test_redaction_escaped_spellings.py`),
  write what you saw (the command and its last lines) under a "## Loop 2 measurement" heading
  at the end of `design.md`, write the question in `docs/questions.md`, and exit.
- **The gate runs ONCE per task, in the hook.** Do NOT run `bash scripts/gate.sh` before you
  commit: the pre-commit hook runs the full gate (about 4-5 min). Run `git commit -F <file>`
  in the foreground with the Bash tool timeout at 600000 ms, and wait for its exit status.
  Never end a turn while it runs. Never start a second `git commit` or gate while one runs.
  If the tool moves the commit to the background, block on its output until it ends; do not
  end the turn. Never use `--no-verify`. If the hook fails, read the failure, fix only what
  it names, and commit again.
- **After each commit,** `git status --porcelain` must print nothing.
- **Commit messages:** short, lowercase, no `Co-Authored-By` trailer, no AI attribution. Write
  the message to a file under `/tmp` (outside the repository) and use `git commit -F <file>`.
- **One checkbox = one commit, suite green.** Tick each box in the same commit as its work.

## 1. Mask the escaped spellings of each secret value

- [x] 1.1 Red then green for the escaped spellings, in ONE commit (design D1-D4). Check the
      SHA-256 sums of both patches against "Measured" in `design.md`. Call them `<A>` =
      `openspec/changes/fix-issue-913-mask-escaped-spellings/patches/A-tests.diff` and `<B>` =
      `openspec/changes/fix-issue-913-mask-escaped-spellings/patches/B-escaped-spellings.diff`.
      Call `<NEW>` the file `tests/unit/test_redaction_escaped_spellings.py`, and `<WIDE>` the
      output of
      `grep -l "mask_secret_values\|secret_values\|redaction\|CommandRunner\|command_runner\|DeploymentManager\|deployment_manager\|REDACTED\|cli_reference" tests/unit/*.py`
      (26 files before patch A, 27 after it, because `<NEW>` matches).
      1. Run `<WIDE>` before any patch. On the host it gave `845 passed, 7 skipped`. Only a
         failure or an error counts here: it must show no `failed` and no `error`. A
         different passed or skipped count in the loop image is not a reason to stop; write
         the total in the commit body.
      2. `git apply --check -p1 <A>`, then `git apply -p1 <A>` (the new file only: 11 tests,
         19 cases). Run `<NEW>` with `-rf`: `15 failed, 4 passed`. Each of the 15 failures is
         an `AssertionError` (a text that still holds the value). The 4 that pass are
         `test_each_spelling_of_the_value_is_masked[literal]`,
         `test_the_spellings_of_the_issue_are_distinct`,
         `test_a_short_value_is_not_masked_in_any_spelling` and
         `test_a_value_with_no_backslash_and_no_quote_masks_only_its_literal_text`. If a
         failure is of another kind (an import, collection or setup error, or a `docker` that
         is not found), STOP (see section 0).
      3. `git apply --check -p1 <B>`, then `git apply -p1 <B>` (`escaped_spellings` and the
         spelling loop in `mask_secret_values`, the 2 docstrings, and the 2 docs sentences).
         Run `<NEW>`: `19 passed`. Run
         `tests/unit/test_cli_redaction.py tests/unit/test_command_runner_redaction.py tests/unit/test_command_runner_timeout.py`
         plus `<NEW>`: `58 passed` (18 + 12 + 9 + 19). Run `<WIDE>` (27 files). On the host it
         gave `864 passed, 7 skipped`. Only a failure or an error counts here: it must show no
         `failed` and no `error`; write the total in the commit body.
      4. Run these commands and put their output in the commit body:
         - `grep -n "^def escaped_spellings\|for spelling in escaped_spellings(value):" src/cli/utils/redaction.py`:
           exactly 2 lines (`72:` and `114:`).
         - `grep -c "issue #913" docs/docs/cli_reference.md`: `1`.
         - `grep -c "a key that compose refuses when its quoted value holds an escape" docs/docs/cli_reference.md`: `1`.
         - `grep -c "a key that compose refuses when the value holds" docs/docs/cli_reference.md`: `0`.
         - `git status --porcelain`, before you tick the box: exactly these 3 lines,
           ` M docs/docs/cli_reference.md`, ` M src/cli/utils/redaction.py` and
           `?? tests/unit/test_redaction_escaped_spellings.py`.
         - If `command -v openspec` finds the CLI:
           `openspec validate fix-issue-913-mask-escaped-spellings --strict`: `is valid`.

      Tick this box, `git add src/cli/utils/redaction.py docs/docs/cli_reference.md
      tests/unit/test_redaction_escaped_spellings.py` and this `tasks.md`, and commit through
      the hook. Put the red and green totals and the grep output in the commit body. Message
      first line: `fix(cli): mask the escaped spellings of each secret value (#913)`.

## 2. Verify, push, and open the PR

- [x] 2.1 Publish. Do not run the gate on its own; the hook commit below runs it.
      1. If `command -v openspec` finds the CLI, run
         `openspec validate fix-issue-913-mask-escaped-spellings --strict` and confirm that it
         passes; if not, skip it (Loop 1 validated the change on the host).
      2. Run `git diff origin/dev...HEAD --stat` (three dots: against the merge base, so a PR
         that merged into `dev` since the branch was made does not show). It must list only
         the 3 files of task 1.1 and the files of this change folder. Remove any other file
         from the branch (for example a `docs/pr-body-*.md` file or a new entry in
         `docs/questions.md`).
      3. Tick this box, commit the tick through the hook (message
         `chore(#913): tick the publish task`), and confirm that `git status --porcelain`
         prints nothing.
      4. Push: `git push -u origin fix/issue-913-mask-escaped-spellings`.
      5. Write the PR body to `/tmp/pr-body-913.md` (outside the repository; never under
         `docs/`). Title:
         `fix(cli): mask the escaped spellings of each secret value (#913)`.
         If `gh pr list --repo fasrc/archi --head fix/issue-913-mask-escaped-spellings --state open`
         shows a PR (the harness can open one with a placeholder body), run
         `gh pr edit <number> --repo fasrc/archi --title "<title>" --body-file /tmp/pr-body-913.md`.
         Else run `gh pr create --repo fasrc/archi --base dev --head
         fix/issue-913-mask-escaped-spellings --title "<title>" --body-file /tmp/pr-body-913.md`.
      6. The body must hold, in this order: `Closes #913` on line 1, on a line of its own; what
         changed (proposal "What Changes"); the acceptance criteria of #913 with the proof of
         each (design "Test oracle"), with the red and green totals and the grep output of
         task 1.1; the measured spellings (design D1: the Docker 29.9.2 and bash texts); the
         guard mutants table (design "Guard mutants"); the refuter pass (design "Refuter
         pass": what three refuters found and what changed); the refused-key table of design
         D4, with the note that #896 stays open (rows 8 and 9 are masked, its Plan step 4 is
         still needed); the overlap with open PR #914 and the merge order (design D5:
         merge #914 first; after both merge, `_masked_arguments` can also search
         `escaped_spellings`); for a human to weigh: the items of design "Risks /
         Trade-offs" and the issue's out-of-scope items (design "Non-Goals"). Write a closing
         keyword (close, closes, fix, fixes, resolve, resolves) only before #913, never before
         another issue number. No `Co-Authored-By` trailer. Do not merge.
      7. Confirm the link: `gh pr view <number> --repo fasrc/archi --json closingIssuesReferences
         -q '.closingIssuesReferences[].number'` prints `913` and nothing else. If it does not,
         fix the body with `gh pr edit` and check again.

## 3. Close the post-PR verification findings (ultracode wrap-up, 2026-12-27)

- [x] 3.1 Close the post-PR findings Q1 and Q2 (design "Post-PR review") in ONE commit, then push.
      Call `<C>` =
      `openspec/changes/fix-issue-913-mask-escaped-spellings/patches/C-post-pr-findings.diff`.
      Check its SHA-256 sum against design "Post-PR review". `<NEW>` and `<WIDE>` are the
      names of task 1.1.
      1. `git apply --check -p1 <C>`, then `git apply -p1 <C>`. The patch adds 1 test function
         (4 cases) to `<NEW>`, `test_each_repeated_escaped_character_is_escaped` (Q1), and
         changes 1 comment line into 2 lines in `test_the_spellings_of_the_issue_are_distinct`
         (Q2). It changes no code. The code is already correct, so the new cases pass at once;
         they kill the mutants MA, MB1, MB2 and MH of design "Post-PR review". Check
         `sha256sum tests/unit/test_redaction_escaped_spellings.py` against design "Post-PR
         review".
      2. Run `<NEW>`: `23 passed`. Run
         `tests/unit/test_cli_redaction.py tests/unit/test_command_runner_redaction.py tests/unit/test_command_runner_timeout.py`
         plus `<NEW>`: `62 passed`. Run `<WIDE>` (27 files): `868 passed, 7 skipped` on the
         host. Only a failure or an error counts for `<WIDE>`: it must show no `failed` and no
         `error`; write the total in the commit body.
      3. `grep -c "^def test_" tests/unit/test_redaction_escaped_spellings.py`: `12`.
      4. Tick this box, `git add tests/unit/test_redaction_escaped_spellings.py` and this
         `tasks.md`, and commit through the hook. Message first line:
         `test(cli): pin each repeated escaped character of a secret value (#913)`.
         Put the totals of step 2 in the commit body.
      5. `git status --porcelain` must print nothing. Then push:
         `git push origin fix/issue-913-mask-escaped-spellings`. Do NOT edit the PR body or
         title; the wrap-up updates them.

## 4. Close the nightly review finding (review run, 2026-12-27)

- [x] 4.1 Close the Codex P1 finding (design "Nightly review"): merge `origin/dev` `15cf5e65`
      (PR #914) into the PR head, then pin the first example of D5. Done by the review run,
      red then green: `test_a_value_across_two_arguments_stays_masked_next_to_an_escaped_spelling`
      gave `1 failed, 23 passed` on `faee480f` and `24 passed` on the merge commit `77dc5b1e`;
      the masking test files of both PRs give `91 passed`.
