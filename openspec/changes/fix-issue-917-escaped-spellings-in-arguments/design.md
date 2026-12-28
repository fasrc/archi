## Context

Issue #917 is the source. Its precondition holds: PR #914 (#912) merged as `15cf5e65` and PR #916 (#913) as `2a67c329`, the `origin/dev` tip. Line numbers are on `2a67c329` unless a line says "patched".

- `run_streaming` masks its command once: `redact = secret_values_to_mask(redact)` (`command_runner.py:190`), then `masked_command = _masked_command(command_str, command_list, redact)` (`:195`). It logs that text at DEBUG (`:196`) and puts it in `subprocess.TimeoutExpired` (`:258`). `run_simple` logs `mask_secret_values(command_str, redact)` (`:135`) and does not call `_masked_command`.
- `_masked_command` (`:95-117`): `plain = mask_secret_values(command_str, redact)`; off POSIX it returns `plain`. It calls `_masked_arguments`; if no argument changed it returns `plain`. Else, if a value that `command_str` holds contains `'`, `"` or `\` (`_SHELL_SYNTAX`, `:33`), it returns `[REDACTED]` (#912 design D3, "fail closed"). Else it returns `mask_secret_values(shlex.join(masked), redact)`.
- `_masked_arguments` (`:50-92`) joins the arguments with one space. For each value it builds one regular expression: if `command_str` or `_unquoted(command_str)` (`:36-47`) holds the value, each run of whitespace of the value matches any run of whitespace (`_SPLIT_WHITESPACE`, `:30`); else the value is matched as it is. It marks each match (overlaps too) and makes each run of marked characters in an argument one `[REDACTED]`.
- `escaped_spellings(value)` (`redaction.py:72-94`) returns the value and up to 4 more texts: each backslash doubled, and each kind of quote with or without a backslash before it. It returns the value first (`dict.fromkeys` keeps the order). Each spelling other than the value holds a backslash. `mask_secret_values` (`:97-135`) masks each spelling of each value since #916.

The issue's measured table holds on `2a67c329`: the probe of its Commands section prints `echo "pa\\\\ss-0123456789"`, and the D5 example `echo abc  def12345 'ab\\cd-0123456789'` prints `echo '[REDACTED]' '[REDACTED]' '[REDACTED]'`.

## Goals / Non-Goals

**Goals:**
- The logged command and the time-limit error of `run_streaming` show no character of a command argument that holds an escaped spelling of a `redact` value (JSON, Go `%q`, `repr()`, the doubled form), also next to a value that spans two arguments and also when the spelling spans two arguments.
- The change shows no value that `origin/dev` hides (measured by three random comparisons, design "Measured").
- The issue's two acceptance probes print `echo '[REDACTED]'` and `echo '[REDACTED]' '[REDACTED]' '[REDACTED]'`.
- A command in which no spelling of any value is found logs the same text as before, byte for byte.

**Non-Goals:**
- A change of `redaction.py`, `escaped_spellings` or `mask_secret_values` (issue constraint). A value with a control character (Docker prints a tab as `\t`) is issue #918.
- A change of the #912 fail-closed rule for the value itself (D3 keeps it as it is). It also fires for a value in single quotes whose form shlex keeps (#912 design "Risks / Trade-offs").
- A raw value with an unmatched quote, which changes how shlex reads the rest of the command, so that the arguments and the raw text hold no spelling of a later value. Both `origin/dev` and the patched code show the same text then (design "Risks / Trade-offs").
- `run_simple`, the docs, and the other log lines of `deployment_manager.py`.

## Decisions

### D1. Look for each escaped spelling in the joined arguments

In `_masked_arguments`, the loop over the values gets an inner loop over `escaped_spellings(value)` (patched `command_runner.py:127-141`). Each spelling gets the same regular expression and marking as the value had. The issue's Plan step 2 asks for this. `escaped_spellings` returns the value first, so for a value with no backslash and no quote the loop runs once, as before.

### D2. The whitespace rule: per value, when the command holds any spelling of it

The issue's Plan says "keep the guard on the value". Patched `:129` widens it: `held` is true if `command_str` or `_unquoted(command_str)` holds any spelling of the value, and then each spelling of the value gets the free-whitespace pattern.

- Why not the value only (guard mutant M1): for the value `pa\ss  word-01234` (two spaces) and the command `echo 'pa\\ss'  word-01234`, the arguments are `pa\\ss` and `word-01234`. The command holds the doubled spelling, not the value, so a guard on the value matches the spelling with two spaces only, and the joined text has one. The command is logged as written on `origin/dev` and with M1; with D2 it is `echo '[REDACTED]' '[REDACTED]'` (test `test_the_escaped_spelling_of_a_value_across_two_arguments_is_masked`, 2 cases).
- Why not a guard per spelling (M2): the #912 rule is "if the command holds the value, look for its whitespace form everywhere". A spelling is the value in another form, so the rule is per value. `echo ab\"cd\ \ e-0123 'ab\"cd'<TAB>e-0123` with the value `ab"cd  e-0123`: shlex gives the value in the first argument, and the second and third hold the escaped spelling with a tab in place of two spaces. A guard per spelling logs `echo '[REDACTED]' 'ab\"cd' e-0123` (test `test_a_value_in_the_command_masks_each_spelling_with_any_whitespace`).
- The "as before" scenario of #912 stays: if the command holds no spelling of a value, each spelling is matched as it is (M3 fails 2 tests, one of them new: `test_a_command_with_only_the_one_space_form_of_a_spelling_is_logged_as_written`).

### D3. Fail closed when shlex gives an escaped spelling another form

D1 alone opened new leaks. When an argument holds an escaped spelling, it now changes, so `_masked_command` takes its `shlex.join` path where before it returned the raw mask. The raw mask hides each spelling in `command_str` (since #916). On the `shlex.join` path, a spelling in `command_str` that shlex changes into a form that is not a spelling shows. Example, measured: the values `ab"'c'd-0123456789` and `pa\ss-0123456789`, the command `echo ab\"'c'd-0123456789 "pa\\\\ss-0123456789"`. shlex gives the first argument `ab"cd-0123456789` (no spelling of the first value) and the second `pa\\ss-0123456789` (the doubled spelling of the second value). `origin/dev` logs `echo [REDACTED] "pa\\\\ss-0123456789"` (shows the second value); D1 alone logs `echo 'ab"cd-0123456789' '[REDACTED]'` (shows the first value). The random comparison found 96 such cases in 136,753 commands with D1 alone.

The #912 rule (a value in `command_str` with a quote or a backslash gives `[REDACTED]`) does not fire, because the command holds the escaped spelling, not the value. To extend that rule to each spelling (M7) breaks the issue's second acceptance criterion: `echo abc  def12345 'ab\\cd-0123456789'` holds the doubled spelling in single quotes, which shlex keeps, and must give the three markers.

So the rule looks at each occurrence. `_a_spelling_changes(command_str, redact)` (patched `:80-104`) takes each occurrence in `command_str` (overlaps too) of each escaped spelling of each value, other than the value itself. It joins the characters of that occurrence that shlex keeps. If that text is not a spelling of the value, it returns True, and `_masked_command` returns `[REDACTED]` (patched `:186-187`), after the #912 rule. Why the result is safe when the check passes: shlex keeps characters in order, so the kept characters of an occurrence are one run of `_unquoted(command_str)`, and that text is a spelling of the value. The command holds that spelling, so D2 looks for it with free whitespace, and the joined arguments hold it with each run of whitespace as one or more whitespace characters. So D1 marks it. The check is safe, not exact: it can fail closed where D1 alone masks each argument (design "Risks / Trade-offs", refuter finding F2).

`_kept_characters(command_str)` (patched `:51-77`) marks each character that shlex keeps. It follows the posix rules of `shlex.shlex.read_token` with no comment characters, as `shlex.split` and `_unquoted` use them: outside quotes a backslash escapes the next character (the backslash goes, the next character stays); in single quotes each character stays up to the closing quote, a backslash too; in double quotes a backslash before `"` or `\` goes and the next character stays, a backslash before another character stays with it; each opening and closing quote goes. It does not call the lexer, because the lexer gives no positions. A random check of 136,858 parsable commands over `a b \ " ' <space> <tab> <LF> $` found 0 where the kept characters differ from `_unquoted`; a refuter found 0 in 7,083 exhaustive short commands and 145,245 random ones with tab, CR, VT, NUL, `$`, a backtick, `|`, `;` and `é`. The new test file pins 6 cases, among them a backslash in single quotes (refuter finding M1).

The check skips the value itself (patched `:92`, `spellings[1:]`): a value with a quote or a backslash in `command_str` already gives `[REDACTED]` by the #912 rule, and a value with neither is kept whole by shlex. Mutant N7 (check the value too) passes all tests for this reason.

The check runs only on the `shlex.join` path, after `if masked == command_list: return plain`. If no argument is masked, the raw mask hides each spelling in `command_str`, so the text stays as before (test `test_a_changed_spelling_with_no_masked_argument_is_masked_in_the_raw_text`, mutant W10, refuter finding M3).

### D3a. Fail closed when the arguments quoted again hold a spelling with an apostrophe

The refuter pass found a second way that D1 shows a value that `origin/dev` hides (finding F1). `origin/dev` can hide a value only by the last step, `mask_secret_values(shlex.join(masked), redact)`, when the value holds quotes that `shlex.join` writes itself. Example, measured: the command `echo "pa\\\\ss-0123456789" other-secret` (the argument is `pa\\ss-0123456789`), and the values `'pa\\ss-0123456789'` (with its own apostrophes), `pa\ss-01` and `other-secret`. `shlex.join` writes the argument as `'pa\\ss-0123456789'`, so on `origin/dev` the last step finds the first value: `echo [REDACTED] '[REDACTED]'`. With D1 the doubled spelling of `pa\ss-01` masks a part of the argument first, so the text quoted again is `'[REDACTED]23456789'`, the last step finds nothing, and `23456789` shows.

Rule (patched `:188-194`): on the `shlex.join` path, after D3, if `shlex.join(command_list)` holds a spelling of a value that holds an apostrophe, `_masked_command` returns `[REDACTED]`. Why this covers the case: `shlex.join` writes an apostrophe of an argument only as `'"'"'`, and puts each argument that needs quotes in apostrophes. A spelling that `shlex.join(command_list)` holds, but that no one argument holds, must cover one of those apostrophes (or only the one joining space, which D1 handles with the arguments). So it holds an apostrophe. The rule checks each spelling, not the value only (mutant R2: the doubled spelling `'pa\\ss-0123456789'` of the value `'pa\ss-0123456789'` is the case). It does not check a spelling with no apostrophe (mutant R3 fails 10 tests, among them the issue's second acceptance criterion). The refuter's targeted random comparison (seed 5, 72,507 commands, values cut from the text that `shlex.join` writes) gave 12 new leaks without the rule and 0 with it.

The masked arguments quoted again also hold the brackets of each `[REDACTED]` marker, so `origin/dev` can also hide a value by its last step across the bracket of a marker. The second text of D3a (patch D, "Post-PR review") therefore checks a spelling with `'`, `[` or `]`; the first text stays on `'` only (issue #920, "Post-PR review 2").

### D4. The tests

`tests/unit/test_command_runner_masked_command.py` gets 15 test functions (19 cases) at its end, after `test_a_command_with_no_value_is_logged_as_written`; patch A adds them, and `import json` and 2 lines of the module docstring. The file has 18 test functions on `2a67c329` and 33 after A. The new file `tests/unit/test_command_runner_kept_characters.py` (1 function, 6 cases) comes with patch B, because it imports `_kept_characters`, which does not exist before B; in patch A it would make the whole file fail with `ImportError`, not `AssertionError`. So its 6 cases never run red.

| Test (cases) | Red on `2a67c329` | What it pins |
|---|---|---|
| `test_an_argument_with_the_doubled_spelling_of_a_value_is_masked` (1) | yes | Issue probe; Plan step 1, first case |
| `test_an_argument_with_the_repr_spelling_of_a_value_is_masked` (1) | yes | `repr()` spelling with `\'` |
| `test_a_json_spelling_next_to_a_value_across_arguments_is_masked` (2) | `[a-backslash-and-an-apostrophe]` only | Plan step 1, second case (see below) |
| `test_the_escaped_spelling_of_a_value_across_two_arguments_is_masked` (2) | yes | D2 (M1, M5, M9) |
| `test_a_value_in_the_command_masks_each_spelling_with_any_whitespace` (1) | yes | D2 per value (M2) |
| `test_a_command_with_only_the_one_space_form_of_a_spelling_is_logged_as_written` (1) | no | D2 "as before" (M3) |
| `test_a_value_that_shell_syntax_changes_next_to_its_doubled_spelling_fails_closed` (1) | yes, by its form | Plan step 3: the #912 rule on the new path (M6) |
| `test_a_spelling_that_shell_syntax_changes_fails_closed` (2) | yes | D3, and the older leak on `origin/dev` (N1, N2, N3, N6) |
| `test_a_spelling_changed_next_to_an_argument_with_another_spelling_fails_closed` (1) | yes | D3, the new-leak case (N1) |
| `test_a_spelling_that_shlex_gives_as_the_value_is_masked_in_place` (1) | no | D3 does not fail closed on a spelling that shlex keeps as a spelling (M7, N5, N8) |
| `test_a_spelling_that_a_single_quote_ends_fails_closed` (1) | yes | D3 with a backslash in single quotes; an older leak (N1, N4, W20) |
| `test_a_changed_spelling_with_no_masked_argument_is_masked_in_the_raw_text` (1) | no | D3 runs after the no-change return (W10) |
| `test_a_spelling_that_shell_quoting_writes_part_of_fails_closed` (2) | yes, by its form | D3a (R1, R2) |
| `test_the_logged_command_masks_the_doubled_spelling_of_a_value` (1) | yes | The real `run_streaming`, DEBUG record |
| `test_the_time_limit_error_masks_the_doubled_spelling_of_a_value` (1) | yes | The real `run_streaming`, `timeout=0.3` |
| `test_the_kept_characters_are_the_text_that_shlex_reads` (6, new file) | never run red (import) | `_kept_characters` equals `_unquoted` (N2-N5, W20) |

"Yes, by its form" means that `origin/dev` shows no value there, and the test is red because it asserts `[REDACTED]` only: `origin/dev` gives `echo [REDACTED] '[REDACTED]'` for each of these 3 cases. The new rules must give `[REDACTED]` there, or D1 would show a value (D3, D3a).

**The issue's second case is not red as written.** The issue's Plan step 1 asks for "the JSON spelling `ab\\cd\"ef-0123456789` of the value `ab\cd"ef-0123456789` next to a value across two arguments", and says it must fail. On `2a67c329` it passes: the value across arguments makes `_masked_command` quote the arguments again, `shlex.join` writes `ab\\cd\"ef-0123456789` in single quotes as it is, and the final `mask_secret_values` finds the spelling. A refuter confirmed it in the `shlex.quote`, double-quote and backslash-escaped forms. It stays as the case `[a-backslash-and-a-quote]` (it kills M7). The red case `[a-backslash-and-an-apostrophe]` uses the value `ab\cd'ef-0123456789`, whose JSON spelling holds an apostrophe; `shlex.join` writes that as `'"'"'`, so the final mask does not find it, and `origin/dev` logs `echo 'ab\\cd'"'"'ef-0123456789' '[REDACTED]' '[REDACTED]'`.

No existing test changes its expected text. The existing D5 test of #913 (`test_redaction_escaped_spellings.py::test_a_value_across_two_arguments_stays_masked_next_to_an_escaped_spelling`) is the issue's second acceptance criterion through the real `run_streaming`.

### D5. The spec delta uses ADDED

`cli-secret-masking` is not in `openspec/specs/`; the unarchived changes `fix-issue-862-mask-secret-values`, `fix-issue-912-masked-command-span` and `fix-issue-913-mask-escaped-spellings` each ADD requirements to it. This change ADDs one requirement too.

## Risks / Trade-offs

- **More `[REDACTED]`-only lines.** D3 and D3a hide the whole command when they fire. The DEBUG line then does not name the command; the lookup WARNING still names the directory. This is a log line and an error text, so a loss of detail is better than a leak. Three kinds:
  - The #912 rule on the new path: `echo ab\cd-0123456789 'ab\\cd-0123456789'` gave `echo [REDACTED] '[REDACTED]'` on `origin/dev` and gives `[REDACTED]` now, because the second argument is now masked.
  - D3 where no value shows (refuter finding F2): a shell quote at the edge of an occurrence that is also the first or last character of the value. The value `"ab\cd-0123456789` (it starts with a double quote) and the command `echo \""ab\\cd-0123456789"`: the argument is the value, D1 masks it, and `origin/dev` gives `echo '[REDACTED]'`. The doubled spelling `"ab\\cd-0123456789` occurs in the raw text with its first `"` as the opening quote, so the kept text has no `"` and is no spelling, and the text is `[REDACTED]`. A refuter measured 686 of 48,059 random commands (1.4 %) with values that start or end with a quote, and 3 of 52,293 with values that start and end with a letter.
  - D3a: a spelling with an apostrophe in the arguments quoted again.
- **A raw value with an unmatched quote.** A value written raw with one quote (for example `v  '8139759483`) opens a quoted part that runs into the next words, so shlex reads the rest of the command in another way. No spelling of a later value is then in the arguments or in the raw text, and both `origin/dev` and the patched code show it. The random comparison found 546 such commands of 136,753; in each of them the patched text is equal to the `origin/dev` text.
- **Cost.** Each value gives up to 5 regular expressions in `_masked_arguments` in place of 1. D3 adds one pass over the command and up to 4 `str.find` loops per value, and D3a one `shlex.join` and up to 5 `in` tests per value, both only on the `shlex.join` path. `probe917/perf2.py` (a 157,964-byte command with 4,002 arguments and 50 values with one backslash each, written in single quotes, so that D1 masks each one and D3 and D3a run): 316 ms on `origin/dev`, 345 ms patched, `_a_spelling_changes` alone 15 ms (best of 3). A refuter measured a 30 KB self-overlapping spelling at 171 ms (33 ms on `origin/dev`) and 300 values at 31 ms (6 ms).
- **N9 survives.** A restart of the occurrence search after the occurrence (in place of `start + 1`) fails no test. A random search of 88,392 commands built from self-overlapping spellings found no input where the two differ. The code keeps `start + 1`, as `mask_secret_values` and `_masked_arguments` do.

## Test oracle (issue acceptance criteria)

| Acceptance criterion of #917 | Proof |
|---|---|
| The probe in Commands prints exactly `echo '[REDACTED]'` | Measured with A and B; `test_an_argument_with_the_doubled_spelling_of_a_value_is_masked` |
| `echo abc  def12345 'ab\\cd-0123456789'` still gives `echo '[REDACTED]' '[REDACTED]' '[REDACTED]'` | Measured with A and B; the #913 D5 test passes; M7 and R3 show the test is not hollow |
| The new tests fail on `origin/dev` with `AssertionError` and pass after the change | Patch A alone: `15 failed, 32 passed` on the masked-command file, each failure an `AssertionError`. 4 new cases pass before the change by design, and the 6 cases of the new file come with patch B and never run red (D4). A and B: `53 passed` on the two files |
| The 4 test files in Commands pass with no change to an existing expected text | `73 passed` before, `92 passed` after (plus `6` in the new file: `98 passed`) |
| The gate passes; `openspec validate --strict` is valid | The hook gate of task 1.1; the validate of Loop 1 and of task 2.1 |

## Guard mutants

Each mutant is one edit of patched `command_runner.py`, run on the 4 test files of the issue's Commands plus the new file (`98` tests). Measured by Loop 1 in a scratch worktree of `2a67c329` with A and B applied (`probe917/mutants.sh`).

| Mutant | Edit | Result |
|---|---|---|
| M1 | guard on the value only (`value in command_str or value in unquoted`) | `2 failed`: `test_the_escaped_spelling_of_a_value_across_two_arguments_is_masked` (both cases) |
| M2 | guard per spelling | `1 failed`: `test_a_value_in_the_command_masks_each_spelling_with_any_whitespace` |
| M3 | whitespace rule for every value | `2 failed`: `test_a_command_with_no_value_is_logged_as_written[only-the-one-space-form-of-a-value-not-in-the-command]`, `test_a_command_with_only_the_one_space_form_of_a_spelling_is_logged_as_written` |
| M4 | no escaped spellings (the `origin/dev` loop) | `10 failed` (the red cases of D4 other than those of D3 only and D3a) |
| M5 | whitespace rule for the value only | `3 failed`: the 2 cases of M1 and the test of M2 |
| M6 | no #912 fail-closed rule | `4 failed`: `test_a_value_with_a_quote_fails_closed` (2), `test_a_value_that_shell_syntax_changes_fails_closed`, `test_a_value_that_shell_syntax_changes_next_to_its_doubled_spelling_fails_closed` |
| M7 | the #912 rule for each spelling (coarse D3) | `3 failed`: `test_a_json_spelling_next_to_a_value_across_arguments_is_masked[a-backslash-and-a-quote]`, `test_a_spelling_that_shlex_gives_as_the_value_is_masked_in_place`, and the #913 D5 test |
| M8 | first occurrence of each spelling only in `_masked_arguments` | `3 failed` (existing #912 tests) |
| M9 | `held` from `command_str` only | `12 failed` (9 existing #912 tests and the 3 of M1 and M2) |
| N1 | no D3 rule | `4 failed`: `test_a_spelling_that_shell_syntax_changes_fails_closed` (2), `test_a_spelling_changed_next_to_an_argument_with_another_spelling_fails_closed`, `test_a_spelling_that_a_single_quote_ends_fails_closed` |
| N2 | each backslash in double quotes escapes | `3 failed`: `test_the_kept_characters_are_the_text_that_shlex_reads[echo "x\\\\y\\"z\\'w\\$v"]`, `test_a_spelling_that_shell_syntax_changes_fails_closed` (2) |
| N3 | no escape in double quotes | `3 failed`: the same 3 as N2 |
| N4 | the closing single quote kept | `5 failed`: 4 cases of the new file, `test_a_spelling_that_a_single_quote_ends_fails_closed` |
| N5 | the escaped character dropped too | `3 failed`: 2 cases of the new file, `test_a_spelling_that_shlex_gives_as_the_value_is_masked_in_place` |
| N6 | first occurrence of each spelling only in D3 | `1 failed`: `test_a_spelling_that_shell_syntax_changes_fails_closed[the-second-occurrence-in-double-quotes]` |
| N7 | D3 checks the value too | `98 passed`: equivalent (D3) |
| N8 | the kept text must be the same spelling | `1 failed`: `test_a_spelling_that_shlex_gives_as_the_value_is_masked_in_place` |
| N9 | D3 search restarts after the occurrence | `98 passed`: no input found (Risks) |
| R1 | no D3a rule | `2 failed`: `test_a_spelling_that_shell_quoting_writes_part_of_fails_closed` (both cases) |
| R2 | D3a checks the value only | `1 failed`: `test_a_spelling_that_shell_quoting_writes_part_of_fails_closed[its-doubled-spelling]` |
| R3 | D3a checks each spelling, also one with no apostrophe | `10 failed`, among them the #913 D5 test and 2 tests of `test_command_runner_timeout.py` |
| W10 | D3 before the no-change return | `1 failed`: `test_a_changed_spelling_with_no_masked_argument_is_masked_in_the_raw_text` |
| W20 | a backslash in single quotes escapes the next character | `2 failed`: `test_the_kept_characters_are_the_text_that_shlex_reads[echo 'a\\\\b\\']`, `test_a_spelling_that_a_single_quote_ends_fails_closed` |

## Refuter pass (ultracode, Loop 1)

Three independent refuters (assumptions against the code, failure modes, missed cases) read the first version of this plan, the old code and the patches, and ran the tasks, mutants, random comparisons and probes in their own scratch worktrees (3 agents, 0 errors, 470,554 subagent tokens, 131 tool calls, about 16 min). They gave 12 findings, 11 distinct (A2 and M2 are one). Loop 1 reproduced each one on the patched code before it changed the plan.

- **Fixed in the code and the tests:**
  - F1 [low]: D1 showed a value that `origin/dev` hides by its last mask, when the value holds apostrophes that `shlex.join` writes (D3a; 2 tests; R1, R2, R3).
  - M1 [medium]: no case of the new file had a backslash in single quotes, so W20 (such a backslash escapes) passed all tests and brought back a leak that D3 closes (one more case in the new file, and `test_a_spelling_that_a_single_quote_ends_fails_closed`).
  - M3 [low]: no test held D3 after the no-change return (W10; `test_a_changed_spelling_with_no_masked_argument_is_masked_in_the_raw_text`).
- **Fixed in the plan text:**
  - A1 [medium]: patch A added 12 test functions, not 9 (now 15 functions, 19 cases, after the 3 new tests). A wrong count in task 1.1 could stop the loop.
  - A2 and M2 [low]: this section was missing.
  - A3 [low]: the cost figures came from a run that the saved `perf.py` does not make. The cost now comes from `perf2.py`, a run in which D3 and D3a run.
  - A4 [low]: one scenario of `spec.md` wrote a value with an escaped quote.
  - M4 [low]: the Test oracle did not say that the cases of the new file never run red.
  - F2 [low]: D3 called itself exact; it is safe, not exact (Risks).
- **Held (selected):** the patch sums and every base and patched anchor; task 1.1 run as written in a fresh worktree (each total, the grep lines, the function counts, the `git status` lines); all 18 mutant rows of the first version; the random comparisons (seeds 917 and 4242, the `_kept_characters` check, the N9 search); 0 new leaks in a refuter's own random comparison of 148,000 commands with 1-3 values, CR, LF, tab, `$` and `#`, and 0 exceptions in 105,000 commands with each ASCII control character, U+2028, U+0085, a lone surrogate and `é`; the full `tests/unit/` suite on the first version: `9079 passed, 60 skipped, 1 xfailed`; no doc names the logged command (no docs change); only `deployment_manager._run_streaming` passes `redact` to `run_streaming`; #918 can add control-character spellings after the 5 current ones with no change here; the publish task's order (tick, commit, clean tree, push).

## Measured (Loop 1, 2026-12-28, `origin/dev` `2a67c329`, host)

- Red baseline (issue Commands): the probe prints `echo "pa\\\\ss-0123456789"`; the D5 example prints `echo '[REDACTED]' '[REDACTED]' '[REDACTED]'`.
- More leaks on `2a67c329`, each masked with A and B: the doubled spelling across two arguments (`echo 'pa\\ss'  word-01234` and `echo pa\\\\ss  word-01234`, value `pa\ss  word-01234`) is logged as written; the `repr()` spelling `echo 'ab\'"'"'cd"ef-0123456789'` is logged as written; `echo "a\\b\'c-0123456789" other-secret` logs `echo 'a\b\'"'"'c-0123456789' '[REDACTED]'`; `echo 'vb\'9348339955' vb\'9348339955 alpha123 bravo456` logs `echo 'vb\9348339955 vb\9348339955' '[REDACTED]' '[REDACTED]'`.
- Patch A alone, on `tests/unit/test_command_runner_masked_command.py`: `15 failed, 32 passed`, each failure an `AssertionError`. A and B, the same file plus `tests/unit/test_command_runner_kept_characters.py`: `53 passed`. The 4 files of the issue's Commands: `73 passed` before the patches; with A and B, the 4 files plus the new file: `98 passed`.
- `<WIDE>` (the `grep -l` of task 1.1): 28 files, `897 passed, 7 skipped` before; 29 files, `922 passed, 7 skipped` with A and B.
- Coverage of patched `command_runner.py` on the 5 files: every changed line is run; the 4 lines not run (`:296`, `:301-303`) are outside the diff.
- Random comparison (`probe917/fuzz.py`: `_masked_command` of `2a67c329` against patched, on random commands of 1 or 2 values over `a b \ " ' <space> <tab> -` with a unique 10-digit tag, each value written 1 or 2 times in a random spelling and a random shell form, plus other words): seed 917, 136,753 commands: 34,586 where `origin/dev` shows a tag and the patch does not, 0 where the patch shows a tag that `origin/dev` hides, 546 where both show the same tag with byte-equal texts. Seed 4242, 91,191 commands: 23,204, 0 and 331. With D1 alone (no D3), seed 917 gave 96 new leaks.
- Targeted random comparison (the refuter's `fm917/fuzz4.py`, seed 5, values cut from the text that `shlex.join` writes): 72,507 commands, 0 new leaks; 12 without D3a.
- `black` 24.10.0 and `isort` 6.0.1: the 3 patched files are clean.
- A second, fresh detached worktree of `2a67c329`: `git apply --check -p1` and `git apply -p1` pass for A, then B; the totals above hold there; the 3 patched files are byte-equal to the files that the mutants ran on.
- SHA-256: `patches/A-tests.diff` `8eb714a5383ad476cf413c25d674c03a79568f916bac89b2ae3eb9915d6d29d2`; `patches/B-spellings-in-arguments.diff` `adb34d1ca7e79f9d4ce1b88a7cb4c8f998021791612eaaeaa76ec4c75acc3e23`; patched `src/cli/utils/command_runner.py` `ba678f72255b4319df646d46213fc15ab66186fe6f91fddef2790ed2cd8d340f`; patched `tests/unit/test_command_runner_masked_command.py` `f91cfd8918f18db707d1505db770a0d9f7f87f55085f6c6ab4d70087032204ad`; `tests/unit/test_command_runner_kept_characters.py` `709b60325aae7f88d8e9bf1318b66164d3a3a13f1d4b100d7e300d15c793a043`.

## Post-PR review (ultracode wrap-up 1, 2026-12-28, PR #919 head `b20b53c5`)

Three finders (correctness, acceptance criteria, regression risk) and two refuters for each
finder with findings: 7 agents, 0 errors, about 21 min. Found 4, confirmed 3, disputed 1,
refuted 0, unverified 0. No verify cap. The regression finder found nothing: 0 exceptions in
2,460,354 random commands, 0 new leaks in 929,308 + 917,317 + 1,058,637 tagged commands, and
0 output differences on the 208 docker and compose commands that `deployment_manager` builds.

**P1 [high, confirmed 2 of 2, reproduced on the host]. D3a missed a value across the quotes of
a masked argument.** D3a looked for a spelling with an apostrophe in
`shlex.join(command_list)`. But the last mask of `origin/dev` runs on
`shlex.join(masked)`, and `shlex.join` writes each masked argument in quotes
(`'[REDACTED]'`), also an argument that it writes with no quotes when it is not masked
(`other-secret`, `secret01`). So a value with an apostrophe next to the space between two
arguments can be in the second text and not in the first. `origin/dev` hides it with its last
mask; D1 masks a spelling of a shorter value in the next argument first, which breaks the
match, and the rest shows:

| Command | Values | `origin/dev` | `b20b53c5` |
|---|---|---|---|
| `echo "pa\\\\ss-0123456789" other-secret` | `'pa\ss-0123456789' '`, `pa\ss-01`, `other-secret` | `echo [REDACTED][REDACTED]'` | `echo '[REDACTED]23456789' '[REDACTED]'` |
| `echo other-secret "pa\\\\ss-0123456789"` | `' 'pa\ss-0123456789'`, `pa\ss-01`, `other-secret` | `echo '[REDACTED][REDACTED]` | `echo '[REDACTED]' '[REDACTED]23456789'` |
| `echo secret01 'zz\\yy-0123456789'` | `' 'zz\yy-0123456789`, `secret01`, `zz\yy-01` | `echo '[REDACTED][REDACTED]'` | `echo '[REDACTED]' '[REDACTED]23456789'` |

The third row also shows on the real path: `CommandRunner.run_streaming` logs
`Executing command: echo '[REDACTED]' '[REDACTED]23456789'`. The values must hold an
apostrophe next to a space, so the case is rare in real secrets, but it breaks the goal "the
change shows no value that `origin/dev` hides". The finder's targeted comparison (values cut
at an apostrophe from the text `shlex.join(masked)` of `origin/dev`) gave 3,194 new leaks in
100,000 commands (seed 5) and 1,639 in 50,000 (seed 6); a refuter's own comparison gave 490 in
3,860 (seed 7).

**Fix (patch D):** D3a also looks in `shlex.join` of the arguments with only each value itself
masked, as `origin/dev` masks them. `_masked_arguments` gets a keyword
`every_spelling: bool = True`; with `False` it looks for the value only, with the guard of
`origin/dev` (`held` from the value only), so it returns the arguments that `origin/dev`
quotes again. The D3a reasoning above stays true for the first text; the second text covers
the quotes around a masked argument. The `_masked_command` docstring says so.

**P2 [low, confirmed 2 of 2]. No test held D3a after the no-change return** (the D3a form of
W10). Mutant D3aY (D3a before `if masked == command_list: return plain`) passed all 98 tests
of the 5 files and the full `tests/unit/` suite, and changed 177 of 47,592 random outputs
(only to `[REDACTED]`, no leak). The spec puts D3a under "If an argument is masked". Patch C
adds `test_a_spelling_with_an_apostrophe_and_no_masked_argument_is_logged_as_written`.

**P3 [low, confirmed 2 of 2]. A test comment was false for one of its two cases.** The comment
of `test_a_json_spelling_next_to_a_value_across_arguments_is_masked` said that `shlex.join`
writes an apostrophe as `'"'"'`, so the mask does not find the JSON spelling "of the second
value". That holds only for the case with an apostrophe, and the JSON-spelled value is the
first value. Patch C rewrites the comment (no code or expected text changes).

**Disputed, not fixed: P4 [low].** No test with two values holds the per-value scope of the
whitespace rule (mutant D1N: `held` once for all values, passes 98). One refuter refuted it as
a gap of #912: the same mutant of `origin/dev` passes its 73 tests too, and it only masks more.
Not in this change.

**Patches (built in a scratch worktree of `b20b53c5`, checked again in a fresh one):**

- `patches/C-post-pr-tests.diff` (`tests/unit/test_command_runner_masked_command.py` only):
  `test_a_spelling_across_the_quotes_of_a_masked_argument_fails_closed` (3 cases, the 3 rows
  above), `test_the_logged_command_masks_a_spelling_across_the_quotes_of_a_masked_word` (the
  real path), `test_a_spelling_with_an_apostrophe_and_no_masked_argument_is_logged_as_written`
  (P2), and the comment of P3. 3 new functions, 5 new cases.
- `patches/D-post-pr-masked-arguments-text.diff` (`src/cli/utils/command_runner.py` only): the
  keyword, the second text of D3a, 2 docstrings.

**Measured (host, `b20b53c5`):**

- C alone, `tests/unit/test_command_runner_masked_command.py` with `-rf`: `4 failed, 48 passed`,
  each failure an `AssertionError`: the 3 cases of the first new function and the real-path
  test. The P2 test passes before D by design (the order is already right; it kills D3aY).
- C and D: the masked-command file plus `tests/unit/test_command_runner_kept_characters.py`:
  `58 passed`. The 4 files of the issue's Commands plus the kept-characters file: `103 passed`.
  `<WIDE>` (29 files): `927 passed, 7 skipped`. `grep -c "^def test_"` on the masked-command
  file: `36`.
- Mutants of patch D on the 5 files: P1a (no second text, the code of `b20b53c5`) `4 failed`;
  P1c (every spelling in the second text) `4 failed`; P1d (`every_spelling` ignored) `4 failed`;
  P1e (the second text from the masked arguments of D1) `4 failed`; D3aY (D3a before the
  no-change return) `1 failed` (the P2 test). **P1b (the second text only, no
  `shlex.join(command_list)`) survives** (`103 passed`) and gave 0 output differences against
  C and D in 200,000 targeted commands (seeds 5 and 8). The first text stays, as in the PR.
- Random comparisons of `origin/dev` against C and D (the reviewers' generators): targeted seed
  5, 100,000 commands, 0 new leaks (3,194 on `b20b53c5`); seed 6, 50,000, 0 (1,639); the
  refuter's seed 7, 3,860, 0 (490); general seed 21 (mix), 100,000, 0; seed 22 (cut), 100,000,
  0. 0 exceptions. Cost in `[REDACTED]`-only lines against `b20b53c5`: seed 21 43,020 against
  42,974 (+46 of 100,000), seed 22 52,593 against 52,466 (+127).
- Cost: a 134,953-byte command with 4,006 arguments and 50 values (`_masked_command`, best of
  3): 328 ms on `b20b53c5`, 609 ms with D. The second `_masked_arguments` call reads the
  command with shlex again; it runs only on the `shlex.join` path, after D3. The commands that
  `deployment_manager` builds are a few hundred bytes.
- Coverage of `command_runner.py` with C and D on the 5 files: 98 %; the 4 lines not run
  (`:307`, `:312-314`) are outside the diff (`:296`, `:301-303` before D).
- `black` 24.10.0 and `isort` 6.0.1: both files clean.
- SHA-256: `patches/C-post-pr-tests.diff`
  `a83b54db1b005f638bfeb2fe2ceb9603ffb34d433126ce3b55c0becb4679a514`;
  `patches/D-post-pr-masked-arguments-text.diff`
  `2a2495e9193f0dac1d122e15536aeda9fe7bd4c9093bdcd4ca1ea057d2beb0d7`; with C and D,
  `src/cli/utils/command_runner.py`
  `2770741ed9de3d0f2e3f5c583aaacb2d4949cd90d5ff8fdc6b3d829a6a83695a` and
  `tests/unit/test_command_runner_masked_command.py`
  `b25f9de7f8e13428a34b492271e4fa7d1e6b30051682ca59bb91b9cc85ec2987`.

## Post-PR review 2 (issue #920, 4AM review run, 2026-12-28, PR #919 head `16f6c83c`)

The second wrap-up of the 2026-12-28 nightly found two findings after its one extra loop cycle and filed them as issue #920. The 4AM review run fixed them on the PR head.

**F1 [high]. D3a missed a value across the bracket of a marker.** The masked arguments that `origin/dev` quotes again hold `[REDACTED]` markers. A value that starts with `]` or ends with `[` can match there only across a marker, so `origin/dev` hides its tail by its last mask. D1 masks a spelling of a shorter value first, so the match breaks:

| Command | Values | `origin/dev` | `16f6c83c` |
|---|---|---|---|
| `echo 'secretAAA\\ss-ab1234567890'` | `secretAAA`, `AA\ss-ab`, `]\\ss-ab1234567890` | `echo '[REDACTED[REDACTED]'` | `echo '[REDACTED]1234567890'` |
| `echo '1234567890ab\\ss-secretAAA'` | `secretAAA`, `ab\ss-se`, `1234567890ab\\ss-[` | `echo '[REDACTED]REDACTED]'` | `echo '1234567890[REDACTED]'` |

**Fix:** the second text of D3a checks each spelling with `'`, `[` or `]`. The first text stays on `'` only: with brackets there too (mutant MG), a secret with its own bracket hides the whole command (`docker run -e TOKEN='ab]cd-0123456789' img` gives `[REDACTED]`, where `origin/dev` and the fix give `docker run -e 'TOKEN=[REDACTED]' img`).

**T1 [medium]. No test held the whitespace rule of the second D3a text.** Mutants ME (the second call passes `""` for `command_str`), MB (the `every_spelling=False` path drops the `text in unquoted` check) and MA (`held` from `escaped_spellings(value)` in both modes) passed all tests. Two more cases of `test_a_spelling_across_the_quotes_of_a_masked_argument_fails_closed` kill them.

**Tests:** 4 more cases of `test_a_spelling_across_the_quotes_of_a_masked_argument_fails_closed` (2 for F1, 2 for T1) and `test_a_value_with_a_bracket_in_one_argument_is_masked_in_place` (kills MG). 37 test functions in the file.

**Measured (host, 9 masking test files):**

- Tests only, on `16f6c83c`: `2 failed, 193 passed` (the 2 F1 cases, each an `AssertionError`). Tests and code: `195 passed`.
- Mutants on the fixed code: ME `1 failed`, MB `1 failed`, MA `1 failed`, MF (no brackets) `2 failed`, MG (brackets in both texts) `1 failed`.
- Targeted random comparison against `origin/dev` (values cut across a marker bracket, seed 41, 50,000 commands): 437 new leaks on `16f6c83c`, 0 with the fix, 0 exceptions.
- General random comparison (seed 32, 100,000 commands): 0 new leaks, 0 exceptions.

**Synchronous Codex adversarial pass on `16f6c83c` (4AM review run), 2 medium findings:**

- **Fixed (tests only): no test held the spelling with both quotes escaped** (the bash `printf %q` form, the last spelling of `escaped_spellings`). Mutant MQ (`_masked_arguments` drops that spelling) passed all 195 tests of the 9 files and logged `echo 'pa\\ss\"0123456789\'"'"'x'` for the value `pa\ss"0123456789'x`. `test_an_argument_with_the_printf_spelling_of_a_value_is_masked` (2 cases, the spellings as bash 5 `printf %q` printed them on the host) fails 2 against MQ and passes on the code: `197 passed`.
- **Not changed: the cost of overlapping occurrences in `_a_spelling_changes`.** Reproduced: for a value of 2,000 (6,000) characters with period 2 in a 72 KB command, 3.05 s (8.09 s) patched and 0.19 s (0.33 s) on `origin/dev`. The cost needs a periodic value of thousands of characters and a command that holds it many times; a compose command of 277 bytes with 10 values that each hold a backslash takes 0.001 s. A prefix count of dropped characters only skips the spans where shlex keeps every character, so a run in double quotes stays quadratic. The cost note of "Risks / Trade-offs" holds for real commands.

**Synchronous Codex adversarial pass on `34126ddb` (round 2, the delta from `16f6c83c`), 2 medium findings:**

- **Fixed (tests only): no test held a bracket inside a spelling.** The F1 cases have `]` first or `[` last. Mutant MP (the second text checks a bracket only at those two places) passed all 197 tests. Two cases more (`D]\\ss-ab1234567890` and `1234567890ab\\ss-[R`, each a value that starts or ends inside a marker) fail 2 against MP and pass on the code: `199 passed`.
- **Fixed: the bracket check of the second text hid a whole command that `origin/dev` masks in place.** `docker run -e 'TOKEN=ab\\cd]ef-0123456789' -e OTHER=other-secret img` with the values `ab\cd]ef-0123456789` and `other-secret` gave `[REDACTED]`; `origin/dev` and `16f6c83c` give `docker run -e 'TOKEN=[REDACTED]' -e 'OTHER=[REDACTED]' img`. The value-only mask does not mask the doubled spelling, so the second text held a spelling with `]` that no marker touches. Rule now: a spelling with `[` or `]` fails closed only if an occurrence of it in the second text overlaps a `[REDACTED]` marker (`_overlaps_a_marker`). A spelling with a bracket that no marker touches lies in the arguments as written (outside a marker the second text holds the characters of the arguments, and a match across the quotes of `shlex.join` holds an apostrophe), so `_masked_arguments` masks it in place. The apostrophe rule does not change.
  - Tests: `test_a_spelling_with_a_bracket_that_no_marker_touches_is_masked_in_place` (2 cases; red before the rule: `2 failed`) and `test_a_marker_overlap_checks_each_occurrence_and_not_a_touch` (4 cases). The 9 files: `205 passed`.
  - Mutants: ME, MB, MA `1 failed` each; MF (no bracket clause) `4 failed`; MO (no overlap check, the rule of `5de86e89`) `2 failed`; MP (a bracket only first or last) `2 failed`; `]` only and `[` only `2 failed` each; MX (skip an occurrence that overlaps an earlier one) `1 failed`; MT (a touch counts as an overlap) `2 failed`; MH (apostrophe in the first text only) `6 failed`. MG (apostrophe in the second text only) passes, as it did on `34126ddb` (`197 passed`) before this rule: the second text can cover the first for an apostrophe. Not proven equivalent; not changed here.
  - Random comparisons against `origin/dev`: targeted F1 (seed 41, 50,000) 0 new leaks; general (seed 32, 100,000) 0 new leaks, 0 exceptions; a generator of a value with a bracket and a backslash next to a second masked argument (seed 7, 20,000): 0 new leaks, and `[REDACTED]`-only output where `origin/dev` masks in place in 562 commands, the same as `16f6c83c` (4,291 with the rule of `5de86e89`).
