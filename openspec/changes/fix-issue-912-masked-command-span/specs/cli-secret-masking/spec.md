## ADDED Requirements

### Requirement: The command runner SHALL mask each secret value in the command that it logs or puts in a time-limit error, also a value that spans two arguments
The text that `CommandRunner.run_streaming` logs as `Executing command: <text>` and puts in the `subprocess.TimeoutExpired` that it raises at its time limit MUST NOT show any character of an occurrence of a `redact` value that the mask of the raw command string (`mask_secret_values(command_str, redact)`) hides, also when the value spans two or more arguments, when shell quoting of the arguments changes the text between them, and when a shorter `redact` value lies inside it. A value that an argument holds MUST stay masked, also when shell quoting writes it in another form in the raw command string (an apostrophe that `shlex.quote` writes as `'"'"'`). The arguments are masked together: each value is looked for in the arguments joined with one space and, if the raw command string holds the value, also with each run of space, tab, CR and LF in the value as one space. If this masks no argument, the text MUST be the mask of the raw command string, as before. If it masks an argument and a value that the raw command string holds contains a quote or a backslash, the text MUST be `[REDACTED]` only. `mask_secret_values` MUST NOT change.

#### Scenario: a value across two arguments that shell quoting changes
- **WHEN** `run_streaming("echo alpha123 bravo456$ other-secret", redact=["alpha123 bravo456$", "other-secret"])` runs with DEBUG logging
- **THEN** the `Executing command:` record holds neither `alpha123` nor `bravo456`

#### Scenario: a shorter value inside a value across two arguments
- **WHEN** `run_streaming("echo alpha123 bravo456", redact=["alpha123 bravo456", "bravo456"])` runs with DEBUG logging
- **THEN** the `Executing command:` record holds neither `alpha123` nor `bravo456`

#### Scenario: the time-limit error masks a value across two arguments
- **WHEN** `run_streaming("sh -c 'sleep 5' alpha123 bravo456$ other-secret", redact=["alpha123 bravo456$", "other-secret"], timeout=0.3)` runs
- **THEN** it raises `subprocess.TimeoutExpired`, and its text holds neither `alpha123` nor `bravo456`

#### Scenario: each part of a value across arguments is masked in its argument
- **WHEN** the command is `echo pre-alpha123 bravo456-post other-secret` and `redact` is `["alpha123 bravo456", "other-secret"]`
- **THEN** the text is `echo 'pre-[REDACTED]' '[REDACTED]-post' '[REDACTED]'`

#### Scenario: a value whose words are apart by more than one space or by a tab
- **WHEN** the command is `echo alpha123<sep>bravo456 other-secret`, with `<sep>` two spaces or a tab, and `redact` holds that value and `other-secret`
- **THEN** the text holds neither `alpha123` nor `bravo456`

#### Scenario: a value with a quoted part across arguments
- **WHEN** the command is `true 'abcdefg'<LF>hijklmn other-secret` and `redact` is `["abcdefg<LF>hijklmn", "other-secret"]`, so a quote of the command stands between the two parts of the value
- **THEN** the text holds neither `abcdefg` nor `hijklmn`

#### Scenario: a value with quoted and unquoted whitespace, or an empty argument between its parts
- **WHEN** the command is `true 'abcdefg<LF>hijklmn'<LF>opqrstu` with `redact` `["abcdefg<LF>hijklmn<LF>opqrstu"]`, or `true abcdefg<tab>''<tab>hijklmn` with `redact` `["abcdefg<tab><tab>hijklmn"]`
- **THEN** the text holds none of `abcdefg`, `hijklmn` and `opqrstu`

#### Scenario: a value with a tab inside one quoted argument
- **WHEN** the command is `echo 'alpha123<tab>bravo456-tail' other-secret` and `redact` is `["alpha123<tab>bravo456", "bravo456-tail", "other-secret"]`
- **THEN** the text holds neither `alpha123` nor `bravo456`

#### Scenario: each occurrence of a value is masked
- **WHEN** the command is `echo alpha123 bravo456 alpha123 bravo456$` and `redact` is `["alpha123 bravo456"]`
- **THEN** the text holds neither `alpha123` nor `bravo456`

#### Scenario: a quoted value and a value across arguments in one command
- **WHEN** the command is `echo '/srv/ab'"'"'cd-0123456789/x' word-one word$two` and `redact` is `["ab'cd-0123456789", "word-one word$two"]`
- **THEN** the text is `echo '/srv/[REDACTED]/x' '[REDACTED]' '[REDACTED]'`

#### Scenario: a value that shell syntax changes fails closed
- **WHEN** the command is `echo ab\cd-0123456789 other-secret` and `redact` is `["ab\cd-0123456789", "other-secret"]`
- **THEN** the text is `[REDACTED]`

#### Scenario: with no value in the arguments the raw command is masked as before
- **WHEN** the command is `echo ab\cd-0123456789 --flag` and `redact` is `["ab\cd-0123456789"]`
- **THEN** the text is `echo [REDACTED] --flag`

#### Scenario: a command with no value is logged as written
- **WHEN** the command is `docker compose -f /srv/x/compose.yaml   -p "archi alpha" up -d` with `redact` `["unrelated-secret"]`, or `echo alpha123 bravo456` with `redact` `["alpha123  bravo456"]` (two spaces)
- **THEN** the text is the command as written, byte for byte
