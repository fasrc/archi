## ADDED Requirements

### Requirement: archi SHALL stop a foreign-container lookup that does not end in 15 seconds
Each foreign-container lookup (the `docker ps -a` or `podman ps -a` command that `DeploymentManager.foreign_project_containers` runs for a deployment directory) MUST have a time limit of `LOOKUP_TIMEOUT_SECONDS` = 15 seconds. A lookup that has not ended in time MUST be stopped (terminate, then kill if it has not ended 5 seconds later), MUST log one WARNING `Could not list the containers of <dir>: <text>` with each secret value of the deployment masked, and MUST give no container; the other lookup MUST still run, and the command MUST continue as for any other failed lookup. `CommandRunner.run_streaming` MUST accept a keyword-only `timeout` (default `None`); with `None` it MUST wait until the command ends, as before, and with a number it MUST raise `subprocess.TimeoutExpired` whose command has each `redact` value masked and which does not chain the error of `Popen.wait`. `DeploymentManager` MUST pass no time limit to its compose commands.

#### Scenario: an engine that does not answer gives a warning and the command continues
- **WHEN** `DOCKER_HOST` points at a Unix socket that accepts the connection and never answers, and `handle_existing_deployment(<ARCHI_DIR>/archi-alpha, "alpha", True)` runs
- **THEN** it logs the WARNING `Could not list the containers of <dir>: Command '<command>' timed out after 15 seconds` and returns in less than 25 seconds

#### Scenario: each lookup gets the time limit and the compose commands do not
- **WHEN** `delete_deployment("alpha", remove_images=True, remove_files=True)` runs for a deployment with no foreign container
- **THEN** the lookup runs with `timeout=15`, and `compose images -q` and `compose down` run with `timeout=None`
- **AND** for a symlinked deployment directory, both lookups run with `timeout=15`

#### Scenario: a timed-out lookup of one path does not hide the other
- **WHEN** the lookup of the path as given raises `subprocess.TimeoutExpired` whose text holds a secret value of the deployment, and the lookup of the real path prints `old-chatbot nr-override`
- **THEN** `foreign_project_containers` returns `[("old-chatbot", "nr-override")]` and logs one WARNING with the secret value shown as `[REDACTED]`

#### Scenario: the runner stops a command at the time limit
- **WHEN** `CommandRunner.run_streaming(<a 30-second sleep>, timeout=0.5)` runs
- **THEN** it raises `subprocess.TimeoutExpired` in less than 10 seconds, and the process has ended
- **AND** with `redact=[<value>]` and the value in the command, the error text shows `[REDACTED]` and not the value, and its context is suppressed

#### Scenario: a process that ignores terminate is killed
- **WHEN** the process does not end in the time limit and does not end in the 5 seconds after `terminate`
- **THEN** `run_streaming` calls `kill`, waits for the process, and raises `subprocess.TimeoutExpired`

#### Scenario: a value that shell quoting changes is masked in the error
- **WHEN** a secret value holds an apostrophe, the command holds it inside a `shlex.quote`d argument, and the command does not end in the time limit
- **THEN** the error text holds neither the value nor its quoted form `'"'"'`; each argument is masked, then the command is quoted again

#### Scenario: a child that holds the pipes does not keep the CLI open
- **WHEN** the command starts a child that keeps its stdout and stderr open, and the command does not end in the time limit
- **THEN** `run_streaming` raises `subprocess.TimeoutExpired`, and the Python process can exit at once after that

#### Scenario: a secret value in the directory is masked in the WARNING
- **WHEN** the deployment directory path holds a secret value of the deployment, and the lookup exits non-zero or does not end in time
- **THEN** each WARNING shows the secret value as `[REDACTED]`, also in the directory

#### Scenario: with no time limit the runner is unchanged
- **WHEN** `CommandRunner.run_streaming("echo ok")` runs with no `timeout`, or a `KeyboardInterrupt` arrives while it waits
- **THEN** it returns `("ok\n", "", 0)`, or it terminates the process, waits up to 5 seconds, and raises the `KeyboardInterrupt` again, as before
