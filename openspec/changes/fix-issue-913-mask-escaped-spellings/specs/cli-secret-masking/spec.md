## ADDED Requirements

### Requirement: The CLI secret mask SHALL also replace each escaped spelling of a secret value that holds a backslash or a quote
For each value that `secret_values_to_mask` keeps (8 or more characters after the strip, and each such line of a multi-line value), `mask_secret_values` MUST also find each escaped spelling of the value: the value with each backslash written as two, with or without a backslash before each `"`, and with or without a backslash before each `'`. These are the forms that JSON, Go `%q`, Python `repr()` and bash `printf %q` print for a value whose other characters they print as they are. Every occurrence of every value and of every escaped spelling MUST be found in the original text first, and spans that overlap MUST become one `[REDACTED]`, as for the literal value. The 8-character minimum MUST apply to the value, not to the spelling. For a value with no backslash and no quote, the masked text MUST be the same as before this change. The fixes at their sites (the lookup does not log its stdout, `error_text`, `_masked_command`) MUST stay.

#### Scenario: each spelling of a value with a backslash and both quotes is masked
- **WHEN** the value is `pa\ss"0123456789'x` and the text holds it as the literal value, as `json.dumps(value)[1:-1]`, as `repr(value)[1:-1]`, as the Go `%q` form that Docker 29.9.2 prints (`pa\\ss\"0123456789'x`), as the value with each backslash doubled, or as the bash `printf %q` form (`pa\\ss\"0123456789\'x`)
- **THEN** `mask_secret_values` replaces that spelling with one `[REDACTED]`, and the result does not hold `0123456789`

#### Scenario: a value with a quote and no backslash is masked in its escaped spelling
- **WHEN** the value is `ab"cd-0123456789` and the text holds `ab\"cd-0123456789`, or the value is `ab'cd-0123456789` and the text holds `ab\'cd-0123456789`
- **THEN** the spelling is replaced with `[REDACTED]`

#### Scenario: a short value is not masked in any spelling
- **WHEN** the value is `ab\cd12` (7 characters) and the text holds it literally, with its backslash doubled, and as a JSON string
- **THEN** the text comes back unchanged

#### Scenario: a plain value masks only its literal text
- **WHEN** the value is `plain-0123456789` and the text is `x \"plain-0123456789\" y "plain-0123456789" z`
- **THEN** the result is `x \"[REDACTED]\" y "[REDACTED]" z`

#### Scenario: an escaped spelling that overlaps another value becomes one marker
- **WHEN** the values are `ab\cd-0123456789` and `0123456789-tail`, and the text is `x ab\\cd-0123456789-tail y`
- **THEN** the result is `x [REDACTED] y`

#### Scenario: each occurrence of each spelling is masked next to the literal value
- **WHEN** the value is `pa\ss"0123456789'x` and the text is `dir=/x/<value> err=<Go %q form> again=<Go %q form>`
- **THEN** the result is `dir=/x/[REDACTED] err=[REDACTED] again=[REDACTED]`

#### Scenario: a failed container lookup masks a Go-quoted value in each log record
- **WHEN** `DeploymentManager(secret_values=["pa\\ss-0123456789"]).foreign_project_containers(<dir>)` runs with the real runner, and `docker` prints `Failed to initialize: unable to resolve docker endpoint: parse "tcp://user:pa\\ss-0123456789@[bad": missing ']' in host` to stderr and exits 1
- **THEN** it returns no container and logs one WARNING, with `[REDACTED]` in place of `pa\\ss-0123456789`
- **AND** the runner's DEBUG stderr line is masked the same way, and no log record holds `0123456789`

#### Scenario: a .env line with a key that compose refuses is masked in the compose error
- **WHEN** the deployment's `.env` file holds `B/C='canary123456"` or `B/C="canary\123456`, and a next line `C=ok`, and the text is the error that Docker Compose 5.6.1 prints for it (`... variable name "B/C='canary123456\""` or `... variable name "B/C=\"canary\\123456"`)
- **THEN** `mask_secret_values` with the values of `deployment_secret_values` gives a text with `[REDACTED]` and without `canary`
