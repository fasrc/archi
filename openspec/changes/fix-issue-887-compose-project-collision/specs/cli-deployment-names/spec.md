## ADDED Requirements

### Requirement: archi create, delete, restart and evaluate SHALL refuse a name whose compose project name is the project name of another directory under ARCHI_DIR
The compose project name of a directory MUST be computed as Docker Compose does: the directory name in lowercase, with each character outside `[-_a-z0-9]` removed, then the leading `-` and `_` removed. The project name of the deployment `<name>` is that of `archi-<name>`. Before `archi create`, `archi delete`, `archi restart` or `archi evaluate` reads a config, a compose file or a secret for `<name>`, prompts, tears down, makes or removes a directory, or runs a `compose` command (also with `--dry` and before the `--rmv` prompt), the command MUST look at every directory under `ARCHI_DIR` other than `archi-<name>`. A check that reads and changes nothing of `<name>`, such as the check that Docker is available or the check of the `--services` value, can run first and stop the command with its own message. If one or more of those directories have the project name of `<name>`, the command MUST exit non-zero, MUST print a message that holds the project name, the directory of `<name>` and each other directory (each with Python `repr()`), and MUST NOT run `compose`, call `DeploymentManager.delete_deployment` or `DeploymentManager.restart_service`, or make or remove a directory. A file under `ARCHI_DIR` and a missing `ARCHI_DIR` MUST NOT cause a refusal. A directory with another project name MUST NOT cause a refusal.

#### Scenario: delete refuses a name whose project is another deployment's
- **WHEN** `ARCHI_DIR` holds `archi-alpha` and `archi-Alpha`, and `archi delete --name Alpha` runs
- **THEN** the command exits 1, and its output holds `has the compose project name 'archi-alpha'` and both directories
- **AND** `DeploymentManager.delete_deployment` is not called, no compose command runs, and both directories still exist

#### Scenario: a legacy whitespace directory blocks delete of the valid name
- **WHEN** `ARCHI_DIR` holds `archi-alpha` and `archi-alpha `, and `archi delete --name alpha` runs
- **THEN** the command exits 1, its output names `archi-alpha `, and `DeploymentManager.delete_deployment` is not called

#### Scenario: delete with no collision still deletes
- **WHEN** `ARCHI_DIR` holds `archi-alpha` and `archi-beta`, and `archi delete --name alpha` runs
- **THEN** the command exits 0 and calls `DeploymentManager.delete_deployment` with `alpha`

#### Scenario: create refuses before any work
- **WHEN** `ARCHI_DIR` holds `archi-alpha`, and `archi create --name Alpha -c x.yaml --services chatbot` runs with `--dry`, or with `--force --podman`
- **THEN** the command exits 1 and its output holds both directories
- **AND** `ConfigurationManager` is not called, no compose command runs, and no `archi-Alpha` directory exists
- **AND** with only `archi-beta` present, `archi create --name alpha` calls `ConfigurationManager` once

#### Scenario: restart and evaluate refuse
- **WHEN** `ARCHI_DIR` holds `archi-alpha` and `archi-Alpha` (with a `chatbot` service), and `archi restart --name Alpha --no-build --podman` runs
- **THEN** the command exits 1, its output holds both directories, and `DeploymentManager.restart_service` is not called
- **AND** with `archi-alpha` present, `archi evaluate --name Alpha -c x.yaml --podman` exits 1, its output holds both directories, and `arm_divergence_refusal` is not called
- **AND** without a colliding directory, `restart` calls `restart_service` once and `evaluate` calls `arm_divergence_refusal` once

#### Scenario: the scan obeys the compose rule
- **WHEN** `ARCHI_DIR` holds the directories `archi-alpha`, `archi-Alpha`, `archi-alpha.`, `archi-beta` and `_archi-alpha`, and the file `archi-ALPHA`
- **THEN** the colliding directories of `Alpha` are `_archi-alpha`, `archi-alpha` and `archi-alpha.`, in that order
- **AND** `beta` has no colliding directory

### Requirement: Every --name option of the archi CLI SHALL refuse a name that holds '/' or a NUL character
After the empty and whitespace check of the `--name` callback passes, the callback MUST refuse a value that holds `/` or `\x00`. The refusal MUST occur when the options are parsed, before the command body runs: the command MUST exit 2 and MUST print `a deployment name must not hold '/' or a NUL character (got '<value>').` (the value as Python `repr()` shows it). A name such as `Alpha`, `alpha.` or `a\b` MUST stay valid.

#### Scenario: a path alias of another deployment
- **WHEN** `ARCHI_DIR` holds `archi-alpha` and `archi-alpha` with a no-break space, and `archi delete --name` runs with `alpha`, a no-break space and `/.`
- **THEN** the command exits 2 and its output holds the rule and the value
- **AND** `DeploymentManager.delete_deployment` is not called and no compose command runs

#### Scenario: the callback refuses each path character
- **WHEN** the callback gets `a/b`, `/alpha`, `alpha/`, `alpha/..`, `alpha` with a no-break space and `/.`, or `a\x00b`
- **THEN** it raises `click.BadParameter` with the rule and the value
- **AND** for `Alpha`, `alpha.`, `a.b` and `a\b` it returns the value unchanged
