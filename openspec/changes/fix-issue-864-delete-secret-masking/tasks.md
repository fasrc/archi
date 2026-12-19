# Tasks — fix-issue-864-delete-secret-masking

## 0. Read first (no checkbox)

- **Design of record:** `design.md` (D1-D4) and `specs/cli-secret-masking/spec.md` in this
  folder. Issue #864 is the source. Design D3 (`--list` stays as it is, issue #869 tracks its
  bug) and D4 (one docs paragraph) record where this change goes past or around the issue's
  plan. Do not reopen them. Do NOT fix `--list` or `list_deployments`.
- **The patches are the change.** The two files in `patches/` are the exact diffs that Loop 1
  built and ran in scratch copies of `origin/dev` `32b80f91`. Apply them with `git apply -p1`
  from the repository root. Do not retype them, do not edit them, and do not run `black` or
  `isort` on any other file (the patched files are already clean). Check their SHA-256 sums
  against "Measured" at the end of this file before you apply them.
- **Scope.** The patches touch only `src/cli/cli_main.py` (the `delete` command),
  `docs/docs/cli_reference.md`, and 1 new test file
  `tests/unit/test_cli_delete_secret_masking.py`. Besides those, edit only this `tasks.md`.
  Do NOT edit an existing test file, `src/cli/utils/redaction.py`, `CommandRunner`,
  `deployment_manager.py`, `deploy/`, `config/`, `.github/`, any requirements file, or
  `proposal.md`, `design.md` or `spec.md` (except under a "## Measurement" heading at the end
  of `design.md`, see below).
- **Loop image gap (#776).** The `archi-loop` image has no `slack_sdk` (checked again on
  2026-12-19). The new test file does not need it, but the full gate can. At the start of
  each turn, run `python -c "import slack_sdk"`. If it fails, run
  `pip install slack_sdk==3.45.0` before any test or commit. Do not edit a requirements file.
- **Run a test file:** `python -m pytest -q -o addopts="" <file> ...` from the repository root.
  The last line is the total. Compare it with the total that the task gives.
- **If a total, an error or a `git apply` differs** from what a task says, STOP: do not commit,
  put the tree back (`git checkout -- src docs` and delete
  `tests/unit/test_cli_delete_secret_masking.py`), write what you saw (the command and its
  last lines) under a "## Measurement" heading at the end of `design.md`, write the question in
  `docs/questions.md`, and exit.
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

## 1. The delete call site and the docs

- [ ] 1.1 Red then green for `archi delete`, then the docs, in ONE commit (design D1-D4).
      Check the SHA-256 sums of the two patches against "Measured". The patches are in
      `openspec/changes/fix-issue-864-delete-secret-masking/patches/`.
      1. `git apply --check -p1 <dir>/A-delete-call-site.diff`, then
         `git apply -p1 --include='tests/*' <dir>/A-delete-call-site.diff` (the test half
         only). Run `tests/unit/test_cli_delete_secret_masking.py` with `-rf`:
         `3 failed, 2 passed`. The three failures are
         `test_delete_masks_the_deployment_secrets_in_compose_down_output[smoke]`,
         `[ smoke ]`, and `test_delete_masks_an_exception_text_and_its_traceback`, and each is
         an `AssertionError` on `assert 'sk-test-FAKE-0123456789' not in ...`. The two tests
         that pass are `test_delete_without_a_name_reads_no_secret_file[args0]` and
         `[args1]`: they pin `--list` behavior that must stay the same, so they pass before
         and after. If a failure is of another kind (an import or setup error), STOP (see
         section 0).
      2. `git apply -p1 --exclude='tests/*' <dir>/A-delete-call-site.diff` (the code half).
         Run the same file: `5 passed`. Run
         `tests/unit/test_cli_secret_masking.py tests/unit/test_cli_delete_secret_masking.py`:
         `15 passed`. Run every test file that uses `cli_main`
         (`python -m pytest -q -o addopts="" $(grep -l cli_main tests/unit/*.py)`, 20 files):
         `556 passed, 1 skipped`.
      3. Run these three commands and put their output in the commit body:
         - `grep -n "secret_values=" src/cli/cli_main.py`: exactly 4 lines, `375:`, `511:`
           (`use_podman=podman, secret_values=secret_values`, in `delete`), `725:` and
           `1022:`.
         - `grep -n "traceback.print_exc()" src/cli/cli_main.py`: no output (exit 1).
         - `grep -n "DeploymentManager(" src/cli/cli_main.py`: 5 lines, `374:`, `471:`,
           `510:`, `723:` and `1021:`.
      4. `git apply --check -p1` then `git apply -p1` on `<dir>/B-docs.diff` (one paragraph
         under `archi delete` in `docs/docs/cli_reference.md`). If `mkdocs` is installed, run
         `mkdocs build --config-file docs/mkdocs.yml --strict --site-dir /tmp/mkdocs-864` and
         confirm that it prints no WARNING (INFO lines about other pages are old and
         expected); if it is not installed, say so in the commit body.

      Tick this box, `git add src/cli/cli_main.py docs/docs/cli_reference.md
      tests/unit/test_cli_delete_secret_masking.py` and this `tasks.md`, and commit through
      the hook. Put the red and green totals and the grep output in the commit body. Message
      first line: `fix(cli): mask secret values in archi delete output (#864)`.

## 2. Verify, push, and open the PR

- [ ] 2.1 Publish. Do not run the gate on its own; the hook commit below runs it.
      1. If `command -v openspec` finds the CLI, run
         `openspec validate fix-issue-864-delete-secret-masking --strict` and confirm that it
         passes; if not, skip it (Loop 1 validated the change on the host).
      2. Run `git diff origin/dev --stat`. It must list only `src/cli/cli_main.py`,
         `docs/docs/cli_reference.md`, `tests/unit/test_cli_delete_secret_masking.py`, and the
         files of this change folder. Remove any other file from the branch (for example a
         `docs/pr-body-*.md` file or a new entry in `docs/questions.md`).
      3. Tick this box, commit the tick through the hook (message
         `chore(#864): tick the publish task`), and confirm that `git status --porcelain`
         prints nothing.
      4. Push: `git push -u origin fix/issue-864-delete-secret-masking`.
      5. Write the PR body to `/tmp/pr-body-864.md` (outside the repository; never under
         `docs/`). Title: `fix(cli): mask secret values in archi delete output (#864)`.
         If `gh pr list --repo fasrc/archi --head fix/issue-864-delete-secret-masking --state open`
         shows a PR (the harness can open one with a placeholder body), run
         `gh pr edit <number> --repo fasrc/archi --title "<title>" --body-file /tmp/pr-body-864.md`.
         Else run `gh pr create --repo fasrc/archi --base dev --head
         fix/issue-864-delete-secret-masking --title "<title>" --body-file /tmp/pr-body-864.md`.
      6. The body must hold, in this order: `Closes #864` on a line of its own; what changed
         (proposal "What Changes"); the acceptance criteria of #864 with the proof of each
         (design "Test oracle"), with the red and green totals and the grep output of task
         1.1; the guard mutants table (design "Guard mutants"); the `--list` bug that is
         already on `origin/dev` and stays as it is (design D3), tracked in #869; the docs
         paragraph beyond the issue's plan (design D4); design "Risks / Trade-offs"; the
         issue's out-of-scope list (`deploy/scripts/redeploy.sh:31-32`, the `.env` format,
         credential rotation). No `Co-Authored-By` trailer. Do not merge.
      7. Confirm the link: `gh pr view <number> --repo fasrc/archi --json closingIssuesReferences
         -q '.closingIssuesReferences[].number'` prints `864`. If it does not, fix the body
         with `gh pr edit` and check again.

## Measured (Loop 1, 2026-12-19, `origin/dev` `32b80f91`)

SHA-256 sums of the patches:

```
9dc6a17778746e51432f392c4e2cb80d539648892fe2207da05c68067e863638  A-delete-call-site.diff
2e665decb6277a52eb19be14b5effeaea20a2a94c164b311c2acfa4ded7bc0f2  B-docs.diff
```

On a fresh `git archive origin/dev` copy: `git apply --check -p1` passed for both patches,
in order. The test half of A gave `3 failed, 2 passed`, the code half `5 passed`, and the
result was byte-equal to the scratch tree that the guard mutants ran on. In the real
checkout with A applied: the 19 existing `cli_main` test files plus the new file gave
`556 passed, 1 skipped` (the 19 files alone on `origin/dev`: `551 passed, 1 skipped`).
`mkdocs build --strict` with B printed no WARNING.
