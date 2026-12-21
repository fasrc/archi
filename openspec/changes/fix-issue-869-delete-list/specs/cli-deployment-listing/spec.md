## ADDED Requirements

### Requirement: archi delete SHALL list the deployments without a DeploymentManager list method
`archi delete --list` MUST exit 0. At every `--verbosity`, it MUST print to stdout (not through the logger) `Available deployments:` and then one line `  - <name>` for each deployment, sorted by name, or `No deployments found` when there is no deployment. A deployment is a directory under the `ARCHI_DIR` directory whose name starts with `archi-`. A missing `ARCHI_DIR` directory holds no deployments. The command MUST NOT call a `list_deployments` method of `DeploymentManager`.

`archi delete` with no `--name` MUST exit non-zero with the message `Please provide a deployment name using --name.`. When there are deployments, the message MUST name them, sorted and joined with `, `, after `Available deployments: `. When there is none, it MUST say `No deployments found. Use 'archi create' to create one.`.

#### Scenario: three deployments
- **WHEN** `ARCHI_DIR` holds the directories `archi-gamma`, `archi-alpha` and `archi-beta`, a file `archi-notadir` and a directory `other`, and `archi delete --list` runs
- **THEN** the command exits 0
- **AND** the lines after `Available deployments:` are `  - alpha`, `  - beta` and `  - gamma`, in that order
- **AND** the output holds no `AttributeError` and no traceback

#### Scenario: no deployment
- **WHEN** the `ARCHI_DIR` directory is empty or does not exist, and `archi delete --list` runs
- **THEN** the command exits 0 and prints `No deployments found`

#### Scenario: the list goes to stdout at any verbosity
- **WHEN** `ARCHI_DIR` holds `archi-beta` and `archi-alpha`, and `archi delete --list --verbosity 2` runs
- **THEN** the command exits 0 and its stdout is exactly `Available deployments:`, `  - alpha` and `  - beta`, one on each line
- **AND** with no deployment, its stdout is exactly `No deployments found`

#### Scenario: no name, two deployments
- **WHEN** `ARCHI_DIR` holds `archi-beta` and `archi-alpha`, and `archi delete` runs with no `--name`
- **THEN** the command exits non-zero
- **AND** the output holds `Error: Please provide a deployment name using --name.` and `Available deployments: alpha, beta`
- **AND** the output holds no `AttributeError`

#### Scenario: no name, no deployment
- **WHEN** the `ARCHI_DIR` directory does not exist, and `archi delete` runs with no `--name`
- **THEN** the command exits non-zero, and the output holds `No deployments found. Use 'archi create' to create one.`

### Requirement: Each name that archi delete lists SHALL be a name that archi delete --name finds
`archi delete --list` and the missing-name message MUST read the `ARCHI_DIR` directory from the environment when they run, as `DeploymentManager.delete_deployment` does. Each name MUST be the directory name with only its leading `archi-` removed. The one exception is a name that is empty or that starts or ends with whitespace (issue #880): the list shows it with `repr()`, and `archi delete --name` refuses it.

#### Scenario: the environment and the module constant differ
- **WHEN** the `ARCHI_DIR` environment variable names a directory that holds `archi-fromenv`, the module constant `cli_main.ARCHI_DIR` names a directory that holds `archi-fromconstant`, and `archi delete --list` runs
- **THEN** the output holds `  - fromenv` and does not hold `fromconstant`

#### Scenario: a name that holds archi-
- **WHEN** `ARCHI_DIR` holds the directory `archi-archi-dev`, and `archi delete --list` runs
- **THEN** the only listed name is `archi-dev`
- **AND** `archi delete --name archi-dev` then removes the directory `archi-archi-dev`

### Requirement: archi list-deployments SHALL keep its output
`archi list-deployments` MUST print the same output as before this change: `No deployments found` when the `ARCHI_DIR` directory is missing or holds no `archi-*` directory; else `Existing deployments:` and then one line for each `archi-*` directory, in the order of the directory scan, with the name rule `replace("archi-", "")` and the suffix ` (incomplete)` for a directory with no `compose.yaml`.

#### Scenario: no deployment
- **WHEN** the `ARCHI_DIR` directory is empty or does not exist, and `archi list-deployments` runs
- **THEN** the output is exactly `No deployments found` and a newline

#### Scenario: a complete and an incomplete deployment
- **WHEN** `ARCHI_DIR` holds `archi-alpha` with a `compose.yaml`, `archi-beta` with no `compose.yaml`, a file `archi-notadir` and a directory `other`, and `archi list-deployments` runs
- **THEN** the first line is `Existing deployments:`
- **AND** the other lines, in any order, are `  alpha` and `  beta (incomplete)`
