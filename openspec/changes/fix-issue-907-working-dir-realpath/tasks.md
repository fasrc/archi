# Tasks — fix-issue-907-working-dir-realpath

## 0. Read first (no checkbox)

- **Design of record:** `design.md` (D1-D7) and `specs/cli-deployment-names/spec.md` in this
  folder. Issue #907 is the source. Do not reopen the decisions. Do NOT add a time limit to the
  lookup (that is #905, open PR #908, design D6), do NOT compare by inode (`os.path.samefile`),
  do NOT make the lookup refuse when it fails (design "Non-Goals"), and do not comment on the
  issue.
- **The patches are the change.** `patches/A-tests.diff` and
  `patches/B-working-dir-realpath.diff` are the exact diffs that Loop 1 built and ran in a
  scratch worktree of `origin/dev` `909f19ae`. Apply them with `git apply -p1` from the
  repository root, A first, then B. Do not retype them, do not edit them, and do not run
  `black` or `isort` on any other file (the patched files are already clean). Check their
  SHA-256 sums against "Measured" in `design.md` before you apply them.
- **Scope.** The patches touch only these 4 files: `src/cli/managers/deployment_manager.py`,
  `docs/docs/cli_reference.md`, `tests/unit/test_deployment_manager_foreign_project.py` and
  `tests/unit/test_force_teardown_foreign_refusal.py`. Besides those, edit only this
  `tasks.md`. Do NOT edit another test file (design D5: the other 4 files of the issue's Plan
  step 3 pass unchanged), `deploy/`, `config/`, `.github/`, any requirements file, another
  change folder (the #902 change folder too, design D7), or `proposal.md`, `design.md` or
  `spec.md` of this change (except under a "## Loop 2 measurement" heading at the end of
  `design.md`, see below).
- **Do NOT run the host probe of the issue in the loop.** The `archi-loop` image has no
  `docker` and no `podman`, so the lookup fails at once with `FileNotFoundError` and gives `[]`
  before and after the change: it proves nothing there. Loop 1 ran the probe on the host with
  Docker and with podman (design "Measured") and removed the probe containers. The unit tests
  are the proof in the loop.
- **Loop image gap (#776).** The `archi-loop` image can lack `slack_sdk`. The patched tests do
  not need it, but the full gate can. At the start of each turn, run
  `python -c "import slack_sdk"`. If it fails, run `pip install slack_sdk==3.45.0` before any
  test or commit. Do not edit a requirements file.
- **Run a test file:** `python -m pytest -q -o addopts="" <file> ...` from the repository root.
  The last line is the total. Compare it with the total that the task gives.
- **If a total, an error or a `git apply` differs** from what a task says, STOP: do not commit,
  put the tree back (`git checkout -- src tests docs`), write what you saw (the command and its
  last lines) under a "## Loop 2 measurement" heading at the end of `design.md`, write the
  question in `docs/questions.md`, and exit.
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

## 1. Find a foreign container by the real path of its working directory

- [x] 1.1 Red then green for the real-path lookup, in ONE commit (design D1-D5). Check the
      SHA-256 sums of both patches against "Measured" in `design.md`. Call them `<A>` =
      `openspec/changes/fix-issue-907-working-dir-realpath/patches/A-tests.diff` and `<B>` =
      `openspec/changes/fix-issue-907-working-dir-realpath/patches/B-working-dir-realpath.diff`.
      Call `<FILES>` these 6 files (the issue's Plan step 3):
      `tests/unit/test_deployment_manager_foreign_project.py tests/unit/test_deployment_manager_compose_project.py tests/unit/test_deployment_manager_remove_images.py tests/unit/test_cli_delete_secret_masking.py tests/unit/test_cli_secret_masking.py tests/unit/test_force_teardown_foreign_refusal.py`.
      1. Run `<FILES>` before any patch: `115 passed`.
      2. `git apply --check -p1 <A>`, then `git apply -p1 <A>` (the engine fake `ps_output`, 11
         new tests, 2 changed tests, 3 removed tests, and the one-lookup helpers in the
         foreign-project file; `_flaky_engine` in the teardown file, design D5). Run `<FILES>`
         with `-rf`: `70 failed, 72 passed`. The 70 failures are 58 `AssertionError` (the
         command text changed), 10 `AttributeError: module
         'src.cli.managers.deployment_manager' has no attribute 'parse_container_line'`
         (`test_a_lookup_line_splits_into_name_project_and_directory`, 10 cases) and 2
         `Failed: DID NOT RAISE ForeignProjectError`
         (`test_delete_refuses_a_container_made_through_another_spelling[docker]` and
         `[podman]`). If a failure is of another kind (an import, collection or setup error),
         STOP (see section 0).
         The 4 guard tests of design D5 (a project with a space, a line separator, an odd
         label, a path that is not UTF-8) pass at this step: the #902 code did not have those
         defects.
      3. `git apply --check -p1 <B>`, then `git apply -p1 <B>` (`CONTAINER_LOOKUP_FORMAT`,
         `container_lookup_command(tool)`, `parse_container_line`, `label_text`,
         `is_same_directory`, the one lookup in `foreign_project_containers`, the message
         sentence, and the docs note). Run `<FILES>`: `142 passed`. If the only difference is
         that `test_a_path_that_is_not_utf8_is_found_as_the_engine_stores_it` is skipped (`141
         passed, 1 skipped`; a file system that refuses a name that is not UTF-8), go on and
         write it in the commit body. Run every test file that names the touched code
         (`python -m pytest -q -o addopts="" $(grep -l "cli_main\|deployment_name\|DeploymentManager\|deployment_manager\|handle_existing_deployment\|CommandRunner\|command_runner" tests/unit/*.py)`,
         34 files): `946 passed, 1 skipped` on the host. It must show `0 failed`; if only the
         skipped count differs in the loop image, go on and write the total in the commit body.
      4. Run these commands and put their output in the commit body:
         - `grep -n "def parse_container_line\|def label_text\|def is_same_directory" src/cli/managers/deployment_manager.py`:
           exactly 3 lines (`58:`, `76:` and `85:`).
         - `grep -n "real_path = os.path.realpath(deployment_dir)" src/cli/managers/deployment_manager.py`:
           exactly 1 line (`222:`, inside `foreign_project_containers`).
         - `grep -n 'for line in stdout.split("\\n"):' src/cli/managers/deployment_manager.py`:
           exactly 1 line (`226:`).
         - `grep -rn "lookup_directories\|CONTAINER_PROJECT_FORMAT" src tests`: no output.
         - `grep -c "working_dir=<directory>" docs/docs/cli_reference.md`: `0`.
         - `grep -c "same real path as the deployment directory" docs/docs/cli_reference.md`: `1`.
         - If `command -v openspec` finds the CLI:
           `openspec validate fix-issue-907-working-dir-realpath --strict`: `is valid`.

      Tick this box, `git add src/cli/managers/deployment_manager.py
      docs/docs/cli_reference.md tests/unit/test_deployment_manager_foreign_project.py
      tests/unit/test_force_teardown_foreign_refusal.py` and this `tasks.md`, and commit
      through the hook. Put the red and green totals and the grep output in the commit body.
      Message first line:
      `fix(cli): find foreign containers by the real path of their directory (#907)`.

## 2. Verify, push, and open the PR

- [x] 2.1 Publish. Do not run the gate on its own; the hook commit below runs it.
      1. If `command -v openspec` finds the CLI, run
         `openspec validate fix-issue-907-working-dir-realpath --strict` and confirm that it
         passes; if not, skip it (Loop 1 validated the change on the host).
      2. Run `git diff origin/dev --stat`. It must list only the 4 files of task 1.1 and the
         files of this change folder. Remove any other file from the branch (for example a
         `docs/pr-body-*.md` file or a new entry in `docs/questions.md`).
      3. Tick this box, commit the tick through the hook (message
         `chore(#907): tick the publish task`), and confirm that `git status --porcelain`
         prints nothing.
      4. Push: `git push -u origin fix/issue-907-working-dir-realpath`.
      5. Write the PR body to `/tmp/pr-body-907.md` (outside the repository; never under
         `docs/`). Title:
         `fix(cli): find foreign containers by the real path of their directory (#907)`.
         If `gh pr list --repo fasrc/archi --head fix/issue-907-working-dir-realpath --state open`
         shows a PR (the harness can open one with a placeholder body), run
         `gh pr edit <number> --repo fasrc/archi --title "<title>" --body-file /tmp/pr-body-907.md`.
         Else run `gh pr create --repo fasrc/archi --base dev --head
         fix/issue-907-working-dir-realpath --title "<title>" --body-file /tmp/pr-body-907.md`.
      6. The body must hold, in this order: `Closes #907` on line 1, on a line of its own; what
         changed (proposal "What Changes"); the acceptance criteria of #907 with the proof of
         each (design "Test oracle"), with the red and green totals and the grep output of
         task 1.1; the real-engine probe table of design "Measured" (Docker and podman, before
         and after), with a note that Loop 1 ran it on the host because the loop image has no
         container engine; the guard mutants table (design "Guard mutants"); the refuter pass
         (design "Refuter pass": what three refuters found and what changed); the overlap with
         open PR #908 and how to resolve it (design D6); for a human to weigh: the items of
         design "Risks / Trade-offs" and the issue's out-of-scope items (design "Non-Goals").
         No `Co-Authored-By` trailer. Do not merge.
      7. Confirm the link: `gh pr view <number> --repo fasrc/archi --json closingIssuesReferences
         -q '.closingIssuesReferences[].number'` prints `907`. If it does not, fix the body
         with `gh pr edit` and check again.
