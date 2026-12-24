## ADDED Requirements

### Requirement: archi SHALL refuse to delete or replace a deployment whose containers are in another compose project
Before `DeploymentManager.delete_deployment` stops or removes anything for an existing deployment directory `<dir>`, and before `archi create --force` or `archi evaluate --force` replaces an existing deployment, archi MUST list the containers whose `com.docker.compose.project.working_dir` label is the absolute path of `<dir>` or, if it differs, its real path, with `docker ps -a` (or `podman ps -a` with `--podman`). It MUST compare the raw (not masked) `com.docker.compose.project` label of each container with `normalize_project_name(<dir>.name)`. If one differs, the command MUST refuse: it MUST NOT run `images -q`, `down`, `rmi`, a volume removal or a directory removal, it MUST NOT write a new deployment file, and its message MUST name each such container and its project and give the listing command. The message MUST mask each secret value of the deployment (its `.env` and `secrets/*.txt` values), in `archi delete` and in `--force` alike. A lookup that fails (a non-zero exit or an exception) MUST log a masked WARNING and give no container, and the other lookup MUST still run. archi MUST NOT change the project name of any deployment.

#### Scenario: delete refuses a container of another project
- **WHEN** `ARCHI_DIR/archi-alpha` exists and the lookup prints `old-chatbot nr-override`, and `delete_deployment("alpha", remove_images=True, remove_files=True)` runs, with `docker` or with `podman`
- **THEN** it raises `DeploymentError` with exit code 1, and the message names `old-chatbot` and `nr-override` and holds the listing command
- **AND** the only command that ran is the lookup, and the directory and its files are still in place

#### Scenario: delete goes on when every container is in the project of the deployment
- **WHEN** the lookup prints nothing, or only `archi-alpha-chatbot-1 archi-alpha` and `chatbot archi-alpha`
- **THEN** `delete_deployment` runs the lookup, then `images -q`, then `down`, each compose command with `-p archi-alpha`, and removes the directory

#### Scenario: a secret value inside the project name does not refuse the deployment
- **WHEN** the deployment `archi-alphalong` has the secret value `alphalong`, and the lookup prints `archi-alphalong-chatbot-1 archi-alphalong`
- **THEN** `delete_deployment` does not refuse, and runs the lookup, then `images -q`, then `down`

#### Scenario: the refusal masks the secret values of the deployment
- **WHEN** the deployment's `.env` holds `COMPOSE_PROJECT_NAME=nr-override-long`, and the lookup prints `nr-override-long-grader-1 nr-override-long`, and `archi delete` or `archi create --force` runs
- **THEN** the message shows `[REDACTED]-grader-1 (project '[REDACTED]')` and the listing command, and does not hold `nr-override-long`

#### Scenario: a failed lookup warns and delete goes on
- **WHEN** the lookup exits with a non-zero code, or raises an exception, and its text holds a secret value of the deployment
- **THEN** `delete_deployment` logs one WARNING `Could not list the containers of <dir>...` with the secret value masked, and runs `down` as before

#### Scenario: create and evaluate with --force refuse before the teardown
- **WHEN** `ARCHI_DIR/archi-alpha` exists, the lookup prints `old-chatbot nr-override`, and `archi create --name alpha --force` runs (also with `--dry`, or with `--podman`), or `archi evaluate --name alpha --force` runs
- **THEN** the command exits with code 1 and prints the message, which names `old-chatbot` and `nr-override`
- **AND** the lookup is the only engine command that ran, `remove_existing_deployment` did not run, no later step of the command ran, and the directory is unchanged

#### Scenario: a refusal in the --force teardown stops the command
- **WHEN** `ARCHI_DIR/archi-alpha` exists, `archi create --name alpha --force` runs, each lookup of the early check fails, and each lookup of the teardown prints `old-chatbot nr-override`
- **THEN** the command exits with code 1 and prints the message, which names `old-chatbot` and `nr-override`
- **AND** no `down` ran, no file was staged or written, the new deployment did not start, and the directory is unchanged

#### Scenario: a symlinked deployment directory is also looked up by its real path
- **WHEN** `ARCHI_DIR/archi-alpha` is a symlink to a directory `elsewhere/archi-real`, with `docker` or with `podman`
- **THEN** archi runs the lookup for `ARCHI_DIR/archi-alpha`, then for the real path `elsewhere/archi-real`, and returns each container of another project once
- **AND** if the first lookup fails, the second still runs and its containers are still returned
