## ADDED Requirements

### Requirement: The command runner SHALL find the one marker that an occurrence of a bracket spelling can overlap by a binary search
For each occurrence of a spelling with `[` or `]` in the arguments with only each value itself masked, quoted again with `shlex.join`, the marker test of the fail-closed bracket rule MUST test only one `[REDACTED]` marker, which a binary search over the right ends of the markers finds, and MUST give the same result as a test of each marker. The text that the command runner logs as `Executing command: <text>` and puts in its time-limit error MUST be the same, byte for byte, as before this change for each command and each set of `redact` values. `redaction.py` MUST NOT change.

#### Scenario: an occurrence at the end of a marker before another marker
- **WHEN** the text is `[REDACTED]x[REDACTED]` and the spelling is `]x`
- **THEN** the occurrence overlaps a marker (the first one)

#### Scenario: an occurrence between two markers
- **WHEN** the text is `[REDACTED]ab[REDACTED]` and the spelling is `ab`
- **THEN** the occurrence overlaps no marker: it touches both and shares no character with either

#### Scenario: only a later occurrence reaches a marker
- **WHEN** the text is `x[a[a[REDACTED]` and the spelling is `[a[`
- **THEN** the occurrence that starts at index 3 overlaps the marker, so the result is that a marker is overlapped

#### Scenario: the issue #922 benchmark
- **WHEN** `_masked_command` masks the 140,804-byte command of issue #922 (4,401 arguments, 33 values) on the host
- **THEN** it returns the same 105,604-character text as `origin/dev`, in no more than 1.3 times the time of `f543825e` on the same host (this is measured outside `tests/unit/`, which holds no timing test)
