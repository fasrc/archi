# Tasks — fix-issue-905-lookup-time-limit

## 0. Read first (no checkbox)

- **Design of record:** `design.md` (D1-D4) and `specs/cli-deployment-names/spec.md` in this
  folder. Issue #905 is the source. Do not reopen the decisions. Do NOT add a time limit to any
  compose command, do NOT add a fixture that stubs the lookup, do NOT make the lookup refuse
  when the engine does not answer (design "Non-Goals"), and do not comment on the issue.
- **The patches are the change.** `patches/A-tests.diff` and `patches/B-lookup-time-limit.diff`
  are the exact diffs that Loop 1 built and ran in a scratch worktree of `origin/dev`
  `909f19ae`. Apply them with `git apply -p1` from the repository root, A first, then B. Do not
  retype them, do not edit them, and do not run `black` or `isort` on any other file (the
  patched files are already clean). Check their SHA-256 sums against "Measured" in `design.md`
  before you apply them.
- **Scope.** The patches touch only these 8 files: `src/cli/utils/command_runner.py`,
  `src/cli/managers/deployment_manager.py`, `docs/docs/cli_reference.md`,
  `tests/unit/test_command_runner_timeout.py` (new),
  `tests/unit/test_deployment_manager_foreign_project.py`,
  `tests/unit/test_deployment_manager_compose_project.py`,
  `tests/unit/test_deployment_manager_remove_images.py` and
  `tests/unit/test_force_teardown_foreign_refusal.py`. Besides those, edit only this
  `tasks.md`. Do NOT edit another test file, `deploy/`, `config/`, `.github/`, any requirements
  file, another change folder, or `proposal.md`, `design.md` or `spec.md` of this change
  (except under a "## Loop 2 measurement" heading at the end of `design.md`, see below).
- **Do NOT run the repro of the issue in the loop.** The `archi-loop` image has no `docker` and
  no `podman`, so the lookup fails at once with `FileNotFoundError` and the repro prints
  `returned` before and after the change: it proves nothing there. Loop 1 measured it on the
  host (design "Measured": `exit=124` before, `returned` and `exit=0` in 15.2 s after). The
  unit tests are the proof in the loop.
- **Loop image gap (#776).** The `archi-loop` image can lack `slack_sdk`. The new test file
  does not need it, but the full gate can. At the start of each turn, run
  `python -c "import slack_sdk"`. If it fails, run `pip install slack_sdk==3.45.0` before any
  test or commit. Do not edit a requirements file.
- **Run a test file:** `python -m pytest -q -o addopts="" <file> ...` from the repository root.
  The last line is the total. Compare it with the total that the task gives.
- **If a total, an error or a `git apply` differs** from what a task says, STOP: do not commit,
  put the tree back (`git checkout -- src tests docs` and delete
  `tests/unit/test_command_runner_timeout.py`), write what you saw (the command and its last
  lines) under a "## Loop 2 measurement" heading at the end of `design.md`, write the question
  in `docs/questions.md`, and exit.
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

## 1. Give the foreign-container lookup a time limit

- [x] 1.1 Red then green for the time limit, in ONE commit (design D1-D4). Check the SHA-256
      sums of both patches against "Measured" in `design.md`. Call them `<A>` =
      `openspec/changes/fix-issue-905-lookup-time-limit/patches/A-tests.diff` and `<B>` =
      `openspec/changes/fix-issue-905-lookup-time-limit/patches/B-lookup-time-limit.diff`.
      Call `<FILES>` these 7 files:
      `tests/unit/test_command_runner_timeout.py tests/unit/test_deployment_manager_foreign_project.py tests/unit/test_deployment_manager_compose_project.py tests/unit/test_deployment_manager_remove_images.py tests/unit/test_cli_delete_secret_masking.py tests/unit/test_cli_secret_masking.py tests/unit/test_force_teardown_foreign_refusal.py`.
      1. `git apply --check -p1 <A>`, then `git apply -p1 <A>` (the new test file, 3 new tests
         and 1 new parameter in the foreign-project file, and `timeout=None` in 8 fakes,
         design D4). Run `<FILES>` with `-rf`: `6 failed, 119 passed`. The 6 failures are 4
         `TypeError` (`run_streaming() got an unexpected keyword argument 'timeout'`:
         `test_a_command_that_outlives_the_limit_is_stopped_and_raises`,
         `test_the_time_limit_error_masks_the_secret_values`,
         `test_a_process_that_ignores_terminate_is_killed`,
         `test_a_command_that_ends_in_time_returns_its_output`) and 2 `AttributeError` (no
         `LOOKUP_TIMEOUT_SECONDS`: `test_each_lookup_has_a_time_limit_of_15_seconds`,
         `test_delete_gives_the_time_limit_to_the_lookup_only`). If a failure is of another
         kind (an import or setup error), STOP (see section 0).
      2. `git apply --check -p1 <B>`, then `git apply -p1 <B>` (`timeout` in
         `CommandRunner.run_streaming` and `DeploymentManager._run_streaming`, the `_stop`
         helper, `LOOKUP_TIMEOUT_SECONDS = 15` and its use in the lookup, the docs sentence).
         Run `<FILES>`: `125 passed`. Run every test file that names the touched code
         (`python -m pytest -q -o addopts="" $(grep -l "cli_main\|deployment_name\|DeploymentManager\|deployment_manager\|handle_existing_deployment\|CommandRunner\|command_runner" tests/unit/*.py)`,
         35 files with the new one): `929 passed, 1 skipped` on the host. It must show
         `0 failed`; if only the skipped count differs in the loop image, go on and write the
         total in the commit body.
      3. Run these commands and put their output in the commit body:
         - `grep -n "LOOKUP_TIMEOUT_SECONDS = 15" src/cli/managers/deployment_manager.py`:
           exactly 1 line (`25:`).
         - `grep -n "timeout=LOOKUP_TIMEOUT_SECONDS" src/cli/managers/deployment_manager.py`:
           exactly 1 line (`183:`, inside `foreign_project_containers`).
         - `grep -c "def run_streaming" src/cli/utils/command_runner.py`: `1`.
         - `grep -n "timeout: float | None = None" src/cli/utils/command_runner.py`: `66:`.
         - `grep -c "has no time limit" docs/docs/cli_reference.md`: `0`.
         - If `command -v openspec` finds the CLI:
           `openspec validate fix-issue-905-lookup-time-limit --strict`: `is valid`.

      Tick this box, `git add src/cli/utils/command_runner.py
      src/cli/managers/deployment_manager.py docs/docs/cli_reference.md
      tests/unit/test_command_runner_timeout.py
      tests/unit/test_deployment_manager_foreign_project.py
      tests/unit/test_deployment_manager_compose_project.py
      tests/unit/test_deployment_manager_remove_images.py
      tests/unit/test_force_teardown_foreign_refusal.py` and this `tasks.md`, and commit
      through the hook. Put the red and green totals and the grep output in the commit body.
      Message first line:
      `fix(cli): give the foreign-container lookup a 15 s time limit (#905)`.

## 2. Verify, push, and open the PR

- [x] 2.1 Publish. Do not run the gate on its own; the hook commit below runs it.
      1. If `command -v openspec` finds the CLI, run
         `openspec validate fix-issue-905-lookup-time-limit --strict` and confirm that it
         passes; if not, skip it (Loop 1 validated the change on the host).
      2. Run `git diff origin/dev --stat`. It must list only the 8 files of task 1.1 and the
         files of this change folder. Remove any other file from the branch (for example a
         `docs/pr-body-*.md` file or a new entry in `docs/questions.md`).
      3. Tick this box, commit the tick through the hook (message
         `chore(#905): tick the publish task`), and confirm that `git status --porcelain`
         prints nothing.
      4. Push: `git push -u origin fix/issue-905-lookup-time-limit`.
      5. Write the PR body to `/tmp/pr-body-905.md` (outside the repository; never under
         `docs/`). Title:
         `fix(cli): give the foreign-container lookup a 15 s time limit (#905)`.
         If `gh pr list --repo fasrc/archi --head fix/issue-905-lookup-time-limit --state open`
         shows a PR (the harness can open one with a placeholder body), run
         `gh pr edit <number> --repo fasrc/archi --title "<title>" --body-file /tmp/pr-body-905.md`.
         Else run `gh pr create --repo fasrc/archi --base dev --head
         fix/issue-905-lookup-time-limit --title "<title>" --body-file /tmp/pr-body-905.md`.
      6. The body must hold, in this order: `Closes #905` on line 1, on a line of its own; what
         changed (proposal "What Changes"); the acceptance criteria of #905 with the proof of
         each (design "Test oracle"), with the red and green totals and the grep output of
         task 1.1; a note that the repro was measured on the host by Loop 1 (the loop image has
         no container engine, design "Risks / Trade-offs"); the guard mutants table (design
         "Guard mutants"); for a human to weigh: the items of design "Risks / Trade-offs" and
         the issue's out-of-scope items (design "Non-Goals"). No `Co-Authored-By` trailer. Do
         not merge.
      7. Confirm the link: `gh pr view <number> --repo fasrc/archi --json closingIssuesReferences
         -q '.closingIssuesReferences[].number'` prints `905`. If it does not, fix the body
         with `gh pr edit` and check again.

## 3. Nightly review (2026-12-25)

- [x] 3.1 Codex adversarial review, round 1, on `d2b21132`: (a) [high] a child of the stopped
      command that holds the pipes kept Python open after the `TimeoutExpired` (measured: exit
      after 30 s); the reader threads of a timed call are now daemon threads. (b) [medium] the
      lookup WARNING masked the error text but not the directory; both WARNINGs now mask the
      whole message. Red first: `test_a_child_that_holds_the_pipes_does_not_keep_python_open`
      (Python did not exit in 30 s) and `test_a_failed_lookup_masks_a_secret_value_in_the_directory`
      (2 failed, the raw path in the WARNING).
- [x] 3.2 Codex adversarial review, round 2, on `c9d998ea`: [medium] a secret value with an
      apostrophe in the directory showed in the timeout WARNING as `ab'"'"'cd`, because the
      mask ran on the shell-quoted command. `_masked_command` masks each parsed argument and
      quotes the command again (error and DEBUG line). Red first:
      `test_the_time_limit_error_masks_a_value_that_shell_quoting_changes` and
      `test_a_timed_out_lookup_masks_a_secret_value_with_an_apostrophe` (real runner, a stub
      `docker` that does not answer, limit 0.3 s): `2 failed`.
      Then the joined command is masked too, for a value with a space that spans two
      arguments (`test_a_value_across_arguments_is_masked_with_a_quoted_one`, red `1 failed`).

