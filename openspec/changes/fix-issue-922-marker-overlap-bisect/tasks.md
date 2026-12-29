# Tasks — fix-issue-922-marker-overlap-bisect

## 0. Read first (no checkbox)

- **Design of record:** `design.md` (D1-D5) and `specs/cli-secret-masking/spec.md` in this
  folder. Issue #922 is the source. Do not reopen the decisions. Do NOT change the rule or
  any output, do NOT change `src/cli/utils/redaction.py`, do NOT change the signature of
  `_overlaps_a_marker`, do NOT add a timing test to `tests/unit/` (design Non-Goals), and do
  not comment on an issue or on another PR.
- **The patches are the change.** `patches/A-tests.diff` and
  `patches/B-marker-overlap-bisect.diff` are the exact diffs that Loop 1 built and ran in a
  scratch worktree of `origin/dev` `e933315c`. Apply them with `git apply -p1` from the
  repository root, A first, then B. Do not retype them, do not edit them, and do not run
  `black` or `isort` on any other file (the patched files are already clean). Check their
  SHA-256 sums against "Measured" in `design.md` before you apply them.
- **Scope.** The patches touch only these 3 files: `src/cli/utils/command_runner.py`,
  `tests/unit/test_command_runner_masked_command.py` and
  `openspec/changes/fix-issue-917-escaped-spellings-in-arguments/design.md` (one sentence,
  design D4). Besides those, edit only this `tasks.md`. Do NOT edit another test file,
  `deploy/`, `config/`, `.github/`, any requirements file, another file of another change
  folder, or `proposal.md`, `design.md` or `spec.md` of this change (except under a
  "## Loop 2 measurement" heading at the end of `design.md`, see below).
- **No Docker in the loop.** No task runs `docker` or `docker compose`.
- **Loop image gap (#776).** The `archi-loop` image can lack `slack_sdk`. The patched tests do
  not need it, but the full gate can. At the start of each turn, run
  `python -c "import slack_sdk"`. If it fails, run `pip install slack_sdk==3.45.0` before any
  test or commit. Do not edit a requirements file.
- **Run a test file:** `python -m pytest -q -o addopts="" -p no:cacheprovider <file> ...`
  from the repository root. The last line is the total. Compare it with the total that the
  task gives.
- **If a total, an error, a SHA-256 sum or a `git apply` differs** from what a task says
  (except where the task says that only a failure or an error counts), STOP: do not commit,
  put the tree back (`git checkout -- src tests openspec/changes/fix-issue-917-escaped-spellings-in-arguments`),
  write what you saw (the command and its last lines) under a "## Loop 2 measurement"
  heading at the end of `design.md`, write the question in `docs/questions.md`, and exit.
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

## 1. Find the marker to check by a binary search

- [ ] 1.1 Apply patches A and B and commit them, in ONE commit (design D1-D4). Call them
      `<A>` = `openspec/changes/fix-issue-922-marker-overlap-bisect/patches/A-tests.diff`
      and `<B>` =
      `openspec/changes/fix-issue-922-marker-overlap-bisect/patches/B-marker-overlap-bisect.diff`.
      Call `<NINE>` the 9 masking test files:
      `tests/unit/test_command_runner_masked_command.py tests/unit/test_command_runner_kept_characters.py tests/unit/test_command_runner_timeout.py $(ls tests/unit/test_*redaction*.py | tr '\n' ' ')`
      (`ls` lists 6 files).
      1. `sha256sum <A> <B>` must give the 2 sums of "Measured" in `design.md`
         (`a595a5e5...` and `4b99f0d0...`, full values there).
      2. Run `<NINE>` before any patch: `333 passed`.
      3. `git apply --check -p1 <A>`, then `git apply -p1 <A>` (2 new cases with two markers
         in `test_a_marker_overlap_checks_each_occurrence_and_not_a_touch`, 1 comment). Run
         `<NINE>`: `335 passed`. The 2 new cases pass on the old code too, because the
         behavior does not change (design D3); this is expected, not a reason to stop.
      4. `git apply --check -p1 <B>`, then `git apply -p1 <B>` (the binary search in
         `_overlaps_a_marker`, `import bisect`, its docstring, and one sentence in the #917
         design). Run `<NINE>`: `335 passed`.
      5. `sha256sum src/cli/utils/command_runner.py tests/unit/test_command_runner_masked_command.py openspec/changes/fix-issue-917-escaped-spellings-in-arguments/design.md`
         must give the 3 sums of "Measured" in `design.md`.
      6. Run these commands and put their output in the commit body:
         - `grep -n "^import bisect\|index = bisect.bisect_right(rights, start)\|if index < len(markers) and markers\[index\]\[0\] < end:" src/cli/utils/command_runner.py`:
           exactly 3 lines (`1:`, `178:` and `179:`).
         - `grep -c "any(left < end and start < right" src/cli/utils/command_runner.py`: `0`.
         - `grep -c "between-two-markers\|the-end-of-a-marker-before-another" tests/unit/test_command_runner_masked_command.py`: `2`.
         - `grep -c "issue #922" openspec/changes/fix-issue-917-escaped-spellings-in-arguments/design.md`: `1`.
         - `git status --porcelain`, before you tick the box: exactly these 3 lines,
           ` M openspec/changes/fix-issue-917-escaped-spellings-in-arguments/design.md`,
           ` M src/cli/utils/command_runner.py` and
           ` M tests/unit/test_command_runner_masked_command.py`.
         - If `command -v openspec` finds the CLI:
           `openspec validate fix-issue-922-marker-overlap-bisect --strict` and
           `openspec validate fix-issue-917-escaped-spellings-in-arguments --strict`: both
           `is valid`.

      Tick this box, `git add src/cli/utils/command_runner.py
      tests/unit/test_command_runner_masked_command.py
      openspec/changes/fix-issue-917-escaped-spellings-in-arguments/design.md` and this
      `tasks.md`, and commit through the hook. Put the totals and the grep output in the
      commit body. Message first line:
      `perf(cli): find the marker an occurrence overlaps by a binary search (#922)`.

## 2. Verify, push, and open the PR

- [ ] 2.1 Publish. Do not run the gate on its own; the hook commit below runs it.
      1. If `command -v openspec` finds the CLI, run
         `openspec validate fix-issue-922-marker-overlap-bisect --strict` and confirm that it
         passes; if not, skip it (Loop 1 validated the change on the host).
      2. Run `git diff origin/dev...HEAD --stat` (three dots: against the merge base, so a PR
         that merged into `dev` since the branch was made does not show). It must list only
         the 3 files of task 1.1 and the files of this change folder. Remove any other file
         from the branch (for example a `docs/pr-body-*.md` file or a new entry in
         `docs/questions.md`).
      3. Tick this box, commit the tick through the hook (message
         `chore(#922): tick the publish task`), and confirm that `git status --porcelain`
         prints nothing.
      4. Push: `git push -u origin fix/issue-922-marker-overlap-bisect`. Then
         `git rev-parse HEAD` must equal the SHA that
         `git ls-remote origin refs/heads/fix/issue-922-marker-overlap-bisect` prints.
      5. Write the PR body to `/tmp/pr-body-922.md` (outside the repository; never under
         `docs/`). Title:
         `perf(cli): find the marker an occurrence overlaps by a binary search (#922)`.
         If `gh pr list --repo fasrc/archi --head fix/issue-922-marker-overlap-bisect --state open`
         shows a PR (the harness can open one with a placeholder body), run
         `gh pr edit <number> --repo fasrc/archi --title "<title>" --body-file /tmp/pr-body-922.md`.
         Else run `gh pr create --repo fasrc/archi --base dev --head
         fix/issue-922-marker-overlap-bisect --title "<title>" --body-file /tmp/pr-body-922.md`.
      6. The body must hold, in this order: `Closes #922` on line 1, on a line of its own;
         what changed (proposal "What Changes"); the acceptance criteria of #922 with the
         proof of each (design "Test oracle"), with the totals and the grep output of task
         1.1; the benchmark times (`origin/dev` 1.12 s, `f543825e` 0.51 s, patched 0.52 s,
         105,604 characters); the guard mutants table (design "Guard mutants"); the
         differential fuzz (design "Differential fuzz": 0 differences in 300,000 direct calls
         and 70,000 commands); the docstring correction of the issue prototype (design D1);
         for a human to weigh: the items of design "Risks / Trade-offs". Write a closing
         keyword (close, closes, fix, fixes, resolve, resolves) only before #922, never
         before another issue number. No `Co-Authored-By` trailer. Do not merge.
      7. Confirm the link: `gh pr view <number> --repo fasrc/archi --json closingIssuesReferences
         -q '.closingIssuesReferences[].number'` prints `922` and nothing else. If it does not,
         fix the body with `gh pr edit` and check again.
