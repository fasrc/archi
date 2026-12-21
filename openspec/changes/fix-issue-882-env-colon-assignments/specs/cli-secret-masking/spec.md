## ADDED Requirements

### Requirement: The values that the CLI reads from a deployment's own .env file SHALL also cover each KEY: value line, which compose reads as KEY=value
`deployment_secret_values` MUST collect from each `KEY: value` line of the deployment's `.env` file the values that it collects from the same line with `=`: the interpolated form, the literal form, and each name of 8 or more characters that compose reads after a `$`. The quotes, the inline comment and the escapes of a colon line MUST obey the rules of a `=` line. A key MUST be a run of characters with no whitespace, `=`, `#` or `:`, after an optional `export ` prefix, so that a line whose key compose refuses also gives its value. A `KEY=value` line with a colon in its value, and a comment line, MUST give no other values than today. Only the colon at the start of a statement MUST read as `=`: a line inside a quoted multi-line value MUST keep its colon, as compose keeps it. A `.env` file that cannot be read MUST still give no values and a warning that names the file and not its content.

#### Scenario: A compose warning that quotes a name from a colon line
- **WHEN** the deployment's `.env` file holds `B: pa$word12345678`
- **THEN** the values of `deployment_secret_values` hold `word12345678`
- **AND** the text that `mask_secret_values` returns for `The "word12345678" variable is not set.` with these values holds `[REDACTED]` and not `word12345678`

#### Scenario: A quoted colon value
- **WHEN** the deployment's `.env` file holds `B: "quotedvalue123"` or `B: 'quotedvalue123'`
- **THEN** the values of `deployment_secret_values` hold `quotedvalue123`

#### Scenario: Each colon line form that compose reads
- **WHEN** the deployment's `.env` file holds `B: value12345678 # comment`, `B:value12345678`, `B : value12345678`, `export B: value12345678`, `  B: lead12345678`, `B: abc=def12345678`, `B: value12345678#nocomment`, or `B: "multi` and a next line `line12345678"`
- **THEN** the values of `deployment_secret_values` hold the value that Docker Compose 5.6.1 read for that line: `value12345678`, `lead12345678`, `abc=def12345678`, `value12345678#nocomment`, or `multi` and a newline and `line12345678`

#### Scenario: The literal and the interpolated form of a colon value
- **WHEN** the deployment's `.env` file holds `C: raw${UNSET_X}tail12345`
- **THEN** the values of `deployment_secret_values` hold `raw${UNSET_X}tail12345` and `rawtail12345`

#### Scenario: A colon line whose key compose refuses
- **WHEN** the deployment's `.env` file holds `B/C: slash12345678`
- **THEN** the masked text of `unexpected character "/" in variable name "B/C: slash12345678"` holds `[REDACTED]` and not `slash12345678`

#### Scenario: A colon inside the value of a KEY=value line
- **WHEN** the deployment's `.env` file holds only `URL=http://user:pass12345678@host`
- **THEN** the values of `deployment_secret_values` are exactly `http://user:pass12345678@host`

#### Scenario: A colon line inside a quoted multi-line value
- **WHEN** the deployment's `.env` file holds `B: "first-line-abc`, a next line `label: sample12345` and a next line `last-line-xyz"`
- **THEN** the values of `deployment_secret_values` hold `first-line-abc`, a newline, `label: sample12345`, a newline and `last-line-xyz`, the value that Docker Compose 5.6.1 read
- **AND** no value holds `label=`, and the masked text of the `docker compose config` lines of that value does not hold `sample12345`

#### Scenario: A colon line inside a quoted multi-line KEY=value value
- **WHEN** the deployment's `.env` file holds only `B="first-line-abc` and a next line `label: sample12345"`
- **THEN** the values of `deployment_secret_values` are exactly that value, `label: sample12345` and `first-line-abc`

#### Scenario: A colon inside a comment line
- **WHEN** the deployment's `.env` file holds only `# NOTE: commentvalue123`
- **THEN** `deployment_secret_values` gives no values

#### Scenario: archi restart masks the name from a colon line
- **WHEN** `archi restart --name smoke --service chatbot --no-build` runs with no `--config`, the deployment's `.env` file holds `B: pa$word12345678`, and compose fails with the warning `The "word12345678" variable is not set`
- **THEN** neither the output, nor the message of the `DeploymentError`, nor its `stderr` holds `word12345678`
- **AND** its `stderr` holds the warning with `[REDACTED]` in place of the name
