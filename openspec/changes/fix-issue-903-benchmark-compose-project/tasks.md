# Tasks — fix-issue-903-benchmark-compose-project

## 0. Read first (no checkbox)

- **Design of record:** `design.md` (D1-D5) and `specs/cli-deployment-names/spec.md` in this
  folder. Issue #903 is the source. Do not reopen the decisions. Do NOT put
  `$(fm_stack_project ...)` inside a compose command (design D2), do NOT change
  `fm_require_stack_name`, do NOT make `rebuild_benchmark.sh` read `ARCHI_DIR` (design
  "Non-Goals"), and do not comment on the issue.
- **The patches are the change.** `patches/A-tests.diff` and
  `patches/B-pass-the-project-name.diff` are the exact diffs that Loop 1 built and ran in a
  scratch worktree of `origin/dev` `2c1c9787`. Apply them with `git apply -p1` from the
  repository root, A first, then B. Do not retype them, do not edit them, and do not run
  `black` or `isort` on any other file (the new Python file is already clean). Check their
  SHA-256 sums against "Measured" at the end of this file before you apply them.
- **Scope.** The patches touch only these 6 files:
  `scripts/benchmarking/feature_matrix/lib.sh`, `scripts/benchmarking/feature_matrix/run_arm.sh`,
  `scripts/benchmarking/feature_matrix/reseed_arm.sh`, `scripts/benchmarking/rebuild_benchmark.sh`,
  `scripts/benchmarking/feature_matrix/test_feature_matrix_wrappers.sh` and
  `tests/unit/test_rebuild_benchmark_compose_project.py` (new). Besides those, edit only this
  `tasks.md`. Do NOT edit another script or test file, `src/`, `docs/`, `deploy/`, `config/`,
  `.github/`, any requirements file, another change folder, or `proposal.md`, `design.md` or
  `spec.md` of this change (except under a "## Measurement" heading at the end of
  `design.md`, see below).
- **Loop image gap (#776).** The `archi-loop` image can lack `slack_sdk`. The new test file
  does not need it, but the full gate can. At the start of each turn, run
  `python -c "import slack_sdk"`. If it fails, run `pip install slack_sdk==3.45.0` before any
  test or commit. Do not edit a requirements file.
- **Run a test file:** `python -m pytest -q -o addopts="" <file> ...` from the repository root.
  The last line is the total. Compare it with the total that the task gives.
- **Run the feature-matrix self-test** in the foreground, with the Bash tool timeout at
  600000 ms (it takes about 75 s on the host):
  `bash scripts/benchmarking/feature_matrix/test_feature_matrix_wrappers.sh > /tmp/fm903.log 2>&1; echo "rc=$?"`.
  Then read the total with `grep -E '^[0-9]+ passed, [0-9]+ failed' /tmp/fm903.log` (not with
  `tail -1`) and the failures with `grep '^not ok' /tmp/fm903.log`. Never run two self-tests
  at the same time.
- **If a total, an error or a `git apply` differs** from what a task says, STOP: do not commit,
  put the tree back (`git checkout -- scripts` and delete
  `tests/unit/test_rebuild_benchmark_compose_project.py`), write what you saw (the command
  and its last lines) under a "## Measurement" heading at the end of `design.md`, write the
  question in `docs/questions.md`, and exit.
- **The gate runs ONCE per task, in the hook.** Do NOT run `bash scripts/gate.sh` before you
  commit: the pre-commit hook runs the full gate (about 5-6 min; it runs the self-test again).
  Run `git commit -F <file>` in the foreground with the Bash tool timeout at 600000 ms, and
  wait for its exit status. Never end a turn while it runs. Never start a second
  `git commit`, gate or self-test while one runs. If the tool moves the commit to the
  background, block on its output until it ends; do not end the turn. Never use
  `--no-verify`. If the hook fails, read the failure, fix only what it names, and commit
  again.
- **Stage before any gate.** `git add` the new test file before the commit, so that the
  gate sees it.
- **After each commit,** `git status --porcelain` must print nothing.
- **Commit messages:** short, lowercase, no `Co-Authored-By` trailer, no AI attribution. Write
  the message to a file under `/tmp` (outside the repository) and use `git commit -F <file>`.
- **One checkbox = one commit, suite green.** Tick each box in the same commit as its work.

## 1. Pass the archi compose project name in each benchmark-script compose call

- [ ] 1.1 Red then green for `-p`, in ONE commit (design D1-D5). Check the SHA-256 sums of
      both patches against "Measured". Call them `<A>` =
      `openspec/changes/fix-issue-903-benchmark-compose-project/patches/A-tests.diff` and
      `<B>` =
      `openspec/changes/fix-issue-903-benchmark-compose-project/patches/B-pass-the-project-name.diff`.
      1. `git apply --check -p1 <A>`, then `git apply -p1 <A>` (checks 7 and 51 changed, checks
         132-135 added, the new pytest file; design D5). Then:
         - `python -m pytest -q -o addopts="" -rf tests/unit/test_rebuild_benchmark_compose_project.py`:
           `8 failed`. Each failure is an `AssertionError`. If a failure is of another kind
           (an import or setup error), STOP (see section 0).
         - The self-test (section 0): `136 passed, 6 failed`, `rc=1`. The 6 `not ok` lines
           start with `rerun recreates only the benchmark service`, `sweep rerun`,
           `run_arm --rerun compose project`, `reseed_arm compose project`,
           `bad stack name` and `fm_stack_project`. If another check fails, STOP.
      2. `git apply --check -p1 <B>`, then `git apply -p1 <B>` (`fm_stack_project`, the 3
         assignments and 4 calls of the wrappers, the check and 2 calls of
         `rebuild_benchmark.sh`). Then:
         - `python -m pytest -q -o addopts="" tests/unit/test_rebuild_benchmark_compose_project.py tests/unit/test_redeploy_compose_project.py`:
           `12 passed`.
         - The self-test: `142 passed, 0 failed`, `rc=0`.
      3. Run these commands and put their output in the commit body:
         - `git grep -nE '(docker|FM_DOCKER"?) compose -f' -- 'scripts/*.sh'`: exactly 6 lines
           (`reseed_arm.sh:79`, `:87`, `run_arm.sh:56`, `:112`, `rebuild_benchmark.sh:101`,
           `:104`), and each holds `-p "$PROJECT"`.
         - `git grep -n 'PROJECT="$(fm_stack_project' -- scripts/benchmarking/feature_matrix/run_arm.sh scripts/benchmarking/feature_matrix/reseed_arm.sh`:
           exactly 3 lines (`reseed_arm.sh:32`, `run_arm.sh:31`, `run_arm.sh:76`). (The
           comment at `lib.sh:275` holds the same text, so the command names the 2 files.)
         - If `command -v openspec` finds the CLI:
           `openspec validate fix-issue-903-benchmark-compose-project --strict`: `is valid`.

      Tick this box, `git add scripts/benchmarking/feature_matrix/lib.sh
      scripts/benchmarking/feature_matrix/run_arm.sh scripts/benchmarking/feature_matrix/reseed_arm.sh
      scripts/benchmarking/rebuild_benchmark.sh
      scripts/benchmarking/feature_matrix/test_feature_matrix_wrappers.sh
      tests/unit/test_rebuild_benchmark_compose_project.py` and this `tasks.md`, and commit
      through the hook. Put the red and green totals and the grep output in the commit body.
      Message first line:
      `fix(benchmarking): pass the archi compose project name with -p in the benchmark scripts (#903)`.

## 2. Verify, push, and open the PR

- [ ] 2.1 Publish. Do not run the gate on its own; the hook commit below runs it.
      1. If `command -v openspec` finds the CLI, run
         `openspec validate fix-issue-903-benchmark-compose-project --strict` and confirm
         that it passes; if not, skip it (Loop 1 validated the change on the host).
      2. Run `git diff origin/dev --stat`. It must list only the 6 files of task 1.1 and the
         files of this change folder. Remove any other file from the branch (for example a
         `docs/pr-body-*.md` file or a new entry in `docs/questions.md`).
      3. Tick this box, commit the tick through the hook (message
         `chore(#903): tick the publish task`), and confirm that `git status --porcelain`
         prints nothing.
      4. Push: `git push -u origin fix/issue-903-benchmark-compose-project`.
      5. Write the PR body to `/tmp/pr-body-903.md` (outside the repository; never under
         `docs/`). Title:
         `fix(benchmarking): pass the archi compose project name with -p in the benchmark scripts (#903)`.
         If `gh pr list --repo fasrc/archi --head fix/issue-903-benchmark-compose-project --state open`
         shows a PR (the harness can open one with a placeholder body), run
         `gh pr edit <number> --repo fasrc/archi --title "<title>" --body-file /tmp/pr-body-903.md`.
         Else run `gh pr create --repo fasrc/archi --base dev --head
         fix/issue-903-benchmark-compose-project --title "<title>" --body-file /tmp/pr-body-903.md`.
      6. The body must hold, in this order: `Closes #903` on a line of its own; what changed
         (proposal "What Changes"); the acceptance criteria of #903 with the proof of each
         (design "Test oracle"), with the red and green totals and the grep output of task
         1.1; the guard mutants table (design "Guard mutants"); for a human to weigh: the
         early assignment in place of the issue's inline `-p "$(fm_stack_project ...)"`
         (design "Context" and D2), the names that the wrappers accepted before and now
         refuse (design "Risks / Trade-offs"), that diff-cover scores no line of this diff
         (proposal "Impact"), and the issue's out-of-scope items (design "Non-Goals"). No
         `Co-Authored-By` trailer. Do not merge.
      7. Confirm the link: `gh pr view <number> --repo fasrc/archi --json closingIssuesReferences
         -q '.closingIssuesReferences[].number'` prints `903`. If it does not, fix the body
         with `gh pr edit` and check again.

## Measured (Loop 1, 2026-12-24, `origin/dev` `2c1c9787`)

SHA-256 sums of the patches:

```
56edb94b18f341495ec32c0ddb4f9adb453d395bf7180b04dba6da7880c18cce  A-tests.diff
d67525160ad8e27bc03eb261efd977472eb6fec993882e6546a2f2c945f010c0  B-pass-the-project-name.diff
```

On a fresh `git worktree add --detach <dir> origin/dev`: `git apply --check -p1` passed for A,
then for B on top, and the 6 patched files were byte-equal to the stage that the 15 guard
mutants ran on (all 15 killed, design "Guard mutants"). The self-test on `origin/dev` gave
`138 passed, 0 failed` (75 s). After A: the new pytest file gave `8 failed` (8
`AssertionError`), and the self-test gave `136 passed, 6 failed` with the 6 checks of task
1.1 step 1. After B: the 2 pytest files gave `12 passed`, and the self-test gave
`142 passed, 0 failed`. `black --check` and `isort --check-only` were clean on the new Python
file. The full gate on the patched stage (`bash scripts/gate.sh`) gave `GATE_EXIT=0`: the
shell suites gave `39 passed, 0 failed`, `142 passed, 0 failed` and `69 passed, 0 failed`,
pytest gave `8885 passed, 60 skipped, 1 xfailed`, and diff-cover printed
`No lines with coverage information in this diff.`
