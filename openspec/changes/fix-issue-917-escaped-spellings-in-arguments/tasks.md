# Tasks — fix-issue-917-escaped-spellings-in-arguments

## 0. Read first (no checkbox)

- **Design of record:** `design.md` (D1-D5) and `specs/cli-secret-masking/spec.md` in this
  folder. Issue #917 is the source. Do not reopen the decisions. Do NOT change
  `src/cli/utils/redaction.py` or `escaped_spellings` (issue constraint), do NOT remove or
  change the #912 fail-closed rule for the value itself (design D3), do NOT call the shlex
  lexer in `_kept_characters` (design D3), and do not comment on an issue or on another PR.
- **The patches are the change.** `patches/A-tests.diff` and
  `patches/B-spellings-in-arguments.diff` are the exact diffs that Loop 1 built and ran in a
  scratch worktree of `origin/dev` `2a67c329`, and that three refuters checked. Apply them
  with `git apply -p1` from the repository root, A first, then B. Do not retype them, do not
  edit them, and do not run `black` or `isort` on any other file (the patched files are
  already clean). Check their SHA-256 sums against "Measured" in `design.md` before you apply
  them.
- **Scope.** The patches touch only these 3 files: `src/cli/utils/command_runner.py`,
  `tests/unit/test_command_runner_masked_command.py` and
  `tests/unit/test_command_runner_kept_characters.py` (new). Besides those, edit only this
  `tasks.md`. Do NOT edit another test file (the existing expected texts must pass with no
  change), `docs/`, `deploy/`, `config/`, `.github/`, any requirements file, another change
  folder, or `proposal.md`, `design.md` or `spec.md` of this change (except under a
  "## Loop 2 measurement" heading at the end of `design.md`, see below).
- **No Docker in the loop.** The tests use `echo` and `sh` only, so they run in the
  `archi-loop` image. Do not run a real `docker` or `docker compose` command.
- **Loop image gap (#776).** The `archi-loop` image can lack `slack_sdk`. The patched tests do
  not need it, but the full gate can. At the start of each turn, run
  `python -c "import slack_sdk"`. If it fails, run `pip install slack_sdk==3.45.0` before any
  test or commit. Do not edit a requirements file.
- **Run a test file:** `python -m pytest -q -o addopts="" <file> ...` from the repository root.
  The last line is the total. Compare it with the total that the task gives.
- **If a total, an error or a `git apply` differs** from what a task says (except where the
  task says that only a failure or an error counts), STOP: do not commit, put the tree back
  (`git checkout -- src tests` and `rm -f tests/unit/test_command_runner_kept_characters.py`),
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

## 1. Mask the escaped spellings of each value in the command arguments

- [x] 1.1 Red then green for the escaped spellings in the arguments, in ONE commit (design
      D1-D4). Check the SHA-256 sums of both patches against "Measured" in `design.md`. Call
      them `<A>` =
      `openspec/changes/fix-issue-917-escaped-spellings-in-arguments/patches/A-tests.diff` and
      `<B>` =
      `openspec/changes/fix-issue-917-escaped-spellings-in-arguments/patches/B-spellings-in-arguments.diff`.
      Call `<MASKED>` the file `tests/unit/test_command_runner_masked_command.py`, `<KEPT>` the
      file `tests/unit/test_command_runner_kept_characters.py`, `<FOUR>` the 4 files
      `tests/unit/test_command_runner_masked_command.py tests/unit/test_command_runner_timeout.py tests/unit/test_command_runner_redaction.py tests/unit/test_redaction_escaped_spellings.py`,
      and `<WIDE>` the output of
      `grep -l "mask_secret_values\|secret_values\|redaction\|CommandRunner\|command_runner\|DeploymentManager\|deployment_manager\|REDACTED\|cli_reference" tests/unit/*.py`
      (28 files before patch B, 29 after it, because `<KEPT>` matches).
      1. Run `<FOUR>` before any patch: `73 passed`. Run `<WIDE>` before any patch. On the host
         it gave `897 passed, 7 skipped`. Only a failure or an error counts for `<WIDE>`: it
         must show no `failed` and no `error`. A different passed or skipped count in the loop
         image is not a reason to stop; write the total in the commit body.
      2. `git apply --check -p1 <A>`, then `git apply -p1 <A>` (`<MASKED>` only: 15 new test
         functions, 19 cases, `import json`, and 2 docstring lines). Run `<MASKED>` with `-rf`:
         `15 failed, 32 passed`. Each of the 15 failures is an `AssertionError` (a text that
         still holds a value, or a text that is not `[REDACTED]`). The 4 new cases that pass are
         `test_a_json_spelling_next_to_a_value_across_arguments_is_masked[a-backslash-and-a-quote]`,
         `test_a_command_with_only_the_one_space_form_of_a_spelling_is_logged_as_written`,
         `test_a_spelling_that_shlex_gives_as_the_value_is_masked_in_place` and
         `test_a_changed_spelling_with_no_masked_argument_is_masked_in_the_raw_text` (design D4).
         If a failure is of another kind (an import, collection or setup error), STOP (see
         section 0).
      3. `git apply --check -p1 <B>`, then `git apply -p1 <B>` (`command_runner.py`: the import,
         `_kept_characters`, `_a_spelling_changes`, the spelling loop of `_masked_arguments`,
         the 2 new rules of `_masked_command`, 2 docstrings; and the new file `<KEPT>`, 6
         cases). Run `<MASKED>` and `<KEPT>`: `53 passed`. Run `<FOUR>` and `<KEPT>`:
         `98 passed`. Run `<WIDE>` (29 files). On the host it gave `922 passed, 7 skipped`. Only a failure or an
         error counts for `<WIDE>`: it must show no `failed` and no `error`; write the total in
         the commit body.
      4. Run these commands and put their output in the commit body:
         - `grep -n "^def _kept_characters\|^def _a_spelling_changes\|        spellings = escaped_spellings(value)\|    if _a_spelling_changes(command_str, redact):\|    requoted = shlex.join(command_list)" src/cli/utils/command_runner.py`:
           exactly 6 lines (`51:`, `80:`, `91:`, `128:`, `186:` and `188:`).
         - `grep -c "^def test_" tests/unit/test_command_runner_masked_command.py`: `33`.
         - `grep -c "^def test_" tests/unit/test_command_runner_kept_characters.py`: `1`.
         - `git status --porcelain`, before you tick the box: exactly these 3 lines,
           ` M src/cli/utils/command_runner.py`,
           ` M tests/unit/test_command_runner_masked_command.py` and
           `?? tests/unit/test_command_runner_kept_characters.py`.
         - If `command -v openspec` finds the CLI:
           `openspec validate fix-issue-917-escaped-spellings-in-arguments --strict`: `is valid`.

      Tick this box, `git add src/cli/utils/command_runner.py
      tests/unit/test_command_runner_masked_command.py
      tests/unit/test_command_runner_kept_characters.py` and this `tasks.md`, and commit through
      the hook. Put the red and green totals and the grep output in the commit body. Message
      first line: `fix(cli): mask the escaped spellings of each secret value in the logged command (#917)`.

## 2. Verify, push, and open the PR

- [x] 2.1 Publish. Do not run the gate on its own; the hook commit below runs it.
      1. If `command -v openspec` finds the CLI, run
         `openspec validate fix-issue-917-escaped-spellings-in-arguments --strict` and confirm
         that it passes; if not, skip it (Loop 1 validated the change on the host).
      2. Run `git diff origin/dev...HEAD --stat` (three dots: against the merge base, so a PR
         that merged into `dev` since the branch was made does not show). It must list only
         the 3 files of task 1.1 and the files of this change folder. Remove any other file
         from the branch (for example a `docs/pr-body-*.md` file or a new entry in
         `docs/questions.md`).
      3. Tick this box, commit the tick through the hook (message
         `chore(#917): tick the publish task`), and confirm that `git status --porcelain`
         prints nothing.
      4. Push: `git push -u origin fix/issue-917-escaped-spellings-in-arguments`.
      5. Write the PR body to `/tmp/pr-body-917.md` (outside the repository; never under
         `docs/`). Title:
         `fix(cli): mask the escaped spellings of each secret value in the logged command (#917)`.
         If `gh pr list --repo fasrc/archi --head fix/issue-917-escaped-spellings-in-arguments --state open`
         shows a PR (the harness can open one with a placeholder body), run
         `gh pr edit <number> --repo fasrc/archi --title "<title>" --body-file /tmp/pr-body-917.md`.
         Else run `gh pr create --repo fasrc/archi --base dev --head
         fix/issue-917-escaped-spellings-in-arguments --title "<title>" --body-file /tmp/pr-body-917.md`.
      6. The body must hold, in this order: `Closes #917` on line 1, on a line of its own; what
         changed (proposal "What Changes"); the acceptance criteria of #917 with the proof of
         each (design "Test oracle"), with the red and green totals and the grep output of
         task 1.1, and the note that 4 new cases pass before the change by design and the 6
         cases of `<KEPT>` never ran red (design D4); the 2 new fail-closed rules and why the
         issue's plan alone was not enough (design D3 and D3a: the 96 and 12 new leaks without
         them, and the random comparisons of "Measured"); the note that the issue's second Plan
         case passes on `origin/dev` as written, and the case that replaced it (design D4); the
         guard mutants table (design "Guard mutants"), with the 2 surviving mutants N7 and N9
         and why;
         the refuter pass (design "Refuter pass": what three refuters found and what changed);
         for a human to weigh: the items of design "Risks / Trade-offs" and the issue's
         out-of-scope items (design "Non-Goals", among them #918). Write a closing keyword
         (close, closes, fix, fixes, resolve, resolves) only before #917, never before another
         issue number. No `Co-Authored-By` trailer. Do not merge.
      7. Confirm the link: `gh pr view <number> --repo fasrc/archi --json closingIssuesReferences
         -q '.closingIssuesReferences[].number'` prints `917` and nothing else. If it does not,
         fix the body with `gh pr edit` and check again.

## 3. Close the post-PR verification findings (ultracode wrap-up, 2026-12-28)

- [x] 3.1 Red then green for the post-PR findings P1-P3 (design "Post-PR review"), in ONE
      commit, then push. Call `<C>` =
      `openspec/changes/fix-issue-917-escaped-spellings-in-arguments/patches/C-post-pr-tests.diff`
      and `<D>` =
      `openspec/changes/fix-issue-917-escaped-spellings-in-arguments/patches/D-post-pr-masked-arguments-text.diff`.
      Check their SHA-256 sums against design "Post-PR review". `<MASKED>`, `<KEPT>`, `<FOUR>`
      and `<WIDE>` are the names of task 1.1. The rules of section 0 apply, with one change: to
      put the tree back, run `git checkout -- src tests` only. Do NOT delete `<KEPT>`: it is
      committed now.
      1. `git apply --check -p1 <C>`, then `git apply -p1 <C>` (`<MASKED>` only: 3 new test
         functions, 5 cases, and the comment of P3). Run `<MASKED>` with `-rf`:
         `4 failed, 48 passed`. Each of the 4 failures is an `AssertionError` (a text that
         holds `23456789`): the 3 cases of
         `test_a_spelling_across_the_quotes_of_a_masked_argument_fails_closed` and
         `test_the_logged_command_masks_a_spelling_across_the_quotes_of_a_masked_word`.
         `test_a_spelling_with_an_apostrophe_and_no_masked_argument_is_logged_as_written`
         passes before `<D>` by design (P2). If a failure is of another kind, STOP (section 0).
      2. `git apply --check -p1 <D>`, then `git apply -p1 <D>` (`src/cli/utils/command_runner.py`
         only: the keyword `every_spelling` of `_masked_arguments`, the second text of D3a, 2
         docstrings). Check `sha256sum src/cli/utils/command_runner.py
         tests/unit/test_command_runner_masked_command.py` against design "Post-PR review".
         Run `<MASKED>` and `<KEPT>`: `58 passed`. Run `<FOUR>` and `<KEPT>`: `103 passed`.
         Run `<WIDE>` (29 files). On the host it gave `927 passed, 7 skipped`. Only a failure
         or an error counts for `<WIDE>`: it must show no `failed` and no `error`; write the
         total in the commit body.
      3. Run these commands and put their output in the commit body:
         - `grep -n "every_spelling\|    requoted = (\|        for text in requoted" src/cli/utils/command_runner.py`:
           exactly 6 lines (`108:`, `124:`, `131:`, `193:`, `196:` and `203:`).
         - `grep -c "^def test_" tests/unit/test_command_runner_masked_command.py`: `36`.
         - `git status --porcelain`, before you tick the box: exactly these 2 lines,
           ` M src/cli/utils/command_runner.py` and
           ` M tests/unit/test_command_runner_masked_command.py`.
      4. Tick this box, `git add src/cli/utils/command_runner.py
         tests/unit/test_command_runner_masked_command.py` and this `tasks.md`, and commit
         through the hook. Message first line:
         `fix(cli): mask a value across the quotes of a masked argument (#917)`. Put the red
         and green totals and the grep output in the commit body.
      5. `git status --porcelain` must print nothing. Then push:
         `git push origin fix/issue-917-escaped-spellings-in-arguments`. Do NOT edit the PR
         body or title; the wrap-up updates them.

## 4. Close issue #920 (4AM review run, 2026-12-28)

- [x] 4.1 Red then green for F1 and T1 of issue #920 (design "Post-PR review 2"), in ONE
      commit through the hook. Red on `16f6c83c`: `2 failed, 193 passed` on the 9 masking
      test files. Green: `195 passed`. Mutants ME, MB, MA, MF and MG each fail at least 1
      test. Add `Closes #920` to the PR body and check `closingIssuesReferences`.

- [x] 4.2 Add the test for the spelling with both quotes escaped (design "Post-PR review 2",
      synchronous Codex pass), in ONE commit through the hook. Against mutant MQ: `2 failed,
      195 passed`. On the code: `197 passed`.
- [x] 4.3 Add the 2 cases with a bracket inside a spelling (design "Post-PR review 2", round
      2), in ONE commit through the hook. Against mutant MP: `2 failed, 197 passed`. On the
      code: `199 passed`.
- [x] 4.4 Fail closed on a bracket only across a marker (design "Post-PR review 2", round 2),
      in ONE commit through the hook. Red: `2 failed` (the in-place cases). Green: `205
      passed`. Random comparisons: 0 new leaks in all three.
