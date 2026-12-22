## Context

Issue #862 (PR #865) added `src/cli/utils/redaction.py`. Issue #871 (PR #877) added the literal form of each `.env` value and the names after a `$`. Issue #882 (PR #885, merged 2026-12-21) added the `KEY: value` lines with `_rewrite_colon_assignments` and `_colon_assignment_values`. The design of record for the mask is `openspec/changes/fix-issue-862-mask-secret-values/design.md`, and for the `.env` forms it is `openspec/changes/fix-issue-871-mask-compose-interpolation-fragments/design.md` and `openspec/changes/fix-issue-882-env-colon-assignments/design.md`. This change keeps `mask_secret_values`, `secret_values_to_mask`, `_compose_variable_names`, `_rewrite_colon_assignments` and `_colon_assignment_values` as they are. It adds only the first line of each quoted value with no closing quote to what `deployment_secret_values` collects from a deployment's `.env` file.

Line numbers below are on `origin/dev` `802ca38d` unless a line says "after the patch".

## Goals / Non-Goals

**Goals:** for each caller of `deployment_secret_values` (`archi restart`, `archi delete`, the `--force` teardown), a statement of the deployment's `.env` file whose quoted value has no closing quote gives the text that compose prints for it: the text after the opening quote, up to the end of that line. This covers the `KEY=` form, the `KEY:` form (with and without a space), the `export ` prefix, whitespace around `=`, and a key that compose refuses.

**Non-Goals:** a change to `mask_secret_values`, `secret_values_to_mask`, `_compose_variable_names`, `_rewrite_colon_assignments`, `_colon_assignment_values`, `CommandRunner`, `DeploymentManager` or `SecretsManager`; the `--env-file` values of `create` and `evaluate` (`write_env_file`, `src/cli/managers/secrets_manager.py:220-229`, writes only the keys that python-dotenv parsed, so a statement that python-dotenv cannot parse does not reach the deployment's `.env`); a full compose `.env` parser; a new third-party dependency.

## Probe (Docker Compose 5.6.1, python-dotenv 1.2.2, 2026-12-22)

A temp dir with a `.env` file and a one-service `compose.yaml` whose `environment` holds `B: ${B-UNSET_B}`, then `docker compose -p probe886 config`. Each `.env` line below is followed by the line `C=ok` (row 1 also has the line `A=first12345678` before it). "Compose prints" is the end of the compose error `failed to read <dir>/.env: line N: unterminated quoted value <...>`, or what compose did. "Before" is `deployment_secret_values` on `origin/dev` `802ca38d`; "after" is the same call with patch A.

| # | `.env` line | Compose prints | Before | After |
|---|---|---|---|---|
| 1 | `B="unterm12345678` | `"unterm12345678` | no value for `B` | `unterm12345678` |
| 2 | `B='unterm12345678` | `'unterm12345678` | `()` | `unterm12345678` |
| 3 | `B: "unterm12345678` | `"unterm12345678` | `()` | `unterm12345678` |
| 4 | `B: 'unterm12345678` | `'unterm12345678` | `()` | `unterm12345678` |
| 5 | `B:"unterm12345678` | `"unterm12345678` | `()` | `unterm12345678` |
| 6 | `B= "unterm12345678` | `"unterm12345678` | `()` | `unterm12345678` |
| 7 | `B = "unterm12345678` | `"unterm12345678` | `()` | `unterm12345678` |
| 8 | `export B="unterm12345678` | `"unterm12345678` | `()` | `unterm12345678` |
| 9 | `  B="lead12345678` | `"lead12345678` | `()` | `lead12345678` |
| 10 | `B="unterm12345678` + 3 spaces | `"unterm12345678   ` | `()` | `unterm12345678` |
| 11 | `B="unterm12345678` + CRLF line ends | `"unterm12345678` | `()` | `unterm12345678` |
| 12 | `B="line-one-secret`, next line `line-two-secret` | `"line-one-secret` | `()` | `line-one-secret` |
| 13 | `B="pa$word12345678` | `"pa$word12345678` | `()` | `pa$word12345678`, `word12345678` |
| 14 | `B="it's-unterm12345` | `"it's-unterm12345` | `()` | `it's-unterm12345` |
| 15 | `B="esc\"aped12345678` | `"esc\"aped12345678` | `()` | `esc\"aped12345678` |
| 16 | `B/C="slash12345678` | fails: `line 1: unexpected character "/" in variable name "B/C=\"slash12345678"` | `()` | `slash12345678` |
| 17 | `B="closed12345678"` | reads `closed12345678`, no error | `closed12345678` | `closed12345678` (unchanged) |
| 18 | `B="closed12345678" trailing` | reads `closed12345678`, no error | `()` | `closed12345678" trailing` (O1) |
| 19 | `B="pa$word12345678" trailing` | warns `The "word12345678" variable is not set` | `()` | `pa$word12345678" trailing`, `word12345678` |
| 20 | `A: "multi`, next line `B="unterm12345678` (no `C=ok`) | `B` is not set; no error | `()` | `()` |

Row 20: compose reads `A` as `multi`, a newline and `B=`, and the rest of the line as another key. The rewritten text that the helper reads (D2) gives the same statement, so the helper collects only `multi`, which is shorter than 8 characters.

## Decisions

### D1. Collect the rest of the line after the opening quote of each error statement

The new helper `_unterminated_quote_values(text)` reads the statements of the text with `dotenv.parser.parse_stream`, the parser that python-dotenv itself uses, as `_rewrite_colon_assignments` already does. For each statement with `binding.error` true whose text (`binding.original.string`) matches `_UNTERMINATED_QUOTE`, it collects group 1: the text after the opening quote, up to the end of that line. This is the issue's plan step 2. It is also exactly the text that compose prints after the opening quote (probe rows 1-15): compose prints the value from the opening quote to the end of that line, with any trailing spaces (row 10), and not the next lines (row 12).

The `binding.error` check keeps a parsed statement out: `B="closed12345678"` already gives `closed12345678`, and without the check it would also give `closed12345678"` (mutant M3, probe row 17). A statement can be an error and start with a closed quote (row 18). The helper then collects the rest of the line with the closing quote in it. That is one more value that holds a part of a secret, which adds no new risk; see O1 for the value that compose reads there.

The value goes through the existing `secret_values_to_mask`, so the surrounding whitespace is removed (row 10) and a value shorter than 8 characters is not masked (`MIN_SECRET_LENGTH`, issue constraint). The `[^\r\n]*` group stops at a CR, so a file with CRLF line ends gives the same value (row 11).

### D2. Read the statements after the colon rewrite of #882

The helper reads `_rewrite_colon_assignments(text)[0]`, not `text`. python-dotenv reads `B:"unterm12345678` (no space) as the key `B:"unterm12345678` with no value, which is not an error statement (probe row 5), but compose reads it as `B="unterm12345678` and fails. After the rewrite, every `KEY:` statement is a `KEY=` statement, so one pattern with `=` covers both forms, and the statements are the ones that compose reads (row 20). With no colon statement, the rewrite returns the text unchanged. Mutant M2 (read `text`) fails the 3 colon items.

### D3. The pattern

`_UNTERMINATED_QUOTE` is `\s*(?:export[ \t]+)?[^=#\s]+[ \t]*=[ \t]*['"]([^\r\n]*)`, used with `match` on the statement text.

- `\s*`: a statement text starts with the whitespace and the blank lines before it (`parse_binding` sets the mark before `_multiline_whitespace`). Mutant M9 fails row 9.
- `(?:export[ \t]+)?`: the `export ` prefix, as compose and python-dotenv read it. Mutant M4 fails row 8.
- `[^=#\s]+`: the unquoted key rule of python-dotenv (`[^=\#\s]+`). It is wider than the key rule of compose on purpose, for the reason of #882 design D2: compose prints the whole line when it refuses a key (row 16), so the value must be masked there too. Mutant M5 (the compose rule `[\w.\-\[\]]+`) fails row 16.
- `[ \t]*=[ \t]*`: whitespace before and after `=`, which both parsers skip. Mutant M6 (no whitespace before `=`) fails row 7. Mutant M7 (no whitespace after `=`) fails row 7 and rows 3 and 4, because the rewrite keeps the space after the colon.
- `['"]`: a single or a double quote. Mutant M10 (double only) fails rows 2 and 4.
- `([^\r\n]*)`: the value without the quote. Mutant M8 (the group holds the quote) fails 10 tests, because the value is then `"unterm12345678` and the acceptance criterion asks for `unterm12345678`.

### D4. One new line in the existing guarded block

`deployment_secret_values` adds `*_unterminated_quote_values(env_file.read_text(encoding="utf-8"))` to the existing `env_values` list (`redaction.py:171-175`), after the `_colon_assignment_values` line. The read is inside the existing `try`, so an unreadable file still gives no `.env` values and one warning that names the file and not its content (`test_an_unreadable_env_file_is_skipped_with_a_warning` in `tests/unit/test_cli_redaction.py` stays green). The encoding is the encoding of the other reads. The existing line `values.extend(_compose_variable_names(env_values))` then adds the names after a `$` from the new values too (rows 13 and 19). For row 13, compose fails before it interpolates, so the name is an extra value; for row 19, compose warns with the name, and the name is now masked.

The cost is one more read of a small local file and one `parse_stream` pass over its text, on a path that runs once for each CLI command. `parse_stream` logs no warning, so the number of `python-dotenv could not parse statement` warnings does not change.

### D5. The docs: one new sentence

The note under `archi create` in `docs/docs/cli_reference.md:83` gets one new sentence after the `KEY: value` sentence of #882: "For a quoted value with no closing quote, compose prints the first line of the value in its error, and the mask replaces that line too." `mkdocs build --strict -f docs/mkdocs.yml` gave exit 0 and no WARNING line.

### D6. Tests

4 new test functions (14 items) at the end of `tests/unit/test_redaction_compose_fragments.py`, the file that the issue names. Each name is new in the file (`grep '^def test_' ... | sort | uniq -d` prints nothing). No existing test changes.

- `test_an_unterminated_quoted_value_is_masked_in_the_compose_error` (9 items): probe rows 1-5, 7-9 and 12 (row 1 without the `A=` line), each followed by `C=ok`, with the text that compose printed. Each item asserts that the value is in the values of `deployment_secret_values` (the issue's second acceptance criterion), and that the masked compose message holds `[REDACTED]` and not the value (the third). The items `double-quoted`, `single-quoted` and `colon-double-quoted` are the issue's plan step 1.
- `test_an_unterminated_value_with_a_key_that_compose_rejects_is_masked`: probe row 16 (mutant M5).
- `test_a_closed_or_short_quoted_value_gives_the_values_of_today` (3 items): the issue's control `B="closed12345678"` and its colon form give exactly `("closed12345678",)` (mutant M3), and `B="short` gives `()` (the 8-character rule).
- `test_restart_masks_an_unterminated_quoted_value`: the CLI path, a copy of `test_restart_masks_the_name_from_a_colon_line` with the file `A=first12345678`, `B="unterm12345678`, `C=ok` and the compose error of probe row 1. It asserts on the raised `DeploymentError`, for the reason of #871 design D3.

## Observations (out of scope; a candidate follow-up issue for a human)

- **O1. A closed quote with more text after it (older than this change).** For `B="closed12345678" trailing` and `B="closed12345678"trailing`, Docker Compose 5.6.1 reads `B` as `closed12345678` with no error (probe row 18). python-dotenv makes the statement an error and gives no value, so on `origin/dev` the mask has nothing for it. With this change the helper collects `closed12345678" trailing`, which masks the raw line but not `closed12345678` alone. Compose prints that value in `docker compose config`, which the docs already tell the reader to treat as secret, and a `$` name in it is masked (row 19). The issue's plan does not cover this form, so this change does not add a rule for it. Issue #896 tracks it, with the other forms that compose reads in another way than python-dotenv.

## Test oracle (measured on detached worktrees of `origin/dev` `802ca38d`)

- Red (the test half of patch A only): `11 failed, 33 passed`. Each failure is an `AssertionError`: the 9 items of `test_an_unterminated_quoted_value_is_masked_in_the_compose_error`, `test_an_unterminated_value_with_a_key_that_compose_rejects_is_masked` and `test_restart_masks_an_unterminated_quoted_value`. The 33 that pass are the 30 tests that the file holds on `origin/dev` and the 3 items of `test_a_closed_or_short_quoted_value_gives_the_values_of_today`, which pin the behavior that must not change.
- Green (all of patch A): `44 passed`.
- The 6 existing masking files and the target file (`tests/unit/test_cli_redaction.py`, `test_cli_redaction_review.py`, `test_cli_secret_masking.py`, `test_cli_delete_secret_masking.py`, `test_deployment_manager_redaction.py`, `test_command_runner_redaction.py`, `test_redaction_compose_fragments.py`): `102 passed` before, `116 passed` after (14 more).
- The 23 test files that use `cli_main` (`grep -l cli_main tests/unit/*.py`): `650 passed, 1 skipped` before, `664 passed, 1 skipped` after (14 more).
- `grep -n "_unterminated_quote_values" src/cli/utils/redaction.py` (after the patch): exactly 2 lines, `161:` (the `def`) and `202:` (the call).
- `black --check` (24.10.0) and `isort --check-only` (6.0.1) are clean on both files of patch A. `diff-cover` against `origin/dev`: `src/cli/utils/redaction.py (100%)`, 9 lines, 0 missing.
- `mkdocs build --strict -f docs/mkdocs.yml` with patch B: exit 0, no WARNING line.

## Guard mutants (each run against the 44 tests of the file)

| Mutant | Change | Failed tests |
|---|---|---|
| M1 | remove the `_unterminated_quote_values(...)` line from `deployment_secret_values` | 11: the red set |
| M2 | read `text`, not the rewritten text | 3: `colon-double-quoted`, `colon-single-quoted`, `colon-no-space` |
| M3 | remove the `binding.error` check | 2: `closed-quote`, `colon-closed-quote` |
| M4 | no `export` prefix | 1: `export` |
| M5 | the key rule of compose, `[\w.\-\[\]]+` | 1: `..._with_a_key_that_compose_rejects_is_masked` |
| M6 | no whitespace before `=` | 1: `spaces-around-equals` |
| M7 | no whitespace after `=` | 3: `colon-double-quoted`, `colon-single-quoted`, `spaces-around-equals` |
| M8 | the group holds the quote | 10: the 9 items of the main test and the `restart` test |
| M9 | no leading `\s*` | 1: `leading-space` |
| M10 | a double quote only | 2: `single-quoted`, `colon-single-quoted` |

## Risks / Trade-offs

- Extra values from an error statement that starts with a closed quote (D1, O1). Each one holds a part of a secret, so the mask replaces only text that is a part of a secret.
- The key rule is wider than compose's (D3), on purpose: a line whose key compose refuses gives its value too.
- One more read of the `.env` file and one `parse_stream` pass (D4). Negligible.
- O1 stays open. It is not new: `origin/dev` gives no value for that form.
