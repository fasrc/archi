## Context

Issue #862 (PR #865) added `src/cli/utils/redaction.py`. Issue #871 (PR #877) added the literal form of each `.env` value and the names after a `$`. Issue #872 (PR #879) is the most recent change in this area. The design of record for the mask is `openspec/changes/fix-issue-862-mask-secret-values/design.md`, and for the `.env` forms it is `openspec/changes/fix-issue-871-mask-compose-interpolation-fragments/design.md`. This change keeps `mask_secret_values`, `secret_values_to_mask` and `_compose_variable_names` as they are. It adds only the values of the `KEY: value` lines to what `deployment_secret_values` collects from a deployment's `.env` file.

Line numbers below are on `origin/dev` `858fb007`.

## Goals / Non-Goals

**Goals:** for each caller of `deployment_secret_values` (`archi restart`, `archi delete`, the `--force` teardown), a `KEY: value` line of the deployment's `.env` file gives the same values as the same line with `=`: the literal form, the interpolated form, and each name of 8 or more characters after a `$`. This includes a colon line whose key compose refuses, because compose then prints the whole line in its error.

**Non-Goals:** a change to `mask_secret_values`, `secret_values_to_mask`, `_compose_variable_names`, `CommandRunner`, `DeploymentManager` or `SecretsManager`; the `--env-file` values of `create` and `evaluate`; a full compose `.env` parser; a new third-party dependency.

## Probe (Docker Compose 5.6.1, python-dotenv 1.2.2, 2026-12-21)

A temp dir with a `.env` file and a one-service `compose.yaml` whose `environment` holds `B: ${B-UNSET_B}`, then `docker compose -p probe config`. "Compose reads" is the value that compose printed for `B`.

| `.env` line | Compose reads | python-dotenv on `origin/dev` |
|---|---|---|
| `B: pa$word12345678` | `pa`, and warns `The "word12345678" variable is not set` (4 times) | parse warning, no value |
| `B: 'pa$word12345678'` | `pa$word12345678` (printed `pa$$word12345678`) | parse warning, no value |
| `B: "pa$word12345678"` | `pa`, and the same warning | parse warning, no value |
| `B: value12345678 # comment` | `value12345678` | parse warning, no value |
| `B: value12345678#nocomment` | `value12345678#nocomment` | parse warning, no value |
| `B:` and `B: ` | `""` | key `B:`, no value |
| `export B: value12345678` | `value12345678` | parse warning, no value |
| `B:value12345678` | `value12345678` | key `B:value12345678`, no value |
| `B : value12345678` | `value12345678` | parse warning, no value |
| `  B: lead12345678`, `\tB:\ttab12345678` | `lead12345678`, `tab12345678` | parse warning, no value |
| `B: abc=def12345678` | `abc=def12345678` | parse warning, no value |
| `B: "a\"b12345678"` | `a"b12345678` | parse warning, no value |
| `B: "multi` + newline + `line12345678"` | `multi` + newline + `line12345678` | parse warning, then key `line12345678"`, no value |
| `B: ${UNSET_X:?missingmsg12345}` | fails: `required variable UNSET_X is missing a value: missingmsg12345` | parse warning, no value |
| `B: first${bad tail12345` | fails: `Invalid template: "first${bad tail12345"` | parse warning, no value |
| `B: crlf12345678` + CR | `crlf12345678` | parse warning, no value |
| `1B:`, `B.C:`, `B-C:`, `B[0]:` + ` value` | accepted (another key) | parse warning, no value |
| `B/C: slash12345678` | fails: `line 1: unexpected character "/" in variable name "B/C: slash12345678"` | parse warning, no value |
| `B C: spaced12345678` | fails: `line 1: key cannot contain a space` | parse warning, no value |
| `B#x: hash12345678` | fails: `unexpected character "#" in variable name "B#x: hash12345678"` | key `B`, no value |

## Decisions

### D1. Write each colon line as `KEY=value`, then let python-dotenv read the changed text

The new helper `_colon_assignment_values(text)` replaces the first colon of each `KEY: value` line with `=` (`_COLON_ASSIGNMENT.subn(r"\1=", text)`), and then reads the changed text with python-dotenv twice, as `deployment_secret_values` reads the file: `dotenv_values(stream=io.StringIO(rewritten))` (interpolated) and `DotEnv(None, stream=io.StringIO(rewritten), interpolate=False).parse()` (literal, every assignment). Both functions take the `stream` argument in python-dotenv 1.2.2, the version that the images pin.

So the quotes, the inline comment, the escapes, the multi-line double-quoted value and the interpolation of a colon line obey the rules of a `=` line. For every line of the probe table that compose reads, the helper gave the value that compose read (measured, see the test oracle). The issue's recommended plan (step 1) is "a small fallback for each line that python-dotenv skips and that matches `KEY: value` ... single or double quotes removed". This design obeys it, with one change: the quote, comment and escape rules come from python-dotenv, not from a second hand-written parser. A hand-written parser was the rejected alternative: it needs its own rules for quotes, `\"`, inline comments and multi-line values, and each rule is a new way to differ from the `=` path.

The issue says "for each line that python-dotenv skips". The helper rewrites every colon line, and not only the lines that python-dotenv skips, because python-dotenv does not skip `B:value12345678`: it reads the key `B:value12345678` with no value (probe table). A colon line that python-dotenv reads is never a `KEY=value` line (D2), so the rewrite does not change what a `=` line gives.

### D2. The key rule: the characters of a python-dotenv key, up to the first colon

`_COLON_ASSIGNMENT` is `^([ \t]*(?:export[ \t]+)?[^=#:\s]+)[ \t]*:` with `re.MULTILINE`.

- `[^=#:\s]+` is the unquoted key rule of python-dotenv (`[^=\#\s]+`, `dotenv/parser.py`) without the colon, so the match stops at the first colon, as compose does (`B: abc=def12345678` gives `abc=def12345678`). The key holds no `=`, so a `KEY=value` line never matches, also when its value holds a colon (`URL=http://user:pass12345678@host`, mutant M9). The key holds no `#`, so a comment line never matches.
- The key rule is wider than the rule of compose on purpose. The issue's plan says "the same key rule as compose". But compose prints the whole line when it refuses a key (`B/C: slash12345678`, probe table), and python-dotenv reads `B/C=slash12345678` with the value `slash12345678`. With the compose rule, the colon form of that line shows its value and the `=` form does not (mutant M4). With the wider rule, the two forms give the same values. The cost is an extra value for a line that is not an assignment, see D3.
- `(?:export[ \t]+)?` takes the `export ` prefix, as compose and python-dotenv do (mutant M5).
- `[ \t]` and not `\s`, so that with `re.MULTILINE` no part of the pattern crosses a line end.

### D3. Only when a colon line exists, and extra values are accepted

With no match, the helper returns `[]` and does not read the text again. Each python-dotenv read of a text with a bad line logs `python-dotenv could not parse statement starting at line N` once, so this keeps the number of these warnings as it is today for a file with no colon line. The test suite cannot see this branch in the values (mutant M8 is equivalent for values).

The rewritten text holds the `=` lines too, so their values come back a second time. `secret_values_to_mask` removes the duplicates, so a file with only `=` lines gives the same values as before (`test_a_value_without_a_dollar_is_kept_once` asserts the exact tuple).

A line inside a multi-line double-quoted `=` value can also match the pattern, for example the line `Proc-Type: 4,ENCRYPTED` of a PEM key. The helper then collects `4,ENCRYPTED` as one more value, and the rewritten form of the multi-line value. These are parts of a secret value, which `secret_values_to_mask` already masks line by line, so the extra values add no new risk. The values of the original read stay in the list, so the exact value of the multi-line `=` line is still collected.

### D4. One new line in the existing guarded block

`deployment_secret_values` adds `*_colon_assignment_values(env_file.read_text(encoding="utf-8"))` to the existing `env_values` list (`redaction.py:120-123`). The read is inside the existing `try`, so an unreadable file still gives no `.env` values and one warning that names the file and not its content. The existing test `test_an_unreadable_env_file_is_skipped_with_a_warning` (`tests/unit/test_cli_redaction.py`) stays green without a change. The encoding is the encoding of the two existing reads. The existing line `values.extend(_compose_variable_names(env_values))` then adds the names after a `$` from the colon values too, so `B: pa$word12345678` gives `word12345678` (the issue's first acceptance criterion).

The cost is one more read of a small local file, on a path that runs once for each CLI command, and two python-dotenv reads of a string when the file holds a colon line.

### D5. The docs: one new sentence

The note under `archi create` in `docs/docs/cli_reference.md` gets one new sentence after the `pa$word12345678` example: "These rules also apply to a `KEY: value` line in that file, because compose reads it as `KEY=value`." The note does not list the line forms, so no other sentence changes. `mkdocs build --strict -f docs/mkdocs.yml` gave no WARNING line.

### D6. Tests

6 new test functions (17 items) at the end of `tests/unit/test_redaction_compose_fragments.py`, the file that the issue names. Each name is new in the file (`grep '^def test_' ... | sort | uniq -d` prints nothing). No existing test changes.

- `test_a_colon_line_gives_the_value_that_compose_reads` (11 items): each line of the probe table that compose reads, with the value that compose read. The `single-quoted` and `double-quoted` items are the issue's second acceptance criterion.
- `test_a_colon_line_masks_the_name_that_compose_quotes`: the issue's first acceptance criterion.
- `test_a_colon_line_keeps_the_literal_and_interpolated_forms`: `C: raw${UNSET_X}tail12345` gives both forms (mutants M2, M3).
- `test_a_colon_line_that_compose_rejects_is_masked_in_its_error`: the `B/C` error of the probe table (mutant M4).
- `test_a_colon_that_starts_no_assignment_adds_no_value` (2 items): a `=` line with a colon in its value and a comment line give exactly the values of today (mutant M9).
- `test_restart_masks_the_name_from_a_colon_line`: the issue's CLI test, a copy of `test_restart_masks_the_name_that_compose_quotes` with the line `B: pa$word12345678`. It asserts on the raised `DeploymentError` for the reason of #871 design D3.

## Observations (out of scope; candidate follow-up issues for a human)

- **O1. A key with `#` (older than this change, also for the `=` form).** For `B#x=hash12345678` and for `B#x: hash12345678`, Docker Compose 5.6.1 fails with `unexpected character "#" in variable name "<the whole line>"`. python-dotenv reads the key `B` and takes the rest as a comment, so neither form gives `hash12345678`, and the error shows it. This change does not make it worse: D2 keeps `#` out of the key on purpose, so that a comment line never gives a value. A fix needs a rule for a line that compose refuses, which the issue does not give.
- **O2. The forms that #871 left open apply to a colon line too.** The message part of a `${NAME:?message}` value (#871 O1; probe table: `missingmsg12345`), and the `--env-file` values of `archi create` and `archi evaluate`, which do not come from `deployment_secret_values` (#871 O2). A colon line gives the same values as the `=` line, so it has the same gaps and no new one.

## Test oracle (measured on a detached worktree of `origin/dev` `858fb007`)

- Red (the test half of patch A only): `15 failed, 13 passed`. Each failure is an `AssertionError`: the 11 items of `test_a_colon_line_gives_the_value_that_compose_reads`, `test_a_colon_line_masks_the_name_that_compose_quotes`, `test_a_colon_line_keeps_the_literal_and_interpolated_forms`, `test_a_colon_line_that_compose_rejects_is_masked_in_its_error` and `test_restart_masks_the_name_from_a_colon_line`. The 13 that pass are the 11 tests of #871 and the 2 items of `test_a_colon_that_starts_no_assignment_adds_no_value`, which pin the behavior that must not change.
- Green (all of patch A): `28 passed`.
- The 6 existing masking files and the new file (`tests/unit/test_cli_redaction.py`, `test_cli_redaction_review.py`, `test_cli_secret_masking.py`, `test_cli_delete_secret_masking.py`, `test_deployment_manager_redaction.py`, `test_command_runner_redaction.py`, `test_redaction_compose_fragments.py`): `84 passed` before, `101 passed` after (17 more).
- The 22 test files that use `cli_main` (`grep -l cli_main tests/unit/*.py`): `584 passed, 1 skipped` before, `601 passed, 1 skipped` after (17 more).
- `grep -n "_colon_assignment_values" src/cli/utils/redaction.py`: exactly 2 lines, `110:` (the `def`) and `150:` (the call).
- `black --check` (24.10.0) and `isort --check-only` (6.0.1) are clean on both files of patch A. `diff-cover` against `origin/dev`: `src/cli/utils/redaction.py (100%)`, 8 lines, 0 missing.
- `mkdocs build --strict -f docs/mkdocs.yml` with patch B: exit 0, no WARNING line.

## Guard mutants (each run against the 28 tests of the file)

| Mutant | Change | Failed tests |
|---|---|---|
| M1 | remove the `_colon_assignment_values(...)` line from `deployment_secret_values` | 15: the red set |
| M2 | remove the interpolated read from the helper | 1: `keeps_the_literal_and_interpolated_forms` |
| M3 | remove the literal read from the helper | 1: `keeps_the_literal_and_interpolated_forms` |
| M4 | the key rule of compose, `[\w.\-\[\]]+` | 1: `that_compose_rejects_is_masked_in_its_error` |
| M5 | no `export` prefix | 1: `gives_the_value_that_compose_reads[export]` |
| M9 | the key can hold `=` (`[^#:\s]+`) | 1: `starts_no_assignment_adds_no_value[colon-inside-an-equals-line]` |
| M8 | remove the `if not count: return []` branch | 0: equivalent for values (D3) |

## Risks / Trade-offs

- Extra values from a line inside a multi-line `=` value that looks like `KEY: value` (D3). These are parts of a secret value, so the mask replaces only text that is a part of a secret.
- The key rule is wider than compose's (D2), on purpose: a colon line that compose refuses gives the same values as its `=` form.
- One more read of the `.env` file, and two python-dotenv reads of a string when the file holds a colon line (D4). Negligible.
- O1 and O2 stay open. They are not new: the `=` form has the same gaps.
