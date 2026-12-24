## ADDED Requirements

### Requirement: Each direct compose call of a benchmark script SHALL name the compose project of archi with -p before the subcommand
For the stack or deployment name `<n>`, each compose call that `scripts/benchmarking/feature_matrix/run_arm.sh` (the arm re-run and the sweep re-run), `scripts/benchmarking/feature_matrix/reseed_arm.sh` (`config-seed` and `benchmark`) and `scripts/benchmarking/rebuild_benchmark.sh` (`build` and `up`) runs MUST start with `<tool> compose -f <dir>/compose.yaml -p archi-<n in lowercase>`, followed by the subcommand. The value MUST NOT come from `COMPOSE_PROJECT_NAME`. A name that holds a character outside `[A-Za-z0-9_-]` MUST be refused with exit 2 before the script runs any `docker` or `archi` command.

#### Scenario: an arm re-run names the project of a mixed-case stack
- **WHEN** the stack `Fm-Mix` is deployed, stamped with the active lock and pinned, `COMPOSE_PROJECT_NAME=archi-other` is exported, and `run_arm.sh 00 --rerun --stack Fm-Mix` runs
- **THEN** its one compose call is `compose -f <ARCHI_DIR>/archi-Fm-Mix/compose.yaml -p archi-fm-mix up --no-deps -d benchmark`
- **AND** no docker call holds `archi-other`

#### Scenario: a re-seed names the project in both compose calls
- **WHEN** `COMPOSE_PROJECT_NAME=archi-other` is exported and `reseed_arm.sh 01 <arm.yaml> --stack Fm-Mix` runs
- **THEN** its two compose calls are `compose -f <ARCHI_DIR>/archi-Fm-Mix/compose.yaml -p archi-fm-mix up --force-recreate config-seed` and `compose -f <ARCHI_DIR>/archi-Fm-Mix/compose.yaml -p archi-fm-mix up --no-deps -d benchmark`
- **AND** no docker call holds `archi-other`

#### Scenario: a sweep re-run names the project of its stack
- **WHEN** `COMPOSE_PROJECT_NAME=archi-other` is exported and `run_arm.sh --sweep <dir> --stack r0 --rerun` runs
- **THEN** its compose call is `compose -f <ARCHI_DIR>/archi-r0/compose.yaml -p archi-r0 up --no-deps -d benchmark`
- **AND** no docker call holds `archi-other`

#### Scenario: a stack name outside the rule is refused before any docker or archi call
- **WHEN** `run_arm.sh 00 <arm.yaml> --stack fm.01`, `run_arm.sh 00 --rerun --stack fm/01` or `reseed_arm.sh 01 <arm.yaml> --stack 'Fm Mix'` runs
- **THEN** each exits 2 and prints `bad stack name '<name>'` on stderr
- **AND** no docker command and no archi command runs

#### Scenario: rebuild_benchmark.sh names the project of the deployment
- **WHEN** `~/.archi/archi-Claw/compose.yaml` exists and `rebuild_benchmark.sh --skip-sync --no-follow -n Claw` runs
- **THEN** the docker calls are `stop benchmarking-Claw`, `compose -f <file> -p archi-claw build --no-cache benchmark` and `compose -f <file> -p archi-claw up -d benchmark`, in that order
- **AND** with `COMPOSE_PROJECT_NAME=archi-other` and `-n dev`, both compose calls hold `-p archi-dev` and no call holds `archi-other`

#### Scenario: rebuild_benchmark.sh refuses a name outside the rule
- **WHEN** the `-n` value is `a.b`, `a b`, `a/b` or `Ä`, and its deployment directory with a `compose.yaml` exists
- **THEN** the script exits 2 and prints `is not a valid deployment name` on stderr
- **AND** no docker command runs
