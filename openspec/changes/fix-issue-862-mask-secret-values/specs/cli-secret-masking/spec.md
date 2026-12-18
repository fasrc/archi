## ADDED Requirements

### Requirement: The CLI SHALL mask known secret values in the compose output that it logs, returns or puts into an error message
`CommandRunner.run_simple` and `CommandRunner.run_streaming` MUST accept a keyword-only argument `redact` (default empty). Each value in `redact` MUST be replaced with `[REDACTED]` in the logged command line, in each logged output line, and in the returned stdout and stderr. The command that runs MUST be the unmasked command.

A value MUST be masked when it is a string of 8 or more characters after surrounding whitespace is removed. A shorter value, an empty value, and a value that is not a string MUST NOT be masked. Occurrences that overlap, or that lie inside each other, MUST be masked as one span, so that no part of any value stays in the text. Each line of a multi-line value MUST also be masked when it has 8 or more characters after surrounding whitespace is removed.

With `redact` empty, the returned text and the log records MUST be the same as before this change.

#### Scenario: A runner masks a value that the child prints
- **WHEN** `run_streaming` runs a command that prints a known value to stdout and to stderr, with that value in `redact`
- **THEN** the returned stdout and stderr hold `[REDACTED]` and not the value
- **AND** no log record of the runner holds the value, including the logged command line

#### Scenario: A runner with no values is unchanged
- **WHEN** `run_streaming` or `run_simple` runs the same command with `redact` empty or not given
- **THEN** the returned stdout, stderr and exit code are the same as the child's raw output

#### Scenario: A value inside a longer value is masked as a whole
- **WHEN** the values are `FAKE-0123456789` and `sk-test-FAKE-0123456789`, in that order, and the text holds the longer value
- **THEN** the text holds `[REDACTED]` where the longer value was, not `sk-test-[REDACTED]`

#### Scenario: Two values that overlap in part are masked as one span
- **WHEN** the values are `sk-test-FAKE-AAAA` and `AAAA-FAKE-tail-0123`, and the text is `value=sk-test-FAKE-AAAA-FAKE-tail-0123`
- **THEN** the masked text is `value=[REDACTED]`

#### Scenario: A multi-line value is masked line by line
- **WHEN** `run_streaming` runs a command that prints a multi-line value in `redact`, each line 8 or more characters
- **THEN** no logged line and no returned string holds either line of the value

#### Scenario: The command that runs is not masked
- **WHEN** a runner runs a command that holds a value in `redact` as an argument
- **THEN** the child process receives the raw value
- **AND** the logged command line holds `[REDACTED]` and not the value

### Requirement: DeploymentManager SHALL carry only masked text in its errors and logs
`DeploymentManager` MUST accept a keyword argument `secret_values` (default empty). Every compose command that it runs MUST pass these values to `CommandRunner` and MUST mask the returned stdout and stderr again. Every `DeploymentError` that it raises MUST hold masked text in its message and in its `stderr`. The `stop_deployment` warning that quotes compose stderr MUST hold masked text. When it has secret values, a `DeploymentError` that it raises from another exception MUST NOT show that exception's raw text in a formatted traceback; with no secret values, the error MUST keep its exception chain.

#### Scenario: A failed compose up
- **WHEN** `start_deployment` runs and compose exits non-zero with stderr that quotes a known value
- **THEN** the `DeploymentError` message and `.stderr` hold `[REDACTED]` and not the value

#### Scenario: A failed restart
- **WHEN** `restart_service` runs and compose exits non-zero with stderr that quotes a known value
- **THEN** the `DeploymentError` message and `.stderr` hold `[REDACTED]` and not the value

#### Scenario: No values given
- **WHEN** `DeploymentManager()` is built with no `secret_values` and compose fails
- **THEN** the `DeploymentError` message is `Deployment failed with exit code <n>\nError output:\n<stderr>` with the raw stderr, as before this change

#### Scenario: A subprocess error that quotes a value
- **WHEN** the compose command raises a `subprocess.SubprocessError` whose text holds a known value, in `start_deployment`, `stop_deployment` or `restart_service`
- **THEN** neither the `DeploymentError` message nor its full formatted traceback holds the value

### Requirement: archi create, evaluate and restart SHALL never print a known secret value from a failed deployment
`archi create` and `archi evaluate` MUST give every value of the `--env-file` file to their `DeploymentManager`. They MUST mask those values in the `ClickException` text of a failure and in the traceback that `-v 4` prints.

`archi restart` MUST give its `DeploymentManager` the values of the deployment's own `.env` file and `secrets/*.txt` files, read before the restart, in every branch (with or without `--config`, with or without `--env-file`). A file that cannot be read MUST NOT stop the restart, and the warning about it MUST NOT hold the file's content. A `secrets/*.txt` entry that is not a regular file, for example a named pipe, MUST be skipped without a read.

The `--force` teardown of `archi create` and `archi evaluate` MUST give its `DeploymentManager` the values of the old deployment's `.env` file and `secrets/*.txt` files.

#### Scenario: A failed create
- **WHEN** `archi create` runs with an `--env-file` that holds a value of 8 or more characters and `compose up` fails with stderr that quotes it
- **THEN** the command exits non-zero, its output holds `[REDACTED]` and not the value
- **AND** the `DeploymentError` that `start_deployment` raised holds masked text only

#### Scenario: A failed evaluate
- **WHEN** `archi evaluate` runs with an `--env-file` that holds a value of 8 or more characters and `compose up` fails with stderr that quotes it
- **THEN** the command exits non-zero, its output holds `[REDACTED]` and not the value

#### Scenario: Another exception at verbosity 4
- **WHEN** `start_deployment` raises an exception whose text holds a known value, and `create` or `evaluate` runs with `-v 4`
- **THEN** neither the printed traceback nor the error message holds the value

#### Scenario: A restart without --env-file
- **WHEN** `archi restart --name <n> --no-build` runs with no `--config` and no `--env-file`, the deployment's `.env` and `secrets/git_token.txt` hold two values, and compose fails with stderr that quotes both
- **THEN** neither the raised `DeploymentError` nor the output holds either value

#### Scenario: The --force teardown
- **WHEN** `remove_existing_deployment` tears down a deployment whose `.env` and `secrets/` hold values and `compose down` fails with stderr that quotes them
- **THEN** no log record holds either value
- **AND** the deployment directory is still removed

#### Scenario: A named pipe in the secrets directory
- **WHEN** the deployment's `secrets/` directory holds a regular file `git_token.txt` and a named pipe `stale.txt` that no process writes to
- **THEN** the value scan returns the value of `git_token.txt` without a wait
- **AND** a warning names `stale.txt`
