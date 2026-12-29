## Context

Issue #922 is the cost follow-up of PR #919 (issue #917, merged 2026-12-28). Line numbers are on `origin/dev` `e933315c` unless a line says "patched".

`_masked_command` (`src/cli/utils/command_runner.py:177-231`) builds `marked`, the arguments with only each value itself masked, quoted again with `shlex.join`, and `markers`, the span of each `[REDACTED]` in `marked` (`:219-220`, from `re.finditer`). For each spelling of each value that holds `[` or `]`, it calls `_overlaps_a_marker(marked, markers, spelling)` (`:225`). If that returns True for any spelling, the text is `[REDACTED]` only (rule D3a of the #917 change, issue #920).

`_overlaps_a_marker` (`:162-174`) finds each occurrence of the spelling with `str.find` (also one that overlaps an earlier one) and, for each occurrence, scans every marker (`:171`). With many arguments that hold a bracket spelling and many markers, the cost is (occurrences) x (markers).

## Goals / Non-Goals

**Goals:**
- Test one marker per occurrence, found by a binary search, so that the issue benchmark takes no more than 1.3 times the `f543825e` time.
- Keep each output the same, byte for byte, for each input.

**Non-Goals:**
- A change to the rule, to the output, or to `src/cli/utils/redaction.py` (the issue forbids both).
- A timing test in `tests/unit/` (it flakes under load; the issue forbids it).
- The cost of the other steps of `_masked_command` (`_masked_arguments`, `_a_spelling_changes`, the two `shlex.join` calls). With the fix, the benchmark time is the `f543825e` time, so the overlap test no longer adds a measurable cost.
- A change of the `_overlaps_a_marker` signature: the existing unit test calls it with `(text, markers, spelling)`.

## Decisions

### D1. One binary search per occurrence, over the right ends of the markers

The markers come from `re.finditer` of one fixed text, so they are in order and do not overlap, and so their right ends are in order too. For an occurrence `[start, end)`:
- each marker before the first marker whose right end is greater than `start` ends at or before `start`, so it cannot overlap the occurrence;
- each marker after that first marker starts at or after the right end of that first marker, which is greater than `start`.

So if the first marker starts at or after `end`, each later marker does too, and no marker overlaps the occurrence. If the first marker starts before `end`, it overlaps the occurrence (its right end is greater than `start`). `bisect.bisect_right(rights, start)` gives the index of that first marker (`len(markers)` if there is none). The strict `<` tests keep the existing rule that a touch is not an overlap. An occurrence that spans two or more markers overlaps the first of them, so the one test finds it too.

This is the prototype of the issue, with one change: the docstring of the issue prototype said that the first marker is "the only one that can overlap" the occurrence. That is false for an occurrence that spans two markers. The docstring says "overlaps a marker only if it overlaps that first one", which is true.

### D2. Build the list of right ends in each call

`rights = [right for _, right in markers]` runs once per call, and a call occurs once per spelling with a bracket (at most about 5 spellings per value). On the benchmark, 33 values and 4,401 markers, this is not measurable (0.52 s against 0.51 s on `f543825e`). A list built once in `_masked_command` would change the signature (Non-Goals) for no measured gain.

### D3. The tests

This is a cost change with no new behavior, so the existing tests are the guard (issue Constraints). The 7 guard mutants (section "Guard mutants") each fail at least 1 of the 9 masking test files with no new test. But in each existing direct case of `test_a_marker_overlap_checks_each_occurrence_and_not_a_touch` the text has at most one marker, so the binary search has only one choice; mutants MB, MS and ML are killed only through `_masked_command`. Patch A adds 2 direct cases with two markers:
- `the-end-of-a-marker-before-another`: `[REDACTED]x[REDACTED]`, `]x`, True. Kills MB, MS and ML directly.
- `between-two-markers`: `[REDACTED]ab[REDACTED]`, `ab`, False. Kills MT1 and MT2 directly.

Both cases pass on `origin/dev` too, because the behavior does not change (a red stage of them exists only against the mutants). One comment line names the reason for the two cases.

### D4. The #917 design "Cost." bullet

The issue asks for one sentence in the "Cost." bullet of `openspec/changes/fix-issue-917-escaped-spellings-in-arguments/design.md` (`:102`), which describes D3a as `in` tests only. Patch B appends one sentence that names the binary search and the measured times. The #917 change is not archived, and `openspec validate fix-issue-917-escaped-spellings-in-arguments --strict` stays valid with the sentence.

### D5. The spec delta uses ADDED

`openspec/specs/cli-secret-masking/` does not exist on `origin/dev`: the capability is in the unarchived change `fix-issue-862-mask-secret-values`. A `MODIFIED` delta fails `openspec validate --strict`, so this change ADDs one requirement with a new name (the #917 and #918 changes did the same).

## Risks / Trade-offs

- **The order of the markers is an assumption of the code.** `_overlaps_a_marker` is private, and its only caller in `src/` builds `markers` from `re.finditer` (`:220`), so the order holds. A future caller with unsorted markers gets wrong results with no error. The docstring states the condition ("in order").
- **No timing test.** A later change can make the overlap test slow again, and no unit test will see it. The issue forbids a timing test in `tests/unit/`; the benchmark in issue #922 is the check.
- **The real gain is on synthetic input.** Real archi commands are a few hundred bytes (about 0.001 s). The change is small and the differential fuzz finds no output change, so the risk is low.

## Test oracle (issue acceptance criteria)

| Acceptance criterion of #922 | Proof (host, 2026-12-29) |
|---|---|
| The benchmark on the fixed code takes no more than 1.3 times the `f543825e` time and prints the same output length (105,604 characters) | `f543825e`: 0.51 s, 0.51 s. Patched: 0.52 s, 0.52 s, `105604 chars` both runs (ratio 1.02). `origin/dev` `e933315c`: 1.12 s, 1.13 s, `105604 chars`. |
| The 9 masking test files pass, 0 failed; mutants MX and MT each fail at least 1 test | 9 files: `333 passed` on `origin/dev`, `335 passed` after A, `335 passed` after A and B. MX: 1 failed. MT1: 2 failed. MT2: 2 failed (section "Guard mutants"). |
| `bash scripts/gate.sh` passes; `openspec validate ... --strict` passes if the change is unarchived | The gate runs in the task 1.1 hook commit. `openspec validate fix-issue-917-escaped-spellings-in-arguments --strict` and `openspec validate fix-issue-922-marker-overlap-bisect --strict`: both valid after patch B. |
| The PR that carries the fix links this issue in `closingIssuesReferences` | Task 2.1 step 7. |

The 9 masking test files are `tests/unit/test_command_runner_masked_command.py`, `tests/unit/test_command_runner_kept_characters.py`, `tests/unit/test_command_runner_timeout.py` and the 6 files of `ls tests/unit/test_*redaction*.py`. The issue gave `205 passed` on the PR #919 head; `origin/dev` now holds the #918 tests too, so the total is 333.

## Guard mutants

Each mutant is one text change in the patched `_overlaps_a_marker`, run against the 9 masking test files with `PYTHONDONTWRITEBYTECODE=1` and each `__pycache__` removed first.

| Mutant | Change | Without patch A | With patch A |
|---|---|---|---|
| MX | `text.find(spelling, start + 1)` to `text.find(spelling, end)` | 1 failed (`only-a-later-occurrence`) | 1 failed |
| MT1 | `markers[index][0] < end` to `<= end` | 1 failed (`ends-where-a-marker-starts`) | 2 failed (+ `between-two-markers`) |
| MT2 | `bisect_right` to `bisect_left` | 1 failed (`starts-where-a-marker-ends`) | 2 failed (+ `between-two-markers`) |
| MB | `bisect_right(rights, start)` to `bisect_right(rights, end)` | 2 failed (2 `_masked_command` cases) | 3 failed (+ `the-end-of-a-marker-before-another`) |
| MS | `bisect_right(rights, start)` to `bisect_right(rights, start + 1)` | 1 failed (1 `_masked_command` case) | 2 failed (+ `the-end-of-a-marker-before-another`) |
| ML | right ends to left ends in `rights` | 2 failed (2 `_masked_command` cases) | 3 failed (+ `the-end-of-a-marker-before-another`) |
| MG | remove `index < len(markers) and` | 2 failed (`IndexError`: `starts-where-a-marker-ends`, `no-marker`) | 2 failed |

The 2 `_masked_command` cases are `test_a_spelling_across_the_quotes_of_a_masked_argument_fails_closed[after-the-bracket-of-a-marker]` and `[from-inside-a-marker-across-its-bracket]` (MS kills only the first).

## Differential fuzz

`origin/dev` `command_runner.py` is loaded with `git show` and `exec` into a `types.ModuleType`; the patched module is imported from the scratch worktree (its `__file__` is printed). A difference is any output that is not equal.

- **Part 1, `_overlaps_a_marker` direct, seed 922:** 300,000 random texts of up to 25 pieces from `[REDACTED]`, `[`, `]`, `R`, `E`, `D`, `x`, `a`, `b`, `'`, `\`, space; the spelling is a substring of the text (80 %) or a random short string. 0 differ; 161,033 give True; 159,801 have two or more markers.
- **Part 2, `_masked_command`, seed 922:** 40,000 commands of 1 to 6 arguments from escaped spellings of 1 to 5 values with `]`, `[`, `\`, `'`, `"`, spaces and digits, with prefixes and suffixes, quoted with `shlex.quote` or `shlex.join`. 0 differ; 13,016 give `[REDACTED]` only; the overlap test ran 40,051 times (17,263 with two or more markers, 0 True).
- **Part 3, `_masked_command`, the overlap test fires, seed 9220:** 30,000 commands with up to 5 arguments `<prefix><suffix>`, where the prefix is a value and a second value is `]` plus the start of the suffix, or the end of the prefix plus `[`, or `x[` plus the start of the suffix. 0 differ; the overlap test ran 12,943 times (3,795 with two or more markers, 2,077 True); 2,077 commands give `[REDACTED]` only.

## Measured (Loop 1, 2026-12-29, `origin/dev` `e933315c`, host)

- `sha256sum` of the patches:
  - `patches/A-tests.diff`: `a595a5e56f8e90b318e3ce2481e6b994907b65642a29825cbe7e7e54c20c8561`
  - `patches/B-marker-overlap-bisect.diff`: `4b99f0d08330b381f9c3d7213827dc616394841d35732bd656f1e6d8f603e147`
- `sha256sum` of the files after `git apply -p1` of A, then B, on `e933315c`:
  - `src/cli/utils/command_runner.py`: `1ed2d0cf1358cc1c5f0149701662e80adf8606adee9e6ee39da18957325ca104`
  - `tests/unit/test_command_runner_masked_command.py`: `580490a1700dbdd360a48efdeeb136d7f2634f4957e510a0bcf5892ffdc36dca`
  - `openspec/changes/fix-issue-917-escaped-spellings-in-arguments/design.md`: `d103b9d43f83b9d4c6035d8489a1232b78edb2ea3bd135f6fb05a92a63afac0f`
- The patches apply in order to a fresh worktree of `e933315c`, and the files come out byte-identical to the scratch worktree where Loop 1 made them.
- `black --check` (24.10.0) and `isort --check-only` (6.0.1) pass on both changed Python files.
- Coverage: `pytest --cov=src/cli/utils tests/unit/test_command_runner_masked_command.py` covers each changed line of `command_runner.py` (patched `:1`, `:174`, `:178`, `:179`).
- Benchmark (the issue #922 script, `_masked_command` only, 2 runs each): `origin/dev` 1.12 s, 1.13 s; `f543825e` 0.51 s, 0.51 s (output `[REDACTED]` only, 10 characters, as the issue expects of that commit); patched 0.52 s, 0.52 s; 105,604 characters on `origin/dev` and patched.
