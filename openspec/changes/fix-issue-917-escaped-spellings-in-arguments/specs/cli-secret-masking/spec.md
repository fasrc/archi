## ADDED Requirements

### Requirement: The command runner SHALL mask each escaped spelling of a secret value in the command that it logs or puts in a time-limit error
The text that `CommandRunner.run_streaming` logs as `Executing command: <text>` and puts in the `subprocess.TimeoutExpired` that it raises at its time limit MUST NOT show a command argument, or a part of one, that holds an escaped spelling of a `redact` value (each spelling that `escaped_spellings` returns: the value with each backslash written as two, with or without a backslash before each `"` and before each `'`), also when the spelling spans two arguments and when another value spans two arguments. The arguments MUST be searched for each spelling of each value as for the value. If `command_str`, as written or once shlex removes its quotes and escapes, holds any spelling of a value, each run of whitespace of each spelling of that value MUST match any run of whitespace; else each spelling MUST be matched as it is. If an argument is masked and `command_str` holds an escaped spelling of a value, other than the value itself, at a place where the characters that shlex keeps of it are not a spelling of that value, the text MUST be `[REDACTED]` only. If an argument is masked and the arguments quoted again with `shlex.join` hold a spelling of a value that holds an apostrophe, or the arguments with only each value itself masked, quoted again with `shlex.join`, hold a spelling of a value that holds an apostrophe, or a spelling with `[` or `]` at a place where it overlaps a `[REDACTED]` marker, the text MUST be `[REDACTED]` only. The rules of the #912 requirement stay: a command in which no spelling of any value is found MUST give the mask of the raw command string, and a value with a quote or a backslash that `command_str` holds MUST still give `[REDACTED]` when an argument is masked. `redaction.py` MUST NOT change.

#### Scenario: an argument with the doubled spelling of a value
- **WHEN** the command is `echo "pa\\\\ss-0123456789"`, so that the argument is `pa\\ss-0123456789`, and `redact` is `["pa\ss-0123456789"]`
- **THEN** the text is `echo '[REDACTED]'`

#### Scenario: the logged command and the time-limit error
- **WHEN** `run_streaming` runs `echo "pa\\\\ss-0123456789"` with DEBUG logging, or `sh -c 'sleep 5' "pa\\\\ss-0123456789"` with `timeout=0.3`, and `redact` is `["pa\ss-0123456789"]`
- **THEN** neither the `Executing command:` record nor the text of the `subprocess.TimeoutExpired` holds `0123456789`

#### Scenario: an argument with the repr spelling of a value with both quotes
- **WHEN** the value is `ab'cd"ef-0123456789` and the command is `echo` followed by `shlex.quote(repr(value)[1:-1])`
- **THEN** the text is `echo '[REDACTED]'`

#### Scenario: a JSON spelling next to a value across two arguments
- **WHEN** the value is `ab\cd'ef-0123456789` or `ab\cd"ef-0123456789`, the command is `echo` followed by `shlex.quote(json.dumps(value)[1:-1])` and `alpha123 bravo456`, and `redact` holds the value and `alpha123 bravo456`
- **THEN** the text is `echo '[REDACTED]' '[REDACTED]' '[REDACTED]'`

#### Scenario: a value across two arguments next to a doubled spelling stays masked
- **WHEN** the command is `echo abc  def12345 'ab\\cd-0123456789'` and `redact` is `["ab\cd-0123456789", "abc  def12345"]`
- **THEN** the text is `echo '[REDACTED]' '[REDACTED]' '[REDACTED]'`

#### Scenario: an escaped spelling across two arguments
- **WHEN** the value is `pa\ss  word-01234` (two spaces) and the command is `echo 'pa\\ss'  word-01234` or `echo pa\\\\ss  word-01234`
- **THEN** the text is `echo '[REDACTED]' '[REDACTED]'`

#### Scenario: a command that holds the value masks each spelling with any whitespace
- **WHEN** the value is `ab"cd  e-0123` and the command is `echo ab\"cd\ \ e-0123 'ab\"cd'<tab>e-0123`
- **THEN** the text is `echo '[REDACTED]' '[REDACTED]' '[REDACTED]'`

#### Scenario: a command with only the one-space form of a spelling is logged as written
- **WHEN** the value is `pa\ss  word-01234` (two spaces) and the command is `echo 'pa\\ss' word-01234` (one space)
- **THEN** the text is the command as written, byte for byte

#### Scenario: an escaped spelling that shlex changes fails closed
- **WHEN** `redact` is `["a\b'c-0123456789", "other-secret"]` and the command is `echo "a\\b\'c-0123456789" other-secret`, or `echo a\\b\'c-0123456789 "a\\b\'c-0123456789" other-secret`
- **THEN** the text is `[REDACTED]`

#### Scenario: an escaped spelling that shlex changes, next to an argument with another spelling
- **WHEN** the command is `echo ab\"'c'd-0123456789 "pa\\\\ss-0123456789"`, and the values are `ab"'c'd-0123456789` and `pa\ss-0123456789`
- **THEN** the text is `[REDACTED]`

#### Scenario: an escaped spelling that a single quote ends fails closed
- **WHEN** the command is `echo 'vb\'9348339955' vb\'9348339955 alpha123 bravo456`, so that shlex keeps the backslash in single quotes and the quote after it ends the quoted part, and the values are `vb'9348339955` and `alpha123 bravo456`
- **THEN** the text is `[REDACTED]`

#### Scenario: a changed spelling with no masked argument is masked in the raw text
- **WHEN** the command is `echo "a\\b\'c-0123456789"` and the value is `a\b'c-0123456789`, so that no argument holds a spelling of the value
- **THEN** the text is `echo "[REDACTED]"`, the mask of the raw command string

#### Scenario: a spelling that shell quoting writes part of fails closed
- **WHEN** the command is `echo "pa\\\\ss-0123456789" other-secret` (the argument is `pa\\ss-0123456789`), and the values are `pa\ss-01`, `other-secret`, and either `'pa\\ss-0123456789'` or `'pa\ss-0123456789'` (each with its own apostrophes)
- **THEN** the text is `[REDACTED]`

#### Scenario: a spelling across the bracket of a masked marker fails closed
- **WHEN** the command is `echo 'secretAAA\\ss-ab1234567890'` and `redact` is `["secretAAA", "AA\ss-ab", "]\\ss-ab1234567890"]`
- **THEN** the text is `[REDACTED]`

#### Scenario: a value with its own bracket is masked in place
- **WHEN** the command is `docker run -e TOKEN='ab]cd-0123456789' img` and `redact` is `["ab]cd-0123456789"]`
- **THEN** the text is `docker run -e 'TOKEN=[REDACTED]' img`

#### Scenario: a spelling with a bracket that no marker touches is masked in place
- **WHEN** the command is `docker run -e 'TOKEN=ab\\cd]ef-0123456789' -e OTHER=other-secret img` and `redact` is `["ab\cd]ef-0123456789", "other-secret"]`
- **THEN** the text is `docker run -e 'TOKEN=[REDACTED]' -e 'OTHER=[REDACTED]' img`

#### Scenario: an escaped spelling that shlex gives as the value is masked in place
- **WHEN** the command is `echo "ab\\cd-0123456789" alpha123 bravo456` and `redact` is `["ab\cd-0123456789", "alpha123 bravo456"]`
- **THEN** the text is `echo '[REDACTED]' '[REDACTED]' '[REDACTED]'`

#### Scenario: a value that shell syntax changes next to its doubled spelling fails closed
- **WHEN** the command is `echo ab\cd-0123456789 'ab\\cd-0123456789'` and `redact` is `["ab\cd-0123456789"]`
- **THEN** the text is `[REDACTED]`
