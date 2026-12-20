# Tasks — fix-issue-872-rmi-raw-image-ids

## 0. Read first (no checkbox)

- **Design of record:** `design.md` (D1-D5) and `specs/cli-secret-masking/spec.md` in this
  folder. Issue #872 is the source. Do not reopen the decisions. Do NOT change the approach
  to `compose down --rmi all` (design "Non-Goals"), and do not comment on the issue.
- **The patch is the change.** `patches/A-rmi-raw-image-ids.diff` is the exact diff that
  Loop 1 built and ran in scratch copies of `origin/dev` `5ad9afb2`. Apply it with
  `git apply -p1` from the repository root. Do not retype it, do not edit it, and do not run
  `black` or `isort` on any other file (the patched files are already clean). Check its
  SHA-256 sum against "Measured" at the end of this file before you apply it.
- **Scope.** The patch touches only `src/cli/utils/command_runner.py`,
  `src/cli/managers/deployment_manager.py`, and 1 new test file
  `tests/unit/test_deployment_manager_remove_images.py`. Besides those, edit only this
  `tasks.md`. Do NOT edit an existing test file, `src/cli/utils/redaction.py`,
  `src/cli/cli_main.py`, `docs/`, `deploy/`, `config/`, `.github/`, any requirements file, or
  `proposal.md`, `design.md` or `spec.md` (except under a "## Measurement" heading at the end
  of `design.md`, see below).
- **Loop image gap (#776).** The `archi-loop` image can lack `slack_sdk`. The new test file
  does not need it, but the full gate can. At the start of each turn, run
  `python -c "import slack_sdk"`. If it fails, run `pip install slack_sdk==3.45.0` before any
  test or commit. Do not edit a requirements file.
- **Run a test file:** `python -m pytest -q -o addopts="" <file> ...` from the repository root.
  The last line is the total. Compare it with the total that the task gives.
- **If a total, an error or a `git apply` differs** from what a task says, STOP: do not commit,
  put the tree back (`git checkout -- src` and delete
  `tests/unit/test_deployment_manager_remove_images.py`), write what you saw (the command and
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
- **Stage before any gate.** `git add` the new test file before the commit, so that the
  gate's diff coverage sees it.
- **After each commit,** `git status --porcelain` must print nothing.
- **Commit messages:** short, lowercase, no `Co-Authored-By` trailer, no AI attribution. Write
  the message to a file under `/tmp` (outside the repository) and use `git commit -F <file>`.
- **One checkbox = one commit, suite green.** Tick each box in the same commit as its work.

## 1. Raw image IDs for rmi, masked log lines

- [x] 1.1 Red then green for `_remove_images` and both runners, in ONE commit (design D1-D4).
      Check the SHA-256 sum of the patch against "Measured". The patch is
      `openspec/changes/fix-issue-872-rmi-raw-image-ids/patches/A-rmi-raw-image-ids.diff`
      (call it `<patch>` below).
      1. `git apply --check -p1 <patch>`, then `git apply -p1 --include='tests/*' <patch>` (the
         test half only). Run `tests/unit/test_deployment_manager_remove_images.py` with `-rf`:
         `6 failed, 1 passed`. The six failures are
         `test_rmi_gets_the_raw_image_id[docker]` and `[podman]` (each an `AssertionError`
         whose recorded command holds `[REDACTED]`),
         `test_a_failed_rmi_logs_a_masked_warning` (`AssertionError: assert [] == [...]`),
         `test_an_exception_text_is_masked` (`AssertionError`, the raw ID in the warning),
         `test_manager_raw_stdout_keeps_stderr_masked` and
         `test_command_runner_raw_stdout_masks_the_log_and_stderr` (each a `TypeError`:
         unexpected keyword argument `raw_stdout`). The test that passes is
         `test_a_removed_image_logs_only_masked_lines` (a regression guard, design "Measured").
         If a failure is of another kind (an import or setup error), STOP (see section 0).
      2. `git apply -p1 --exclude='tests/*' <patch>` (the code half). Run the same file:
         `7 passed`. Run `tests/unit/test_deployment_manager_remove_images.py
         tests/unit/test_deployment_manager_redaction.py
         tests/unit/test_command_runner_redaction.py`: `32 passed`. Run every test file that
         names the touched code
         (`python -m pytest -q -o addopts="" $(grep -l "deployment_manager\|command_runner\|cli_main\|DeploymentManager\|CommandRunner" tests/unit/*.py)`,
         25 files with the new one): `652 passed, 1 skipped`.
      3. Run these two commands and put their output in the commit body:
         - `grep -rn "cwd=deployment_dir, raw_stdout=True" src`: exactly 1 line,
           `src/cli/managers/deployment_manager.py:274:`.
         - `grep -n "raw_stdout" src/cli/utils/command_runner.py`: exactly 3 lines, `55:`,
           `61:` and `131:`.

      Tick this box, `git add src/cli/utils/command_runner.py
      src/cli/managers/deployment_manager.py tests/unit/test_deployment_manager_remove_images.py`
      and this `tasks.md`, and commit through the hook. Put the red and green totals and the
      grep output in the commit body. Message first line:
      `fix(cli): run rmi on raw image ids, log them masked (#872)`.

## 2. Verify, push, and open the PR

- [ ] 2.1 Publish. Do not run the gate on its own; the hook commit below runs it.
      1. If `command -v openspec` finds the CLI, run
         `openspec validate fix-issue-872-rmi-raw-image-ids --strict` and confirm that it
         passes; if not, skip it (Loop 1 validated the change on the host).
      2. Run `git diff origin/dev --stat`. It must list only `src/cli/utils/command_runner.py`,
         `src/cli/managers/deployment_manager.py`,
         `tests/unit/test_deployment_manager_remove_images.py`, and the files of this change
         folder. Remove any other file from the branch (for example a `docs/pr-body-*.md` file
         or a new entry in `docs/questions.md`).
      3. Tick this box, commit the tick through the hook (message
         `chore(#872): tick the publish task`), and confirm that `git status --porcelain`
         prints nothing.
      4. Push: `git push -u origin fix/issue-872-rmi-raw-image-ids`.
      5. Write the PR body to `/tmp/pr-body-872.md` (outside the repository; never under
         `docs/`). Title: `fix(cli): run rmi on raw image ids, log them masked (#872)`.
         If `gh pr list --repo fasrc/archi --head fix/issue-872-rmi-raw-image-ids --state open`
         shows a PR (the harness can open one with a placeholder body), run
         `gh pr edit <number> --repo fasrc/archi --title "<title>" --body-file /tmp/pr-body-872.md`.
         Else run `gh pr create --repo fasrc/archi --base dev --head
         fix/issue-872-rmi-raw-image-ids --title "<title>" --body-file /tmp/pr-body-872.md`.
      6. The body must hold, in this order: `Closes #872` on a line of its own; what changed
         (proposal "What Changes"); the acceptance criteria of #872 with the proof of each
         (design "Test oracle"), with the red and green totals and the grep output of task
         1.1; the guard mutants table (design "Guard mutants"); the choice not to use
         `compose down --rmi all` (design "Non-Goals"), for a human to weigh; design
         "Risks / Trade-offs". No `Co-Authored-By` trailer. Do not merge.
      7. Confirm the link: `gh pr view <number> --repo fasrc/archi --json closingIssuesReferences
         -q '.closingIssuesReferences[].number'` prints `872`. If it does not, fix the body
         with `gh pr edit` and check again.

## Measured (Loop 1, 2026-12-20, `origin/dev` `5ad9afb2`)

SHA-256 sum of the patch:

```
e588e2b47b23912e870d71724bfbef3b5f3c04da2d17af069a3798cd2666544b  A-rmi-raw-image-ids.diff
```

On a fresh `git archive origin/dev` copy: `git apply --check -p1` passed. The test half gave
`6 failed, 1 passed`, the code half `7 passed`, the three masking test files `32 passed`, and
the three patched files were byte-equal to the scratch tree that the 14 guard mutants ran on
(0 survivors). `black --check` and `isort --check-only` were clean on the three files. In the
real checkout with the patch: the 24 related test files plus the new file gave
`652 passed, 1 skipped` (the 24 files alone on `origin/dev`: `645 passed, 1 skipped`).
