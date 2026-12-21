## ADDED Requirements

### Requirement: archi delete SHALL never print a known secret value of the deployment that it deletes
`archi delete --name <n>` MUST give the `DeploymentManager` that runs `delete_deployment` the values of the deployment's own `.env` file and `secrets/*.txt` files, read from the directory that `delete_deployment` stops and removes, after the `--rmv` confirmation. (Issue #880 removed the strip of the name: a name with surrounding whitespace is now refused before the command reads any file.) It MUST mask those values in the text of any exception in its error message and in the traceback that it prints. A file that cannot be read MUST NOT stop the delete.

`archi delete --list`, and `archi delete` with no `--name`, MUST read no secret file and MUST build their `DeploymentManager` with no secret values, as before this change. When a failure occurs before the name is known, the error handling MUST still run with no values to mask.

#### Scenario: compose down fails and quotes the deployment's values
- **WHEN** `archi delete --name smoke` runs, the deployment's `.env` and `secrets/git_token.txt` hold two values of 8 or more characters, and `compose down` exits non-zero with stderr that quotes both
- **THEN** the command output holds `[REDACTED]` twice and neither value
- **AND** the deployment directory is still removed

#### Scenario: the name has surrounding whitespace
- **WHEN** `archi delete --name " smoke "` runs on the same deployment
- **THEN** the command exits 2 before it reads a secret file or runs `compose down` (issue #880)
- **AND** the command output holds neither value

#### Scenario: a secret file changes while the --rmv confirmation waits
- **WHEN** `archi delete --name smoke --rmv` runs, `secrets/git_token.txt` gets a new value of 8 or more characters before the user confirms, and `compose down` then fails with stderr that quotes the new value
- **THEN** the command output holds `[REDACTED]` and not the new value

#### Scenario: another exception quotes a value
- **WHEN** `delete_deployment` raises an exception whose text holds a value of the deployment's `.env`
- **THEN** the command exits non-zero
- **AND** neither its error message nor its printed traceback holds the value

#### Scenario: --list and a missing name read no secret file
- **WHEN** `archi delete --list` runs, or `archi delete` runs with no `--name`
- **THEN** no secret file of any deployment is read, and exactly one `DeploymentManager` is built, with no secret values
- **AND** the command does not fail with an `UnboundLocalError` or a `NameError`
- **AND** the exit code and the output lines of `delete` are the same as before this change
