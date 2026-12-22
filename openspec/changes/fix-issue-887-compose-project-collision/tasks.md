# Tasks — fix-issue-887-compose-project-collision

## 0. Read first (no checkbox)

- **Design of record:** `design.md` (D1-D5) and `specs/cli-deployment-names/spec.md` in this
  folder. Issue #887 is the source. Do not reopen the decisions. Do NOT add a `name:` key to
  `src/cli/templates/base-compose.yaml`, do NOT add `-p` to a compose command, do NOT make the
  name rule stricter than `/` and NUL (design "Non-Goals"), and do not comment on the issue.
- **The patches are the change.** `patches/A-tests-and-collision-helpers.diff` and
  `patches/B-wire-the-rule.diff` are the exact diffs that Loop 1 built and ran in scratch
  worktrees of `origin/dev` `802ca38d`. Apply them with `git apply -p1` from the repository
  root, A first, then B. Do not retype them, do not edit them, and do not run `black` or
  `isort` on any other file (the patched files are already clean). Check their SHA-256 sums
  against "Measured" at the end of this file before you apply them.
- **Scope.** The patches touch only these 6 files: `src/cli/utils/deployment_name.py`,
  `src/cli/cli_main.py`, `tests/unit/test_cli_compose_project_collision.py` (new),
  `tests/unit/test_cli_deployment_name_whitespace.py`, `docs/docs/cli_reference.md` and
  `openspec/changes/fix-issue-880-deployment-name-whitespace/specs/cli-deployment-names/spec.md`.
  Besides those, edit only this `tasks.md`. Do NOT edit another test file, `deploy/`,
  `config/`, `.github/`, any requirements file, or `proposal.md`, `design.md` or `spec.md` of
  this change (except under a "## Measurement" heading at the end of `design.md`, see below).
- **Loop image gap (#776).** The `archi-loop` image can lack `slack_sdk`. The new test file
  does not need it, but the full gate can. At the start of each turn, run
  `python -c "import slack_sdk"`. If it fails, run `pip install slack_sdk==3.45.0` before any
  test or commit. Do not edit a requirements file.
- **Run a test file:** `python -m pytest -q -o addopts="" <file> ...` from the repository root.
  The last line is the total. Compare it with the total that the task gives.
- **If a total, an error or a `git apply` differs** from what a task says, STOP: do not commit,
  put the tree back (`git checkout -- src tests docs openspec/changes/fix-issue-880-deployment-name-whitespace`
  and delete `tests/unit/test_cli_compose_project_collision.py`), write what you saw (the
  command and its last lines) under a "## Measurement" heading at the end of `design.md`,
  write the question in `docs/questions.md`, and exit.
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

## 1. Refuse a name whose compose project is another directory's

- [x] 1.1 Red then green for the compose project rule, in ONE commit (design D1-D5). Check the
      SHA-256 sums of both patches against "Measured". Call them `<A>` =
      `openspec/changes/fix-issue-887-compose-project-collision/patches/A-tests-and-collision-helpers.diff`
      and `<B>` =
      `openspec/changes/fix-issue-887-compose-project-collision/patches/B-wire-the-rule.diff`.
      1. `git apply --check -p1 <A>`, then `git apply -p1 <A>` (the four helpers and
         `PATH_RULE` in `deployment_name.py`, the new test file, and the control half of the
         #880 test (a), design D4). Run `tests/unit/test_cli_compose_project_collision.py` with
         `-rf`: `13 failed, 26 passed`. The 13 failures are: the 6 items of
         `test_validate_refuses_a_path_character` (each `Failed: DID NOT RAISE BadParameter`),
         and, each an `AssertionError`,
         `test_delete_refuses_a_path_alias_of_another_deployment`,
         `test_delete_refuses_a_name_whose_project_is_another_deployments`,
         `test_delete_refuses_a_valid_name_while_a_legacy_directory_shares_its_project`, the 2
         items of `test_create_refuses_a_name_whose_project_is_another_deployments`,
         `test_restart_refuses_a_name_whose_project_is_another_deployments` and
         `test_evaluate_refuses_a_name_whose_project_is_another_deployments`. Run
         `tests/unit/test_cli_deployment_name_whitespace.py`: `48 passed`. If a failure is of
         another kind (an import or setup error), STOP (see section 0).
      2. `git apply --check -p1 <B>`, then `git apply -p1 <B>` (the `/` and NUL rule in the
         callback, the 4 call sites in `cli_main.py`, the docs paragraph, the #880 spec line).
         Run `tests/unit/test_cli_compose_project_collision.py`: `39 passed`. Run
         `tests/unit/test_cli_compose_project_collision.py tests/unit/test_cli_deployment_name_whitespace.py`:
         `87 passed`. Run every test file that names the touched code
         (`python -m pytest -q -o addopts="" $(grep -l "cli_main\|sources_build\|deployment_name\|DeploymentManager" tests/unit/*.py)`,
         30 files with the new one): `880 passed, 1 skipped` on the host. It must show
         `0 failed`; if only the skipped count differs in the loop image, go on and write the
         total in the commit body.
      3. Run these commands and put their output in the commit body:
         - `grep -n "refuse_project_collision(" src/cli/cli_main.py`: exactly 4 lines,
           `207:`, `526:`, `628:` and `954:` (create, delete, restart, evaluate).
         - `grep -c "callback=validate_deployment_name" src/cli/cli_main.py`: `5`.
         - If `command -v openspec` finds the CLI:
           `openspec validate fix-issue-880-deployment-name-whitespace --strict`: `is valid`.

      Tick this box, `git add src/cli/utils/deployment_name.py src/cli/cli_main.py
      tests/unit/test_cli_compose_project_collision.py
      tests/unit/test_cli_deployment_name_whitespace.py docs/docs/cli_reference.md
      openspec/changes/fix-issue-880-deployment-name-whitespace/specs/cli-deployment-names/spec.md`
      and this `tasks.md`, and commit through the hook. Put the red and green totals and the
      grep output in the commit body. Message first line:
      `fix(cli): refuse a deployment name whose compose project is another directory's (#887)`.

## 2. Verify, push, and open the PR

- [ ] 2.1 Publish. Do not run the gate on its own; the hook commit below runs it.
      1. If `command -v openspec` finds the CLI, run
         `openspec validate fix-issue-887-compose-project-collision --strict` and confirm
         that it passes; if not, skip it (Loop 1 validated the change on the host).
      2. Run `git diff origin/dev --stat`. It must list only the 6 files of task 1.1 and the
         files of this change folder. Remove any other file from the branch (for example a
         `docs/pr-body-*.md` file or a new entry in `docs/questions.md`).
      3. Tick this box, commit the tick through the hook (message
         `chore(#887): tick the publish task`), and confirm that `git status --porcelain`
         prints nothing.
      4. Push: `git push -u origin fix/issue-887-compose-project-collision`.
      5. Write the PR body to `/tmp/pr-body-887.md` (outside the repository; never under
         `docs/`). Title:
         `fix(cli): refuse a deployment name whose compose project is another directory's (#887)`.
         If `gh pr list --repo fasrc/archi --head fix/issue-887-compose-project-collision --state open`
         shows a PR (the harness can open one with a placeholder body), run
         `gh pr edit <number> --repo fasrc/archi --title "<title>" --body-file /tmp/pr-body-887.md`.
         Else run `gh pr create --repo fasrc/archi --base dev --head
         fix/issue-887-compose-project-collision --title "<title>" --body-file /tmp/pr-body-887.md`.
      6. The body must hold, in this order: `Closes #887` on a line of its own; what changed
         (proposal "What Changes"); the acceptance criteria of #887 with the proof of each
         (design "Test oracle"), with the red and green totals and the grep output of task
         1.1; the guard mutants table (design "Guard mutants"); for a human to weigh: the
         `evaluate` call site that the issue plan did not name (design D3), the legacy-directory
         change to the #880 test and spec (design D4), the issue's other options that this PR
         does not take (design "Non-Goals") and "Risks / Trade-offs". No `Co-Authored-By`
         trailer. Do not merge.
      7. Confirm the link: `gh pr view <number> --repo fasrc/archi --json closingIssuesReferences
         -q '.closingIssuesReferences[].number'` prints `887`. If it does not, fix the body
         with `gh pr edit` and check again.

## Measured (Loop 1, 2026-12-22, `origin/dev` `802ca38d`)

SHA-256 sums of the patches:

```
21b7723f5a41644fa31bb6ae5669e545e235eca5e6bc6b9728ab16359f6fc03e  A-tests-and-collision-helpers.diff
24cea115b3e8b6fe8cb2852d2fca841fd6c0710e205274d7848010207af93539  B-wire-the-rule.diff
```

On a fresh `git worktree add --detach <dir> origin/dev`: `git apply --check -p1` passed for A,
then for B on top, and the 6 patched files were byte-equal to the stage that the 14 guard
mutants ran on (all 14 killed, design "Guard mutants"). After A the new file gave
`13 failed, 26 passed` (7 `AssertionError`, 6 `DID NOT RAISE`) and the #880 file `48 passed`;
after B the new file gave `39 passed`. `black --check` and `isort --check-only` were clean on
the 4 Python files. The 30 related test files gave `880 passed, 1 skipped` (the 29 old files
on `origin/dev`: `841 passed, 1 skipped`), and diff-cover on them was 100 % (35 lines) for
`src/cli/cli_main.py` and `src/cli/utils/deployment_name.py`.
`openspec validate fix-issue-880-deployment-name-whitespace --strict` passed with the patch B
edit.
