## Context

Issue #912 is the source. It gives the defect, the 3 tests, and the acceptance criteria, and it says "Any design is acceptable if it obeys the acceptance criteria". Its two constraints hold: `mask_secret_values` (`src/cli/utils/redaction.py:70`) does not change, and the two #908 tests stay green. PR #909 merged after the issue was filed (`origin/dev` `91ea50cd`). It added `encoding` and `log_stdout` to `run_streaming` and did not change `_masked_command` (lines 24-37 are the same on `e94de7b5` and `91ea50cd`). Line numbers are on `origin/dev` `91ea50cd` unless a line says "patched".

- `_masked_command(command_str, command_list, redact)` (`command_runner.py:24-37`). `run_streaming` calls it once (`:115`) and uses the result for the DEBUG `Executing command:` line (`:116`) and for `subprocess.TimeoutExpired(masked_command, timeout)` (`:178`). The foreign-container lookup puts `str()` of that error in its WARNING (`deployment_manager.py:281-288`; `error_text` returns `str(e)` for an error that is not an `OSError`, `:143-144`) and masks the whole WARNING again.
- `redact` is already `secret_values_to_mask(redact)` (`:110`): distinct values, each stripped, 8 characters or more, longest first, plus each line of a multi-line value.
- `run_simple` (`:44-73`) logs `mask_secret_values(command_str, redact)` only. No caller in `src/` passes `redact` to it (`grep -rn "run_simple(" src/`: 4 calls in `volume_manager.py`, none with `redact`).
- Reachability (issue "Reachability in archi"): `DeploymentManager._compose` builds `f"{self.compose_tool} -f {compose_file} -p {project}"` (`deployment_manager.py:241`) with the path not quoted, so a value with a space in the path spans two arguments. The project rule is that each secret value is masked in each log line and error (`openspec/changes/fix-issue-905-lookup-time-limit/specs/cli-deployment-names/spec.md`).

## Goals / Non-Goals

**Goals:**
- The logged command and the time-limit error show no character of an occurrence of a `redact` value that the mask of the raw command string hides, also of a value that spans two arguments.
- The #908 fix stays: a value that an argument holds is masked, also when shell quoting writes it in another form in the raw string.
- A command in which `_masked_arguments` finds no value logs the same text as before, byte for byte.

**Non-Goals:**
- A change of `mask_secret_values` or of any of its callers (about 27 call sites in `src/`, with `DeploymentManager._mask`). Issue constraint.
- The escaped spellings of a value in output text (JSON, `repr()`, Go `%q`): issue #913. The two issues do not depend on each other.
- `run_simple`. It does not quote the command again, so the defect of #912 is not there, and no caller passes `redact` to it.
- The other log lines that show a deployment path. `start_deployment` logs `Starting compose deployment from <dir>` and `Using compose file: <file>` with no mask (`deployment_manager.py:336-337`), and the `-p` project name (`normalize_project_name(deployment_dir.name)`, `:240`) holds a value in the path with its spaces removed, which no mask finds. The Loop-1 review measured both (a directory `archi-pw alpha123 bravo456`). They are older than #905 and not in the issue; a human decides whether to file them.
- A docs change. `docs/docs/cli_reference.md:83` describes the mask of compose output and does not describe the text of the logged command.

## Decisions

### D1. Mask the arguments together, in the text of the arguments joined with one space

`_masked_arguments(command_list, redact, command_str)` (patched `command_runner.py:36-71`) joins the arguments with one space. For each value, it finds every occurrence (overlaps too) of the value as it is. If `command_str` holds the value, it also finds every occurrence of the value with each run of space, tab, CR and LF as one space (`_SPLIT_WHITESPACE`, patched `:30`, the characters of `shlex.whitespace`). It marks each character of each occurrence. Then, in each argument, each run of marked characters becomes one `[REDACTED]`. A value that spans two arguments thus becomes one marker in each of them, and the characters of an argument outside the value stay (test `test_each_part_of_a_value_across_arguments_becomes_a_marker`: `echo 'pre-[REDACTED]' '[REDACTED]-post' '[REDACTED]'`).

Why the joined text finds each occurrence of a value in the raw string: take a value with no quote and no backslash (D3 handles the others), at an occurrence in `command_str`.
- If the occurrence is inside one quoted part, shlex copies its characters as they are into one argument. A quote character would end the part, and the value has none. So the value as it is occurs in the joined text.
- If the occurrence is outside quotes, shlex copies each character as it is, except that each run of space, tab, CR and LF ends an argument (a backslash before the occurrence escapes a character outside it). The value is stripped, so it does not start or end with such a run. So the value with each run as one space occurs in the joined text, across the arguments.
- A value with no quote can not be partly inside and partly outside a quoted part, because the quote character is between them.

In posix mode `shlex.split` treats only `'`, `"`, `\` and `shlex.whitespace` in a special way (no comments, no punctuation characters), so this covers every change that shlex can make. The whitespace spelling is needed only for a value that `command_str` holds, so the helper looks for it only then; a value that only that spelling matches, and that the raw string does not hold, does not change the output (test `test_a_command_with_no_value_is_logged_as_written[only-the-one-space-form-of-a-value-not-in-the-command]`). The last step quotes the masked arguments with `shlex.join` and masks that text again, as before.

The issue's own option (build the re-quoted text, check it, and return the raw mask if the check fails) was not chosen. The raw mask misses a value that `shlex.quote` changes inside one argument (#908). So when one command holds that value and a value across arguments that needs new quotes (a `$`, for example), the fallback shows the first value: `echo '/srv/ab'"'"'cd-0123456789/x' [REDACTED]` (triage of 2026-12-27; test `test_a_quoted_value_and_a_value_across_arguments_are_both_masked`, guard mutant M9). D1 masks both kinds in one pass. The older test `test_a_value_across_arguments_is_masked_with_a_quoted_one` does not show this, because its value across arguments needs no new quotes.

### D2. No value found in the arguments: the raw mask, as before

If `_masked_arguments` changes no argument, `_masked_command` returns `mask_secret_values(command_str, redact)` (patched `:89-90`), as the old code did when no argument changed. This keeps the logged text of such a command byte for byte, also a command that is not in `shlex.join` form (test `test_a_command_with_no_value_is_logged_as_written[not-in-shlex-join-form]`, guard mutant M3). It is safe: a value that the raw string holds and that the arguments do not hold (a backslash that shlex removes) is masked in the raw text (test `test_with_no_value_in_the_arguments_the_raw_command_is_masked`). A value that an argument holds is found by D1, so it does not reach this branch.

The non-POSIX branch (`os.name != "posix"`) returns the raw mask, as before (patched `:86-87`).

### D3. A value with a quote or a backslash in the raw string: fail closed

If `_masked_arguments` changed an argument, and a value that occurs in `command_str` contains `'`, `"` or `\` (`_SHELL_SYNTAX`, patched `:33`), `_masked_command` returns `[REDACTED]` only (patched `:91-95`).

Shell syntax in such a value can make shlex give the arguments another form of it: `echo ab\cd-0123456789 other-secret` gives the argument `abcd-0123456789`, so D1 does not find the value, and D1 alone logged `echo abcd-0123456789 '[REDACTED]'` (guard mutant M2; the Loop-1 review measured 1,343 leaks in 400,000 random commands with D3 removed). The raw mask hides that value but can miss a value that shell quoting changes in another argument (#908). No text built from either form hides both in every case, so the result hides the whole command.

This is a log line and an error text, so a loss of detail is better than a leak. In archi the case needs a secret value with a quote or a backslash inside a command string. The command strings of `deployment_manager.py` hold paths, a compose file, a project name, flags (`:350`), service names (`:432`) and image IDs from compose output (`:587`). A narrower rule needs a proof that each raw occurrence maps to an occurrence in the arguments, and shell syntax prevents that proof.

### D4. The tests

`tests/unit/test_command_runner_masked_command.py` (new, 10 functions, 13 tests). The 3 tests of the issue's plan are the 2 parameters of `test_the_logged_command_masks_a_value_across_two_arguments` (the real `run_streaming`, `caplog` at DEBUG on `src.cli.utils.command_runner`, exactly one `Executing command:` record) and `test_the_time_limit_error_masks_a_value_across_two_arguments` (the real runner, `timeout=0.3`). The other 8 functions call `_masked_command` with `shlex.split(command)` and `secret_values_to_mask(redact)`, as `run_streaming` does. Five tests pass before the change too: they pin behavior that must stay, and each one kills a guard mutant (`test_a_value_with_a_tab_inside_one_argument_is_masked` M6, `test_each_occurrence_of_a_value_is_masked` M7, `test_with_no_value_in_the_arguments_the_raw_command_is_masked` M3, and the 2 parameters of `test_a_command_with_no_value_is_logged_as_written` M3, M6, M8). The issue plan put the tests in `tests/unit/test_command_runner_timeout.py`; a new file keeps that file on the time limit and holds the D1-D3 tests together. No existing test changes.

## Risks / Trade-offs

- **More markers.** A value across arguments shows as one `[REDACTED]` in each argument, and shell quoting adds quotes: `echo '[REDACTED]' '[REDACTED]' '[REDACTED]'` for the first row of the issue (the raw mask gave `echo [REDACTED] [REDACTED]`). Two values side by side in one argument now show one marker, not two (`echo '[REDACTED]' x` for `echo alpha1234bravo4567 x`). No test pins the old forms.
- **More masked text.** The joined text has one space between arguments, so a value can match there when the raw string had other text between the arguments (for example `alpha123 'bravo456'` for the value `alpha123 bravo456`). The result then masks more than the raw mask, never less. The whitespace spelling of a value that the raw string holds can be shorter than 8 characters (`ab      c`); it is looked for in this one command only.
- **The whole command can be `[REDACTED]` (D3).** The DEBUG line and the time-limit error then do not name the command. The time-limit WARNING of the lookup still names the directory (`Could not list the containers of <dir>: Command '[REDACTED]' timed out after 15 seconds`). Such a value written in single quotes (`'pa\ss-0123456789'`) also gives `[REDACTED]`, though D1 alone would mask it.
- **A value that holds the quote syntax of `shlex.join`.** The old code masked its own re-quoted text, so it could hide a value that holds `' ` exactly as `shlex.join` writes it between two arguments (`alpha123' bravo456`); the raw mask does not hide it, and the patched code does not either. The guarantee is relative to the raw mask. The Loop-1 review found 0 such cases in 600,000 random commands and built one by hand.
- **Cost on a very long argument.** The helper marks characters one by one. A real 141 KB command with 4,000 arguments and 50 values took 10.9 ms (old code: 96.2 ms). Only an artificial repeated input is slow (one 128 KiB argument of `a` with a 4,000-character value of `a`: 2.64 s).
- **No container engine in the loop image.** The tests use `echo` and `sh` only, so the loop image runs them all.

## Test oracle (issue acceptance criteria)

| Acceptance criterion of #912 | Proof |
|---|---|
| The 3 new tests fail on `origin/dev` and pass after the change | Patch A alone: `8 failed, 26 passed` on the 3 runner test files, the 3 issue tests among the 8. A and B: `34 passed` ("Measured"). |
| Both table rows: the `Executing command:` record holds neither `alpha123` nor `bravo456` | `test_the_logged_command_masks_a_value_across_two_arguments[shell-quoting-changes-the-second-argument]` and `[a-shorter-value-inside-the-longer-one]` |
| `str()` of the `TimeoutExpired` of `sh -c 'sleep 5' alpha123 bravo456$ other-secret` (`timeout=0.3`) holds neither | `test_the_time_limit_error_masks_a_value_across_two_arguments` |
| The two #908 tests still pass | `test_the_time_limit_error_masks_a_value_that_shell_quoting_changes` and `test_a_value_across_arguments_is_masked_with_a_quoted_one`, in the `34 passed` |
| Full gate on the PR head, diff coverage of 80 % or more | The pre-commit hook of task 1.1. Only patched `:87` (the non-POSIX return) is not run by the tests. |

## Guard mutants

Each mutant is one edit of patched `command_runner.py`, run on the 3 runner test files (`34` tests). Measured by Loop 1 in a scratch worktree of `origin/dev` `91ea50cd` with A and B applied.

| Mutant | Edit | Result |
|---|---|---|
| M1 | look for the value as it is only (no whitespace spelling) | `2 failed`: `test_a_value_whose_space_is_not_one_space_is_masked[  ]` and `[\t]` |
| M2 | no fail-closed return (`return REDACTED` becomes `pass`) | `1 failed`: `test_a_value_that_shell_syntax_changes_fails_closed` |
| M3 | no raw-mask return when no argument changed | `2 failed`: `test_with_no_value_in_the_arguments_the_raw_command_is_masked`, `test_a_command_with_no_value_is_logged_as_written[not-in-shlex-join-form]` |
| M4 | one marker per character (`elif not previous:` becomes `else:`) | `5 failed`: `test_each_part_of_a_value_across_arguments_becomes_a_marker`, `test_a_quoted_value_and_a_value_across_arguments_are_both_masked`, and 3 tests of `test_command_runner_timeout.py` |
| M5 | no step over the joining space (`offset += len(argument)`) | `5 failed`: the same 5 tests |
| M6 | look for the whitespace spelling only | `2 failed`: `test_a_value_with_a_tab_inside_one_argument_is_masked`, `test_a_command_with_no_value_is_logged_as_written[only-the-one-space-form-of-a-value-not-in-the-command]` |
| M7 | mask the first occurrence of each spelling only | `1 failed`: `test_each_occurrence_of_a_value_is_masked` |
| M8 | look for the whitespace spelling of every value, also one that `command_str` does not hold | `1 failed`: `test_a_command_with_no_value_is_logged_as_written[only-the-one-space-form-of-a-value-not-in-the-command]` |
| M9 | the issue's option: the old per-argument mask and join, and the raw mask if a word of a value of `command_str` shows | `3 failed`: `test_each_part_of_a_value_across_arguments_becomes_a_marker`, `test_a_quoted_value_and_a_value_across_arguments_are_both_masked`, `test_a_value_that_shell_syntax_changes_fails_closed` |

## Loop-1 review (ultracode, 2026-12-27)

Three independent refuters read the first version of this change: claims against the code, failure modes, and missed cases. They fuzzed about 2,000,000 random commands (quotes, backslashes, escapes, tabs, CR, `\x0b`, `\xa0`, `$`, `#`, overlapping and repeated values) and found no case where the patched code shows a value that the raw mask hides, or a value that an argument holds. All base and patched anchors, totals, SHA-256 sums and grep expectations held. Their confirmed findings, all fixed in this version:
- [medium] Two wrong versions passed all tests (look for the whitespace spelling only; mask the first occurrence only). Fixed: 2 tests, guard mutants M6 and M7.
- [low] The whitespace spelling masked text in a command that holds no value, against the "as before" rule. Fixed: the helper looks for that spelling only for a value that `command_str` holds (M8), and the spec states the rule as the code works.
- [low] D2's "byte for byte" had no test (a re-join mutant passed). Fixed: `test_a_command_with_no_value_is_logged_as_written[not-in-shlex-join-form]` (M3).
- [low] D1 cited a test that does not tell the issue's option from D1. Fixed: the combined test (M9) and the citation.
- [low] Counts: 8 tests, not 9 (now 13); about 27 call sites, not about 40; 2 import edits; the D3 list of what a command string holds.
- Recorded, not changed: the `shlex.join` quote-syntax value and the cost on a long repeated argument (Risks), and the unmasked path in other log lines (Non-Goals).

## Measured (Loop 1, 2026-12-27, `origin/dev` `91ea50cd`, host)

- Repro with the real `run_streaming` on `91ea50cd`: `echo alpha123 'bravo456$' '[REDACTED]'`, `echo alpha123 '[REDACTED]'`, and `Command 'sh -c 'sleep 5' alpha123 'bravo456$' '[REDACTED]'' timed out after 0.3 seconds` (the issue's 3 cases, also on `91ea50cd`).
- More leaks of `_masked_command` on `91ea50cd`, found by the new tests: `echo alpha123  bravo456 other-secret` (two spaces) and the same with a tab log `echo alpha123 bravo456 '[REDACTED]'`; `echo ab\cd-0123456789 other-secret` logs `echo abcd-0123456789 '[REDACTED]'`.
- Patch A alone, on `tests/unit/test_command_runner_masked_command.py tests/unit/test_command_runner_timeout.py tests/unit/test_command_runner_redaction.py`: `8 failed, 26 passed`. All 8 are `AssertionError`, all in the new file: both parameters of `test_the_logged_command_masks_a_value_across_two_arguments`, `test_the_time_limit_error_masks_a_value_across_two_arguments`, `test_each_part_of_a_value_across_arguments_becomes_a_marker`, both parameters of `test_a_value_whose_space_is_not_one_space_is_masked`, `test_a_quoted_value_and_a_value_across_arguments_are_both_masked`, and `test_a_value_that_shell_syntax_changes_fails_closed`.
- Patches A and B: `34 passed`. The 23 test files that name `CommandRunner`, `command_runner`, `DeploymentManager`, `deployment_manager`, `redaction` or `mask_secret_values`: `631 passed`. The first version of the change gave `9015 passed, 60 skipped` on the full `tests/unit/` suite (refuter run); this version adds 5 tests to the new file.
- `black` 24.10.0 and `isort` 6.0.1: both patched files are clean.
- SHA-256: `patches/A-tests.diff` `bf9826d28bfa4a97fdc197110fa422cc0b2bb977d6ff30c6e22a664b5a7836cd`; `patches/B-masked-command.diff` `75b8f0c5dcedfabc8d77432e40abce98f3e9179f58537d79f17e000fcb29383f`; patched `src/cli/utils/command_runner.py` `563c8faeb0d36d15c950004e89941b2f6c7d0fa7043e3cff1ddac43edcf70d81`.

## Post-PR review (ultracode wrap-up, 2026-12-27, PR #914 head `05cdb0f1`)

Three finders read the PR diff (correctness, the issue's acceptance criteria, regression risk for the callers). Two refuters checked each finding, one by reading the code and one by running the repro. Result: 5 findings, 5 distinct, 4 confirmed by both refuters, 1 refuted, 0 disputed, 0 unverified. The regression finder found nothing. No finder found a leak in the code of the PR.
- **P1 [medium], confirmed.** The quote part of the fail-closed rule (D3) has no test. `test_a_value_that_shell_syntax_changes_fails_closed` uses a backslash only. With `_SHELL_SYNTAX = ("\\",)`, `echo x'abc-0123456789'y other-secret` logs `echo xabc-0123456789y '[REDACTED]'` and all 34 tests pass.
- **P2 [low], confirmed.** The CR and LF part of the whitespace spelling (D1) has no test. The tests use two spaces and a tab. With `_SPLIT_WHITESPACE = re.compile(r"[ \t]+")`, `echo abcdefg<LF>hijklmn other-secret` logs `echo abcdefg hijklmn '[REDACTED]'` and all 34 tests pass. Each line has 7 characters, so `secret_values_to_mask` does not keep a line as a value of its own.
- **P3 [low], confirmed.** Overlapping occurrences (D1, "overlaps too") have no test. With the search restart at `start + len(spelling)`, `echo ababababab other-secret` with the value `abababab` logs `echo '[REDACTED]ab' '[REDACTED]'` and all 34 tests pass.
- **P4 [low], confirmed.** The `_masked_command` docstring states its two rules wrongly. It says "If no argument holds a value, the masked string is returned as is", but a value across two arguments is in no argument and the code still masks the arguments (the condition is that `_masked_arguments` changes no argument). It says that a value with a quote or a backslash gives `[REDACTED]`, but only when an argument was masked. The spec states both rules correctly.
- **Refuted (ground: not a defect).** The masked command shows one marker in each argument, so it shows how many words a multi-word value has (`echo correct horse battery staple` gives 4 markers; the raw mask gives 1). No character of the value shows, the spec scenario requires this form, and the PR body lists it under "More markers".

Patch C (`patches/C-post-pr-findings.diff`) closes P1-P4: 3 test functions (5 tests) and 3 docstring lines. Measured on a `git worktree add --detach` of `05cdb0f1`:

| Mutant | Edit | Result with C |
|---|---|---|
| M10 | `_SHELL_SYNTAX = ("\\",)` | `2 failed`: both parameters of `test_a_value_with_a_quote_fails_closed` |
| M10a | no `'` in `_SHELL_SYNTAX` | `1 failed`: `test_a_value_with_a_quote_fails_closed[']` |
| M10b | no `"` in `_SHELL_SYNTAX` | `1 failed`: `test_a_value_with_a_quote_fails_closed["]` |
| M11 | `_SPLIT_WHITESPACE = re.compile(r"[ \t]+")` | `2 failed`: both parameters of `test_a_value_whose_space_is_a_line_break_is_masked` |
| M11a | no CR in `_SPLIT_WHITESPACE` | `1 failed`: its `[\r]` parameter |
| M11b | no LF in `_SPLIT_WHITESPACE` | `1 failed`: its `[\n]` parameter |
| M12 | search restart at `start + len(spelling)` | `1 failed`: `test_overlapping_occurrences_of_a_value_are_all_masked` |

Without C, M10, M11 and M12 each give `34 passed` on the 3 runner test files. With C: the 3 runner test files give `39 passed`; the 23 related test files give `636 passed`. `black` 24.10.0 and `isort` 6.0.1 are clean on both files. `git apply --check -p1` passes on `05cdb0f1`, and the 2 patched files are byte-equal to the files that the mutants ran on.
- SHA-256: `patches/C-post-pr-findings.diff` `7f75afa8f8f364f8626160a1a598a0f8bdd5831aaf4b98d03a63e92d8856947c`; patched `src/cli/utils/command_runner.py` `171c40dd8e7c09340923bff0e43f87a61fde124c9f6b3f8e265f006d4b0fce7a`; patched `tests/unit/test_command_runner_masked_command.py` `a1508d40e63621b809283e18101b2ab89e6c27f2f2a63fd9838340bd3247baac`.

## Nightly review (4AM, 2026-12-27, PR #914 head `14efbaa8`)

A synchronous Codex adversarial pass on the PR head gave 2 findings.
- **[high], fixed.** The whitespace spelling of D1 was looked for only for a value that `command_str` holds as written. A quote of the command can stand between two parts of a value, so the raw string does not hold it: `true 'abcdefg'<LF>hijklmn other-secret` logged `true abcdefg hijklmn '[REDACTED]'`, and `true 'abcdefg'<LF>hijklmn` alone was logged as written. Each part has 7 characters, so no part is a value of its own. The proof under D1 covers an occurrence of the value in `command_str`, not a value that a quote splits. With one space between the parts the raw spelling already matched the joined text, so only a run of 2 or more spaces, a tab, CR or LF showed the value. Fix: `_unquoted(command_str)` reads the command with the shlex lexer of `shlex.split`, but with no whitespace, so the quotes and escapes go and each run of whitespace stays. The whitespace spelling is looked for if `command_str` or that text holds the value. The scenario "a command with no value is logged as written" still holds: `echo alpha123 bravo456` holds no run of 2 spaces after shlex either. Test `test_a_value_with_a_quoted_part_across_arguments_is_masked` (4 cases) and the runner test `test_the_logged_command_masks_a_value_with_a_quoted_part`: `5 failed, 18 passed` before the fix, all `AssertionError`.
- **[medium], not changed.** With `redact=["blue  up"]`, `docker compose --project-name 'blue ' up` logs `'[REDACTED]' '[REDACTED]'`. The arguments `blue ` and `up` are what the shell gives for that value written with a quote inside it, and they show each character of it. Text cannot tell this from a match by chance, and a mask that keeps the trailing space apart from the separator shows the value in the first case. The cost is the name of the operation in a DEBUG line (see "More markers").

Mutants of the fix, on the 3 runner test files (`44` tests): the old guard (`value in command_str` only) gives `5 failed`; a lexer that splits at whitespace gives `5 failed`; the whitespace spelling for every value (M8) gives `1 failed` (the scenario above). The guard `value in _unquoted(command_str)` alone gives `44 passed`: for a value with no quote and no backslash the two checks agree, because shlex copies such a value as it is. The `or` keeps every case of the old guard.

### Round 2 (synchronous Codex adversarial pass on `3a66399e`)

- **[high], fixed.** A value whose whitespace is partly in quotes: `true 'abcdefg<LF>hijklmn'<LF>opqrstu` was logged as written. The first line break stays in the argument and the second becomes the joining space, so neither the value nor its one-space spelling is in the joined text.
- **[medium], fixed as a leak.** Codex read `true abcdefg<tab>''<tab>hijklmn abcdefg hijklmn` (value `abcdefg<tab><tab>hijklmn`) as a mask of an unrelated pair. The real defect was the first occurrence: the empty argument adds a joining space, so the text `abcdefg  hijklmn` did not match the one-space spelling, and `true abcdefg '' hijklmn` showed the value. The second pair shows each character of the value, so it is masked too (as in the round-1 [medium] finding).
- Fix: for a value that `command_str` or `_unquoted(command_str)` holds, each run of whitespace of the value matches any run of whitespace in the joined text (`[ \t\r\n]+`), not one space. A run in quotes, a joining space, and the extra joining space of an empty argument are all whitespace, and shlex removes the quotes between them. The scenario "a command with no value is logged as written" still holds, because the guard is unchanged.
- Tests: `test_a_value_with_quoted_and_unquoted_whitespace_is_masked` (3 cases) and `test_the_time_limit_error_masks_a_value_with_quoted_and_unquoted_whitespace`: `4 failed, 23 passed` on the masked-command file before the fix, all `AssertionError`; the 3 runner test files give `48 passed` after it.
- Mutants on the 3 runner test files (48 tests): the old rule (the value or its one-space spelling) `4 failed`; the whitespace rule for every value (M8) `1 failed`; the raw guard only `9 failed`; one whitespace character per run `2 failed`; the search restart after the match `1 failed`; the unquoted guard only `48 passed` (equivalent, see above).
