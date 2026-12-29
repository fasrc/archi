## Why

Issue #922 is a follow-up of PR #919 (issue #917, merged 2026-12-28 as `a41a77df`). Line numbers are on `origin/dev` `e933315c` unless a line says "patched".

- `_masked_command` (`src/cli/utils/command_runner.py:177-231`) returns only `[REDACTED]` (rule D3a of the #917 change) if a spelling with `[` or `]` of a value overlaps a `[REDACTED]` marker in the arguments with only each value itself masked, quoted again with `shlex.join`. `_overlaps_a_marker` (`:162-174`) makes that test.
- For each occurrence of the spelling, `_overlaps_a_marker` scans the whole marker list (`:171`, `any(left < end and start < right for left, right in markers)`). So the cost is (occurrences) x (markers). This work runs before `Popen`, so the time limit of the command does not bound it.
- Measured on the host on 2026-12-29 with the issue benchmark (140,804 bytes, 4,401 arguments, 33 values, `_masked_command` only, best of 2): 1.12 s on `origin/dev` `e933315c`, 0.51 s on `f543825e` (the PR #919 commit before the overlap test). The issue gives the same numbers (1.13 s and 0.51 s).
- Real archi commands are compose invocations of a few hundred bytes (a 277-byte compose command with 10 values takes about 0.001 s), so this is a cost of synthetic input. The fix is small and changes no output.

## What Changes

- `_overlaps_a_marker` (patched `:163-182`) finds the marker to check by a binary search (`bisect.bisect_right`) over the right ends of the markers, not by a scan of each marker. `import bisect` goes with the other imports (design D1, D2).
- Its docstring says why one marker is enough: the markers are in order and do not overlap, so the first marker that ends after the start of an occurrence is the only one to check.
- Tests: patch A adds 2 cases with two markers to `test_a_marker_overlap_checks_each_occurrence_and_not_a_touch` in `tests/unit/test_command_runner_masked_command.py`. Both pass on `origin/dev` too: they guard the new search, which has more than one marker to choose from only in them (design D3).
- Docs: one sentence at the end of the "Cost." bullet of `openspec/changes/fix-issue-917-escaped-spellings-in-arguments/design.md` names the binary search and the measured times (design D4). The #917 change is not archived.

Out of scope (design Non-Goals): any change to the rule or to the output, `src/cli/utils/redaction.py`, a timing test in `tests/unit/`, and the cost of the other masking steps.

## Capabilities

### New Capabilities

None.

### Modified Capabilities

None in `openspec/specs/`. This change ADDs one requirement to the capability `cli-secret-masking`, which the unarchived change `fix-issue-862-mask-secret-values` introduces. So the delta uses `ADDED` (design D5).

## Impact

- Code: `src/cli/utils/command_runner.py` only (1 import, 4 lines in `_overlaps_a_marker`, its docstring).
- Tests: `tests/unit/test_command_runner_masked_command.py` (2 new cases in one parametrized test, 1 comment).
- Docs: the "Cost." bullet of the #917 design (1 sentence).
- Behavior: none. A differential fuzz against `origin/dev` found 0 differences in 300,000 direct calls and 70,000 commands (design "Differential fuzz").
- Cost: the issue benchmark takes 0.52 s, against 1.12 s on `origin/dev` and 0.51 s on `f543825e` (ratio 1.02; the acceptance bound is 1.3).
- Overlap: no open PR touches `command_runner.py` or the #917 design (open PRs #783, #807, #863 checked 2026-12-29).
