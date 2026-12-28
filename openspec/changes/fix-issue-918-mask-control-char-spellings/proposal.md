## Why

Issue #918 came from the Codex adversarial review of PR #916 (issue #913) on 2026-12-27. Line numbers are on `origin/dev` `2a67c329` (the merge of PR #916) unless a line says "patched".

- `escaped_spellings(value)` (`src/cli/utils/redaction.py:72-94`) returns the value, the value with each backslash doubled, and the forms with each `"` and each `'` with or without a backslash before it. It does not change an ASCII control character (the codes 0x00-0x1f and 0x7f). `mask_secret_values` (`:97-135`) masks each of these spellings of each value.
- Go `%q`, JSON and Python `repr()` write a control character as an escape: Go `%q` writes a tab as `\t` and a bell as `\a`, JSON as `\t` and `\u0007`, `repr()` as `\t` and `\x07`. So a value with a control character is in a tool's text in a form that the mask does not find, and a reader can turn that form back into the value.
- Measured on the host on 2026-12-28 with Docker 29.9.2, `DOCKER_HOST="tcp://user:<value>@[bad" docker ps` (exit 1). The first line of stderr is the same as the issue table, byte for byte:
  - `'ca\tna"ry-12345678'`: `... parse "tcp://user:ca\tna\"ry-12345678@[bad": net/url: invalid control character in URL`
  - `'ca\tnary-12345678'`: `... parse "tcp://user:ca\tnary-12345678@[bad": ...`
  - `'ca\x07nary-12345678'`: `... parse "tcp://user:ca\anary-12345678@[bad": ...`
  On `origin/dev`, `mask_secret_values(line, [value])` gives each line back with the full value text in it.
- python-dotenv reads the `.env` line `PW="ca\tna\"ry-12345678"` as a value with a real tab, and `deployment_secret_values` collects it. The text shows in the DEBUG stderr record of `CommandRunner.run_streaming`, in the WARNING of `DeploymentManager.foreign_project_containers`, and in the returned stderr that a compose error message includes.

## What Changes

- `redaction.py` (patched `:53-94`) gets three `str.translate` tables, `_GO_QUOTE`, `_JSON` and `_REPR`, which a small helper `_escape_table` builds, and a pattern `_CONTROL_CHARACTER` for the codes 0x00-0x1f and 0x7f (design D1).
- `escaped_spellings(value)` (patched `:116`): for a value that holds a control character, after the 5 spellings of #913, it adds the Go `%q` form, the JSON form, the `repr()` form, and the `repr()` form with each `'` escaped. The result stays deduplicated, in order. For a value with no control character, the tuple is the same as before (design D2).
- The module docstring, the `escaped_spellings` docstring and the `mask_secret_values` docstring name the new forms.
- Docs: in the "Secret values in output" note of `docs/docs/cli_reference.md:83`, the sentence "A tool that also escapes another character of the value can still show the value: for example a tab as `\t`, ..." becomes three sentences: the mask replaces the full Go `%q`, JSON and `repr()` form of a value with a control character; a character that is not ASCII and the shell forms can still show; a JSON writer that keeps a DEL character as it is can also show a value (design D6).
- Tests: patch A adds 11 test functions (127 cases) to `tests/unit/test_redaction_escaped_spellings.py`, and changes the expected text of one #913 test in that file, because the JSON form of a multi-line value is now masked whole (design D3, D4).

Out of scope (design Non-Goals): a character that is not ASCII; a JSON writer that keeps 0x7f as it is (`ensure_ascii=False`, Go `encoding/json`); the shell forms (`$'\t'`); an escape that is written in the `.env` file itself (#896); the logged command on `origin/dev`, which issue #917 (PR #919) covers.

## Capabilities

### New Capabilities

None.

### Modified Capabilities

None in `openspec/specs/`. This change ADDs one requirement to the capability `cli-secret-masking`, which the unarchived change `fix-issue-862-mask-secret-values` introduces. So the delta uses `ADDED` (design D7).

## Impact

- Code: `src/cli/utils/redaction.py` only (1 helper, 3 tables, 1 pattern, 8 lines in `escaped_spellings`, 3 docstrings).
- Tests: `tests/unit/test_redaction_escaped_spellings.py` (11 new functions, 1 changed expected text).
- Docs: `docs/docs/cli_reference.md` (1 sentence becomes 3).
- Behavior: each CLI path that masks with `mask_secret_values` now also hides the Go `%q`, JSON and `repr()` forms of a value that holds a control character. For each other value, `escaped_spellings` gives the same tuple as before (a random comparison of 60,000 values: 0 differences).
- Side effect: two `.env` lines with a key that compose refuses and a value with a real tab now show masked in the compose error (design D3; #896 stays open).
- Overlap: open PR #919 (#917) calls `escaped_spellings` in `command_runner.py` and does not touch `redaction.py`. On its head the two patches apply, and its masking tests pass (121 before, 248 after). With both changes, the logged command masks the new forms too (design D5).
- Verification: the issue carries `ultracode`, so three independent refuters checked this plan before the hand-off. They found 9 distinct defects; each is fixed (design "Refuter pass").
