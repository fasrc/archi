## Context

Issue #903 is the source. It gives the approach (`-p` with the project name that archi uses, in each direct compose call of the benchmark scripts), the tests and the acceptance criteria. PR #901 is merged (`2c1c9787`), so the "if PR #901 is still open" constraint does not apply: the branch base is `origin/dev`. Line numbers are on `origin/dev` `2c1c9787` unless a line says "patched".

Loop 1 found two points that the issue body does not state. This design takes both:

1. The refusal must come early. The issue's plan step 3 puts `-p "$(fm_stack_project "$STACK")"` in each compose call. But each wrapper runs `docker` before its compose call: `run_arm.sh` runs `docker inspect` (`fm_require_stack_up`, `:106`) and `docker rm -f` (`:109`), and `reseed_arm.sh` runs `docker inspect` (`:39-40`). So a check in the compose call cannot meet the acceptance criterion "refused before any `docker` call" (design D2).
2. A failed `$(...)` in the arguments of a command does not stop a `set -e` script. Measured with bash 5.3.20: `set -euo pipefail; f(){ exit 2; }; printf "[%s]\n" x "$(f)" y` prints `[x]`, `[]` and `[y]`, and the script goes on. `P="$(f)"` stops the script with exit 2. So the inline form of step 3 can give compose an empty `-p` (design D2).

## Goals / Non-Goals

**Goals:**
- Each direct compose call of `run_arm.sh`, `reseed_arm.sh` and `rebuild_benchmark.sh` holds `-p archi-<name in lowercase>` right after `-f <file>`.
- `COMPOSE_PROJECT_NAME` cannot change the project of these calls.
- A name with a character outside `[A-Za-z0-9_-]` is refused before any `docker` or `archi` command.
- The project of each stack that archi made (with no override) does not change.

**Non-Goals:**
- `ARCHI_DIR` in `rebuild_benchmark.sh`. It uses `${HOME}/.archi` (`:54`); the issue keeps that out.
- The sweep rule `fm_require_stack_name` (`lib.sh:587`, `[a-z0-9-]` only). It stays as it is and runs before `fm_stack_project`, which accepts each name that it accepts.
- The `docker` commands that name a container, not a compose project: `inspect`, `rm -f`, `stop`, `logs` and `exec`.
- `qa_arm.sh`, `archive_run.sh`, `lock_campaign.sh` and `qa_prepare.sh`. They run no compose command. Outside the test file, `git grep -nE '\bcompose\b' -- 'scripts/*.sh'` finds the six calls, three comments of `rebuild_benchmark.sh` and three lines that only name the compose file (`run_arm.sh:103`, `rebuild_benchmark.sh:55`, `:59`); no Python file under `scripts/` runs compose. `deploy/scripts/redeploy.sh:36` already passes `-p` (#901).
- Docs. No page describes the project of these calls. `docs/docs/cli_reference.md` describes the project of an archi command (#897), and these scripts now use the same name.

## Decisions

### D1. One function gives the project of a feature-matrix stack

`fm_stack_project` (patched `lib.sh:277-280`) is next to `fm_stack_dir`:

```bash
fm_stack_project() { # $1 = stack name -> archi-<stack name in lowercase>
  [[ "${1:-}" =~ ^[A-Za-z0-9_-]+$ ]] || fm_die "bad stack name '${1:-}' (letters, digits, '_' and '-' only)"
  printf 'archi-%s\n' "$1" | tr '[:upper:]' '[:lower:]'
}
```

This is the rule that the issue recommends, and the rule of `deploy/scripts/lib.sh:103-108` (`DEPLOYMENT`) and `deploy/scripts/redeploy.sh:34`. Its comment (patched `lib.sh:270-276`) says to call it only in an assignment (D2).

### D2. Each wrapper calls it once, in an assignment, right after its options

- `run_arm.sh`, sweep form: `PROJECT="$(fm_stack_project "$STACK")"` right after `fm_require_stack_name` (patched `:31`). The sweep re-run call (patched `:56`) passes `-p "$PROJECT"`.
- `run_arm.sh`, arm form: the same assignment right after the option loop (patched `:76`), before `mkdir -p "$FM_OUT"`. So it also runs for the deploy form, before `docker inspect` (`:86`) and `archi evaluate` (`:88`): the stack name becomes the deployment name, and a name that the re-run refuses must not be deployed by the same wrapper. The arm re-run call (patched `:112`) passes `-p "$PROJECT"`.
- `reseed_arm.sh`: the same assignment right after the option loop (patched `:32`). Both calls (patched `:79`, `:87`) pass `-p "$PROJECT"`.

In an assignment, `set -e` stops the wrapper when `fm_stack_project` refuses (Context point 2). `fm_die` runs in the subshell of `$(...)`, so it prints the message and the subshell exits 2. Then the assignment fails and the wrapper exits 2. Check 135 proves this contract, and guard mutants M4 and M5 (the inline form, and a late assignment) fail check 134.

### D3. rebuild_benchmark.sh has its own check

`rebuild_benchmark.sh` does not source `lib.sh`; it is not a feature-matrix wrapper. Right after its option loop (patched `:54-65`), before `DEPLOY_DIR`, it refuses an empty name or a name with a character outside `[A-Za-z0-9_-]` (`case "$NAME" in ''|*[!A-Za-z0-9_-]*)`, the pattern of `deploy/scripts/lib.sh:103-104`), with `ERROR: '<name>' is not a valid deployment name (allowed: letters, digits, - and _)` and exit 2 (its usage-error status, `:49`). Then `PROJECT="archi-$(printf '%s' "$NAME" | tr '[:upper:]' '[:lower:]')"` (patched `:65`), the line of `redeploy.sh:34`. Both calls (patched `:101`, `:104`) pass `-p "$PROJECT"`. The script has 4-space indentation; the new lines use it.

### D4. The value equals the name that compose derives today

For a name of only `[A-Za-z0-9_-]`, `normalize_project_name("archi-<name>")` (`src/cli/utils/deployment_name.py:80`) is the lowercase of `archi-<name>`: no character is removed, and the name starts with `archi`. Measured: `fm-00` gives `archi-fm-00`, `r0` gives `archi-r0`, `Fm-Mix` gives `archi-fm-mix`, `Fm-Mix_01` gives `archi-fm-mix_01`, `Claw` gives `archi-claw`, `a_B-9` gives `archi-a_b-9` and `bench-dryrun` gives `archi-bench-dryrun`. This is the `-p` value of archi itself since #901, and the name that compose derives from the directory with no override.

On 2026-12-24 Loop 1 read the deployments under `~/.archi` on the dev host: `archi-claw`, `archi-dev`, `archi-main-gpu-agent`, `archi-ragas-205`, `archi-ragas-test` (and `bench-205`, which is not an archi deployment). Each name obeys the rule. None has a `COMPOSE_PROJECT_NAME` line in its `.env`, none has a top-level `name:` key in its `compose.yaml`, and the Loop-1 shell has no `COMPOSE_PROJECT_NAME`. So no stack on this host changes its project.

### D5. Tests

The feature-matrix self-test stubs `docker` (it records `$*` in `$T/docker.calls`) and `archi`. Changed checks:

| Check | Change | What it proves |
|---|---|---|
| 7 (origin `:427-428`) | `grep -qx "compose -f $S/compose.yaml -p archi-fm-00 up --no-deps -d benchmark"` | the arm re-run passes `-p archi-fm-00` (issue line 428) |
| 51 (origin `:776-777`) | the second run gets `env COMPOSE_PROJECT_NAME=archi-other`; `grep -qx "compose -f $R0/compose.yaml -p archi-r0 up --no-deps -d benchmark"` and no `archi-other` | the sweep re-run passes `-p archi-r0`, also with the variable set (issue line 777) |

New checks 132-135 are at the end of the file (patched `:1744-1788`), before the summary line. They use their own stack `Fm-Mix` (mixed case): the baseline rendered config that check 9 saved (`$T/rendered.before`), the stamp of the active lock, a corpus pin equal to the live fingerprint, and state files for its containers. So no earlier check's state changes, and no earlier check's state is used.

| Check | What it proves |
|---|---|
| 132 | `run_arm.sh 00 --rerun --stack Fm-Mix`, with `COMPOSE_PROJECT_NAME=archi-other` exported: exit 0, exactly 1 compose call, `compose -f <ARCHI_DIR>/archi-Fm-Mix/compose.yaml -p archi-fm-mix up --no-deps -d benchmark`, no `archi-other` |
| 133 | `reseed_arm.sh 01 <01-rerank-off.yaml> --stack Fm-Mix`, with the variable exported: exit 0, exactly 2 compose calls, `... -p archi-fm-mix up --force-recreate config-seed` and `... -p archi-fm-mix up --no-deps -d benchmark`, no `archi-other` |
| 134 | `run_arm.sh 00 <00-baseline.yaml> --stack fm.01` (deploy form), `run_arm.sh 00 --rerun --stack fm/01` and `reseed_arm.sh 01 <01-rerank-off.yaml> --stack 'Fm Mix'`: each exits 2 with `bad stack name '<name>'`, and `docker.calls` and `archi.calls` stay empty |
| 135 | `fm_stack_project Fm-Mix_01` prints `archi-fm-mix_01`; `P="$(fm_stack_project fm.01)"` in a script that sources `lib.sh` stops it with exit 2, prints nothing on stdout, and says `bad stack name 'fm.01'` |

`tests/unit/test_rebuild_benchmark_compose_project.py` (8 items) uses the pattern of `tests/unit/test_redeploy_compose_project.py`: it runs the real script with `--skip-sync --no-follow`, a temporary `HOME` that holds `.archi/archi-<name>/compose.yaml`, and a stub `docker` on `PATH` that records its arguments.

| Test | Items | What it proves |
|---|---|---|
| `test_both_compose_calls_name_the_project_of_archi` | 3 | no `-n` (`archi-bench-dryrun`), `-n Claw` (`archi-claw`), `-n a_B-9` (`archi-a_b-9`): the docker calls are exactly `stop benchmarking-<name>`, `compose -f <file> -p <project> build --no-cache benchmark`, `compose -f <file> -p <project> up -d benchmark` |
| `test_compose_project_name_in_the_shell_changes_nothing` | 1 | with `COMPOSE_PROJECT_NAME=archi-other`, both compose calls hold ` -p archi-dev ` and no call holds `archi-other` |
| `test_a_name_outside_the_rule_is_refused_before_any_docker_call` | 4 | `a.b`, `a b`, `a/b`, `Ä` (its directory exists): exit 2, `is not a valid deployment name` on stderr, no docker call |

## Test oracle

| Issue acceptance criterion | Proof |
|---|---|
| `git grep -nE '(docker\|FM_DOCKER"?) compose -f' -- 'scripts/*.sh'` lists no call without `-p` (test files excepted) | patched: exactly 6 lines (`reseed_arm.sh:79`, `:87`; `run_arm.sh:56`, `:112`; `rebuild_benchmark.sh:101`, `:104`), each with `-p "$PROJECT"`; no test file line matches (task 1.1 step 3) |
| The feature-matrix suite passes and holds a case with `COMPOSE_PROJECT_NAME=archi-other` exported where each recorded compose call holds `-p archi-<stack>` and not `archi-other` | checks 132, 133 and 51 (all 4 feature-matrix calls); green `142 passed, 0 failed` |
| A stack name with a character outside `[A-Za-z0-9_-]` is refused before any `docker` call | check 134 (3 wrapper runs) and the 4 refusal items of the new pytest file |
| The new `rebuild_benchmark.sh` test fails before the change and passes after it | red `8 failed` (each an `AssertionError`), green `8 passed` (task 1.1) |
| The gate exits 0 | the hook commit of task 1.1 (Loop 1 measured `GATE_EXIT=0` on the patched stage, see `tasks.md` "Measured") |

## Guard mutants

Run on the patched stage (A then B). Each mutant fails at least one test. M1-M10 ran against the feature-matrix self-test (142 checks), M11-M15 against `tests/unit/test_rebuild_benchmark_compose_project.py` (8 items):

| Mutant | Result | Failed |
|---|---|---|
| M1 `fm_stack_project` without the lowercase | 139 passed, 3 failed | 132, 133, 135 |
| M2 `fm_stack_project` without the name check | 140 passed, 2 failed | 134, 135 |
| M3 the rule also allows `.` | 140 passed, 2 failed | 134, 135 |
| M4 `run_arm.sh` arm form: no early assignment; the re-run call has `-p "$(fm_stack_project "$STACK")"` (the issue's literal step 3) | 141 passed, 1 failed | 134 |
| M5 `reseed_arm.sh`: the assignment moves to just before the first compose call | 141 passed, 1 failed | 134 |
| M6 the sweep re-run call without `-p` | 141 passed, 1 failed | 51 |
| M7 the `config-seed` call without `-p` | 141 passed, 1 failed | 133 |
| M8 the re-seed `benchmark` call without `-p` | 141 passed, 1 failed | 133 |
| M9 the arm re-run call with `-p "archi-$STACK"` (no lowercase) | 141 passed, 1 failed | 132 |
| M10 the arm re-run call with `-p "${COMPOSE_PROJECT_NAME:-$PROJECT}"` | 141 passed, 1 failed | 132 |
| M11 `rebuild_benchmark.sh`: the refusal does not exit | 4 failed, 4 passed | the 4 refusal items |
| M12 `rebuild_benchmark.sh`: no lowercase | 2 failed, 6 passed | `Claw`, `a_B-9` |
| M13 the `build` call without `-p` | 4 failed, 4 passed | the 3 call-list items and the environment item |
| M14 the `up` call with `-p` after the subcommand | 3 failed, 5 passed | the 3 call-list items |
| M15 the `up` call with `-p "${COMPOSE_PROJECT_NAME:-$PROJECT}"` | 1 failed, 7 passed | the environment item |

## Risks / Trade-offs

- **A name that the wrappers accepted before is now refused.** An arm-form `--stack` or a `rebuild_benchmark.sh -n` with a character outside `[A-Za-z0-9_-]` (for example `fm.01`) stops with exit 2. archi itself accepts such a name (`validate_deployment_name`, `deployment_name.py:49`, refuses only an empty name, whitespace at the ends, `/` and NUL), so `archi evaluate --name fm.01` still works, but these scripts do not drive that stack. For such a name, the directory `archi-fm.01` and the project `archi-fm01` differ, so a `-p` from a plain lowercase would be wrong. No stack on the dev host has such a name (D4).
- **A stack made under an override changes its project.** If an operator exported `COMPOSE_PROJECT_NAME` when archi made a stack (before #901), its containers are in the override's project. After #901, archi already acts on `archi-<stack>`; after this change the scripts do the same. That is the fix that the issue asks for.
- **Measured precedence, not measured runs.** The tests check the arguments that the stub `docker` gets. The precedence of `-p` over `COMPOSE_PROJECT_NAME` was measured with `docker compose config` (Docker Compose 5.6.1, issue body). No test in this change runs compose.
- **No coverage measurement.** The diff has no line under `src/`, so diff-cover scores nothing. The tests are named, the guard mutants above show that they catch each removed piece, and the gate runs the self-test.

## Measurement

**Task 1.1, step 1 — self-test after patch A (2026-12-24, `origin/dev` `2c1c9787`)**

Command:
```
bash scripts/benchmarking/feature_matrix/test_feature_matrix_wrappers.sh > /tmp/fm903.log 2>&1; echo "rc=$?"
```

Expected: `136 passed, 6 failed`, `rc=1`, with these 6 `not ok` lines:
- `rerun recreates only the benchmark service`
- `sweep rerun`
- `run_arm --rerun compose project`
- `reseed_arm compose project`
- `bad stack name`
- `fm_stack_project`

Observed: `135 passed, 7 failed`, `rc=1`, with an additional unexpected failure:
```
not ok - qa_arm sweep SIGTERM pid-only (launcher=-15 clean: ARGS: -s feature_matrix: stack r0 arm fasrc-docs-r0b-icl: failed after long work (exit 0) ops@example.org
```

The 6 expected failures were all present. The 7th (`qa_arm sweep SIGTERM pid-only`) is not related to the `-p` compose project change and is likely a timing/signal-handling flap in the loop environment. The tree was restored (`git checkout -- scripts/`; `rm tests/unit/test_rebuild_benchmark_compose_project.py`) before stopping.
