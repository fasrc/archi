## Context

Issue #907 is the source. PR #904 (#902) added `DeploymentManager.foreign_project_containers(deployment_dir)`. `delete_deployment` (`src/cli/managers/deployment_manager.py:340-355`) and `handle_existing_deployment` (`src/cli/utils/helpers.py:321-341`, the `--force` path of `archi create` and `archi evaluate`) call it before they stop or remove anything, and refuse with `foreign_containers_message` if a container that compose made from the deployment directory is in another compose project.

The lookup filters `ps` on the exact `working_dir` label value, once for the absolute path and once for the real path. Docker Compose writes the label as the path was given. So a container made through any third spelling of the directory (a symlink above or at the directory, other than the one in `ARCHI_DIR`) is not found. Line numbers are on `origin/dev` `909f19ae` unless a line says "patched".

## Goals / Non-Goals

**Goals:**
- Find each container whose `working_dir` label is a path with the same real path as the deployment directory, whatever the spelling, with Docker and with podman.
- Find every container that the #902 lookup found (no regression), also for a path that is not UTF-8 and for a project label with a space.
- Keep every #902 rule: raw `ps` output (#872), masked messages, the fail-open policy (a failed lookup warns and gives no container), no change of any project name.

**Non-Goals:**
- A time limit on the lookup. That is issue #905, open PR #908 (see D6).
- A comparison by inode (`os.path.samefile`) for a case-insensitive file system or a bind mount (see "Risks / Trade-offs"). The issue's Plan step 1 prescribes the real-path comparison.
- A fail-closed policy, or a change of the project name of a deployment.
- A fixture that stubs the lookup in the tests that run a real `docker ps` (finding F4 of #902).

## Decisions

### D1. One `ps` over each container that has the label; a parser that needs an absolute directory

`container_lookup_command(tool)` returns `<tool> ps -a --filter label=com.docker.compose.project.working_dir --format '{{.Names}} {{json (.Label "com.docker.compose.project")}} {{json (.Label "com.docker.compose.project.working_dir")}}'`, with each argument quoted by `shlex.quote`. A label filter with no value matches each container that has the label. Measured on the host: Docker 29.9.2 listed 40 of its 43 containers (the 3 others have no label) and Podman 6.1.4 skipped a container with no label; both exit 0. `{{json ...}}` prints each label as a JSON string, so a space, a trailing space, a CR or an LF stays inside the quotes (post-PR F2).

`parse_container_line(line)` (`deployment_manager.py:60`): the name ends at the first space (a container name has no space; the engines refuse one). The project and the directory follow as JSON strings, read with `json.JSONDecoder().raw_decode`, with one space between them and nothing after the directory. Each must be a `str`, and the directory must start with `/`: compose writes an absolute directory. The project can be empty, and it can hold a space: Docker Compose 5.6.1 refuses `COMPOSE_PROJECT_NAME='a b'` and podman-compose 1.4.0 changes that variable to `ab`, but podman-compose 1.4.0 keeps a `-p 'a b'` value as given (measured by a refuter; also `podman_compose.py` 1.4.0 normalizes only when `-p` is absent). A line that does not parse, or with no name or no absolute directory, gives `None` and is skipped, so a relative or empty label never matches.

The line is not stripped. A legacy directory such as `archi-alpha ` keeps its trailing space in the label (measured with both engines; also `tests/unit/test_cli_deployment_name_whitespace.py:244`); with quoted fields that space is inside the quotes, so a strip changes nothing that an engine prints (mutant M3 is equivalent).

The output is decoded as UTF-8 with `errors="replace"` whatever the locale (issue #910, N1): `run_streaming` gets `encoding="utf-8"` for this lookup only. Under a locale that is not UTF-8, the locale codec stopped the read at the first byte that is not ASCII and hid each container after it, and the lookup now lists each compose container of the host. The output is split at `"\n"` only, not with `str.splitlines()`, which also splits at U+2028, U+2029, `\x85`, `\x0b`, `\x0c` and `\x1c`-`\x1e`. In a JSON string the engines escape the control characters, U+2028 and U+2029, but Docker 29.9.2 and Podman 6.1.4 print U+0085 raw (issue #910, N2), so with `splitlines()` the line of a deployment directory that holds U+0085 is cut and its container is not found (mutant M16). Text-mode `Popen` turns `\r\n` and `\r` into `\n`; JSON escapes a CR or LF inside a field.

Alternatives: one filtered `ps` per spelling (there is no list of spellings to filter on); the plain label fields of the first version (a CR or LF in a label split the line, post-PR F2, so `{{json ...}}` replaced them); `printf "%q"` for the directory (a Go-quoted string needs a parser of its own; JSON has one in the standard library); the first staged parser, `line.split(" ", 2)` (it lost a project with a space, mutant M4).

### D2. A container is of the deployment if its label is an exact spelling or has the same real path

`is_same_directory(label_directory, deployment_dir, real_path)` (patched `:85`), with `real_path = os.path.realpath(deployment_dir)` computed once per lookup (patched `:222`):

1. True if the label is `label_text(str(deployment_dir.absolute()))` or `label_text(real_path)`. `label_text` (`deployment_manager.py:91`) gives one U+FFFD for each byte of `os.fsencode(path)` that is not UTF-8 (post-PR F1: a decode with `errors="replace"` gave one U+FFFD for a cut multi-byte sequence): Docker 29.9.2 stores and prints each byte of a path that is not UTF-8 as U+FFFD, in a label and in a `ps` filter value alike. These are the values that the #902 filters matched, so every container that the #902 lookup found is still found. For a UTF-8 path, this step also matches the deployment's own labels with no file system call.
2. Else true if `os.path.realpath` of the label is `real_path`. The label is UTF-8 text, so its real path is taken from `os.fsdecode(label_directory.encode("utf-8", "surrogateescape"))`, the file system form of its bytes, whatever the locale (issue #910, N1).
3. If `os.path.realpath` raises `ValueError` (a label that holds a NUL, a refuter made one through the Docker API; or a `UnicodeEncodeError`), `OSError` or `RecursionError` (post-PR F3), the label does not match. One odd container of another directory must not stop the lookup of every deployment: before this guard, `archi delete` failed with `embedded null byte`.

The condition is `other != project and is_same_directory(...) and (name, other) not in found`, in this order: the real path is computed only for a container of another project, and each pair is returned once (the dedupe keeps the #902 contract).

### D3. The message gives the one lookup as the listing command

`foreign_containers_message` gives `container_lookup_command(tool)` as the listing command, and then: "Each line shows a container, its project and the directory that compose made it from; a symlink can give the same directory another path."

The issue's Plan step 2 offers another option: keep the exact filters for the absolute and the real path, and add a sentence about the unfiltered `ps -a`. Not chosen: those filters do not list the container that this change adds, so in exactly the new case the listing command of the message would not show a container that the message names. With one command, the user runs what archi ran. The cost: on a host with many compose projects the list is long; the message already names each container and its project, and the docs say that the listing prints each compose container of the host.

`lookup_directories` and the `directory` argument of `container_lookup_command` go: `grep -rn "lookup_directories\|container_lookup_command" src/ scripts/` on `origin/dev` shows no caller outside `deployment_manager.py`. The one test import of `lookup_directories` (`tests/unit/test_force_teardown_foreign_refusal.py:27`) changes in the test patch.

### D4. The fail-open policy stays, with one lookup

A lookup that raises logs `Could not list the containers of <deployment_dir>: <masked error>`; a non-zero exit logs `Could not list the containers of <deployment_dir> (exit code <n>): <masked stderr>`. Both return `[]`. The #902 clause "the other lookup MUST still run" has no object now: there is one lookup. The early check of `create --force` and the teardown check each run it once, so `test_create_force_stops_when_only_the_teardown_lookup_finds_a_container` now fails 1 lookup (before: one per directory) and then expects 2 calls in total.

### D5. The tests

- The `runner` fake of `tests/unit/test_deployment_manager_foreign_project.py` keeps `runner["ps"]` as a map from a working directory (as the engine stores it) to its `name project` lines. A new helper `ps_output(command, containers)` prints them as the engine does: a `--filter label=<key>=<value>` keeps only the directory `<value>` (in engine text, as Docker compares it), a filter with no value keeps each directory, each line follows the `--format` fields, and each line ends with `\n`. So the main acceptance test fails on the #902 code for the right reason (`DID NOT RAISE ForeignProjectError`; the #902 filter on `ARCHI_DIR/archi-alpha` matches nothing), not only because the command text changed. `engine_text(path)` is the test copy of `label_text`.
- `lookup_command(tool)` is the one command. `lookup_commands(tool, directory)` stays as a helper and returns `[lookup_command(tool)]`, so `tests/unit/test_deployment_manager_compose_project.py` and `tests/unit/test_deployment_manager_remove_images.py`, which import it, need no edit. `tests/unit/test_cli_delete_secret_masking.py` and `tests/unit/test_cli_secret_masking.py` match `" ps -a "` and answer `""`, which parses to no container: no edit. The issue's Plan step 3 named these 4 files; each of them passes unchanged with the patched code (the green total of task 1.1 includes them).
- `_assert_refusal` checks the one listing command and the new sentence.
- New tests (11 tests, 30 cases): the line parse (10 cases: plain, space, trailing space, no project, no directory, relative directory, project with a space, 2 fields, blank, no name); a directory with a space is found; delete refuses a container made through `<alias>/archi-alpha` with `<alias>` a real symlink to `ARCHI_DIR` (raises `ForeignProjectError`, the lookup is the only call, no `down`, the directory stays); a container of `archi-beta` is not returned for `archi-alpha`; a container of the legacy directory `archi-alpha ` is not returned for `archi-alpha`; a relative or empty label (`""`, `"archi-alpha"`, `"."`) never matches; a failed lookup warns once and finds nothing; a project with a space is found (docker, podman); a line separator in a label of another directory adds no container (6 characters); a label of a gone directory and a label with a NUL do not stop the lookup; a path that is not UTF-8 is found as the engine stores it (skipped on a file system that refuses such a name).
- Changed tests: the one-command test (exact `shlex.split` argv), and the symlink test (one lookup finds the containers of the path and of the real path, each pair once).
- Removed tests: `test_a_directory_with_a_space_is_one_filter_argument` (no directory in the filter now), `test_a_failed_lookup_of_one_path_does_not_hide_the_other` and `test_a_raised_lookup_of_one_path_does_not_hide_the_other` (no second lookup now). The exit-code and exception warnings stay tested by `test_a_failed_lookup_warns_and_delete_goes_on` and the new `test_a_failed_lookup_warns_once_and_finds_no_container`.
- `tests/unit/test_force_teardown_foreign_refusal.py`: `_flaky_engine` takes the directory and answers with `ps_output`; the import of `lookup_directories` goes.
- The 4 tests of the D2 and D1 guards (project with a space, line separator, odd label, not UTF-8) pass on the #902 code too: the #902 code did not have those defects. They fail on the first staged version of this change, and on mutants M4, M13-M16.

### D6. Overlap with open PR #908 (#905)

PR #908 (head `d2b21132`) adds `timeout=LOOKUP_TIMEOUT_SECONDS` to the `_run_streaming` call inside the per-directory loop of `foreign_project_containers`, a `timeout` parameter to `_run_streaming` and to `CommandRunner.run_streaming`, `timeout=None` to the strict fake signatures, 3 tests that assume two lookups, a spec requirement that assumes two lookups, and it replaces the docs sentence "The lookup has no time limit: ..." with two sentences about the 15-second limit. This branch does not stack on PR #908: the issue says to branch from `origin/dev`.

The two PRs conflict in `deployment_manager.py`, `tests/unit/test_deployment_manager_foreign_project.py` and `docs/docs/cli_reference.md`. Two refuters merged them as an earlier version of this section said (code and docs only) and got `3 failed`. Whichever PR merges second resolves the conflict so:

1. Code: keep the one lookup of this change, keep `LOOKUP_TIMEOUT_SECONDS = 15`, and pass `timeout=LOOKUP_TIMEOUT_SECONDS` to its one `_run_streaming` call.
2. Tests: keep `timeout=None` in each fake signature (`runner`, `_flaky_engine` and the others of #908). Rewrite `test_each_lookup_has_a_time_limit_of_15_seconds` to expect 1 call with timeout 15. In `test_delete_gives_the_time_limit_to_the_lookup_only`, call `lookup_command(tool)` with one argument. Replace `test_a_timed_out_lookup_of_one_path_does_not_hide_the_other` with a test that a timed-out lookup warns once and finds no container.
3. Docs: keep the listing sentences of this change and the two 15-second sentences of #905 (they say "a lookup"; there is one); drop "The lookup has no time limit: ...".
4. Spec: the ADDED requirement of this change already replaces the two-lookup clauses of the #905 requirement (D7). If #907 merges first, the #908 branch edits its own spec delta the same way.

With one lookup, the longest wait of the lookup is 15 seconds, not 30 for a symlinked directory.

Applied on 2026-12-26, when `dev` (`e94de7b5`, PR #908 merged) was merged into this branch, as items 1-4 say. PR #908 also changed after `d2b21132`: each lookup WARNING masks the whole message, because the directory can hold a secret value. The one lookup of this change does the same. The renamed time-limit test is `test_the_lookup_has_a_time_limit_of_15_seconds`, and the new test is `test_a_timed_out_lookup_warns_once_and_finds_no_container`.

### D7. The spec delta uses ADDED and narrows the #902 and #905 requirements

The #902 change is not archived, so its requirement is not in `openspec/specs/` and this delta cannot use `MODIFIED`. The ADDED requirement says that it replaces the lookup procedure (the two exact filters, "the other lookup MUST still run") and the scenario "a symlinked deployment directory is also looked up by its real path" of the #902 requirement, and the clauses "the other lookup MUST still run" and "both lookups run with `timeout=15`" and the scenario "a timed-out lookup of one path does not hide the other" of the requirement that `fix-issue-905-lookup-time-limit` adds, once that change is merged. `openspec validate` checks each change alone, so it does not see the overlap; whoever archives the changes merges them. No other change folder is edited here.

## Risks / Trade-offs

- **The real path touches the file system for each container of another project.** `os.path.realpath` reads each component of each such label. A hung network mount (NFS, Lustre) under one of those directories can make the lookup of every deployment wait. On a hard mount the wait does not stop on Ctrl-C (only `kill -9` stops it); the `ps` time limit of #905 does not cover this step. Before this change, only the deployment directory was resolved. Not reproduced (no hung mount was available). Accepted: the wait refuses nothing wrongly and removes nothing. For a human to weigh (an option: resolve the labels in a worker with a deadline).
- **A changed symlink.** A label is resolved when the lookup runs. If the symlink that compose ran through now points to another directory, its containers are attributed to the new target (that deployment is refused, and the message names a container that compose made from the old target) and are not found for the old target. A refuter measured this with real Docker (`current` → `v1`, then `current` → `v2`). A removed symlink: its containers are not found. No lookup can resolve a path as it was when compose ran. The docs say so.
- **A case-insensitive file system or a bind mount gives a spelling with another real path** (for example `archi-Alpha` for `archi-alpha` on macOS; a refuter measured a bind mount with `unshare -rm`: `samefile True`, real paths different). `os.path.realpath` does not fold case and does not see a bind mount, so such a container is still not found. A comparison by inode (`os.path.samefile`) would find it, but it can not be tested on the Linux CI, and the issue prescribes the real path. For a human to weigh.
- **A newline, carriage return or `" /"` in a label** is now inside the JSON-quoted field, so it cannot split a line or misdirect the directory parse (post-PR finding F2, fixed).
- **DEBUG logs.** `CommandRunner.run_streaming` logs each stdout line, masked, at DEBUG. The lookup lists each compose container of the host, and it prints each label as a JSON string, which writes a quote or a backslash with an escape. The review of 2026-12-25 (round 2) showed that the mask of each line then missed a secret value with a quote or a backslash. The lookup now passes `log_stdout=False`: its stdout lines are not logged (stderr is still logged, masked). The command line itself is still logged at DEBUG.
- **A container of another deployment that has the same real path** (a deployment directory that is a symlink to the directory of another deployment) is found, as the #902 real-path lookup found it. The docs already tell the user to check each container before removal.
- **The loop image has no container engine** (`Containerfile`: no `docker`, no `podman`), so the probes can run only on the host. Loop 1 ran them there (see "Measured"). The unit tests and the guard mutants are the proof in the loop.

## Test oracle (issue acceptance criteria)

| Criterion of #907 | Proof |
|---|---|
| Lookup prints `old-chatbot nr-override <alias>/archi-alpha` with `<alias>` a real symlink to `ARCHI_DIR`: `delete_deployment("alpha", ...)` raises `ForeignProjectError` naming both, no `down`, directory stays; fails on the PR #904 code | `test_delete_refuses_a_container_made_through_another_spelling[docker,podman]`: on `origin/dev`, `Failed: DID NOT RAISE ForeignProjectError` (both cases) |
| A container of `archi-beta` is not returned for `archi-alpha` | `test_a_container_of_another_deployment_directory_is_not_returned[docker,podman]` |
| A working directory with a space parses (name, project and directory intact) | `test_a_lookup_line_splits_into_name_project_and_directory[space]`, `test_a_working_directory_with_a_space_is_found` |
| The existing #902 tests pass with the new command | the 6 files of the issue's Plan step 3 give `142 passed` after the patches |
| The host probe returns the container with the new code; the probe container is removed | "Measured" below; Loop 1 removed every probe container, network and directory, and checked that none is left |
| The gate exits 0 | the hook of the task 1.1 commit; Loop 1 ran the full gate on the staged patches (exit 0) |

## Guard mutants

Each mutant was applied alone to the patched `deployment_manager.py`, then `tests/unit/test_deployment_manager_foreign_project.py` and `tests/unit/test_force_teardown_foreign_refusal.py` ran (80 tests). Each mutant failed at least one named test:

| Mutant | Failed | A test that fails |
|---|---|---|
| M1 compare the label as given, not its real path | 2 | `test_delete_refuses_a_container_made_through_another_spelling` |
| M2 accept a line with no absolute directory | 3 | `test_a_lookup_line_splits_into_name_project_and_directory[no-directory]` |
| M3 strip the line before the parse | 0 | none: equivalent with quoted fields (re-measured 2026-12-25; no engine prints whitespace outside the quotes) |
| M4 split at the first two spaces (the first staged parser) | 8 | `test_a_project_with_a_space_is_found` |
| M5 drop the empty-name check | 1 | `test_a_lookup_line_splits_into_name_project_and_directory[no-name]` |
| M6 drop the project comparison | 10 | `test_only_the_containers_of_another_project_are_returned` |
| M7 drop the dedupe | 2 | `test_a_symlinked_directory_is_found_by_its_path_and_its_real_path` |
| M8 ignore a non-zero exit code | 2 | `test_a_failed_lookup_warns_once_and_finds_no_container` |
| M9 let a lookup exception through | 1 | `test_a_failed_lookup_warns_and_delete_goes_on[exception]` |
| M10 use the deployment directory as given, not its real path | 2 | `test_a_symlinked_directory_is_found_by_its_path_and_its_real_path` |
| M11 another listing command in the message | 31 | `test_delete_refuses_a_container_made_through_another_spelling` |
| M12 drop the directory sentence of the message | 31 | `test_delete_refuses_a_container_made_through_another_spelling` |
| M13 let `os.path.realpath` raise `ValueError` | 1 | `test_an_odd_label_of_another_directory_does_not_stop_the_lookup` |
| M14 drop the exact match in engine text | 1 | `test_a_path_that_is_not_utf8_is_found_as_the_engine_stores_it` |
| M15 keep the surrogates in `label_text` (no U+FFFD) | 3 | `test_a_path_that_is_not_utf8_is_found_as_the_engine_stores_it` |
| M16 split the output with `splitlines()` | 1 | `test_a_deployment_directory_with_a_line_separator_is_found[nel]` |
| M17 no `encoding="utf-8"` in the lookup | 3 | `test_foreign_lookup_locale.py::test_a_non_ascii_container_before_it_does_not_hide_the_foreign_one` |
| M18 real path of the label as given (no file system form) | 1 | `test_foreign_lookup_locale.py::test_a_non_ascii_symlink_spelling_of_the_directory_is_found` |
| M19 strict UTF-8 in `run_streaming` (no `errors="replace"`) | 1 | `test_foreign_lookup_locale.py::test_the_runner_decodes_utf8_with_replacement_when_asked` |

Rows M3 and M15-M19 were measured on 2026-12-25 (issue #910) with `test_deployment_manager_foreign_project.py`, `test_force_teardown_foreign_refusal.py` and `test_foreign_lookup_locale.py` (104 tests).

Not mutated: the `OSError` half of `except (OSError, ValueError)`. On Python 3.11 `os.path.realpath` does not raise `OSError` (a refuter checked a missing path, an unreadable parent and a symlink loop), so no test can reach it; it stays as a guard for other Python versions.

## Refuter pass (ultracode, Loop 1)

Three independent refuters (assumptions versus code, failure modes, missed cases) read the first version of this plan, the old code and the staged code, and ran tests and real-engine probes. 17 findings, 12 distinct; each was checked against the code before it changed the plan:

- Fixed in the patches: a NUL in a label raised `ValueError` (D2 step 3); `splitlines()` split at U+2028 and other characters (D1); a path that is not UTF-8 lost the #902 match (D2 step 1); a project with a space (podman-compose `-p`) was skipped (D1); no test fed a label of a gone directory (the odd-label test).
- Fixed in the plan text: D6 did not cover the tests and the spec of PR #908 (3 confirmed by merge); the docs claimed that "another path to the same directory" is found (bind mount and case are not); the Test oracle said that the probe container was removed before it was (Loop 1 then removed it, its network, and an empty podman pod `pod_ab` that podman-compose left).
- Recorded in "Risks / Trade-offs": a changed symlink; a hung network mount that Ctrl-C does not stop (plausible, not reproduced).
- Held up (selected): the patch sums and the red and green totals; the key-only filter on both engines; an empty project label prints as an empty field on both engines; 25 spellings of `ARCHI_DIR` and of the label (relative, trailing slash, `sub/..`, leading `//`, alias) all refuse; Docker Compose cleans a `..` in the `-f` path before it writes the label; `podman compose` on this host delegates to Docker Compose 5.6.1; the 34-file total is the same in the loop image.

## Measured (Loop 1, 2026-12-25, `origin/dev` `909f19ae`, host)

Built in a detached scratch worktree of `origin/dev`. Docker 29.9.2, Docker Compose 5.6.1, podman 6.1.4, podman-compose 1.4.0, Python 3.11.15, black 24.10.0, isort 6.0.1.

```
b8b6db291eaa8787872fce1c5f9d888600d1c02b151742f4b41b523a758cb9ac  A-tests.diff
d4abab3605ab6a3c8e7c4a1c6213e5493f6d8f25da36e92764fdac59436fc4b8  B-working-dir-realpath.diff
```

- Before any patch, the 6 files of the issue's Plan step 3 gave `115 passed`.
- After A only, the same 6 files gave `70 failed, 72 passed`: 58 `AssertionError` (the command text changed), 10 `AttributeError: module 'src.cli.managers.deployment_manager' has no attribute 'parse_container_line'` (the 10 cases of `test_a_lookup_line_splits_into_name_project_and_directory`), and 2 `Failed: DID NOT RAISE ForeignProjectError` (`test_delete_refuses_a_container_made_through_another_spelling[docker]` and `[podman]`).
- After A and B: `142 passed`. The 34 test files that name the touched code gave `946 passed, 1 skipped` in the host checkout (34 = `grep -l "cli_main\|deployment_name\|DeploymentManager\|deployment_manager\|handle_existing_deployment\|CommandRunner\|command_runner" tests/unit/*.py`). `black --check` and `isort --check-only` were clean on the 3 Python files.
- The full gate on the staged A+B tree in the host checkout: `8957 passed, 60 skipped, 1 xfailed`; diff coverage 100 % (37 lines, `deployment_manager.py`); exit 0.
- Real-engine probes, `foreign_project_containers` on `origin/dev` and with A and B, all made and removed by Loop 1:

  | Probe | `origin/dev` | A and B |
  |---|---|---|
  | Docker: `COMPOSE_PROJECT_NAME=<p> docker compose -f <tmp>/alias/archi-alpha/compose.yaml create`, lookup through `<tmp>/real/archi-alpha` (issue "Context you need" steps 1-3) | `[]` | the container |
  | Docker: the same, lookup through `<tmp>/alias/archi-alpha` | the container | the container |
  | podman: a container with the two compose labels and the directory `<tmp>/alias/archi-alpha`, lookup through `<tmp>/real/archi-alpha` | `[]` | the container |
  | Docker: plus a label `/tmp/elsewhere<U+2028>ghost nr907-phantom <tmp>/real/archi-alpha` and a label with a NUL (Docker API) | no `ghost`, no error | no `ghost`, no error |
  | Docker: a deployment path with the byte `\xff` | the container | the container |
  | podman: the project label `a b` | the container | the container |

- A project name with a space: `COMPOSE_PROJECT_NAME='a b' docker compose ... config --quiet` printed `invalid project name "a b": must consist only of lowercase alphanumeric characters, hyphens, and underscores as well as start with a letter or number`; `COMPOSE_PROJECT_NAME='a b' podman-compose -f compose.yaml up --no-start` made a container with the project label `ab`.
- `docker ps -a --filter label=com.docker.compose.project.working_dir --format '<the format of D1>'` and the same `podman ps -a` printed `nr907-ws nr907-ws /tmp/nr907/archi-alpha $` under `cat -A` for a label with a trailing space: the space is kept.
