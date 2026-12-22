## ADDED Requirements

### Requirement: Every --name option of the archi CLI SHALL refuse a name that is empty or that starts or ends with whitespace
The `--name` option of `archi create`, `archi delete`, `archi restart`, `archi evaluate` and `archi sources build` MUST refuse a value that is empty or that differs from its `str.strip()`. The refusal MUST occur when the options are parsed, before the command body runs: the command MUST exit 2, MUST print `a deployment name must not be empty and must not start or end with whitespace (got '<value>').` (the value as Python `repr()` shows it), and MUST NOT make a directory, read a secret file, or run a `compose` command. A valid name MUST reach the command unchanged; no command strips it. When an optional `--name` is not given, the command MUST keep its own handling of a missing name. A new `--name` option in `src/cli/cli_main.py` MUST use the same rule.

#### Scenario: delete with a trailing space never selects the stripped deployment
- **WHEN** `ARCHI_DIR` holds `archi-alpha` and `archi-alpha `, and `archi delete --name "alpha "` runs
- **THEN** the command exits 2 and its output holds the rule
- **AND** `DeploymentManager.delete_deployment` is not called, and both directories still exist
- **AND** after `archi-alpha ` is removed, `archi delete --name alpha` calls `delete_deployment` with `alpha` (while `archi-alpha ` exists, the compose project rule of #887 refuses it)

#### Scenario: create refuses before any work
- **WHEN** `archi create --name "alpha " -c x.yaml --dry` runs
- **THEN** the command exits 2 and its output holds the rule
- **AND** the output does not hold `Starting ARCHI deployment process`, the command body does not run, and no `archi-alpha ` directory exists

#### Scenario: each command refuses each kind of bad name
- **WHEN** `create`, `delete`, `restart`, `evaluate` or `sources build` runs with `--name` set to `"alpha "`, `" alpha"`, `"\talpha"` or `""`
- **THEN** the command exits 2, its output holds the rule and the value, and the first call of its body is never made
- **AND** with `--name alpha` the first call of its body is made once

#### Scenario: every --name option has the rule
- **WHEN** every Click command of `src/cli/cli_main.py` is read, also each command inside a group
- **THEN** the commands with a `--name` option are exactly `build`, `create`, `delete`, `evaluate` and `restart`
- **AND** each of those options has the callback `validate_deployment_name`
- **AND** `src/cli/cli_main.py` holds no `name = name.strip()`

### Requirement: archi delete SHALL show a deployment name that breaks the name rule with repr()
`archi delete --list`, and the `Available deployments:` line of `archi delete` with no `--name`, MUST show each name that is empty or that starts or ends with whitespace with Python `repr()`, for example `'alpha '`. Every other name MUST be shown as before. The names MUST stay sorted by their raw value.

#### Scenario: --list with bad and good names
- **WHEN** `ARCHI_DIR` holds `archi-alpha`, `archi-alpha `, `archi- beta` and `archi-`, and `archi delete --list` runs
- **THEN** the command exits 0
- **AND** the lines after `Available deployments:` are `  - ''`, `  - ' beta'`, `  - alpha` and `  - 'alpha '`, in that order

#### Scenario: no name, a bad name present
- **WHEN** `ARCHI_DIR` holds `archi-alpha` and `archi-alpha `, and `archi delete` runs with no `--name`
- **THEN** the command exits non-zero, and the output holds `Available deployments: alpha, 'alpha '`
