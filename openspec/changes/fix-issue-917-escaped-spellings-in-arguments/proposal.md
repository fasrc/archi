## Why

Issue #917 was filed by the nightly review of 2026-12-27 (a synchronous Codex adversarial pass on PR #916). Its precondition holds: PR #914 (#912) and PR #916 (#913) both merged, and `origin/dev` is `2a67c329`. Line numbers are on that commit unless a line says "patched".

- `CommandRunner.run_streaming` logs `Executing command: <text>` and puts the same text in the `subprocess.TimeoutExpired` of its time limit (`src/cli/utils/command_runner.py:195-196`, `:258`). `_masked_command` (`:95-117`) builds that text. It masks the arguments with `_masked_arguments` (`:50-92`) and quotes them again with `shlex.join`; if no argument changes, it returns the mask of the raw command.
- `_masked_arguments` looks for each value as it is (and with free whitespace). It never looks for `escaped_spellings(value)` (`src/cli/utils/redaction.py:72-94`), the forms that JSON, Go `%q` and `repr()` print. PR #916 design D5 named this gap; no issue tracked it until #917.
- Measured on `2a67c329`: for the value `pa\ss-0123456789`, the command `echo "pa\\\\ss-0123456789"` (the argument holds the doubled spelling `pa\\ss-0123456789`) is logged as `echo "pa\\\\ss-0123456789"`. The raw command does not hold the value or its spelling, and no argument holds the value, so nothing is masked. The issue's probe prints this text.
- More leaks of the same shape, measured on `2a67c329` (design "Measured"): the `repr()` spelling of a value with both quotes (`echo 'ab\'"'"'cd"ef-0123456789'`), and the JSON spelling of a value with a backslash and an apostrophe next to a value across two arguments.

## What Changes

- `_masked_arguments` looks for each escaped spelling of each value in the joined arguments, with the same marking as for the value (design D1). The whitespace rule of #912 (each run of whitespace matches any run) applies to each spelling of a value when `command_str` or its unquoted text holds any spelling of that value (design D2).
- Two more fail-closed rules in `_masked_command`, after the #912 rule and only when an argument was masked:
  - D3: if `command_str` holds an escaped spelling of a value (other than the value itself) at a place where shlex gives it a form that is not a spelling of that value, the text is `[REDACTED]` only. Without this rule the change opened new leaks: a random comparison of 136,753 commands found 96 where the patched code showed a value that `origin/dev` hides; with the rule it found 0 (design "Measured"). The rule also closes older leaks of the same shape on `origin/dev`, for example `echo "a\\b\'c-0123456789" other-secret`, which logs `echo 'a\b\'"'"'c-0123456789' '[REDACTED]'`.
  - D3a: if the arguments quoted again with `shlex.join` hold a spelling of a value that holds an apostrophe, the text is `[REDACTED]` only. Such a spelling covers a quote that `shlex.join` wrote, and `origin/dev` hid it only with its last mask, which a part masked by D1 can break (refuter finding F1; 12 new leaks without the rule in a targeted comparison of 72,507 commands, 0 with it).
- Two new private helpers in `command_runner.py`: `_kept_characters(command_str)` marks each character that shlex keeps, and `_a_spelling_changes(command_str, redact)` is the check of D3. The `_masked_arguments` and `_masked_command` docstrings name the new rules.
- Tests: 15 new test functions (19 cases) at the end of `tests/unit/test_command_runner_masked_command.py`, and a new file `tests/unit/test_command_runner_kept_characters.py` (1 function, 6 cases) that pins `_kept_characters` to `_unquoted` (design D4). No existing expected text changes.
- No docs change. The "Secret values in output" note of `docs/docs/cli_reference.md:83` does not name the logged command (issue Plan step 4).

Out of scope (design Non-Goals): `redaction.py` and `escaped_spellings` (issue constraint; a control character is #918); the old fail-closed rule for the value itself; a raw value whose quote changes how shlex reads the rest of the command (the raw mask shows the same text, design "Risks / Trade-offs"); `run_simple`.

## Capabilities

### New Capabilities

None.

### Modified Capabilities

None in `openspec/specs/`. This change ADDs one requirement to the capability `cli-secret-masking`, which the unarchived change `fix-issue-862-mask-secret-values` introduces, as the unarchived changes of #912 and #913 do. So the delta uses `ADDED` (design D5).

## Impact

- Code: `src/cli/utils/command_runner.py` only (1 import, 2 new helpers, the spelling loop of `_masked_arguments`, 9 lines of `_masked_command`, 2 docstrings).
- Tests: `tests/unit/test_command_runner_masked_command.py` (19 new cases, 1 import, 2 docstring lines) and `tests/unit/test_command_runner_kept_characters.py` (new, 6 cases).
- Behavior: the DEBUG `Executing command:` line and the time-limit error of `run_streaming` now mask a command argument that holds an escaped spelling of a value. A command in which an argument is masked and an escaped spelling changes form, or crosses a quote of `shlex.join`, now gives `[REDACTED]` only (design "Risks / Trade-offs"). For a command whose values have no backslash and no quote, the text is the same as before. `run_simple` and `mask_secret_values` do not change.
- Verification: the issue carries `ultracode`, so three independent refuters checked this plan before the hand-off; design "Refuter pass" lists their findings and what changed.
