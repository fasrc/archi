## ADDED Requirements

### Requirement: Each compose command that DeploymentManager runs SHALL name the compose project with -p before the subcommand
For the deployment directory `<dir>`, each compose command that `DeploymentManager` runs (`up -d` in `start_deployment`, `down` in `stop_deployment`, `up -d <service>` in `restart_service`, and `images -q` in `_image_ids`) MUST start with `<compose tool> -f <dir>/compose.yaml -p <project>`, followed by the subcommand. `<project>` MUST be `normalize_project_name(<dir>.name)`, computed from the name of the directory path as given, not from its real path; for the directory `archi-<name>` it is `compose_project_name(<name>)`. The command MUST NOT take the project from `COMPOSE_PROJECT_NAME`, from a `.env` file, or from a `name:` key.

#### Scenario: every command names the project of the deployment
- **WHEN** `ARCHI_DIR` holds `archi-alpha` (or `archi-Alpha`, or `archi-alpha.`) with a `compose.yaml`, and `start_deployment`, `stop_deployment`, `restart_service`, `_image_ids` or `delete_deployment` runs for it, with `docker compose` or with `podman compose`
- **THEN** each compose command that runs starts with `<tool> -f <dir>/compose.yaml -p archi-alpha `, followed by `up -d`, `down` or `images -q`
- **AND** `delete_deployment` with `remove_images=True` runs `images -q`, then `down`, both with `-p archi-alpha`

#### Scenario: COMPOSE_PROJECT_NAME in the environment does not change the project
- **WHEN** `COMPOSE_PROJECT_NAME=archi-other` is set, and `start_deployment`, `restart_service` and `delete_deployment` run for `archi-alpha`
- **THEN** each of the 4 compose commands starts with `<tool> -f <dir>/compose.yaml -p archi-alpha `
- **AND** no command holds `archi-other`

#### Scenario: a symlinked deployment directory keeps the project of its own name
- **WHEN** `ARCHI_DIR/archi-beta` is a symlink to a directory `archi-alpha` outside `ARCHI_DIR`, and `delete_deployment("beta", remove_images=True)` runs
- **THEN** both compose commands hold `-f <ARCHI_DIR>/archi-beta/compose.yaml -p archi-beta`
