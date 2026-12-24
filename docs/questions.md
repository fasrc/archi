# Open questions

The Ralph loop appends here when it hits a decision the specs don't cover, then
stops without committing code (see PROMPT.md "Stop conditions"). Answer a question
by resolving it in the relevant spec or a decision record, then remove it from this
list. An empty list below means nothing is currently blocked.

<!-- The loop appends entries below this line. -->

## Task 1.1 (fix-issue-903) — self-test has an unexpected extra failure after patch A

**Status: BLOCKED — observed `135 passed, 7 failed`; expected `136 passed, 6 failed`.**

After applying `patches/A-tests.diff` to `origin/dev` `2c1c9787`, the feature-matrix
self-test gave one extra unexpected failure:

```
not ok - qa_arm sweep SIGTERM pid-only (launcher=-15 clean: ARGS: -s feature_matrix: stack r0 arm fasrc-docs-r0b-icl: failed after long work (exit 0) ops@example.org
```

The 6 expected failures (all compose-project-name related) were present. The 7th is a
signal/timing test (`qa_arm sweep SIGTERM pid-only`) unrelated to the `-p` change.
The instructions say STOP if any check outside the 6 fails; the tree was restored.

**Action needed from a human operator:** confirm whether `qa_arm sweep SIGTERM pid-only`
is a known flaky test in this loop environment (signal handling / timing), and either:
(a) confirm it is safe to treat as a pre-existing flap and proceed with the patches, or
(b) identify what changed and fix it before re-running task 1.1.

**Wrap-up finding (host, 2026-12-24 03:50 ET).** Patch A does not touch this check (check
126, `test_feature_matrix_wrappers.sh:1632-1641`). The same patch A on `b795a697` in a
scratch worktree on the host gave `136 passed, 6 failed` (76 s), with only the 6 expected
`not ok` lines; check 126 passed. In the container the wrapper died of SIGTERM as
expected (`launcher=-15 clean`), but the page said `(exit 0)` and not `(exit 143)`. This is
a timing flake in the page body, not a result of the change. The same family of check
(`qa_arm SIGINT pid-only`, check 123) flaked in CI on 2026-12-20 (run 50602032336).

## Task 5.1 (fix-issue-463) — PR creation blocked by PAT scope

**Status: BLOCKED — fine-grained PAT cannot create PRs in `fasrc/archi`.**

The branch `fix/issue-463-local-mode-canonicalization` has been pushed to the fork at
`https://github.com/swinney/archi/tree/fix/issue-463-local-mode-canonicalization`.
The gate is green (4392 passed, 100% diff coverage on 39 lines, re-confirmed 2026-09-12).

`gh pr create --repo fasrc/archi --base dev` fails with HTTP 403:
"Resource not accessible by personal access token". The active PAT
(`github_pat_11AADEDXI0Sxfs6F2YCK5t_...`) is a fine-grained token scoped to
`swinney/archi` only — it cannot write to `fasrc/archi`. Cross-fork `gh pr create
--head swinney:fix/...` also fails with the same 403.

**Action needed from a human operator:** run these two commands with a PAT that has
`repo` write access to `fasrc/archi`, or open the PR via the GitHub web UI:

```
git push -u origin fix/issue-463-local-mode-canonicalization
gh pr create \
  --repo fasrc/archi \
  --base dev \
  --title "fix(#463): canonicalize and validate the local provider's mode at the config seams" \
  --body-file docs/pr-body-463.md
```

The complete PR body is in `docs/pr-body-463.md` (committed on this branch).

## Task 5.2 — "Run before/after benchmark; record recall/precision deltas"

**Status: BLOCKED — requires live infrastructure not available to the loop.**

The first unchecked task in `tasks.md` is section 5.2, which asks to *run* the
benchmark before and after the title-aware retrieval change and record the
recall/precision deltas. This cannot be executed in the Ralph loop sandbox:

- `src/bin/service_benchmark.py` reads `OPENAI_API_KEY`, `ANTHROPIC_API_KEY`, and
  `HUGGING_FACE_HUB_TOKEN` via `read_secret(...)` at import time, and constructs a
  Postgres connection through `PostgresServiceFactory.from_env(...)`. None of these
  secrets are present (`.env` is empty; no `.secrets.env`).
- A real before/after run needs an **ingested corpus** whose documents have the
  title-only / filename-only keywords described in
  `src/bin/benchmark_query_sets/title_aware_query_set.json`. The harness blocks on
  the data-manager ingestion-status endpoint (`wait_for_ingestion_completion`)
  before scoring.
- The environment has **no container runtime** (neither `docker` nor `podman` on
  PATH) and **no reachable Postgres/pgvector** (port 5432 closed), so a deployment
  cannot be brought up to ingest the corpus or serve retrieval.
- Producing recall/precision numbers without that stack would mean fabricating
  results, which the spec ("Retrieval quality is benchmarked") and the loop's
  "report outcomes faithfully" rule forbid.

**Decision needed from a human operator:** run the benchmark on a real deployment
and record the deltas, OR clarify how the loop should satisfy 5.2 offline (e.g.
a fixture-backed, deterministic mini-corpus + an offline benchmark path that does
not require secrets or a container runtime). The two "baseline vs. new behavior"
configs should be the `title_header.enabled` / `title_weight` / `filename_boost`
knobs toggled off vs. on (see `add-title-aware-retrieval` design.md, Migration
Plan step 4). Until resolved, tasks 5.2–5.4 (which depend on the recorded
results) and the test/validation work in section 6 remain queued behind this.
