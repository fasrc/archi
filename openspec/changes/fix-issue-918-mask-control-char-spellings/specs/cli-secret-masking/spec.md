## ADDED Requirements

### Requirement: The CLI secret mask SHALL also replace the Go %q, JSON and repr() forms of a secret value that holds an ASCII control character
For each value that `secret_values_to_mask` keeps and that holds an ASCII control character (a code 0x00-0x1f or 0x7f), `escaped_spellings` MUST also return, after the 5 spellings of issue #913, the full form of the value that Go `%q` prints (`\a \b \f \n \r \t \v`, else `\x` and two lowercase hex digits; `\` as `\\`, `"` as `\"`), the full form that `json.dumps` prints (`\b \f \n \r \t`, else `\u` and four lowercase hex digits; `\` as `\\`, `"` as `\"`), and the full form that `repr()` prints (`\t \n \r`, else `\x` and two lowercase hex digits; `\` as `\\`), the last both with each `'` as it is and with each `'` escaped. The result MUST have no duplicate and MUST keep the value first. `mask_secret_values` MUST mask each occurrence of each of these forms as it masks the other spellings. For a value with no control character, `escaped_spellings` MUST return the same tuple as before this change. A character that is not ASCII MUST stay as it is in each form. This narrows the issue #913 rule that the masked text of a value with no backslash and no quote stays the same: that rule holds for a value with no backslash, no quote and no control character.

#### Scenario: a measured Docker error with a control character is masked
- **WHEN** the value is `'ca\tna"ry-12345678'`, `'ca\tnary-12345678'` or `'ca\x07nary-12345678'` (Python literals), and the text is the first line of stderr that Docker 29.9.2 prints for `DOCKER_HOST="tcp://user:<value>@[bad" docker ps`, for example `Failed to initialize: unable to resolve docker endpoint: parse "tcp://user:ca\tna\"ry-12345678@[bad": net/url: invalid control character in URL`
- **THEN** `mask_secret_values(line, [value])` gives the line with `[REDACTED]` in place of the value form, and the result does not hold `12345678`

#### Scenario: each form of each control character is masked
- **WHEN** the value is `ca<c>na"r\y'-12345678` for a control character `<c>` (each of the 33 codes), and the text holds the Go `%q` form, `json.dumps(value)[1:-1]` or `repr(value)[1:-1]`
- **THEN** the form is replaced with one `[REDACTED]`

#### Scenario: a value with every control character is masked whole in each form
- **WHEN** the value is `ca`, then each of the 33 codes 0x00-0x1f and 0x7f, then `na"r\y'-12345678`, and the text is its Go `%q` form, `json.dumps(value)[1:-1]` or `repr(value)[1:-1]`
- **THEN** `mask_secret_values(text, [value])` is exactly `[REDACTED]`

#### Scenario: a character that is not ASCII stays as it is in each form
- **WHEN** the value is `café<TAB>na"ry-12345678`
- **THEN** `escaped_spellings(value)` holds `é` as it is in each text, and no text holds `\u00e9`

#### Scenario: the repr() form inside a larger repr() is masked
- **WHEN** the value is `it's\x07-12345678` and the text is `repr(value)` or `repr('say "' + value + '"')`
- **THEN** the result is `"[REDACTED]"` or `'say "[REDACTED]"'`

#### Scenario: a value with no control character keeps its spellings
- **WHEN** the value is `pa\ss"0123456789'x`, `plainvalue123`, `it's-0123456789` or `café-0123456789`
- **THEN** `escaped_spellings(value)` returns the same tuple as on `origin/dev` `2a67c329`

#### Scenario: a failed container lookup masks a value with a tab in each log record
- **WHEN** `DeploymentManager(secret_values=['ca\tna"ry-12345678']).foreign_project_containers(<dir>)` runs with the real runner, and `docker` prints the first measured Docker line to stderr and exits 1
- **THEN** it returns no container and logs one WARNING, with `[REDACTED]` in place of the value form
- **AND** the runner's DEBUG stderr line is masked the same way, and no log record holds `12345678`

#### Scenario: a multi-line value in JSON form is masked whole
- **WHEN** the value is `line-one\0123456789` and `line-two"abcdefghij` on two lines, and the text is `json.dumps(value)`
- **THEN** the result is `"[REDACTED]"`, and the text with each line in JSON form apart (`"line-one\\0123456789" "line-two\"abcdefghij"`) gives `"[REDACTED]" "[REDACTED]"`
