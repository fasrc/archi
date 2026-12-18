# Tasks — fix-issue-862-mask-secret-values

## 0. Read first (no checkbox)

- **Design of record:** `design.md` (D1-D7) and `specs/cli-secret-masking/spec.md` in this
  folder. Issue #862 is the source. Design D5, D6 and D7 record the three places where this
  change goes past the issue's plan, and why. Do not reopen them.
- **The patches are the change.** The five files in `patches/` are the exact diffs that Loop 1
  built and ran in scratch copies of `origin/dev` `2e9f7279`. Apply them with `git apply -p1`
  from the repository root. Do not retype them, do not edit them, and do not run `black` or
  `isort` on any other file (the patched files are already clean). Their SHA-256 sums are in
  the "Measured" section below; check them before you apply.
- **Scope.** The patches touch only `src/cli/utils/redaction.py` (new),
  `src/cli/utils/command_runner.py`, `src/cli/managers/deployment_manager.py`,
  `src/cli/cli_main.py`, `src/cli/utils/helpers.py`, `docs/docs/cli_reference.md`, and 4 new
  test files. Besides those, edit only this `tasks.md`. Do NOT edit an existing test file,
  `deploy/`, `config/`, `.github/`, any requirements file, or `proposal.md`, `design.md` or
  `spec.md` (except under a "## Measurement" heading at the end of `design.md`, see below).
- **Loop image gap (#776).** The `archi-loop` image has no `slack_sdk` (checked again on
  2026-12-18). The four new test files do not need it (`53 passed` in the image), but the
  full gate can. At the start of each turn, run `python -c "import slack_sdk"`. If it fails,
  run `pip install slack_sdk==3.45.0` before any test or commit. Do not edit a requirements
  file.
- **Run a test file:** `python -m pytest -q -o addopts="" <file> ...` from the repository root.
  The last line is the total. Compare it with the total that the task gives.
- **If a total, an error or a `git apply` differs** from what a task says, STOP: do not commit,
  put the tree back (`git checkout -- src docs` and delete the new untracked test and source
  files that the patches made), write what you saw (the command and its last lines) under a
  "## Measurement" heading at the end of `design.md`, write the question in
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
- **After each commit,** `git status --porcelain` must print nothing.
- **Commit messages:** short, lowercase, no `Co-Authored-By` trailer, no AI attribution. Write
  the message to a file under `/tmp` (outside the repository) and use `git commit -F <file>`.
- **One checkbox = one commit, suite green.** Tick each box in the same commit as its work.

## 1. The mask, the runners and the manager

- [ ] 1.1 Red then green for three layers, in ONE commit (design D1-D4). Check the SHA-256
      sums of the five patches against "Measured". The patches are in
      `openspec/changes/fix-issue-862-mask-secret-values/patches/`. For each patch P in the
      order `A-redaction.diff`, `B-command-runner.diff`, `C-deployment-manager.diff`:
      1. `git apply --check -p1 <P>`, then `git apply -p1 --include='tests/*' <P>` (the test
         half only), and run its test file to see it fail with exactly the red total below.
         Add `-rf` to see the error of each failure; it must be the error that the table
         names.
      2. `git apply -p1 --exclude='tests/*' <P>` (the code half), and run the same file to
         see the green total.

      | Patch | Test file | Red | Green |
      |---|---|---|---|
      | A | `tests/unit/test_cli_redaction.py` | `1 error` (collection: `ModuleNotFoundError: No module named 'src.cli.utils.redaction'`) | `18 passed` |
      | B | `tests/unit/test_command_runner_redaction.py` | `11 failed, 1 passed`; each failure is `TypeError: CommandRunner.run_streaming() got an unexpected keyword argument 'redact'` (7) or the same for `run_simple()` (4) | `12 passed` |
      | C | `tests/unit/test_deployment_manager_redaction.py` | `12 failed, 1 passed`; 11 failures are `TypeError: DeploymentManager.__init__() got an unexpected keyword argument 'secret_values'`, and `test_without_secret_values_the_error_is_unchanged` fails with `KeyError: 'redact'` | `13 passed` |

      The test that passes in red B is `test_without_redact_the_streamed_log_is_unchanged`,
      and the test that passes in red C is
      `test_without_secret_values_a_raised_error_keeps_its_chain`. Both pin behavior that
      must stay the same, so they pass before and after.

      Then run the three files together (`43 passed`) and the existing CLI files
      `tests/unit/test_cli_create_dev_smoke.py tests/unit/test_cli_missing_input_lists.py
      tests/unit/test_cli_input_list_inside_deployment.py tests/unit/test_cli_restart_source_flags.py
      tests/unit/test_render_preflight.py tests/unit/test_render_preflight_review.py
      tests/unit/test_restart_torch_threads.py tests/unit/test_secret_manager_provisioning.py
      tests/unit/test_sources_build.py` (`203 passed`, with no edit to any of them). Tick
      this box, `git add` the 3 source files, the 3 test files and this `tasks.md`, and
      commit through the hook. Put the six red and green totals in the commit body. Message
      first line: `fix(cli): mask secret values in command and compose output (#862)`.

## 2. The call sites and the docs

- [ ] 2.1 Red then green for the call sites, then the docs, in ONE commit (design D5-D7).
      1. `git apply --check -p1` then `git apply -p1 --include='tests/*'` on
         `D-call-sites.diff`. Run `tests/unit/test_cli_secret_masking.py`: `10 failed`. Each
         failure is an `AssertionError` on the fake value `sk-test-FAKE-0123456789` (or
         `ghp-test-FAKE-token-abcdef`) in the output, the error or a log record, not an
         import or setup error. If a failure is of another kind, STOP (see section 0).
      2. `git apply -p1 --exclude='tests/*'` on `D-call-sites.diff`. Run the same file:
         `10 passed`. Run the four new test files together: `53 passed`. Run the 9 existing
         CLI files of task 1.1: `203 passed`.
      3. Run `grep -n "secret_values=" src/cli/cli_main.py src/cli/utils/helpers.py` and put
         its output in the commit body. It must print exactly 4 lines: `cli_main.py:375` in
         `create` (`secret_values=secret_values`), `cli_main.py:707` in `restart`
         (`secret_values=deployment_secret_values(deployment_dir)`), `cli_main.py:1004` in
         `evaluate` (`secret_values=secret_values`), and `helpers.py:345` in
         `remove_existing_deployment` (`secret_values=deployment_secret_values(base_dir)`).
      4. `git apply --check -p1` then `git apply -p1` on `E-docs.diff` (one paragraph pair
         under `archi create` in `docs/docs/cli_reference.md`). If `mkdocs` is installed, run
         `mkdocs build --config-file docs/mkdocs.yml --strict --site-dir /tmp/mkdocs-862` and
         confirm that it prints no WARNING; if it is not installed, say so in the commit body.

      Tick this box, `git add` the 2 changed source files, the new test file, the docs page
      and this `tasks.md`, and commit through the hook. Put the red and green totals and the
      grep output in the commit body. Message first line:
      `fix(cli): mask secret values in create, restart, evaluate and the force teardown (#862)`.

## 3. Verify, push, and open the PR

- [ ] 3.1 Publish. Do not run the gate on its own; the hook commit below runs it.
      1. If `command -v openspec` finds the CLI, run
         `openspec validate fix-issue-862-mask-secret-values --strict` and confirm that it
         passes; if not, skip it (Loop 1 validated the change on the host).
      2. Run `git diff origin/dev --stat`. It must list only the 5 source files and the 4 new
         test files of the patches, `docs/docs/cli_reference.md`, and the files of this
         change folder. Remove any other file from the branch (for example a
         `docs/pr-body-*.md` file or a new entry in `docs/questions.md`).
      3. Tick this box, commit the tick through the hook (message
         `chore(#862): tick the publish task`), and confirm that `git status --porcelain`
         prints nothing.
      4. Push: `git push -u origin fix/issue-862-mask-secret-values`.
      5. Write the PR body to `/tmp/pr-body-862.md` (outside the repository; never under
         `docs/`). Title: `fix(cli): mask secret values in compose output and deploy errors (#862)`.
         If `gh pr list --repo fasrc/archi --head fix/issue-862-mask-secret-values --state open`
         shows a PR (the harness can open one with a placeholder body), run
         `gh pr edit <number> --repo fasrc/archi --title "<title>" --body-file /tmp/pr-body-862.md`.
         Else run `gh pr create --repo fasrc/archi --base dev --head
         fix/issue-862-mask-secret-values --title "<title>" --body-file /tmp/pr-body-862.md`.
      6. The body must hold, in this order: `Closes #862` on a line of its own; what changed
         (proposal "What Changes"); the acceptance criteria of #862 with the test that proves
         each (design "Test oracle"); the three additions beyond the issue's plan (design D5
         `-v 4` traceback, D6 `restart` value source, D7 `--force` teardown) with one line of
         reason each; the known gap that `archi delete` still logs raw `compose down` stderr
         (design D7), tracked in #864; design "Risks / Trade-offs"; the issue's
         out-of-scope list, including the operator change to `deploy/scripts/redeploy.sh:31-32`
         and the credential rotation. No `Co-Authored-By` trailer. Do not merge.
      7. Confirm the link: `gh pr view <number> --repo fasrc/archi --json closingIssuesReferences
         -q '.closingIssuesReferences[].number'` prints `862`. If it does not, fix the body
         with `gh pr edit` and check again.

## Measured (no checkbox)

Measured on 2026-12-18 in scratch copies of `origin/dev` `2e9f7279` (host: Python 3.11.15,
black 24.10.0, isort 6.0.1 with the repository's `profile = "black"`). The four new test
files also gave `53 passed` in the `archi-loop` image (Python 3.12.13, click 8.1.8), with no
`slack_sdk`.

SHA-256 of the patches (`sha256sum openspec/changes/fix-issue-862-mask-secret-values/patches/*.diff`):

```
9240d2210c3871267c4313553f23052f186dc1e8989ea557e775eb114a62d6cb  A-redaction.diff
23af7285d73fd34e25c8ba38f0e3fd6cbfe2b3f1a1901ed33215ae0243cc4b67  B-command-runner.diff
30596ff771e09ab4b140d10e3a1964c41ef158aab1210cb8390fad51050a6328  C-deployment-manager.diff
b0089dc59e8ee16c4bb26e4c25d9761fa89f47ca8e1930bc39f4c1a069da7288  D-call-sites.diff
9c3fdfa16518b2fa40a2238bdcc166b1dfe832fe30504b54e4d95ff04b4a2310  E-docs.diff
```

| Stage | Command | Result |
|---|---|---|
| A test half only | `test_cli_redaction.py` | `1 error` |
| A | `test_cli_redaction.py` | `18 passed` |
| + B test half | `test_command_runner_redaction.py` | `11 failed, 1 passed` |
| + B | the first two files | `30 passed` |
| + C test half | `test_deployment_manager_redaction.py` | `12 failed, 1 passed` |
| + C | the three files | `43 passed` |
| + D test half | `test_cli_secret_masking.py` | `10 failed` |
| + D | the four files | `53 passed` |
| `origin/dev`, after C, after D | the 9 existing CLI files of task 1.1 | `203 passed` each |
| + D | the 22 unit-test files that match `grep -lE "cli_main\|DeploymentManager\|CommandRunner\|deployment_manager\|command_runner" tests/unit/*.py` (the 4 new files included) | `625 passed, 1 skipped` |
| + E | `mkdocs build --strict` | exit 0, no WARNING, no INFO line for `cli_reference.md` |

The five patches apply in order to a fresh `git archive origin/dev`, with the test half
first and then the code half of each, and give the final files byte for byte. On the final
stage, 35 one-change variants (design "Test oracle") each made at least one named test fail.
