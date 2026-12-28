## Context

`mask_secret_values` (`src/cli/utils/redaction.py:97-135` on `origin/dev` `2a67c329`) is the one mask of the archi CLI. For each value that `secret_values_to_mask` keeps (8 or more characters after the strip, and each such line of a multi-line value), it finds each occurrence of each text of `escaped_spellings(value)` (`:72-94`), merges the spans, and puts one `[REDACTED]` in place of each merged span. Issue #913 (PR #916, merged 2026-12-27) added `escaped_spellings`: the value, each backslash doubled, and each kind of quote with or without a backslash before it.

Its Non-Goals left out the ASCII control characters (`openspec/changes/fix-issue-913-mask-escaped-spellings/design.md:17`). Docker prints its parse errors in Go `%q` form, which writes a tab as `\t`. So a value with a tab, from a `.env` line such as `PW="ca\tna\"ry-12345678"`, shows in the lookup WARNING and in the runner's DEBUG stderr line. Issue #918 asks for the full Go `%q`, JSON and `repr()` forms of such a value.

## Goals / Non-Goals

**Goals:**
- For a value that holds an ASCII control character (0x00-0x1f, 0x7f), the mask also hides the full form of the value that Go `%q` (Docker), JSON (`json.dumps`) and Python `repr()` print.
- The 3 Docker lines of the issue, masked with their value, hold `[REDACTED]` and not `12345678`.
- The row-1 path (`foreign_project_containers`, the real runner, a `docker` stub that prints the first line) logs no record that holds `12345678`.
- For each value with no control character, `escaped_spellings` returns the same tuple as before, so the mask of such a value does not change.
- The 8-character floor stays on the value.

**Non-Goals:**
- A character that is not ASCII. Each table changes only the ASCII control characters, the backslash and the double quote, so `é` stays as it is in each form (pinned by `test_a_character_that_is_not_ascii_stays_as_it_is_in_each_form`). `json.dumps` writes it as `\u00e9`, and `repr()` escapes a non-printable one such as U+0085 or U+2028. Design D1 of #913 (`design.md:37`) explains why: to escape such a character only in a value that also holds a control character gives a rule that hides some values and not others.
- A JSON writer that keeps 0x7f as it is: `json.dumps(..., ensure_ascii=False)`, Go `encoding/json`, and so the `{{json}}` template of Docker (measured with Docker 29.9.2: `docker version --format '{{json "ca\tna\u007f-12345678"}}'` prints `"ca\tna<DEL>-12345678"`). For a value whose only control character is 0x7f, that form is spelling 3 of #913 and is masked. For a value with 0x7f and another control character, it can still show; the docs say so (D6). Go `encoding/json` also escapes `<`, `>` and `&`, which a value with no control character can hold, so its forms would change the tuple of a plain value (the issue's constraint forbids that). No path in `src/cli` writes such JSON of a secret value: `git grep -n "json.dumps\|ensure_ascii" origin/dev -- src/cli` finds code only at `git_diff_capture.py:43` (a byte count of diff text) and `templates_manager.py:1183` (a list of SQL file names), plus two docstring lines in `git_diff_capture.py` (`:42`, `:49`).
- The shell forms (bash `printf %q` writes a tab as `$'\t'`; `shlex.quote` keeps it raw).
- An escape that is written in the `.env` file itself, for example `B/C="canary\t123456"` (a backslash and a `t` in the file). python-dotenv reads it as a tab; compose prints the raw line in Go `%q` form, so the text holds `canary\\t123456`. It still shows (measured, D3), as the docs say (#896).
- The logged command. On `origin/dev`, `_masked_arguments` looks for the value and its whitespace forms only, so a command argument with an escaped form of a value can still show. Issue #917 (open PR #919) makes it search `escaped_spellings(value)`; then this change reaches the logged command too (D5).
- A value of 0x00 in `DOCKER_HOST`: an environment variable cannot hold it, so the Go `%q` text of 0x00 (`\x00`, the rule of `strconv.Quote`) is not measured with Docker.

## Decisions

### D1. The forms: one `str.translate` table for each tool

`_escape_table(named, other, quote)` returns a table that maps each of the 33 control codes to its entry in `named` (keyed by the character), else to `other.format(code)`; maps `\` to `\\`; and, when `quote` is true, maps `"` to `\"`. Three tables (patched `redaction.py:74-94`):

| Table | Named escapes | Other control codes | `"` |
|---|---|---|---|
| `_GO_QUOTE` (Go `%q`, `strconv.Quote`) | `\a \b \f \n \r \t \v` | `\x` + 2 lowercase hex digits | `\"` |
| `_JSON` (`json.dumps`) | `\b \f \n \r \t` | `\u` + 4 lowercase hex digits (also `\u007f`) | `\"` |
| `_REPR` (`repr()`) | `\n \r \t` | `\x` + 2 lowercase hex digits | as it is |

Measured: Docker 29.9.2 printed the `_GO_QUOTE` form for each of the 32 codes 0x01-0x1f and 0x7f in the value `ca<code>na"r\y'-12345678` (0 differences), and for one value that holds all 32 codes (the `every-code` case of the Docker-line test). A random comparison of 60,000 values of printable ASCII, `\`, `"`, `'` and control characters found `json.dumps(v)[1:-1]` and `repr(v)[1:-1]` in `escaped_spellings(v)` for each value with a control character (0 misses).

`repr()` puts an apostrophe in the text with a backslash only when it puts the text in apostrophes: for a value that holds `'` and no `"` it uses double quotes, but a larger text that also holds `"` escapes the `'`. So the `repr()` form comes twice: with each `'` as it is, and with each `'` escaped. The random comparison also found the value's part of `repr('"\'' + v)` in the tuple for each value (0 misses). Go `%q` and JSON never escape `'`.

Alternatives considered:
- `json.dumps(value)[1:-1]` and `repr(value)[1:-1]` from the standard library. `repr(value)` gives only one apostrophe form, so `repr('say "' + value + '"')` of the value `it's\a-12345678` shows (mutant N19). `json.dumps` also escapes a character that is not ASCII, but only in a value with a control character (Non-Goals; mutant N29). Rejected.
- One form with the escapes of all three tools mixed. No tool prints it. Rejected.
- One regular expression for each value. Rejected for the reasons of #913 D1.

### D2. Where: after the 5 spellings of #913, for a value with a control character

`escaped_spellings` keeps its 5 spellings first (the value first). If `_CONTROL_CHARACTER.search(value)` finds a control character, it adds the Go `%q`, JSON and `repr()` forms and the `repr()` form with each `'` escaped, in this order. `dict.fromkeys` removes each duplicate and keeps the first one.

- For a value with no control character, the 4 new forms are spellings 3, 3, 2 and 4 of #913 (the tables then only double each backslash and escape each `"`), so the tuple would be the same also with no check. The pattern only saves the 3 `translate` calls and the 1 `replace` for each such value at each call of the mask (mutant N1 is equivalent: no test can fail it). The guard test pins 4 tuples of `origin/dev` as literals.
- `mask_secret_values` does not change. Each new form goes into the same span list, so a form that overlaps another value or another form becomes one `[REDACTED]`. The floor is on the value.
- PR #919 (D5) uses `spellings[0]` as the value and `spellings[1:]` as the escaped spellings, so the value stays first. Each new form holds a backslash (a control character always becomes an escape), as each other escaped spelling does.

### D3. What the change reaches

- **Docker errors** (rows 1-3 of the issue): the WARNING of `foreign_project_containers`, the DEBUG stderr line of `run_streaming`, and the returned stderr in a compose error message.
- **A multi-line value.** `secret_values_to_mask` keeps the full value (with its line break) and each line of 8 or more characters. A line break is a control character, so the JSON form of the full value is now a spelling, and the `\n` escape between the lines is masked with the value. The #913 test `test_each_line_of_a_multi_line_value_is_masked_in_its_escaped_spelling` expected `"[REDACTED]\n[REDACTED]"` for `json.dumps(value)`; it now expects `"[REDACTED]"`, and gets a second check with each line printed apart (`"[REDACTED]" "[REDACTED]"`, which passes before and after). This is the only change of an existing expected text. The 3 files of the issue's acceptance criterion 5 do not change. No spec scenario of #913 pins the old text (its design D2, `design.md:46`, describes it).
- **#896 side effect.** Measured on the host on 2026-12-28 with Docker Compose 5.6.1 (`docker compose config`, each line followed by `C=ok`) and `deployment_secret_values` plus `mask_secret_values`:

| `.env` line | value | `origin/dev` | with patch B |
|---|---|---|---|
| `B/C="canary<TAB>123456` (a real tab, no closing quote) | `canary<TAB>123456` | shows | masked |
| `B/C='canary<TAB>123456'` (a real tab) | `canary<TAB>123456` | shows | masked |
| `B/C="canary\t123456"` (a backslash and a `t` in the file) | `canary<TAB>123456` | shows | shows (compose prints `\\t`) |
| `B/C="canary\123456` (#896 row 9) | `canary\123456` | masked | masked |

The test `test_a_line_with_a_refused_key_and_a_tab_is_masked_in_the_compose_error` pins the first two rows with the measured compose texts. Issue #896 stays open.

### D4. The tests: one file

Patch A changes only `tests/unit/test_redaction_escaped_spellings.py`: 11 new test functions (127 cases), 1 import (`escaped_spellings`), 1 paragraph of the module docstring, and the expected text of the multi-line test (D3). `grep -c "^def test_"` gives 13 on `origin/dev` and 24 with A.

| Test | Cases | With A only |
|---|---|---|
| `test_a_docker_error_masks_a_value_with_a_control_character` | 6: the 3 measured Docker lines of the issue verbatim (tab and `"`, tab, bell), and 3 more measured lines: a bell last (`canary-12345678\a`), an escape first (`\x1bcanary-12345678`), and one value with each of the 32 codes 0x01-0x1f and 0x7f; the result is the line with `[REDACTED]` in place of the value form | 6 fail |
| `test_each_form_of_each_control_character_is_masked` | 99: each of the 33 codes 0x00-0x1f and 0x7f, in the value `ca<code>na"r\y'-12345678`, in its Go `%q` form (the measured rule, built in the test), `json.dumps` form and `repr()` form | 99 fail |
| `test_a_value_with_every_control_character_is_masked_whole_in_each_form` | 3: one value with all 33 codes, as Go `%q`, `json.dumps` and `repr()`; the result must be exactly `[REDACTED]`. Go `%q` and JSON write `\b \f \n \r \t` the same way, so for a value with only those the two forms are one text; here they differ, so a wrong entry in one table cannot hide behind the other (refuter finding R2) | 3 fail |
| `test_the_json_and_repr_forms_of_a_plain_value_with_a_control_character` | 8: `\t`, `\n`, `\a` and 0x7f in `ca<c>nary-12345678` (no backslash, no quote), as `json.dumps` and `repr()` | 8 fail |
| `test_a_repr_inside_a_larger_repr_is_masked_with_its_apostrophe_escaped` | 1: `it's\a-12345678` in `repr(value)` and in `repr('say "' + value + '"')` | fails |
| `test_the_spellings_of_a_value_with_a_control_character_keep_their_order` | 1: the full 9-text tuple of `pa\ss"\a0123'x-5678`, as literals | fails |
| `test_a_character_that_is_not_ascii_stays_as_it_is_in_each_form` | 1: the full 4-text tuple of `café\tna"ry-12345678`, as literals (`é` stays raw) | fails |
| `test_a_value_with_no_control_character_keeps_its_spellings` | 4: the tuples of `pa\ss"0123456789'x`, `plainvalue123`, `it's-0123456789` and `café-0123456789` on `origin/dev`, as literals | 4 pass |
| `test_a_dotenv_value_with_an_escaped_tab_is_masked_in_the_docker_error` | 1: `.env` `PW="ca\tna\"ry-12345678"` through `deployment_secret_values`, the first Docker line | fails |
| `test_a_failed_lookup_masks_a_value_with_a_tab_in_each_log_record` | 1: row 1 of the issue through `foreign_project_containers`, the real runner and a stub `docker` on `PATH` | fails |
| `test_a_line_with_a_refused_key_and_a_tab_is_masked_in_the_compose_error` | 2: the D3 rows with a real tab | 2 fail |
| `test_each_line_of_a_multi_line_value_is_masked_in_its_escaped_spelling` (changed) | 1 | fails |

The log-record test is a copy of `test_a_failed_lookup_masks_a_go_quoted_value_in_each_log_record` with the first Docker line: the stub runs `cat <file> >&2` and `exit 1`, so no shell quoting touches the text. It asserts `found == []`, the WARNING list is exactly the one masked message, the masked line is one of the runner's DEBUG messages, and no record holds `12345678`. The loop image has no Docker, so the stub is required. The measured Docker lines are long raw strings (up to 274 characters): `black` does not split a string, and the issue asks for the lines verbatim.

### D5. Overlap with open PR #919 (#917) and issue #920

PR #919 (head `16f6c83c`) changes `src/cli/utils/command_runner.py` and two test files, and does not touch `redaction.py`, the docs or `tests/unit/test_redaction_escaped_spellings.py`. Its `_a_spelling_changes`, `_masked_arguments` and `_masked_command` call `escaped_spellings(value)`. Measured on a detached worktree of `16f6c83c`:

- Patches A and B apply with `git apply -p1`. The masking test files of PR #919 (`test_command_runner_masked_command.py`, `test_command_runner_kept_characters.py`), the 3 files of acceptance criterion 5 and `<NEW>` give `121 passed` before and `248 passed` after (127 new cases).
- A random check of 20,000 commands `echo x <arg> y`, where `<arg>` is the Go `%q`, JSON or `repr()` form of a value with one control character, quoted by `shlex.quote` or in apostrophes, through `_masked_command`: on `16f6c83c`, 15,604 logged commands hold the last 9 characters of the value; with A and B, 0; 0 exceptions. On `origin/dev` with A and B: 1,020 (the `_masked_arguments` of `origin/dev` does not search the spellings, which is #917).

So either PR can merge first with no text conflict and no change of expected text. Issue #920 (a follow-up of PR #919) changes PR #919's `_masked_command` rule; it does not touch `escaped_spellings`.

### D6. Docs

In the "Secret values in output" note (`docs/docs/cli_reference.md:83`), the sentence "A tool that also escapes another character of the value can still show the value: for example a tab as `\t`, a character that is not ASCII as `\u00e9`, or a space or a `$` with a backslash before it." becomes three sentences: "For a value that holds an ASCII control character, such as a tab, the mask also replaces the full form of the value that Go `%q`, JSON and `repr()` print, for example a tab as `\t` (issue #918). A tool that escapes another character of the value can still show the value: for example a character that is not ASCII as `\u00e9`, or a space or a `$` with a backslash before it. A JSON writer that keeps a DEL character (0x7f) as it is, for example the `{{json}}` template of Docker, can also show a value that holds a DEL and another control character." The #896 example in the same note ("a key that compose refuses when its quoted value holds an escape such as `\\`, `\"`, `\'` or `\t`") stays, because such a line still shows (D3 table, row 3). `docs/mkdocs.yml` has no template plugin, and other pages already hold `{{`.

### D7. The spec delta uses ADDED, and narrows the #913 rule

`openspec/specs/cli-secret-masking/` does not exist on `origin/dev` `2a67c329`; the capability is in the unarchived change `fix-issue-862-mask-secret-values`. A `MODIFIED` delta fails `openspec validate --strict`, so this change ADDs one requirement with a name that no other change uses. The #913 requirement says "For a value with no backslash and no quote, the masked text MUST be the same as before this change"; this change masks more for such a value when it holds a control character. So the new requirement says that the #913 rule holds for a value with no backslash, no quote and no control character (refuter finding R6). The #913 folder does not change.

## Risks / Trade-offs

- **Cost.** Measured with 5,000 lines of 70 characters and 100 values of 16 characters: plain values 0.50 s on `origin/dev`, 0.57 s with B (the pattern check); values that each hold a tab 0.50 s on `origin/dev`, 2.14 s with B (3 more `translate` calls, 1 more `replace` and 1 more spelling for each value at each call of the mask). A deployment `.env` file seldom holds a control character. A long multi-line value costs more (see "Post-PR review", cost note).
- **More text is masked.** A text that holds a form of a value in a tool's escapes is the value in another form, so this is the intent. A multi-line value in JSON form now becomes one `[REDACTED]`, so the reader no longer sees the `\n` between its lines (D3).
- **A form can be in the text for another reason**, for example the text `ca\tnary-12345678` (a backslash and a `t`) next to a value with a real tab. Both spell the same characters for a reader, so to mask both is safe.
- **Other escapes stay open** (Non-Goals): a character that is not ASCII, a JSON writer that keeps 0x7f, the shell forms, an escape written in the `.env` file, and the logged command until #917 merges. The docs note says so.

## Test oracle (issue acceptance criteria)

| Criterion | Proof |
|---|---|
| Each of the 3 measured Docker lines, masked with its value, holds `[REDACTED]` and not `12345678`; the test fails on the base and passes after the change | `test_a_docker_error_masks_a_value_with_a_control_character` (cases `tab-and-double-quote`, `tab`, `bell`, and 3 more measured lines): with A only, 6 fail; with A and B, 6 pass |
| The JSON and `repr()` forms of the values with `\t`, `\n`, `\x07` and `\x7f` are masked | `test_the_json_and_repr_forms_of_a_plain_value_with_a_control_character` (8 cases), `test_each_form_of_each_control_character_is_masked` (99 cases, all 33 codes), `test_a_value_with_every_control_character_is_masked_whole_in_each_form` (3 cases) |
| For `'ca\tna"ry-12345678'`, no WARNING and no DEBUG record of the container lookup holds `12345678` | `test_a_failed_lookup_masks_a_value_with_a_tab_in_each_log_record` |
| For each value with no control character, `escaped_spellings` returns the same tuple as on the base | `test_a_value_with_no_control_character_keeps_its_spellings` (4 literal tuples, pass before and after); the random comparison (60,000 values: 0 differences in the tuple and in the mask) |
| `test_cli_redaction.py`, `test_command_runner_redaction.py` and `test_command_runner_timeout.py` pass with no change of their expected texts | The patches do not touch them: `39 passed` before and after; `190 passed` with `<NEW>` |
| The gate exits 0, with diff coverage of at least 80 % | Measured on the staged A and B tree: exit 0, diff coverage 100 % (14 lines); the hook gate of task 1.1 is the proof on the branch |

## Guard mutants

Each mutant was built from the patched `redaction.py` in a clean worktree of `origin/dev` with A and B, and run against `<NEW>` (151 cases). Each test name below drops its `test_` prefix.

| Mutant | Result | Failing tests (selected) |
|---|---|---|
| N1: no control pattern (always add the 4 forms) | `151 passed` | none: equivalent (D2) |
| N2: `_GO_QUOTE` with no named escape | `8 failed` | the Docker-line test, the every-code test, the each-code test |
| N3: `_GO_QUOTE` with uppercase hex | `11 failed` | the Docker-line test, the every-code test, the each-code test |
| N4: `_JSON` with uppercase hex | `12 failed` | the every-code test, the each-code test, the plain-value test |
| N5: `_JSON` with the named escapes of Go (`\a`, `\v`) | `5 failed` | the every-code test, the each-code test, the plain-value test |
| N6: `_REPR` with `\a` | `5 failed` | the larger-repr test, the every-code test, the each-code test |
| N7: no `repr()` form with `'` escaped | `36 failed` | the larger-repr test, the every-code test, the each-code test |
| N8: no JSON form | `32 failed` | the every-code test, the each-code test, the plain-value test |
| N9: no Go `%q` form | `33 failed` | the Docker-line test, the every-code test, the each-code test |
| N10: no `repr()` form with `'` as it is | `2 failed` | the larger-repr test, the order test |
| N11: `_GO_QUOTE` with no `"` escape | `32 failed` | the Docker-line test, the every-code test, the each-code test |
| N12: `_REPR` with a `"` escape | `36 failed` | the not-ASCII test, the every-code test, the each-code test |
| N13: the tables do not double a backslash | `105 failed` | the each-code test, the multi-line test, the order test |
| N14: the tables without 0x7f | `9 failed` | the Docker-line test, the every-code test, the each-code test |
| N15: the pattern without 0x7f | `5 failed` | the each-code test, the plain-value test |
| N16: the pattern without 0x00 | `3 failed` | the each-code test |
| N17: the new forms before the 5 spellings | `2 failed` | the not-ASCII test, the order test |
| N18: no deduplication | `4 failed` | the not-ASCII test, the no-control-character guard test |
| N19: the rejected design of D1 (`json.dumps(value)[1:-1]` and `repr(value)[1:-1]` only) | `3 failed` | the not-ASCII test, the larger-repr test, the order test |
| N20: the Go `%q` form with `'` escaped too | `31 failed` | the Docker-line test, the every-code test, the each-code test |
| N21: the pattern checks the first character only (`match`) | `123 failed` | each new test except the guard test, and the multi-line test |
| N22: one of `\b \f \n \r \t` removed from `_GO_QUOTE` (5 mutants) | `2 failed` each (`3` for `\t`) | the Docker-line test (`every-code`), the every-code test |
| N23: one of `\b \f \n \r \t` removed from `_JSON` (5 mutants) | `1 failed` each (`2` for `\t`) | the every-code test |
| N24: `_GO_QUOTE` keeps only `\a` and `\v` | `3 failed` | the Docker-line test, the every-code test, the not-ASCII test |
| N25: `_GO_QUOTE` writes a tab as `\T` | `3 failed` | the Docker-line test, the every-code test, the not-ASCII test |
| N26: `_JSON` with no named escape | `2 failed` | the every-code test, the not-ASCII test |
| N27: the pattern skips the first and the last character | `2 failed` | the Docker-line test (`bell-last`, `escape-first`) |
| N28: the pattern checks the first half only | `1 failed` | the Docker-line test (`bell-last`) |
| N29: the JSON form by `json.dumps` (escapes `é`) | `1 failed` | the not-ASCII test |

## Refuter pass (ultracode, Loop 1)

Three independent refuters (assumptions versus code, failure modes, missed cases) read the first version of this plan, the old code and the staged patches, and ran tests, mutants and real Docker and Docker Compose probes (3 agents, 0 errors, about 10.5 min). 11 findings, 9 distinct; Loop 1 checked each one against the code before it changed the plan. None needed a human decision.

- **R1 [medium, 2 refuters]: a wrong D5 total.** D5 said `239 passed` on the PR #919 head; the ready-made tree held an older copy of patch A. Re-measured on a fresh worktree of `16f6c83c`: now `248 passed` (127 new cases) with the final patches.
- **R2 [medium]: 13 table mutants survived.** Go `%q` and JSON write `\b \f \n \r \t` the same way, so a wrong entry in one table hid behind the other. Fixed in patch A: the every-code test (3 cases) and the `every-code` Docker line; mutants N22-N26 now fail.
- **R3 [low]: edge mutants survived.** No test value had a control character first or last. Fixed in patch A: 2 measured Docker lines (`bell-last`, `escape-first`); mutants N27 and N28 now fail.
- **R4 [low]: the `é` clause had no test.** Fixed in patch A: the not-ASCII test; mutant N29 now fails.
- **R5 [low, 2 refuters]: a 109-character docstring line** in patch B. Fixed: the paragraph is rewrapped with the same line count, so the anchors 116, 145 and 173 do not move.
- **R6 [low]: the #913 requirement and the new one contradicted each other** after archive. Fixed in the spec delta (D7).
- **R7 [low]: the docs did not name a JSON writer that keeps DEL.** Fixed in patch B (D6), with the Docker `{{json}}` measure in Non-Goals.
- **R8 [low]: the cost line said "9 spellings in place of 1".** A value with no backslash and no quote has at most 4. Fixed in "Risks / Trade-offs".
- **R9 [low]: the `git grep` claim in Non-Goals left out 2 docstring lines.** Fixed.
- **Held up (selected):** the patch sums and the patched file sums, the cited `origin/dev` and patched lines, every total and grep of task 1.1 (on the base and patched trees), the red (each failure an `AssertionError`, the stub `docker` runs), the 3 issue lines and the 32 codes with real Docker, the D3 compose table, the D1 escape tables against `json.dumps` and `repr()`, the claim that the 4 new forms equal spellings 3, 3, 2 and 4 for a value with no control character, `openspec validate --strict`, `black` and `isort`, and diff coverage 100 %.

## Measured (Loop 1, 2026-12-28, `origin/dev` `2a67c329`, host)

Built in a detached scratch worktree of `origin/dev` under `~/.cache`. Docker 29.9.2, Docker Compose 5.6.1, Python 3.11.15, black 24.10.0, isort 6.0.1.

```
3f68ade77c939c1f4adeaba21b623dd645fcf6ab8e29b46e044b3871b4377a32  A-tests.diff
94c59e628fce331f3ec947e505aec13548efe77e548e9d660c8fa275e52aa7cd  B-control-char-spellings.diff
```

Patched files (SHA-256): `src/cli/utils/redaction.py` `b0c14943f50b90956c99ff52978da9a3be3457a762ebdcdf34c3aff67c92e4a4`, `tests/unit/test_redaction_escaped_spellings.py` `f5ff459913af685a49cfea2779a82371290b79f862705ed0b4e4add2e4796f12`, `docs/docs/cli_reference.md` `f3e0fa5d4066d6434d1e91c87a208e48673513873d5a546ad8801dfef1a75426`.

- The 3 Docker lines of the issue, measured again: the same text, byte for byte.
- `<NEW>` = `tests/unit/test_redaction_escaped_spellings.py`. On `origin/dev`: `24 passed`. With A only: `124 failed, 27 passed`; each failure is an `AssertionError` (no import, collection or setup error). The 27 that pass are the 23 unchanged cases of #913 and the 4 cases of `test_a_value_with_no_control_character_keeps_its_spellings`. With A and B: `151 passed`.
- The 3 files of acceptance criterion 5: `39 passed` before and after; with `<NEW>`: `190 passed`.
- `<WIDE>` (`grep -l "mask_secret_values\|secret_values\|redaction\|CommandRunner\|command_runner\|DeploymentManager\|deployment_manager\|REDACTED\|cli_reference\|escaped_spellings" tests/unit/*.py`): 28 files before and after. `897 passed, 7 skipped` on `origin/dev`; `1024 passed, 7 skipped` with A and B (127 new cases). No test changed state except the multi-line test (D3).
- Both patches apply in order with `git apply -p1` to a fresh worktree of `origin/dev`, and the 3 files are byte-identical to the scratch files. `black --check` and `isort --check-only` are clean on the 2 Python files. `redaction.py` has no line over 88 characters.
- The full gate (the repository gate script, bare) on the staged A and B tree: `9186 passed, 60 skipped, 1 xfailed`; diff coverage 100 % (14 lines, `redaction.py`); exit 0.
- Random comparisons (seed 918): D1 (60,000 values), D5 (20,000 commands). Cost: "Risks / Trade-offs".
- `grep -n "^def escaped_spellings\|if _CONTROL_CHARACTER.search(value):\|for spelling in escaped_spellings(value):" src/cli/utils/redaction.py` with A and B: `116:`, `145:`, `173:`.
- Docs counts (`grep -c`), `origin/dev` then with B: `issue #918` 0 then 1; `A tool that also escapes another character` 1 then 0; `A JSON writer that keeps a DEL character` 0 then 1; `a key that compose refuses when its quoted value holds an escape` 1 then 1.

## Post-PR review (ultracode, wrap-up 1, 2026-12-28)

Head `5ba1ac3c` (PR #921). 3 finders (correctness, acceptance criteria, regression against `origin/dev`), then 2 refuters for each finder with findings: 5 agents, 0 errors, about 15 min. No verify cap.

| Finding | Severity | Verdict | Fixed in |
|---|---|---|---|
| C1: the module docstring (`redaction.py:8-9`), the `escaped_spellings` docstring (`:128-132`) and the comment at `:87` say that the full Go `%q`, JSON and `repr()` form is masked. They do not say that each table keeps a character that is not ASCII as it is. For `'caf\u00e9\tna"ry-12345678'` (Python literal), `json.dumps` writes `\u00e9`, and that form shows on the head and on `origin/dev`. The docs (`cli_reference.md:83`), the spec delta and Non-Goals say it; the docstrings do not. | low | confirmed 2 of 2 | patch C, task 3.1 |
| C2: the PR body held a raw DEL character in place of the text `\u007f` (D1 table, row `_JSON`), and the character `é` in place of the text `\u00e9` (Non-Goals). This file has the correct text. | low | confirmed 2 of 2 | the PR body (wrap-up 1) |
| C3: D2 and "Risks / Trade-offs" said "4 `translate` calls". The code makes 3 (`_REPR`, `_GO_QUOTE`, `_JSON`) and 1 `replace`. | low | confirmed 2 of 2 | this file and the PR body (wrap-up 1) |

Totals: found 3, confirmed 3, disputed 0, refuted 0, unverified 0.

**Patch C** (`patches/C-docstrings.diff`) changes only 2 docstrings and 1 comment of `src/cli/utils/redaction.py`; no code and no test. Built and measured in a detached worktree of `5ba1ac3c`:

```
197544bd77118961533eba9a219684b00dc84b14330bb697ec70c75a82502ad9  C-docstrings.diff
a42daa4ea5fb7e209f88b976a44e3f17344048ece07a445291293d39ea828746  src/cli/utils/redaction.py (with C)
```

- `git apply --check -p1` is clean on `5ba1ac3c`. `black --check` and `isort --check-only` are clean. No line is over 88 characters.
- `<THREE>` plus `<NEW>`: `190 passed` with C (the same as without C).
- `_JSON` equals `json.dumps(c)[1:-1]` for each of the 128 ASCII characters, so the new comment is true.
- `grep -c` on `redaction.py`, without C then with C: `that is not ASCII stays as it is in each form` 0 then 1; `is not ASCII as it is, so for a value` 0 then 1; `json.dumps writes each ASCII character` 0 then 1; `json.dumps writes it\.` 1 then 0.

**What held** (selected):

- Forms against the real tools: Docker 29.9.2 printed the `_GO_QUOTE` form for 128 values (the 32 codes 0x01-0x1f and 0x7f, each in 4 templates), and `docker version --format '{{printf "%q" ...}}'` for all 33 codes: 0 differences. 136,003 ASCII values with a control character: 0 misses for the Go `%q`, `json.dumps`, `repr()` forms and `repr()` of a larger text.
- Differential fuzz against `origin/dev` with a unique tag in each value: `mask_secret_values` 200,000 texts and `_masked_command` 184,807 commands: 0 new leaks, 0 exceptions. A second mask over masked text (180,000 cases): 10 tags show on the head and not on `origin/dev`. Each needs a Non-Goal form and a cut value that holds part of the `[REDACTED]` marker, so `origin/dev` hides it only by a chance match on its own marker (the #920 family). The path of `_masked_command` does not depend on `escaped_spellings`.
- `run_streaming` with a real subprocess: 300 tagged values in 6 forms each: 0 tags in a DEBUG record or in the returned text (253 on `origin/dev`).
- Each acceptance criterion of #918 has a test that fails on `origin/dev` and passes on the head. Mutants N1-N29 give the failure counts of "Guard mutants" (N28 differs only in how "the first half" is rounded; it is killed either way). Totals: `124 failed, 27 passed` (A only), `151 passed`, `190 passed`, `<WIDE>` `897 passed, 7 skipped` then `1024 passed, 7 skipped`.
- With PR #919 (`16f6c83c`): both diffs apply in either order; `248 passed`; 0 tags in the logged command with both.

**Cost note (not a finding).** "Risks / Trade-offs" measures only short values. For a long multi-line value (for example a PEM key in a `secrets/*.txt` file), each call of the mask does 3 `translate` calls of the full value. Measured by wrap-up 1: 20 plain values and one multi-line value of 1,743 characters, 20,000 lines masked one at a time and then joined: 1.07 s on `origin/dev`, 6.63 s on the head. The regression finder measured a real `run_streaming` of `cat` with 20,000 lines: 1.11 s, then 5.13 s. That is about 3,000 lines per second, faster than compose writes. A human decides whether to compute the spellings once for each `redact` tuple.

## Post-PR review 2 (4AM review run, 2026-12-28, PR #921 head `3b8040fa`)

A synchronous Codex adversarial pass gave 3 medium findings. Each was reproduced on the host against `origin/dev` `2a67c329`.

- **Fixed: the docs promised the full form for a control character at an end of a value.** `secret_values_to_mask` strips each value first (`str.strip()`, which also removes a tab, a newline, a carriage return and the codes 0x1c-0x1f), so such a character is in no form of the value. For the value `<tab>12345678`, a JSON text gives `"\t[REDACTED]"` (the same on `origin/dev`), and `<tab>1234567` is not masked. The CLI reference now says so. `test_the_docs_show_a_control_character_at_an_end_of_a_value` pins both outputs and the docs example (red before the docs change: `1 failed, 151 passed`, an `AssertionError`; green: `152 passed`).
  - Round 2 (synchronous Codex pass on `b29b8f4a`): that test passed with a wrong docs input, with the short-value claim reversed, and with `lstrip()` in place of `strip()`. The escape can also show only in part: for `<tab>tttttttt`, the value `tttttttt` matches from the `t` of the escape, so only the backslash shows. The docs sentence now says "can show ..., whole or in part" and gives a trailing case (`12345678<CR>` gives `"[REDACTED]\r"`, `1234567<tab>` is not masked). The test builds the docs phrase from the real outputs of each documented input. It fails against `lstrip()`, `rstrip()`, a changed docs input and a reversed claim (`1 failed` each).
- **Not changed: a JSON control escape inside an escaped literal backslash.** For the value `<BEL>-nary-12345678`, the JSON text of the literal string `\u0007-nary-12345678` holds the exact JSON form of the value, and a reader can decode it. The mask replaces each value wherever it occurs; `origin/dev` does the same for a value that starts with a backslash (the doubled spelling of `\abc-12345678` in the JSON text of `\\abc-12345678` gives `"\\[REDACTED]"`). The masked text was never valid JSON by contract.
- **Not changed: the second mask of the failed lookup warning.** `origin/dev` hides the tail only through a registered value that holds the full marker text `[REDACTED]` and matches the marker that its own first mask wrote. The stderr does not hold that value as written.
