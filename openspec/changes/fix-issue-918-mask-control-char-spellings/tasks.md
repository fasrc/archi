# Tasks — fix-issue-918-mask-control-char-spellings

## 0. Read first (no checkbox)

- **Design of record:** `design.md` (D1-D7) and `specs/cli-secret-masking/spec.md` in this
  folder. Issue #918 is the source. Do not reopen the decisions. Do NOT use `json.dumps` or
  `repr` in the code to make the forms (design D1), do NOT change `mask_secret_values`,
  `secret_values_to_mask`, `deployment_secret_values`, `command_runner.py` or
  `deployment_manager.py` (design D2, D5), and do not comment on an issue or on another PR.
- **The patches are the change.** `patches/A-tests.diff` and
  `patches/B-control-char-spellings.diff` are the exact diffs that Loop 1 built and ran in a
  scratch worktree of `origin/dev` `2a67c329`, and that three refuters checked. Apply them with
  `git apply -p1` from the repository root, A first, then B. Do not retype them, do not edit
  them, and do not run `black` or `isort` on any other file (the patched files are already
  clean). Check their SHA-256 sums against "Measured" in `design.md` before you apply them.
- **Scope.** The patches touch only these 3 files: `src/cli/utils/redaction.py`,
  `docs/docs/cli_reference.md` and `tests/unit/test_redaction_escaped_spellings.py`. Besides
  those, edit only this `tasks.md`. Do NOT edit another test file (the existing test files
  other than `<NEW>` must pass with no change), `deploy/`, `config/`, `.github/`, any
  requirements file, another change folder, or `proposal.md`, `design.md` or `spec.md` of
  this change (except under a "## Loop 2 measurement" heading at the end of `design.md`, see
  below).
- **No Docker in the loop.** The log-record test uses a stub `docker` script on `PATH`, so it
  runs in the `archi-loop` image. Do not run a real `docker` or `docker compose` command.
- **Loop image gap (#776).** The `archi-loop` image can lack `slack_sdk`. The patched tests do
  not need it, but the full gate can. At the start of each turn, run
  `python -c "import slack_sdk"`. If it fails, run `pip install slack_sdk==3.45.0` before any
  test or commit. Do not edit a requirements file.
- **Run a test file:** `python -m pytest -q -o addopts="" <file> ...` from the repository root.
  The last line is the total. Compare it with the total that the task gives.
- **If a total, an error or a `git apply` differs** from what a task says (except where the
  task says that only a failure or an error counts), STOP: do not commit, put the tree back
  (`git checkout -- src docs tests`), write what you saw (the command and its last lines)
  under a "## Loop 2 measurement" heading at the end of `design.md`, write the question in
  `docs/questions.md`, and exit.
- **The gate runs ONCE per task, in the hook.** Do NOT run the gate script before you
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

## 1. Mask the control-character forms of each secret value

- [x] 1.1 Red then green for the control-character forms, in ONE commit (design D1-D6). Check
      the SHA-256 sums of both patches against "Measured" in `design.md`. Call them `<A>` =
      `openspec/changes/fix-issue-918-mask-control-char-spellings/patches/A-tests.diff` and
      `<B>` =
      `openspec/changes/fix-issue-918-mask-control-char-spellings/patches/B-control-char-spellings.diff`.
      Call `<NEW>` the file `tests/unit/test_redaction_escaped_spellings.py`, `<THREE>` the
      files `tests/unit/test_cli_redaction.py tests/unit/test_command_runner_redaction.py
      tests/unit/test_command_runner_timeout.py`, and `<WIDE>` the output of
      `grep -l "mask_secret_values\|secret_values\|redaction\|CommandRunner\|command_runner\|DeploymentManager\|deployment_manager\|REDACTED\|cli_reference\|escaped_spellings" tests/unit/*.py`
      (28 files before and after the patches).
      1. Run `<WIDE>` before any patch. On the host it gave `897 passed, 7 skipped`. Only a
         failure or an error counts here: it must show no `failed` and no `error`. A
         different passed or skipped count in the loop image is not a reason to stop; write
         the total in the commit body. Run `<NEW>`: `24 passed`. Run `<THREE>`: `39 passed`.
      2. `git apply --check -p1 <A>`, then `git apply -p1 <A>` (`<NEW>` only: 11 new test
         functions, 127 new cases, and the changed multi-line test). Run `<NEW>` with `-rf`:
         `124 failed, 27 passed`. Each of the 124 failures is an `AssertionError` (a text
         that still holds the value, or a tuple without the new forms). The 27 that pass are
         the 23 unchanged cases of #913 and the 4 cases of
         `test_a_value_with_no_control_character_keeps_its_spellings`. If a failure is of
         another kind (an import, collection or setup error, or a `docker` that is not
         found), STOP (see section 0).
      3. `git apply --check -p1 <B>`, then `git apply -p1 <B>` (the 3 tables, the pattern and
         the helper, the 8 lines in `escaped_spellings`, 3 docstrings, and the docs
         sentences). Run `<NEW>`: `151 passed`. Run `<THREE>` plus `<NEW>`: `190 passed`
         (39 + 151). Run `<WIDE>` (28 files). On the host it gave `1024 passed, 7 skipped`.
         Only a failure or an error counts here: it must show no `failed` and no `error`;
         write the total in the commit body.
      4. Run these commands and put their output in the commit body:
         - `grep -n "^def escaped_spellings\|if _CONTROL_CHARACTER.search(value):\|for spelling in escaped_spellings(value):" src/cli/utils/redaction.py`:
           exactly 3 lines (`116:`, `145:` and `173:`).
         - `grep -c "^def test_" tests/unit/test_redaction_escaped_spellings.py`: `24`.
         - `grep -c "issue #918" docs/docs/cli_reference.md`: `1`.
         - `grep -c "A tool that also escapes another character" docs/docs/cli_reference.md`: `0`.
         - `grep -c "A JSON writer that keeps a DEL character" docs/docs/cli_reference.md`: `1`.
         - `grep -c "a key that compose refuses when its quoted value holds an escape" docs/docs/cli_reference.md`: `1`.
         - `git status --porcelain`, before you tick the box: exactly these 3 lines,
           ` M docs/docs/cli_reference.md`, ` M src/cli/utils/redaction.py` and
           ` M tests/unit/test_redaction_escaped_spellings.py`.
         - If `command -v openspec` finds the CLI:
           `openspec validate fix-issue-918-mask-control-char-spellings --strict`: `is valid`.

      Tick this box, `git add src/cli/utils/redaction.py docs/docs/cli_reference.md
      tests/unit/test_redaction_escaped_spellings.py` and this `tasks.md`, and commit through
      the hook. Put the red and green totals and the grep output in the commit body. Message
      first line: `fix(cli): mask the control-character forms of each secret value (#918)`.

## 2. Verify, push, and open the PR

- [x] 2.1 Publish. Do not run the gate on its own; the hook commit below runs it.
      1. If `command -v openspec` finds the CLI, run
         `openspec validate fix-issue-918-mask-control-char-spellings --strict` and confirm
         that it passes; if not, skip it (Loop 1 validated the change on the host).
      2. Run `git diff origin/dev...HEAD --stat` (three dots: against the merge base, so a PR
         that merged into `dev` since the branch was made does not show). It must list only
         the 3 files of task 1.1 and the files of this change folder. Remove any other file
         from the branch (for example a `docs/pr-body-*.md` file or a new entry in
         `docs/questions.md`).
      3. Tick this box, commit the tick through the hook (message
         `chore(#918): tick the publish task`), and confirm that `git status --porcelain`
         prints nothing.
      4. Push: `git push -u origin fix/issue-918-mask-control-char-spellings`.
      5. Write the PR body to `/tmp/pr-body-918.md` (outside the repository; never under
         `docs/`). Title:
         `fix(cli): mask the control-character forms of each secret value (#918)`.
         If `gh pr list --repo fasrc/archi --head fix/issue-918-mask-control-char-spellings --state open`
         shows a PR (the harness can open one with a placeholder body), run
         `gh pr edit <number> --repo fasrc/archi --title "<title>" --body-file /tmp/pr-body-918.md`.
         Else run `gh pr create --repo fasrc/archi --base dev --head
         fix/issue-918-mask-control-char-spellings --title "<title>" --body-file /tmp/pr-body-918.md`.
      6. The body must hold, in this order: `Closes #918` on line 1, on a line of its own; what
         changed (proposal "What Changes"); the acceptance criteria of #918 with the proof of
         each (design "Test oracle"), with the red and green totals and the grep output of
         task 1.1; the forms of each tool (design D1 table) and the Docker measure (32
         codes, 0 differences); the guard mutants table (design "Guard mutants", with N1
         marked equivalent); the refuter pass (design "Refuter pass": what three refuters
         found and what changed); the changed #913 multi-line test and the #896 side effect
         (design D3, with the note that #896 stays open); the overlap with open PR #919 and
         issue #920 (design D5: no merge order is needed; with both, the logged command
         masks the new forms); for a human to weigh: the items of design "Risks /
         Trade-offs" and the issue's out-of-scope items (design "Non-Goals"). Write a
         closing keyword (close, closes, fix, fixes, resolve, resolves) only before #918,
         never before another issue number. No `Co-Authored-By` trailer. Do not merge.
      7. Confirm the link: `gh pr view <number> --repo fasrc/archi --json closingIssuesReferences
         -q '.closingIssuesReferences[].number'` prints `918` and nothing else. If it does not,
         fix the body with `gh pr edit` and check again.

## 3. Post-PR review finding (ultracode, wrap-up 1)

- [x] 3.1 Apply patch C (finding C1, design "Post-PR review"), in ONE commit, then push. C
      changes only 2 docstrings and 1 comment in `src/cli/utils/redaction.py`: no code, no
      test. Call it `<C>` =
      `openspec/changes/fix-issue-918-mask-control-char-spellings/patches/C-docstrings.diff`.
      Findings C2 and C3 are already fixed (PR body and `design.md`); do nothing for them.
      1. `sha256sum <C>` must give
         `197544bd77118961533eba9a219684b00dc84b14330bb697ec70c75a82502ad9`.
      2. `git apply --check -p1 <C>`, then `git apply -p1 <C>`. Then
         `sha256sum src/cli/utils/redaction.py` must give
         `a42daa4ea5fb7e209f88b976a44e3f17344048ece07a445291293d39ea828746`.
      3. Run `<THREE>` plus `<NEW>`: `190 passed` (the same total as before C).
      4. Run these commands and put their output in the commit body:
         - `grep -c "that is not ASCII stays as it is in each form" src/cli/utils/redaction.py`: `1`.
         - `grep -c "is not ASCII as it is, so for a value" src/cli/utils/redaction.py`: `1`.
         - `grep -c "json.dumps writes each ASCII character" src/cli/utils/redaction.py`: `1`.
         - `grep -c "json.dumps writes it\." src/cli/utils/redaction.py`: `0`.
         - `git status --porcelain`, before you tick the box: exactly one line,
           ` M src/cli/utils/redaction.py`.
      5. Tick this box, `git add src/cli/utils/redaction.py` and this `tasks.md`, and commit
         through the hook (section 0: `git commit -F <file>`, in the foreground). Message
         first line: `docs(cli): name the not-ascii limit of the masking forms (#918)`.
      6. `git status --porcelain` must print nothing. Push:
         `git push origin fix/issue-918-mask-control-char-spellings`. Then
         `git rev-parse HEAD` must equal the SHA that
         `git ls-remote origin refs/heads/fix/issue-918-mask-control-char-spellings` prints.
      7. Do NOT edit the PR body (wrap-up 1 already updated it) and do not comment on the PR.

## 4. Post-PR review 2 (4AM review run, 2026-12-28)

- [x] 4.1 Red then green for the docs finding (design "Post-PR review 2"), in ONE commit
      through the hook: `test_the_docs_show_a_control_character_at_an_end_of_a_value`,
      then the CLI reference sentence. Red: `1 failed, 151 passed`. Green: `152 passed`.
- [x] 4.2 Round 2: tie each documented input to its real output in the docs test and cover
      the trailing side, in ONE commit through the hook. Red: `1 failed, 151 passed`. Green:
      `152 passed`. Mutants `lstrip()`, `rstrip()`, a changed docs input and a reversed claim:
      `1 failed` each.
