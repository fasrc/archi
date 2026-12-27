## Why

Issue #912 is a finding of the synchronous Codex adversarial pass of the nightly review on 2026-12-26, on the diff `c9d998ea..e94de7b5` of merged PR #908 (#905). The round-2 fix commits of PR #908 (`53a8e06c`, `bb08f12c`) added `_masked_command`, and no reviewer saw them before the merge (the async Codex review hit its usage limit). PR #909 merged after the issue was filed. It did not change `_masked_command`, so the branch base is `origin/dev` `91ea50cd`. Line numbers are on `origin/dev` `91ea50cd` unless a line says "patched".

- `_masked_command` (`src/cli/utils/command_runner.py:24-37`) gives the text of the DEBUG `Executing command:` line (`:116`) and of the `subprocess.TimeoutExpired` that `run_streaming` raises at its time limit (`:178`). The lookup WARNING shows that text too (`deployment_manager.py:281-288`, `error_text(e)`).
- It masks each parsed argument. If an argument changed, it quotes the arguments again with `shlex.join` and masks that text. The new quotes change the text between two arguments, so a value that spans two arguments is not found any more. A mask of the raw command found it.
- Measured on 2026-12-27 on `origin/dev` `91ea50cd` with the real `run_streaming`: `echo alpha123 bravo456$ other-secret` with `redact=["alpha123 bravo456$", "other-secret"]` logs `echo alpha123 'bravo456$' '[REDACTED]'`. `echo alpha123 bravo456` with `redact=["alpha123 bravo456", "bravo456"]` logs `echo alpha123 '[REDACTED]'`. `sh -c 'sleep 5' alpha123 bravo456$ other-secret` with `timeout=0.3` raises `Command 'sh -c 'sleep 5' alpha123 'bravo456$' '[REDACTED]'' timed out after 0.3 seconds`.
- Loop 1 found two more leaks of the same function on `91ea50cd` (design "Measured"). A value with two spaces or a tab between its words: the arguments do not hold it in that form. A value with a backslash that shlex removes (`echo ab\cd-0123456789 other-secret` logs `echo abcd-0123456789 '[REDACTED]'`).
- The issue's own option (fall back to the raw mask when a check fails) loses the #908 fix when one command holds both a value that `shlex.quote` changes and a value across arguments (the triage of 2026-12-27 measured it; design D1). This change masks both.

## What Changes

- A new helper `_masked_arguments(command_list, redact, command_str)` (patched `command_runner.py:36-71`) masks the arguments together. It joins them with one space and finds each value in that text. A value that `command_str` holds is also looked for with each run of space, tab, CR and LF as one space. Each run of the characters of a found value in an argument becomes `[REDACTED]` (design D1).
- `_masked_command` (patched `command_runner.py:74-96`) uses it. If the helper changes no argument, `_masked_command` returns the mask of the raw command, as before (design D2). If a value that the raw command holds has a quote or a backslash, it returns only `[REDACTED]` (fail closed, design D3). Else it returns the masked arguments, quoted again with `shlex.join` and masked again.
- Tests: 1 new file `tests/unit/test_command_runner_masked_command.py` (10 test functions, 13 tests). The 3 tests of the issue's plan are there (2 parameters of one function, and the time-limit test). No existing test changes.

Out of scope (design Non-Goals): a change of `mask_secret_values` (issue constraint), the escaped spellings of a value in the output (issue #913), `run_simple` (it logs the raw mask and has no caller that passes `redact`), and the other log lines that show a deployment path (`deployment_manager.py:336-337`, and the `-p` project name).

## Capabilities

### New Capabilities

None.

### Modified Capabilities

None in `openspec/specs/`. This change ADDs one requirement to the capability `cli-secret-masking`, which the unarchived change `fix-issue-862-mask-secret-values` introduces (`openspec/specs/cli-secret-masking/` does not exist on `origin/dev`). So the delta uses `ADDED`.

## Impact

- Code: `src/cli/utils/command_runner.py` only (2 import edits: `re` and `REDACTED`; 2 constants; 1 new helper; the body of `_masked_command`).
- Tests: `tests/unit/test_command_runner_masked_command.py` (new).
- Docs: none. `docs/docs/cli_reference.md:83` describes the mask of compose output, not the text of the logged command.
- Behavior: the logged command and the time-limit error of `run_streaming` hide each value that the raw mask hid, also across two arguments. A value across arguments now shows as one `[REDACTED]` in each argument (before: one marker for the whole value, when it was found). In the rare case of D3, the whole command is `[REDACTED]`. A command in which the helper finds no value logs the same text as before, byte for byte.
