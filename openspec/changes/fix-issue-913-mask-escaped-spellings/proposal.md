## Why

Issue #913 was filed by the nightly review on 2026-12-26 as the third instance of one shape (four review findings on PRs #908 and #909). Line numbers are on `origin/dev` `91ea50cd` unless a line says "patched".

- `mask_secret_values(text, values)` (`src/cli/utils/redaction.py:70-105`) replaces each literal occurrence of each value of 8 or more characters with `[REDACTED]`. It looks for no other spelling.
- Many tools print a string in a quoted form. JSON and Go `%q` write `\` as `\\` and `"` as `\"`. Python `repr()` writes `\` as `\\`, and `'` as `\'` for a value that also holds `"`. bash `printf %q` escapes `\`, `"` and `'`. A secret value with a backslash or a quote then is in the text in a spelling that the literal mask does not find, and a reader can turn that spelling back into the value.
- Measured on the host on 2026-12-27, Docker 29.9.2: with `DOCKER_HOST='tcp://user:pa\ss-0123456789@[bad'`, `docker ps ...` prints `parse "tcp://user:pa\\ss-0123456789@[bad": missing ']' in host` and exits 1. `DeploymentManager.foreign_project_containers` logs that text in its WARNING (`deployment_manager.py:292-297`) and the runner logs it in a DEBUG stderr line (`command_runner.py:140-141`), both unmasked (issue row 3).
- The same shape leaks rows 8 and 9 of open issue #896: Docker Compose 5.6.1 prints a `.env` line with a key that it refuses in Go `%q` form (measured on the host on 2026-12-27), so `B/C="canary\123456` shows as `canary\\123456`.

## What Changes

- A new module function `escaped_spellings(value)` (`redaction.py`, patched `:72`) returns the value and each spelling of it with each backslash doubled and with or without a backslash before each `"` and before each `'`: at most 5 distinct texts (design D1). A value with no backslash and no quote gives only itself.
- `mask_secret_values` looks for each escaped spelling of each value that `secret_values_to_mask` keeps, then masks as now: all spans are found in the original text first, then merged (design D2). The 8-character floor stays on the value, not on the spelling.
- The module docstring and the `mask_secret_values` docstring name the escaped spellings.
- Docs: the "Secret values in output" note of `docs/docs/cli_reference.md:83` says that the mask replaces each escaped spelling, and which escapes it does not cover. Its example "a key that compose refuses when the value holds `"` or `\` (issue #896)" is narrowed to a quoted value that holds an escape such as `\\`, `\"`, `\'` or `\t`: the fix masks the other refused-key lines, among them #896 rows 8 and 9, and these still show (design D4).
- Tests: a new file `tests/unit/test_redaction_escaped_spellings.py` with 11 tests (19 cases), among them the five spellings of the issue's Plan step 1 and the row-3 test through `foreign_project_containers` with the real runner and a stub `docker` on `PATH` (design D3). No other test file changes.

Out of scope (design Non-Goals): the escape of any other character (a control character, `\uXXXX` for a character that is not ASCII, a space or `$` that bash escapes); the shell spellings of `shlex.quote` (row 4 of the issue, fixed in `_masked_command`); the #896 rows other than 8 and 9; `command_runner.py`; the rows 1, 2 and 4 fixes, which stay.

## Capabilities

### New Capabilities

None.

### Modified Capabilities

None in `openspec/specs/`. This change ADDs one requirement to the capability `cli-secret-masking`, which the unarchived change `fix-issue-862-mask-secret-values` introduces. So the delta uses `ADDED` (design D6).

## Impact

- Code: `src/cli/utils/redaction.py` only (1 new function, 4 changed lines of `mask_secret_values`, 2 docstrings).
- Tests: `tests/unit/test_redaction_escaped_spellings.py` (new).
- Docs: `docs/docs/cli_reference.md` (2 sentences of one note).
- Behavior: each CLI path that masks with `mask_secret_values` or `DeploymentManager._mask` (26 call sites in `cli_main.py`, `deployment_manager.py`, `command_runner.py` and `helpers.py` on `91ea50cd`, among them the per-line DEBUG mask of `CommandRunner.run_streaming` and the stdout and stderr of `run_simple`) now also hides the escaped spellings of each value that holds a backslash or a quote. For every other value, `mask_secret_values` gives the same text as before. One contrived command line (a value that spans two arguments, next to an argument with an escaped spelling) logs a different secret until PR #914 merges, so merge #914 first (design D5).
- Overlap: open PR #914 (#912) edits `src/cli/utils/command_runner.py` only; the two patches of this change apply on its head, and its 57 tests and these 19 cases pass together (design D5).
- Verification: the issue carries `ultracode`, so three independent refuters checked this plan before the hand-off; design "Refuter pass" lists their findings and what changed.
