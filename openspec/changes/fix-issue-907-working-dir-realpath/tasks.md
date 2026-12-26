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

## 3. Close the post-PR findings F1-F3 (wrap-up, 2026-12-25)

The post-PR check of head `25a62634` (3 finders, then 2 refuters for each finding; each
refuter reproduced each finding with the real code) confirmed 3 defects. This box
supersedes the D1 format and the D1 parser rule. Section 0 holds otherwise: no time limit,
no `os.path.samefile`, fail-open, no other test file. There are no patches for this box:
write the tests first, then the code. The box gives no pre-measured totals, so the STOP
rule of section 0 applies only to a test that still fails after step 2. Scope of this box:
`src/cli/managers/deployment_manager.py`, `tests/unit/test_deployment_manager_foreign_project.py`,
`docs/docs/cli_reference.md` (the "Compose project names" note only), the
"Risks / Trade-offs" section of `design.md`, `specs/cli-deployment-names/spec.md` of this
change, and this `tasks.md`.

- **F1 (medium).** `label_text` (`deployment_manager.py:82`) uses `decode("utf-8", "replace")`.
  That gives ONE U+FFFD for a truncated sequence such as the bytes `\xe2\x82`, but Docker
  and Docker Compose (Go) write one U+FFFD for EACH byte that is not UTF-8 (measured: the
  directory `x\xe2\x82` gets a label with two U+FFFD). So the PR misses a container that
  the #902 filter found, and `delete` runs `down` and removes the directory. The test fake
  `engine_text` (test file `:74`) has the same defect, so the test at `:382` (one byte
  `\xff`) can not see it.
- **F2 (low; 4 of the 6 raw findings).** The format prints the raw label text, the code
  splits at `\n`, and the text-mode `Popen` of `CommandRunner` turns `\r` and `\r\n` into
  `\n`. So a CR or LF in a label splits a line. (a) A deployment path with CR or LF, or a
  project label `nr\nx`, `nr\rx` or `nr\n`, hides a foreign container that #902 found.
  (b) A label of another directory, such as `/tmp/x\nghost nr-ghost <deployment dir>`, adds
  a container `ghost` that does not exist to the refusal. The "Risks" text "It can never
  hide a container" in `design.md` is false.
- **F3 (low).** `is_same_directory` (`:103`) catches only `OSError` and `ValueError`. On
  Python 3.11, `os.path.realpath` recurses once for each symlink, so a label through a
  chain of about 1100 symlinks raises `RecursionError`, and the lookup of each deployment
  crashes. The spec says that a label on which `os.path.realpath` raises MUST NOT stop
  the lookup.

- [x] 3.1 Red then green for F1-F3, in ONE commit, then push.
      1. Red, in `tests/unit/test_deployment_manager_foreign_project.py` only:
         a. Set `FORMAT` to
            `'{{.Names}} {{json (.Label "com.docker.compose.project")}} {{json (.Label "com.docker.compose.project.working_dir")}}'`.
            Docker 29.9.2 and podman 6.1.4 accept it (measured on the host, 2026-12-25:
            `phoenix "media-composarr" "/home/..."`, and `""` for a missing label).
         b. In `ps_output`, render `{{json (.Label "<key>")}}` as
            `json.dumps(value, ensure_ascii=False)`, and keep the plain `{{.Label "<key>"}}`
            replacement, so that the fake still renders the old format. Return the stdout
            after the newline translation of the text-mode `Popen`: `\r\n` and `\r` become `\n`.
         c. `engine_text(path)`: one U+FFFD for each byte that is not UTF-8:
            `re.sub("[\udc80-\udcff]", "\ufffd", os.fsencode(path).decode("utf-8", "surrogateescape"))`.
         d. New tests, with docker and podman where the file's other tests use both:
            F1: a deployment directory whose name holds the bytes `x\xe2\x82` (skip if the
            file system refuses it, as at `:382`) is found by its `engine_text` label, and
            `label_text` of that path holds two U+FFFD.
            F2a: a deployment directory whose name holds `\r`, and one whose name holds
            `\n`, each find `("old-chatbot", "nr-override")`. The projects `nr\nx`, `nr\rx`
            and `nr\n` are each found, and the returned project is exact.
            F2b: the labels `/tmp/x{sep}ghost nr-ghost {directory}` for `sep` in `\n`, `\r`
            and `\r\n` add no container.
            F3: monkeypatch `os.path.realpath` in the module so that it raises
            `RecursionError` for one label of another directory: the lookup still returns
            the container of the deployment.
         e. Change the cases of `test_a_lookup_line_splits_into_name_project_and_directory`
            to the JSON field form.
         Run the file. Record the failed count and the failure types. The format-text tests
         and the F1, F2 and F3 tests must fail on the current code.
      2. Green, in `src/cli/managers/deployment_manager.py`:
         a. `CONTAINER_LOOKUP_FORMAT` = the new `FORMAT`.
         b. `parse_container_line(line)`: the name ends at the first space. Then use
            `json.JSONDecoder().raw_decode` for the project at the next index, require one
            space, `raw_decode` the directory, and require the end of the line after it.
            Each value must be a `str`, and the directory must start with `/`. A
            `json.JSONDecodeError`, or any other shape, gives `None`. Update the docstring.
         c. `label_text(path)`: the same rule as `engine_text` in step 1c. Update the
            docstring.
         d. `is_same_directory`: catch `(OSError, ValueError, RecursionError)`.
         Run `black` 24.10.0 and `isort` 6.0.1 on the two edited Python files only, before
         `git add`.
      3. Docs: `docs/docs/cli_reference.md:119` gives the new listing command and says that
         the project and the directory show as quoted JSON strings. Change nothing else.
      4. `design.md` "Risks / Trade-offs": replace the two bullets "A newline or carriage
         return in a label" and "A project label that holds `" /"`" with one bullet: the
         lookup prints each label as a JSON string, so a CR, an LF or a `" /"` in a label
         stays inside its field (post-PR finding F2, fixed). `spec.md`: change the format
         text (requirement body and the scenario at `:13`) and the parse rule (the name
         ends at the first space; the project and the directory are JSON strings; a line
         that does not parse is skipped); add "or `RecursionError`" where a raised
         `os.path.realpath` must not stop the lookup. Run
         `openspec validate fix-issue-907-working-dir-realpath --strict`; it must pass.
      5. Run the 6 files of the issue's Plan step 3 and each test file that imports
         `deployment_manager`. All must pass.
      6. Tick this box, and commit through the hook (message
         `fix(cli): quote the lookup labels as json and match each non-utf-8 byte (#907)`).
         `git status --porcelain` must print nothing.
      7. Push: `git push origin fix/issue-907-working-dir-realpath`. Then add a section
         "Post-PR findings F1-F3: fixed in `<sha>`" to the end of the PR body, with the red
         and green totals, and keep the rest of the body:
         `gh pr view 909 --repo fasrc/archi --json body -q .body > /tmp/pr-body-907.md`, edit
         that file, then `gh pr edit 909 --repo fasrc/archi --body-file /tmp/pr-body-907.md`.
         Confirm that `closingIssuesReferences` still prints `907`. Do not merge.

## 4. Close the post-PR findings N1-N3 (nightly review, 2026-12-25, issue #910)

- [x] 4.1 N1: decode the lookup as UTF-8 whatever the locale. `CommandRunner.run_streaming`
      and `DeploymentManager._run_streaming` take a keyword-only `encoding` (default `None`,
      every other caller unchanged); the lookup passes `encoding="utf-8"` (`errors="replace"`).
      `is_same_directory` takes the real path of the file system form of the label. New
      `tests/unit/test_foreign_lookup_locale.py` (4 tests, a child Python under `LC_ALL=C`
      against a stub `docker`): red `4 failed` (3 x `[] == [('old-chatbot', 'nr-override')]`,
      1 x no `encoding` keyword), green `4 passed`. Commit `813a3213`.
- [x] 4.2 N2: the fake prints JSON as Go does (U+2028 and U+2029 escaped, U+0085 raw); new
      `test_a_deployment_directory_with_a_line_separator_is_found` (U+0085, U+2028) and 5
      parser cases that give `None`. Mutant M16 (`splitlines()`) fails the U+0085 case.
- [x] 4.3 N3: spec, design and proposal describe the JSON format, the `raw_decode` parser,
      `label_text` and the UTF-8 decode; mutant rows M3 and M15-M19 re-measured.
- [x] 4.4 Codex adversarial review, round 2, on `992b31da`: [medium] a secret value with a
      quote or a backslash survived the mask of each DEBUG line in JSON-escaped form.
      `run_streaming` takes a keyword-only `log_stdout` (default `True`); the lookup passes
      `False`. Red first: `test_the_lookup_output_is_not_logged` (the escaped value in a DEBUG
      record) and `test_the_runner_can_keep_stdout_out_of_the_log` (no keyword): `2 failed`.
      The other round-2 finding (a hung mount under an unrelated label) is the recorded
      trade-off of design "Risks / Trade-offs"; it is tracked in its own issue.
- [x] 4.5 Merge of `dev` `e94de7b5` (PR #908, issue #905) as design D6 says: one lookup with
      `timeout=LOOKUP_TIMEOUT_SECONDS`, the lookup WARNING masked whole, `timeout=None` in each
      strict fake, the time-limit tests rewritten for one lookup, and
      `test_a_timed_out_lookup_warns_once_and_finds_no_container`.
- [x] 4.6 Codex adversarial review, round 1 of 2026-12-26, on the merge `509910ce`: [medium]
      a lookup that can not start (the directory is gone) raised `FileNotFoundError`, whose
      text shows the directory with `repr()`, so a secret value with a backslash was in the
      WARNING with each backslash doubled. `error_text` gives the file name as it is, and the
      mask finds the value. Red first:
      `test_a_lookup_that_can_not_start_masks_a_secret_value_with_a_backslash` and 7
      `error_text` cases: `8 failed`. The [high] finding of the same pass (a hung mount under
      an unrelated label stalls the lookup after the `ps` time limit) is the recorded
      trade-off of design "Risks / Trade-offs" and issue #911; the CLI reference now says
      that the 15-second limit does not cover that step.
