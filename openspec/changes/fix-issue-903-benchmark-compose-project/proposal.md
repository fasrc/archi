## Why

Issue #903 is a deferred finding of the 2026-12-23 nightly review of PR #901 (#897), round 1, finding 2. PR #901 merged on 2026-12-23 (`2c1c9787`). Since then, each compose command of `DeploymentManager` passes `-p <normalize_project_name(archi-<name>)>`. Line numbers are on `origin/dev` `2c1c9787` unless a line says "patched".

- Six direct compose calls on archi deployments in the benchmark scripts pass no `-p`: `scripts/benchmarking/feature_matrix/run_arm.sh:55` (sweep re-run) and `:110` (arm re-run), `scripts/benchmarking/feature_matrix/reseed_arm.sh:78` (`config-seed`) and `:86` (`benchmark`), and `scripts/benchmarking/rebuild_benchmark.sh:88` (`build`) and `:91` (`up`).
- Without `-p`, compose takes the project name from `COMPOSE_PROJECT_NAME` first. The issue measured this with Docker Compose 5.6.1: `COMPOSE_PROJECT_NAME=archi-other` gives `name: archi-other`, and `-p archi-dev` gives `name: archi-dev` with the same variable set.
- Result: with `COMPOSE_PROJECT_NAME` exported, `archi` acts on `archi-<stack>` but these scripts act on the other project. The usual result is a loud failure (the fixed `container_name` values collide), after the script has already removed `benchmarking-<stack>` (`run_arm.sh:54`, `:109`; `reseed_arm.sh:85`).
- The issue says that neither script family validates the stack name. That is true for the arm form: the `--stack` option of `run_arm.sh` (`:69`) and of `reseed_arm.sh` (`:26`) takes any value. The sweep form of `run_arm.sh` calls `fm_require_stack_name` (`:30`, `lib.sh:587`), which allows only `[a-z0-9-]`. `rebuild_benchmark.sh` takes any `-n` value (`:31-33`).

## What Changes

- `scripts/benchmarking/feature_matrix/lib.sh` gets `fm_stack_project` next to `fm_stack_dir` (patched `:270-280`). It refuses a stack name with a character outside `[A-Za-z0-9_-]` (`fm_die`, exit 2) and prints `archi-<stack>` in lowercase (design D1, D4).
- `run_arm.sh` (both forms) and `reseed_arm.sh` set `PROJECT="$(fm_stack_project "$STACK")"` once, right after their options are read, and each of their four compose calls passes `-p "$PROJECT"` right after `-f <file>` (design D2).
- `scripts/benchmarking/rebuild_benchmark.sh` refuses a `-n` name outside `[A-Za-z0-9_-]` (exit 2) right after its options are read, and passes `-p archi-<name in lowercase>` in its two compose calls (design D3).
- Tests (design D5): `scripts/benchmarking/feature_matrix/test_feature_matrix_wrappers.sh` changes the expected call text of checks 7 and 51 (the issue's lines 428 and 777), runs the second sweep re-run of check 51 with `COMPOSE_PROJECT_NAME=archi-other`, and adds checks 132-135. A new file `tests/unit/test_rebuild_benchmark_compose_project.py` has 8 items.

Out of scope (design Non-Goals): `ARCHI_DIR` in `rebuild_benchmark.sh` (the issue keeps it out); the stricter sweep rule `fm_require_stack_name`; the `docker` commands that name a container and not a project (`inspect`, `rm -f`, `stop`, `logs`, `exec`); docs.

## Capabilities

### New Capabilities

None.

### Modified Capabilities

None in `openspec/specs/`. This change ADDs one requirement to the capability `cli-deployment-names`, which the unarchived changes `fix-issue-880-deployment-name-whitespace`, `fix-issue-887-compose-project-collision` and `fix-issue-897-explicit-compose-project` introduce. So the delta uses `ADDED`.

## Impact

- Code: `scripts/benchmarking/feature_matrix/lib.sh` (1 function), `run_arm.sh` (2 assignments, 2 calls), `reseed_arm.sh` (1 assignment, 2 calls), `scripts/benchmarking/rebuild_benchmark.sh` (1 name check, 1 assignment, 2 calls).
- Tests: `scripts/benchmarking/feature_matrix/test_feature_matrix_wrappers.sh` (2 changed checks, 4 new checks), `tests/unit/test_rebuild_benchmark_compose_project.py` (new).
- Coverage: the diff has no line under `src/`, so diff-cover scores nothing (`No lines with coverage information in this diff.`). The tests are named and run by path in each task, and the gate runs the feature-matrix self-test.
- Behavior: each compose call of the three scripts holds `-p archi-<name in lowercase>` right after `-f <file>`. An arm-form `--stack` name, or a `rebuild_benchmark.sh -n` name, with a character outside `[A-Za-z0-9_-]` is now refused before any `docker` or `archi` command (design "Risks / Trade-offs").
