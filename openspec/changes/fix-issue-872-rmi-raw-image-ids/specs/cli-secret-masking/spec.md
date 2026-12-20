## ADDED Requirements

### Requirement: Image removal SHALL use the raw image IDs and SHALL log only masked text
`DeploymentManager._remove_images` MUST pass each raw, stripped image ID that `compose images -q` prints to `docker rmi` or `podman rmi`, also when a known secret value occurs inside the ID. It MUST skip a blank line. Every log line of `_remove_images`, and every log line that `CommandRunner` writes for these commands, MUST hold only masked text. A non-zero exit of an `rmi` command MUST give exactly one WARNING that names the masked image ID, the exit code and the masked stderr, and no `Removing image with id` line for that ID.

`CommandRunner.run_streaming` and `DeploymentManager._run_streaming` MUST return masked stdout unless the caller passes `raw_stdout=True`. With `raw_stdout=True` they MUST still mask the returned stderr and every log line. A caller other than the `images -q` call (`DeploymentManager._image_ids`) MUST NOT pass `raw_stdout=True`.

`DeploymentManager.delete_deployment` with `remove_images=True` MUST run `images -q` before `compose down`, because compose lists only the images of containers that exist. It MUST give those IDs to `rmi` after `compose down`. A failed `images -q` MUST NOT stop `compose down` from running, and MUST give one WARNING with masked text.

#### Scenario: delete reads the image IDs before compose down
- **WHEN** `delete_deployment` runs with `remove_images=True`, and `images -q` prints `sha256:0123456789abcdef` only while the container exists
- **THEN** the commands that run are `images -q`, then `down`, then `docker rmi sha256:0123456789abcdef`

#### Scenario: the image lookup fails
- **WHEN** `delete_deployment` runs with `remove_images=True`, and `images -q` exits 1 or raises an exception that quotes the ID
- **THEN** `down` still runs, and no `rmi` runs
- **AND** an exit code of 1 with stderr `Error: lookup failed for sha256:0123456789abcdef` gives the only WARNING, `Could not list images (exit code 1): Error: lookup failed for sha256:[REDACTED]cdef`
- **AND** an exception gives the only WARNING, `Could not remove images: ` followed by the exception text with the value masked

#### Scenario: an image ID holds a known value
- **WHEN** a manager with the secret value `0123456789ab` removes the images of a deployment, and `images -q` prints `sha256:0123456789abcdef`, a blank line, and `sha256:fedcba9876543210`
- **THEN** the commands that run are `docker rmi sha256:0123456789abcdef` and `docker rmi sha256:fedcba9876543210`, in that order
- **AND** only the `images -q` call asks for raw stdout

#### Scenario: an image is removed
- **WHEN** `rmi` exits 0 for the ID `sha256:0123456789abcdef`
- **THEN** the log holds `Removing image with id: sha256:[REDACTED]cdef`
- **AND** no log line holds `0123456789ab`, and no WARNING occurs

#### Scenario: rmi fails
- **WHEN** `rmi` exits 1 with stderr `Error: No such image: sha256:0123456789abcdef`
- **THEN** the only WARNING is `Could not remove image sha256:[REDACTED]cdef (exit code 1): Error: No such image: sha256:[REDACTED]cdef`
- **AND** no `Removing image with id` line occurs, and no log line holds `0123456789ab`

#### Scenario: an rmi call raises an exception that quotes the ID
- **WHEN** the `rmi` call raises an exception whose text holds `sha256:0123456789abcdef`
- **THEN** the only WARNING is `Could not remove images: ` followed by the exception text with the value masked

#### Scenario: CommandRunner returns raw stdout on request
- **WHEN** `CommandRunner.run_streaming` runs a child process that prints the value to stdout and to stderr, with `redact` set to the value and `raw_stdout=True`
- **THEN** the returned stdout holds the value, and the returned stderr holds `[REDACTED]` in its place
- **AND** the logged command and each logged output line hold `[REDACTED]` and not the value

#### Scenario: a caller that does not ask for raw stdout
- **WHEN** `DeploymentManager._run_streaming` runs with no `raw_stdout` keyword and the runner returns the value in stdout and stderr
- **THEN** both returned streams hold `[REDACTED]` and not the value
