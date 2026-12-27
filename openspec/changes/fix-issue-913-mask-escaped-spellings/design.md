## Context

`mask_secret_values` (`src/cli/utils/redaction.py:70-105` on `origin/dev` `91ea50cd`) is the one mask of the archi CLI. `secret_values_to_mask` (`:51-67`) strips each value, drops each value of fewer than 8 characters, adds each line of 8 or more characters of a multi-line value, and sorts the result. `mask_secret_values` then finds each occurrence of each such value with `str.find` (also an occurrence that overlaps another), merges the spans, and puts one `[REDACTED]` in place of each merged span.

Issue #913 lists four review findings of one shape: a tool printed a secret value in a quoted form, and the literal mask did not find it. Rows 1, 2 and 4 of the issue are fixed at their sites (the lookup does not log its stdout, `error_text`, `_masked_command`). Row 3 is open on `dev`: Docker prints its errors with Go `%q`, so a value with a backslash shows with `\\` in the lookup WARNING and in the runner's DEBUG stderr line. A fix at each site leaves the cause, so the issue asks for the fix in the mask.

## Goals / Non-Goals

**Goals:**
- The mask hides each spelling of a value that a backslash-escaping quoter prints: JSON, Go `%q`, Python `repr()`, bash `printf %q` (for a value with no shell-special character), and the value with only its backslashes doubled.
- The five spellings of the issue's Plan step 1, for the value `pa\ss"0123456789'x`, are masked whole, so `0123456789` is not in the result.
- The row-3 path (`foreign_project_containers`, the real runner, a `docker` that prints the Go-quoted value to stderr and exits 1) logs no record that holds `0123456789`.
- For each value with no backslash and no quote, `mask_secret_values` gives the same text as before.
- The 8-character floor stays on the value.

**Non-Goals:**
- The escape of any other character of a value: a control character (`\t`, `\x07`), a character that is not ASCII (`json.dumps` with `ensure_ascii=True` writes `é` as `\u00e9`), or a space, `$` or other character that bash `printf %q` escapes. Such a value can still show in a tool's escaped form. To mask these forms for a value with no backslash and no quote breaks the issue's constraint that the masked text of such a value must not change. No CLI path in `src/cli` is known to print such a form of a secret value (`grep -rn printf src/cli` finds only the new docstring). The docs note says that these forms can still show.
- The shell spellings of `shlex.quote` (`'"'"'`). Row 4 of the issue is fixed at its site by `_masked_command`, and open PR #914 (#912) extends that fix.
- The rows of open issue #896 other than 8 and 9, and the refused-key lines of D4 that still show. Those need a change of `deployment_secret_values` (the values), not of the mask. Rows 8 and 9 of #896 are masked by this change as a side effect (D4).
- A change of `secret_values_to_mask`, of its callers, of `command_runner.py` (open PR #914 rewrites `_masked_command`), or of the fixes of rows 1, 2 and 4.

## Decisions

### D1. The escaped spellings: each backslash doubled, each kind of quote with or without a backslash

`escaped_spellings(value)` returns, in this order and with duplicates removed:

1. `value`;
2. `doubled = value.replace("\\", "\\\\")` (Python `repr()` of a value with only one kind of quote, or with none);
3. `quoted = doubled.replace('"', '\\"')` (JSON, and Go `%q` for printable text: Docker 29.9.2 printed `pa\\ss\"0123456789'x` for the issue's value);
4. `doubled.replace("'", "\\'")` (Python `repr()` of a value with both kinds of quote);
5. `quoted.replace("'", "\\'")` (bash `printf %q` of a value with no space and no other shell-special character: it printed `pa\\ss\"0123456789\'x`).

The backslashes are doubled first, so the backslash that a quote escape adds is not doubled. A value with no backslash and no quote gives a tuple of one text, so the mask of such a value is unchanged by construction (the Goal). The function is public so that a reader of `mask_secret_values` finds the rule by name.

Alternatives considered:
- `json.dumps(value)[1:-1]` and `repr(value)[1:-1]` from the standard library. For a value with a control character or a character that is not ASCII, they add spellings with `\t` or `\u00e9`, also for a value with no backslash and no quote, which the issue's constraint forbids. To add them only for a value with a backslash or a quote gives a rule that hides `p\u00e4ss\\word` but not `p\u00e4ssword`. The hand-built rule touches only `\`, `"` and `'`, and covers the five spellings of the issue for each value whose other characters a tool prints as they are.
- One regular expression for each value, with `\\{1,2}` for each backslash and `\\?` before each quote. It also matches a mix of escapes that no tool prints, a run of backslashes needs care to avoid slow backtracking, and the issue's Plan step 4 asks to add spellings to the values that the mask looks for and to mask as now. Rejected.
- A form with a quote escaped but the backslashes not doubled. No measured tool prints it (each tool above that escapes a quote also doubles each backslash). Rejected.

### D2. Where: in `mask_secret_values`, after the floor

`mask_secret_values` keeps its first step, `secret_values_to_mask(values)`, then runs its `str.find` loop (each occurrence, at each position, `start + 1`) once for each text of `escaped_spellings(value)`. All spans of all spellings of all values go into the one list, so the merge step is unchanged: an escaped spelling that overlaps another value, another spelling, or itself becomes one `[REDACTED]`.

- The floor is applied to the value before the spellings are made. So a 7-character value (`ab\cd12`) is not masked, also in its 8-character spelling `ab\\cd12`.
- Each line of a multi-line value is a value of its own in `secret_values_to_mask`, so each line also gets its escaped spellings. A JSON form of a multi-line value (`"line-one\\0123456789\nline-two\"abcdefghij"`) is masked line by line around the `\n` escape.
- The spellings are searched in each text, also when the literal value is in it: the lookup WARNING can hold the directory with the literal value and the engine error with the Go `%q` spelling.
- `secret_values_to_mask` does not change. Its callers (`DeploymentManager.secret_values`, `CommandRunner.run_streaming`, `deployment_secret_values`) keep their values.

### D3. The tests: one new file

`tests/unit/test_redaction_escaped_spellings.py` (new; patch A): 11 tests, 19 cases. The existing test files do not change, so their expected texts are the proof of the Goal "unchanged for a plain value" (acceptance criterion 4).

| Test | Cases | On `origin/dev` |
|---|---|---|
| `test_each_spelling_of_the_value_is_masked` | 6: literal, `json` (`json.dumps(VALUE)[1:-1]`), `repr` (`repr(VALUE)[1:-1]`), `go-q` (the Docker 29.9.2 text), `backslash-doubled`, `bash-printf-q` (the bash text) | `literal` passes, 5 fail |
| `test_the_spellings_of_the_issue_are_distinct` | 1: the 6 cases give 5 distinct texts, and Go `%q` equals the JSON form for this ASCII value (so no case is a silent duplicate) | passes |
| `test_a_value_with_a_quote_and_no_backslash_is_masked_escaped` | 3: `ab"cd-0123456789` as JSON, `ab'cd-0123456789` as bash, `ab"c'd-0123456789` as `repr()` | 3 fail |
| `test_a_short_value_is_not_masked_in_any_spelling` | 1: `ab\cd12` in its literal, doubled and JSON forms | passes |
| `test_a_value_with_no_backslash_and_no_quote_masks_only_its_literal_text` | 1: `plain-0123456789` next to `\"` and inside a JSON string; only the value is replaced | passes |
| `test_each_line_of_a_multi_line_value_is_masked_in_its_escaped_spelling` | 1 | fails |
| `test_an_escaped_spelling_that_overlaps_another_value_is_one_marker` | 1 | fails |
| `test_each_occurrence_of_each_spelling_is_masked_next_to_the_literal_value` | 1: the literal value once and the Go `%q` spelling twice in one text | fails |
| `test_an_escaped_spelling_that_overlaps_itself_is_masked_whole` | 1: `x\x\x\x\`, whose doubled spelling is in the text twice, 3 characters apart | fails |
| `test_a_line_with_a_refused_key_is_masked_in_the_compose_error` | 2: #896 rows 8 and 9, the `.env` bytes through `deployment_secret_values`, the Docker Compose 5.6.1 text | 2 fail |
| `test_a_failed_lookup_masks_a_go_quoted_value_in_each_log_record` | 1: row 3 (below) | fails |

The row-3 test follows `test_a_timed_out_lookup_masks_a_secret_value_with_an_apostrophe` (`tests/unit/test_deployment_manager_foreign_project.py:817-843`): a stub `docker` in a new `bin` directory first on `PATH`, and the real `CommandRunner`. The stub runs `cat <file> >&2` and `exit 1`, where the file holds the Docker 29.9.2 parse error for `pa\ss-0123456789`, so no shell quoting touches the text. The test sets DEBUG on the loggers `src.cli.managers.deployment_manager` and `src.cli.utils.command_runner`, and asserts: `found == []`; the WARNING list is exactly the one masked message; the masked error is one of the runner's DEBUG messages (so the capture saw the stderr line); and no record holds `0123456789`. The loop image has no Docker, so the stub is required.

### D4. Docs, and the refused-key lines of #896

The "Secret values in output" note (`docs/docs/cli_reference.md:83`) gets two sentences after "A value of 8 or more characters is masked wherever it occurs": the mask replaces each escaped spelling of a value with a backslash or a quote, as JSON, Go `%q` and `repr()` print it; a tool that also escapes another character of the value (a tab, a character that is not ASCII, a space or a `$`) can still show it. bash `printf %q` is not named in the docs (no CLI path prints it, and it also escapes a space and `$`).

The same note says that "a key that compose refuses when the value holds `"` or `\`" can still show (issue #896). Compose prints such a line raw in Go `%q` form, and the mask spells the value as python-dotenv decodes it. Measured on the host on 2026-12-27 with Docker Compose 5.6.1 (`docker compose config`, each line followed by `C=ok`) and the patched mask:

| `.env` line | values | with patch B |
|---|---|---|
| `B/C='canary123456"` (#896 row 8) | `canary123456"` | masked |
| `B/C="canary\123456` (#896 row 9) | `canary\123456` | masked |
| `B/C='canary\123456'`, `B/C="canary\123456"`, `B/C=canary\123456` | `canary\123456` | masked |
| `B/C="canary\\123456"`, `B/C='canary\\123456'` | `canary\123456` | shows (compose prints `\\\\`) |
| `B/C="canary\"123456"` | `canary"123456` | shows (compose prints `\\\"`) |
| `B/C='canary123456\''` | `canary123456'` | shows |
| `B/C="canary\t123456"` | `canary<TAB>123456` | shows |

All 8 lines show on `origin/dev`. So the sentence keeps the refused-key example, narrowed to "a key that compose refuses when its quoted value holds an escape such as `\\`, `\"`, `\'` or `\t` (issue #896)". The test `test_a_line_with_a_refused_key_is_masked_in_the_compose_error` pins rows 8 and 9. Issue #896 stays open: its Plan step 4 (also collect the Go `%q` form of a refused-key value) is still needed for a quoted value with an escape, because compose Go-quotes the raw escaped text.

### D5. Overlap with open PR #914 (#912)

PR #914 (head `14efbaa8`) changes `src/cli/utils/command_runner.py` and adds `tests/unit/test_command_runner_masked_command.py`. It does not touch `redaction.py`, the docs or the new test file. Measured: on an archive of the #914 head, patches A and B apply with `git apply -p1`, and its 4 masking test files plus the new file give `76 passed` (57 before the patches, plus the 19 new cases). So either PR can merge first with no text conflict and no change of expected text.

Two interactions in meaning (refuter findings FM3 and MC6, both reproduced, both need a secret value inside a command line):
- **Merge #914 first.** On `origin/dev`, `_masked_command` (`command_runner.py:24-37`) takes the `shlex.join` path only when the mask of one argument changes it. With patch B, an argument that holds an escaped spelling now changes, so the path switches, and on that path a value that spans two arguments is not masked (the #912 defect). Example: values `ab\cd-0123456789` and `abc  def12345`, command `echo abc  def12345 'ab\\cd-0123456789'`: `origin/dev` logs `echo [REDACTED] 'ab\\cd-0123456789'`; with A and B it logs `echo abc def12345 '[REDACTED]'`; on the #914 head with A and B it logs `echo '[REDACTED]' '[REDACTED]' '[REDACTED]'`.
- **After both merge.** #914's `_masked_arguments` looks for the literal value (and a form with the whitespace collapsed), not for `escaped_spellings(value)`. A command argument that holds an escaped spelling (`echo "pa\\\\ss-0123456789"` for the value `pa\ss-0123456789`) is masked with A and B on `origin/dev`, and shows on the #914 head with A and B, as it shows on `origin/dev` today. Whichever PR merges second can make `_masked_arguments` search `escaped_spellings(value)` too; this change does not touch `command_runner.py`.

### D6. The spec delta uses ADDED

`openspec/specs/cli-secret-masking/` does not exist on `origin/dev` `91ea50cd`; the capability is in the unarchived change `fix-issue-862-mask-secret-values`. A `MODIFIED` delta fails `openspec validate --strict`, so this change ADDs one requirement with a name that no other change uses.

## Risks / Trade-offs

- **More text can be masked.** A text that holds an escaped spelling of a value is now masked there. Such a text is the value in another form, so this is the intent. For a plain value (no backslash, no quote), `mask_secret_values` masks the same text as before; a 20,000-case random comparison of the two masks (a refuter's check) found 0 differences.
- **Merge order with #914** (D5): before #914 merges, one contrived command line can log a different secret than now. Merge #914 first.
- **A spelling can be in the text for another reason.** For example, a value `ab\cd-0123456789` and an unrelated text `ab\\cd-0123456789`. Both spell the same characters for a reader, so to mask both is safe.
- **Cost.** Each value gives at most 5 `str.find` loops in place of 1, and only a value with a backslash or a quote gives more than 1. A refuter measured 5000 lines and 100 values: 0.27 s on `origin/dev`, 0.48 s with B (plain values), 0.80 s with B (values with a quote and a backslash).
- **Other escapes stay open** (Non-Goals): a control character, `\uXXXX`, a shell-special character, the shell forms, and the refused-key lines of D4 that still show. The docs note says so.
- **Partial escapes.** A tool that escapes only some of the quotes of a value (no measured tool does) is not covered.

## Test oracle (issue acceptance criteria)

| Criterion | Proof |
|---|---|
| The new tests fail on `origin/dev` and pass after the change | Patch A alone on `origin/dev`: `15 failed, 4 passed` (each failure an `AssertionError`); A and B: `19 passed` (Measured) |
| The five spellings of Plan step 1 are masked, `0123456789` not in the result | `test_each_spelling_of_the_value_is_masked` (cases `literal`, `json`, `repr`, `go-q`, `backslash-doubled`) |
| Row 3: no WARNING and no DEBUG record holds `0123456789` | `test_a_failed_lookup_masks_a_go_quoted_value_in_each_log_record` |
| `test_cli_redaction.py`, `test_command_runner_redaction.py`, `test_command_runner_timeout.py` pass with no change to their expected texts | Patches A and B do not touch them; they give 18 + 12 + 9 = 39 passed before and after, and `58 passed` with the new file |
| The full gate passes on the PR head, diff coverage at least 80 % | The hook gate of task 1.1 (Measured gives the host total) |

## Guard mutants

Each mutant was built from the patched `redaction.py` in the scratch worktree and run against the new file (19 cases). Each one fails at least one named test:

| Mutant | Result | Failing tests |
|---|---|---|
| M1: no `doubled` spelling | `1 failed, 18 passed` | `[backslash-doubled]` |
| M2: no `quoted` spelling | `3 failed, 16 passed` | `[json]`, `[go-q]`, the each-occurrence test |
| M3: no `doubled` with `\'` | `2 failed, 17 passed` | `[repr]`, `[repr-both]` |
| M4: no `quoted` with `\'` | `1 failed, 18 passed` | `[bash-printf-q]` |
| M5: quote escape before the doubling (`\\"`) | `7 failed, 12 passed` | `[json]`, `[go-q]`, `[bash-printf-q]`, `[json-double-quote]`, `[896-row-8]`, the multi-line test, the each-occurrence test |
| M6: the floor on the spelling, not on the value | `1 failed, 18 passed` | `test_a_short_value_is_not_masked_in_any_spelling` |
| M7: spellings only for a value with a backslash | `5 failed, 14 passed` | `[json-double-quote]`, `[bash-apostrophe]`, `[repr-both]`, `[896-row-8]`, the multi-line test |
| M8: spellings only for a value with a quote | `5 failed, 14 passed` | the row-3 test, `[896-row-9]`, the overlap test, the self-overlap test, the multi-line test |
| M9: each spelling masked at its first occurrence only | `3 failed, 16 passed` | the each-occurrence test, the self-overlap test, the plain-value test |
| M10: no escaped spelling when the literal value is in the text | `1 failed, 18 passed` | the each-occurrence test |
| M11: search from `start + len(spelling)` (no overlapping occurrence) | `1 failed, 18 passed` | the self-overlap test |

## Refuter pass (ultracode, Loop 1)

Three independent refuters (assumptions versus code, failure modes, missed cases) read the first version of this plan, the old code and the staged patches, and ran tests, mutants and real Docker, Docker Compose and bash probes (3 agents, 0 errors, about 13 min). 16 findings, 12 distinct; Loop 1 checked each one against the code before it changed the plan:

- **Fixed in the plan (would have halted the loop):** task 1.1 step 3 said `51 passed` for the 4 files; the real total was `56` (now `58`), because 5 cases were added after the measure. Section 0 STOPs on a total that differs, so the night would have ended with no PR (2 refuters, both reproduced).
- **Fixed in the patches:** patch B deleted the docs caveat for a refused-key line, but 5 of 8 such lines still show (D4 table, re-measured by Loop 1 with Docker Compose 5.6.1); the caveat now stays, narrowed (2 refuters). bash `printf %q` also escapes a space and `$`, so the docs no longer name it and the docstring qualifies it (2 refuters). Three mutants of patch B (M9, M10, M11) passed all 17 cases; 2 new tests now kill them.
- **Fixed in the task text:** `git diff --stat` does not list the new untracked file (now `git status --porcelain`); `git diff origin/dev --stat` lists the files of PR #914 if it merges first (now `origin/dev...HEAD`); the `<WIDE>` totals are a host reference, and the STOP rule now fires only on a failure or an error; the PR body must not put a closing keyword before #896; the docs-contract file count in Measured.
- **Recorded in D5 and "Risks / Trade-offs":** the `_masked_command` path switch before #914 merges (merge #914 first), and `_masked_arguments` of #914 not searching the escaped spellings after both merge.
- **Held up (selected):** the patch sums, the cited lines and the 26 call sites; the red is the claimed red (each failure an `AssertionError`, and the row-3 stub ran); the row-3 test is not hollow (both loggers captured, the runner's DEBUG line asserted); the Docker, bash and Compose texts byte for byte; a plain value is unchanged (20,000 random cases); edge values (a trailing or leading backslash, 8 backslashes, 8 quotes) are masked whole; mutants M1-M8; the cost; the #914 overlap in text and tests; rows 1, 2 and 4 of the issue stay fixed.

## Measured (Loop 1, 2026-12-27, `origin/dev` `91ea50cd`, host)

Built in a detached scratch worktree of `origin/dev` under `~/.cache`. Docker 29.9.2, Docker Compose 5.6.1, bash 5, Python 3.11, black 24.10.0, isort 6.0.1.

```
cb7a2954f56779694b95c3a9063f88639bee43c1c1d61d99de769ac9177266ae  A-tests.diff
f95078b5a708315e9f5e6681a28e08cb165e44a2f1b3a2c22aa7b7bdc0306e5a  B-escaped-spellings.diff
```

- Patch A alone, in a clean worktree of `origin/dev`: the new file gives `15 failed, 4 passed`. Each failure is an `AssertionError`. The 4 that pass are `[literal]`, the distinct-spellings test, the short-value test and the plain-value test.
- Patches A and B: the new file gives `19 passed`. The 3 files of acceptance criterion 4 plus the new file give `58 passed` (18 + 12 + 9 + 19).
- `<WIDE>` (`grep -l "mask_secret_values\|secret_values\|redaction\|CommandRunner\|command_runner\|DeploymentManager\|deployment_manager\|REDACTED\|cli_reference" tests/unit/*.py`): 26 files on `origin/dev`, `845 passed, 7 skipped`; 27 files with A and B (the new file matches), `864 passed, 7 skipped`. No test changed state. The `cli_reference` pattern adds 1 file (`test_port_rejection_docs_contract.py`, 40 tests); it does not pin the edited sentences.
- Both patches apply in order with `git apply -p1` to a fresh `git archive` of `origin/dev`, and the 3 files are byte-identical to the scratch files. `black --check` and `isort --check-only` are clean on the 2 Python files.
- The full gate (the repository gate script, bare) on the staged A+B tree in the scratch worktree: `9026 passed, 60 skipped, 1 xfailed`; diff coverage 100 % (10 lines, `redaction.py`); exit 0.
- #896 rows through `deployment_secret_values` and `mask_secret_values`: see the D4 table. On `origin/dev` all rows show.

## Post-PR review (ultracode wrap-up, 2026-12-27, PR #916 head `6bc6be18`)

Three finders read the PR diff (correctness, the issue's acceptance criteria, regression risk for the callers). Two refuters checked each finding: one ran the repro again, one checked scope and impact. Result: 3 findings, 2 distinct, 0 unverified. The regression finder found nothing. No finder found a leak in the code of the PR, and no finder found a wrong spelling (fuzz against `json.dumps`, `repr()`, real Docker 29.9.2 Go `%q` and real bash `printf %q`: 0 bad).

- **Q1 [low], confirmed.** No test value repeats an escaped character: each value holds at most one `"`, at most one `'`, and no two backslashes side by side. So the word "each" of the spec delta has no test. Two finders found it. The acceptance copy: 2 of 2 refuters did not refute it. The correctness copy: 1 did not refute it; 1 refuted it because the code is correct today, but it reproduced the result. All 4 refuters reproduced it. On `6bc6be18`, mutants MA, MB1, MB2 and MH (table below) each give `19 passed` on the new file, and a mutant with all three `count=1` edits gives `9026 passed, 60 skipped, 1 xfailed` on all of `tests/unit/`. Each mutant shows the value: for example, with MA the JSON text `ab\"cd\"ef-0123456789` stays as it is.
- **Q2 [low], confirmed (2 of 2).** The comment in `test_the_spellings_of_the_issue_are_distinct` says "Go %q is the JSON form for ASCII". That is true for printable ASCII only. For an ASCII control character, Docker 29.9.2 prints `\a` and `\x7f`, and `json.dumps` prints `\u0007` and `\u007f`. The assertion next to the comment is correct for `VALUE`, and D3 words it correctly.

Patch C (`patches/C-post-pr-findings.diff`) closes Q1 and Q2. It changes only `tests/unit/test_redaction_escaped_spellings.py`: 1 new test function, `test_each_repeated_escaped_character_is_escaped` (4 cases: `json-two-double-quotes`, `repr-two-apostrophes`, `bash-two-apostrophes`, `json-two-backslashes`), and the comment of Q2. It changes no code. The code is already correct, so the new cases pass at once; they kill the 4 mutants. The bash text `a\"b\'c\'d-0123456789` is the output of bash 5 `printf '%q'` on the host. Measured on a `git worktree add --detach` of `6bc6be18`:

| Mutant | Edit in `escaped_spellings` | Without C | With C |
|---|---|---|---|
| MA | `quoted = doubled.replace('"', '\\"', 1)` | `19 passed` | `1 failed`: `[json-two-double-quotes]` |
| MB1 | `doubled.replace("'", "\\'", 1)` (the 4th spelling) | `19 passed` | `1 failed`: `[repr-two-apostrophes]` |
| MB2 | `quoted.replace("'", "\\'", 1)` (the 5th spelling) | `19 passed` | `1 failed`: `[bash-two-apostrophes]` |
| MH | `doubled = re.sub(r"\\+", r"\\\\", value)` (a run of backslashes becomes two) | `19 passed` | `1 failed`: `[json-two-backslashes]` |

With C: the new file gives `23 passed`; the 3 files of acceptance criterion 4 plus the new file give `62 passed` (18 + 12 + 9 + 23); `<WIDE>` (27 files) gives `868 passed, 7 skipped` on the host. `grep -c "^def test_" tests/unit/test_redaction_escaped_spellings.py` gives `12`. `black` 24.10.0 and `isort` 6.0.1 are clean on the file. `git apply --check -p1` passes on `6bc6be18`.
- SHA-256: `patches/C-post-pr-findings.diff` `32cf6d19ee8c0b7b6e3a60fb766a402de7d18148822578223f3352954a33b03d`; patched `tests/unit/test_redaction_escaped_spellings.py` `7b2b14236689a514e7871e29247fec314bb642ce0677ece209477e3d1d4159aa`.

## Nightly review (review run of 2026-12-27, 07:56 EST, PR #916 head `faee480f`)

PR #914 merged into `dev` as `15cf5e65`. Before that, the Codex code review of `faee480f` gave one P1 finding (`src/cli/utils/redaction.py:115`): the first example of D5. The finding is valid on the PR head alone, because the head still has the `_masked_command` of `91ea50cd`. Measured with `run_streaming` on `faee480f`: `Executing command: echo abc def12345 '[REDACTED]'`.

Fix: the review run merged `origin/dev` `15cf5e65` into the PR head (merge commit `77dc5b1e`). There was no conflict: #914 changes `command_runner.py`, and this change changes `redaction.py`. So the PR head now has the fix of #912. The new test `test_a_value_across_two_arguments_stays_masked_next_to_an_escaped_spelling` pins the D5 example on the real path (`run_streaming`, the DEBUG record):

- On `faee480f`: `1 failed, 23 passed`; the logged command is `echo abc def12345 '[REDACTED]'`.
- On `77dc5b1e`: `24 passed`; the logged command is `echo '[REDACTED]' '[REDACTED]' '[REDACTED]'`.
- The masking test files of both PRs (`<NEW>`, `test_command_runner_masked_command.py` and the 3 files of acceptance criterion 4) give `91 passed`.

The first half of D5 ("Merge #914 first") is now closed. The second half (`_masked_arguments` does not search the escaped spellings) is issue #917.
