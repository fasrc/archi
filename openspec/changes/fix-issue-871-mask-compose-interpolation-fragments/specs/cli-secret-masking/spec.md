## ADDED Requirements

### Requirement: The values that the CLI reads from a deployment's own .env file SHALL also cover the literal form of each value and each name that compose reads after a $
`deployment_secret_values` MUST collect each `.env` value in its interpolated form (`dotenv_values(env_file)`) and in the literal form of every assignment, also an assignment that a later line for the same key replaces (`DotEnv(env_file, interpolate=False).parse()`). For each `.env` value that is a string, it MUST also collect each name that compose interpolates, the identifier that follows `$` or `${` (`\$\{?([A-Za-z_][A-Za-z0-9_]*)`). A name, like a value, MUST be masked only when it has 8 or more characters. A `.env` key with no value MUST give no name and MUST NOT stop the read. A `.env` file that cannot be read MUST still give no values and a warning that names the file and not its content.

#### Scenario: A compose warning that quotes the part of a value after a $
- **WHEN** the deployment's `.env` file holds `B=pa$word12345678`
- **AND** the text is `The "word12345678" variable is not set. Defaulting to a blank string.`
- **THEN** the text that `mask_secret_values` returns with the values of `deployment_secret_values` holds `[REDACTED]` and not `word12345678`

#### Scenario: A message that quotes the literal form of a value
- **WHEN** the deployment's `.env` file holds `C=raw${UNSET_X}tail12345`
- **THEN** the values of `deployment_secret_values` hold `raw${UNSET_X}tail12345` and `rawtail12345`
- **AND** the masked text of `Invalid template: "raw${UNSET_X}tail12345"` holds neither form

#### Scenario: A braced name of 8 or more characters
- **WHEN** the deployment's `.env` file holds `G=abc${SECRET_NAME_1}def`
- **THEN** the values of `deployment_secret_values` hold `SECRET_NAME_1`

#### Scenario: A name shorter than 8 characters is not masked
- **WHEN** the deployment's `.env` file holds `C=raw${UNSET_X}tail12345`
- **THEN** the values of `deployment_secret_values` do not hold `UNSET_X`
- **AND** the text `The "UNSET_X" variable is not set. Defaulting to a blank string.` comes back unchanged

#### Scenario: A key with no value
- **WHEN** the deployment's `.env` file holds a line `KEY_ONLY` and a line `B=pa$word12345678`
- **THEN** `deployment_secret_values` raises no error and its values hold `word12345678`

#### Scenario: archi restart masks the name that compose quotes
- **WHEN** `archi restart --name smoke --service chatbot --no-build` runs with no `--config`, the deployment's `.env` file holds `B=pa$word12345678`, and compose fails with the warning `The "word12345678" variable is not set`
- **THEN** neither the output, nor the message of the `DeploymentError`, nor its `stderr` holds `word12345678`
- **AND** its `stderr` holds the warning with `[REDACTED]` in place of the name

#### Scenario: An assignment that a later line for the same key replaces
- **WHEN** the deployment's `.env` file holds `B=pa$word12345678` or `B=first${bad tail12345`, and then `B=secondvalue99999`
- **THEN** the masked text of `The "word12345678" variable is not set.` holds `[REDACTED]` and not `word12345678`
- **AND** the masked text of `Invalid template: "first${bad tail12345"` holds `[REDACTED]` and not `first${bad tail12345`
