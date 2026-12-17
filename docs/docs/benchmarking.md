# Benchmarking

Archi provides benchmarking functionality via the `archi evaluate` CLI command to measure retrieval and response quality.

Archi also offers a separate `archi qa` command and browser console for
atom-based correctness evaluation of complete agent answers: repeated
attempts, optional manual gold-atom review, live Dataset V2 checks, and
persisted per-attempt tool evidence. The two workflows measure different
things and do not replace each other. See the [Evaluation Guide](evaluation.md)
for that workflow.

## Evaluation Modes

Two modes are supported (can be used together):

### SOURCES Mode

Checks if retrieved documents contain the correct sources by comparing metadata fields.

- Default match field: `file_name` (configurable per-query)
- Override with `sources_match_field` in the queries file

### RAGAS Mode

Uses the [Ragas](https://docs.ragas.io/en/stable/concepts/metrics/) evaluator. Four
metrics are on by default and a fifth is opt-in:

- **Answer relevancy**: How relevant the answer is to the question
- **Faithfulness**: Whether the answer is grounded in the retrieved context
- **Context precision**: How relevant the retrieved documents are
- **Context recall**: Whether retrieval found everything the reference answer needed
- **Answer correctness** (opt-in): Whether the answer is *correct* against the
  reference answer, as one blended score. The other four above grade relevance
  and grounding, so none of them can tell a right answer from a wrong one. Enable
  it by adding
  `answer_correctness` to
  `services.benchmarking.mode_settings.ragas_settings.enabled_metrics`.
- **Generation-side metrics** (opt-in, same list): `factual_correctness_recall`
  (did the answer leave facts out?), `factual_correctness_precision` (did it add
  unsupported claims?), `noise_sensitivity` (share of wrong claims; **lower is
  better**), `answer_accuracy` and `response_groundedness` (two-rating averaged
  variants of correctness and faithfulness). See
  [Interpreting benchmark results §2.1](interpreting_benchmark_results.md).

---

## Preparing the Queries File

Provide questions, ground-truth answers, and correct sources in ragas 0.3.5's
modern JSON schema (`user_input`/`reference`). Banks authored in the legacy
`question`/`answer` schema are still accepted — the harness normalizes them on
read (`question`→`user_input`, `answer`→`reference`, `contexts`→`retrieved_contexts`).

```json
[
  {
    "user_input": "Does Jorian Benke work with the PPC?",
    "sources": [
      "https://ppc.mit.edu/blog/2025/07/14/welcome-our-first-ever-in-house-masters-student/",
      "CMSPROD-42"
    ],
    "reference": "Yes, Jorian works with the PPC and her topic is Lorentz invariance.",
    "source_match_field": ["url", "ticket_id"]
  }
]
```

| Field | Required | Description |
|-------|----------|-------------|
| `user_input` | Yes | The question to ask (ragas `user_input`) |
| `sources` | SOURCES mode | List of source identifiers (URLs, ticket IDs, etc.) |
| `reference` | No¹ | Ground-truth answer (ragas `reference`, used for RAGAS evaluation) |
| `source_match_field` | No | Metadata fields to match sources against (defaults to config value) |
| `difficulty` | No | Optional bank label; copied verbatim into `single_question_results` when present, so `compare_runs.py` can slice by it. |

¹ Only `user_input` is required at load (plus `sources` for SOURCES mode). An
empty `reference` is a valid draft row: it is skipped by every metric that needs
the ground truth (`context_precision`, `context_recall`, `answer_correctness`,
`factual_correctness_recall`, `factual_correctness_precision`,
`noise_sensitivity` and `answer_accuracy`) but still scored by
`answer_relevancy`, `faithfulness` and `response_groundedness`.

See `examples/benchmarking/queries.json` for a complete example.

---

## Configuration

```yaml
services:
  benchmarking:
    agent_class: CMSCompOpsAgent
    agent_md_file: examples/agents/cms-comp-ops.md
    provider: local
    model: qwen3:32b
    ollama_url: http://host.containers.internal:7870
    queries_path: examples/benchmarking/queries.json
    out_dir: bench_out
    modes:
      - "RAGAS"
      - "SOURCES"
    mode_settings:
      sources:
        default_match_field: ["file_name"]
      ragas_settings:
        embedding_model: OpenAI
```

| Key | Default | Description |
|-----|---------|-------------|
| `agent_class` | — | Pipeline/agent class to run for benchmark questions |
| `agent_md_file` | — | Path to a single agent markdown file |
| `provider` | — | Provider used for benchmark question answering |
| `model` | — | Model used for benchmark question answering |
| `ollama_url` | — | SUT base URL when `provider: local` (e.g. an Ollama server, or an OpenAI-compatible `/v1` endpoint such as a vLLM) |
| `provider_mode` | _auto_ | Local SUT client mode: `openai_compat` (ChatOpenAI) or `ollama` (ChatOllama). Auto-detected from `ollama_url` — a `/v1` endpoint → `openai_compat`, otherwise `ollama`. Set explicitly to override |
| `queries_path` | — | Path to the queries JSON file (ragas modern dialect `user_input`/`reference`; legacy `question`/`answer` banks are normalized on read) |
| `out_dir` | — | Output directory for results (must exist) |
| `modes` | — | List of evaluation modes (`RAGAS`, `SOURCES`) |
| `mode_settings.ragas_settings.timeout` | `180` | Max seconds per QA pair for RAGAS evaluation. Must be a positive number; fractions are allowed. An invalid value (`0`, `-1`, `"many"`, NaN, infinity, an oversized integer) falls back to `180` with a warning. An integral float such as `600.0` is recorded as `600` |
| `mode_settings.ragas_settings.max_workers` | `16` | Concurrent RAGAS judge calls. Lower it when the judge throttles: ragas wraps each row in one `timeout` budget with its retries inside, so throttling spends the budget and loses the score. Must be a positive integer; anything else falls back to the default with a warning |
| `mode_settings.ragas_settings.batch_size` | Ragas default | Number of QA pairs to evaluate at once |

`archi evaluate` now requires benchmark runtime fields under `services.benchmarking`.
`services.chat_app` fields are not used for benchmark runtime configuration.

### RAGAS Settings

| Key | Description |
|-----|-------------|
| `embedding_model` | `OpenAI` or `HuggingFace` |

### Deferred judge (`judge_mode`)

A run can skip the RAGAS judge and write each arm's judge input to disk, so that a later job scores it offline (judge offload, #729). Three optional keys in `mode_settings.ragas_settings` control this. A config that sets none of them renders and runs as before.

| Key | Default | Description |
|-----|---------|-------------|
| `judge_mode` | `inline` | `inline` scores each arm with the judge during the run. `deferred` writes a judge bundle for each arm and makes no judge call. `inline+bundle` writes the bundle and then scores inline (see below). Any other value, including `false`, `both` and `Deferred`, stops the run before the first question |
| `judge_bundle_dir` | `judge_bundles` | Folder for the bundles, relative to `out_dir`. It must be a relative path with no `..` part, so that the bundles stay in the output folder that the container mounts |
| `evaluator_model_revision` | — | Revision of the judge model (`evaluator_model`) that a deferred bundle asks for. Required when `judge_mode` is `deferred` |

```yaml
      ragas_settings:
        judge_mode: deferred
        judge_bundle_dir: judge_bundles  # the default
        evaluator_model: <judge model id>
        evaluator_model_revision: <judge model revision>
```

The run checks these keys once, before the ingest wait and before the first question. It stops, and the error names the configs, when:

- the configs of one sweep do not all have the same `judge_mode` (an absent key counts as `inline`);
- a deferred config has an empty `evaluator_model` or `evaluator_model_revision`;
- the configs of a deferred sweep do not resolve to the same `judge_bundle_dir`;
- a deferred run cannot compute its code digest or its package digest (`pip freeze`). Without them, no scorer can match the bundles.

`judge_mode: inline+bundle` keeps the inline judge and the bundle together: the run writes the arm's bundle before it builds the judge or the embeddings (so a judge outage still leaves a scorable bundle), then scores the arm inline exactly as `inline` does. The arm record keeps its RAGAS aggregates and gains `judge_bundle` (the folder name and the SHA-256 of `rows.jsonl`); it has no `judge_status` key, so it reads as inline everywhere, gate G11 accepts it, and no `RESULT_COMPLETE` marker is written. The start rules are those of `deferred` except that `evaluator_model_revision` is not required (the inline judge is a hosted model). The manifest records `judge_mode`, and `publish.py` copies only `deferred` bundles to the queue, so an `inline+bundle` bundle never waits there for a judge job. Use it when the same answers must be scored both by the inline judge and offline, for example to compare candidate judges ([#737](https://github.com/fasrc/archi/issues/737)) or to run the Lynx metric beside the RAGAS scores.

A deferred arm writes `<out_dir>/<judge_bundle_dir>/<result basename>-arm<N>/` (`N` starts at 0) with `rows.jsonl`, `manifest.json` and an empty `BUNDLE_COMPLETE`. An arm with no scorable answer still writes a bundle, with no rows. In the result JSON, the arm has `judge_status: pending`, `judge_bundle` (the folder name and the SHA-256 of `rows.jsonl`), and no RAGAS aggregates, so the leaderboard shows its metrics as missing. After the result JSON is written, the run creates `<result basename>.RESULT_COMPLETE` in `out_dir`. `python scripts/benchmarking/judge/publish.py --out-dir <out_dir> --queue <queue>` copies complete bundles and complete pending results to the queue folder. A Slurm GPU job scores the bundles, and a merge writes `<result basename>.judged.json`: see [Offloaded RAGAS judge on Slurm](#offloaded-ragas-judge-on-slurm). Until the judged file exists, the result has no RAGAS scores, and `compare_runs.py` and the campaign archiver refuse it (gate G11).

---

## Running

Evaluate one or more configurations:

```bash
# Single config file
archi evaluate -n benchmark -c config.yaml -e .secrets.env

# Directory of configs (for comparing hyperparameters)
archi evaluate -n benchmark -cd configs/ -e .secrets.env

# With GPU support
archi evaluate -n benchmark -c config.yaml -e .secrets.env --gpu-ids all
```

Make sure the `out_dir` exists before running.

With `-cd`, the configs in the directory are the arms of one deployment. That
deployment seeds Postgres once, and the agent reads every setting outside
`services.benchmarking` from that seed. So the arms must agree everywhere except
`services.benchmarking`, `name`, and the `agents_dir`/`skills_dir` paths that the
deploy rewrites. `archi evaluate` compares the arm files before it touches an
existing runtime, and refuses the run with the differing paths if they disagree.
A missing key and an empty value count as different. To A/B a setting outside
`services.benchmarking` (for example `services.chat_app.force_initial_retrieval`
or a chunking setting), run one deployment per value, as in
[Hierarchical-rerank A/B](#hierarchical-rerank-ab).

### Environment variables

| Variable | Default | Description |
|----------|---------|-------------|
| `BENCH_INGEST_WAIT_TIMEOUT` | `7200` | **Stall** budget: seconds allowed since the ingest last reported progress. It restarts on every poll reporting work in progress (`state=running` at any step past `initializing`), so an ingest that is working is never cut off for taking a long time — only one that goes silent, or never starts, is. When the status payload carries a `progress` counter, a `running` poll restarts the budget only if `progress.done` advanced. The counter advances once per batch of 25 files, so if one batch takes longer than this budget, raise it. |
| `BENCH_INGEST_MAX_WAIT` | `21600` | Absolute ceiling on the whole wait, in seconds — the backstop for an ingest that reports `running` forever without finishing. `0` disables it and logs a warning; prefer a large finite value for unattended runs. |
| `BENCH_INGEST_POLL_INTERVAL` | `5` | Seconds between ingestion-status polls. |

The two budgets answer three different failures, which is why neither one is a
plain "give up after N seconds":

- **The endpoint went away.** No status URL answers any more.
  `BENCH_INGEST_WAIT_TIMEOUT` ends the run after that much silence. Errors are
  kept per candidate URL, so the message names the URL that *had* been serving
  status and quotes **that URL's own** failure — never one from a candidate the
  harness merely fell through on its way there, and never the last fallback's
  unrelated DNS error. If nothing ever answered, each candidate is listed with
  its own error instead, since then they are all separate facts.
- **The ingest never started.** The endpoint answers, but with `state=pending`,
  with a state the harness does not recognize, or with `state=running
  step=initializing` past the moment the ingest is due to start. None of those
  is progress, so none restarts the stall budget, and `BENCH_INGEST_WAIT_TIMEOUT`
  ends the wait on the same schedule as a dead endpoint — naming the state and
  step in the error. An ingest queued behind a scheduled source refresh or an
  upload does not show `initializing`: the endpoint keeps reporting the running
  refresh (`step=scheduled:<source>` or `step=upload`) until the ingest takes
  the lock.
- **The ingest is alive but stuck.** Polls keep reporting `running` and the
  state never reaches `completed`. `BENCH_INGEST_MAX_WAIT` ends that, and the
  error reports the last observed `state` and `step` rather than a connection
  problem. A data manager that publishes the `progress` counter (see
  [`GET /api/ingestion/status`](api_reference.md#get-apiingestionstatus))
  lets the stall budget catch this case sooner: during the embedding loop, a
  `running` poll whose `progress.done` did not advance does not restart
  `BENCH_INGEST_WAIT_TIMEOUT`. Without the counter (an older data manager, or
  a phase before the embedding loop starts), a wedged ingest is byte-for-byte
  the same as a working one, and only the ceiling can catch it.

Scheduled source refreshes and uploads (from the start of their collection to the
end of their vectorstore update) also report through this endpoint
(`step=scheduled:<source>` or `step=upload`), so a benchmark that starts while one
runs waits for it, and the refresh's polls keep
the stall budget alive. The endpoint reports `completed` only when no such run is
queued. A refresh is not the corpus build, so its time is not counted in
`ingest_wall_seconds`. This includes a refresh that runs after the ingest and
before `completed`: the timing stops at the first poll that shows the refresh.
An upload whose collection outlives the ingest shows `step=upload` from the
moment the ingest ends, so the timing stops there too, and its polls keep the
stall budget alive.

What this wait does **not** cover: a corpus change that starts *after* the
benchmark's wait returned. An upload is reported from the start of its collection,
not only during its vectorstore update, so a wait that saw `completed` has no upload
collecting behind it; an upload that starts after the wait returned is still
invisible to it. The harness detects those changes after the fact, by fingerprinting
the corpus on both sides of each arm and recording `corpus_unchanged_at_endpoints`
in the results.

A long-but-healthy ingest hits none of them. CPU-only ingest of the full FASRC
corpus takes ~64 min; with `processing.categorization.enabled: true` it runs one
extra LLM call per document before embedding, and has been measured at over two
hours on a loaded host. The 2026-09 feature-matrix campaign put that tax at about
+19 min on a 1091-document corpus — 4956 s against 3802 s, roughly +30 % to enable
— which is why the FASRC configs now ship the feature off. The two arms did not
ingest identical corpora, so treat the figure as approximate. Under the old absolute deadline that run was killed at
exactly 7200s while every one of its 1433 status polls was succeeding, two
minutes short of finishing (issue #378).

However long the wait turns out to be, it is recorded: every arm of the run
carries `ingest_wall_seconds`, and both report formats show it in the **Run
provenance** block as "Time to ingest". A run that finds the corpus already
built records `null` there rather than `0` — see
[Interpreting benchmark results](interpreting_benchmark_results.md).

Each arm also carries `ingest_wall_source`, which says where the duration came
from:

- `"status_timestamps"` — the wait saw the ingest progressing, and the data
  manager's `started_at`/`finished_at` timestamps were usable; the duration is
  the span between them, which is the span of the whole visible run (see
  below).
- `"harness_observed"` — the wait saw the ingest progressing, but the
  timestamps were not usable (missing, unparsable, without a UTC offset, out
  of order, tainted by a refresh or upload step, see below, or from a
  different `run_id` than the progress the wait saw); the duration is the
  harness's own observed span.
- `"missed"` — the wait never saw the ingest progressing, but a run ended
  while it waited: the `completed` poll had a `run_id` different from the
  first poll's, or the first poll was already `completed` with a `finished_at`
  later than the start of the wait. Normally that run is the ingest. A
  scheduled refresh or an upload that ran alone gives the same signal, and the
  status payload cannot tell them apart. The duration is the timestamp span
  when the timestamps are usable, else `null`.
- `null` — the wait never saw the ingest progressing and found no sign one
  ran; `ingest_wall_seconds` is `null` too. An ingest also gives `null` when
  the first poll showed it before its work started (step `initializing`) and
  the next poll showed it `completed` under the same `run_id`.

The wait uses the timestamps only when it saw no scheduled-refresh or upload
step on any status poll. Such a step in the same visible run is inside the
timestamp span, so the timestamps would then include that step's time. In that
case an observed ingest records the harness-observed span, and a missed ingest
records `null`. A refresh or upload that no poll sampled stays inside the
span: one shorter than a poll interval (`BENCH_INGEST_POLL_INTERVAL`), or one
that ran before the wait's first poll while the ingest queued behind it.

---

## Results

Results are saved in a timestamped subdirectory of `out_dir` (e.g., `bench_out/2042-10-01_12-00-00/`).

### Report formats

Each run writes two artifacts with one shared timestamp: the JSON results
(`<name>-<timestamp>.json`, the source of truth) and a human-readable
**markdown** report (`<name>-<timestamp>_report.md`), rendered from the JSON.
Markdown is the default report format: it renders on GitHub, diffs cleanly,
and pastes into issues and PRs.

The report CLI re-renders a report from any saved JSON:

```bash
# Markdown (default): writes <stem>_report.md next to the JSON
python src/utils/generate_benchmark_report.py bench_out/<run>.json

# Name the markdown path, or opt into the HTML report instead
python src/utils/generate_benchmark_report.py bench_out/<run>.json --markdown_output report.md
python src/utils/generate_benchmark_report.py bench_out/<run>.json --html_output report.html
```

To bulk re-render markdown reports after a renderer fix — or to recreate a
report whose write failed after the JSON landed — use the backfill script:

```bash
python scripts/benchmarking/backfill_report_provenance.py --regenerate-md
```

`--regenerate-md` re-renders an existing `_report.md` sibling and creates a
missing one for a valid artifact; `--regenerate-html` still re-renders only
HTML reports that already exist.

To analyze results, see `scripts/benchmarking/` which contains:

- Plotting functions
- An IPython notebook with usage examples (`benchmark_handler.ipynb`)
- `analyze_grades.ipynb` — for runs that pushed human grades to Argilla (see below)

---

## Offloaded RAGAS judge on Slurm

A `judge_mode: deferred` run (see [Deferred judge](#deferred-judge-judge_mode)) writes a judge bundle for each arm and calls no judge. A FASRC Slurm GPU job then scores the bundles with an open-weights judge on vLLM, and a CPU job merges the scores into one judged result file for each run. These are the operator steps. The design is the OpenSpec change `offload-ragas-judge-to-slurm` (archived under `openspec/changes/archive/`), and the first cluster run is tracked in [#737](https://github.com/fasrc/archi/issues/737).

The scripts are in `scripts/benchmarking/slurm/`, and each one has its settings at the top. The defaults are the design's first option: the `gpu_h200` partition, 2 GPUs, `bf16`, and the judge home `$HOME/archi-judge` with the queue folder `$HOME/archi-judge/queue`. The operator confirms them on [#729](https://github.com/fasrc/archi/issues/729). These environment variables change them for every script:

| Variable | Default | What it is |
|---|---|---|
| `JUDGE_HOME` | `$HOME/archi-judge` | The judge home: `judge.env`, `archi-scorer.sif` and `scorer-identity.json` |
| `JUDGE_QUEUE` | `$JUDGE_HOME/queue` | The queue folder. The dev host publishes to it and the jobs read it, so it must be on shared storage |
| `JUDGE_LAB` or `JUDGE_SCRATCH` | — | Lab storage for the judge weights (about 140 GB), the Apptainer cache and the vLLM compile cache: `/n/netscratch/<lab>/Lab/$USER/archi-judge`, or a folder of your own. The judge job refuses to start without one of them |
| `JUDGE_SECRETS` | `$JUDGE_HOME/secrets.env` | `KEY=VALUE` credentials the scorer needs, for example `OPENAI_API_KEY` for OpenAI embeddings. The file must have mode `0600`. The jobs pass each key into the containers as `APPTAINERENV_<KEY>`, because `--cleanenv` passes no other host variable |
| `JUDGE_PYTHON` | `python3` | The Python on the login node, 3.8 or later (for example after `module load python`). The submitter uses the standard library only |
| `JUDGE_VLLM_IMAGE` | `<lab storage>/vllm-openai.sif` | The vLLM image of the judge job, a local SIF file. A `docker://` tag is refused, because a tag can move to other bytes |

### 1. Get the vLLM image and the judge weights

Pull the vLLM image at a pinned tag to a SIF file in lab storage, and download the judge weights at their pinned revision, on a node with internet access. The judge job sets `HF_HUB_OFFLINE=1`, so it never downloads weights itself. For a gated model (Llama 3.3), accept its license on Hugging Face and give your token in `HF_TOKEN`:

```bash
LAB_DIR=/n/netscratch/<lab>/Lab/$USER/archi-judge
apptainer pull $LAB_DIR/vllm-openai.sif docker://vllm/vllm-openai:<pinned tag>
apptainer exec --env HF_HOME=$LAB_DIR/hf $LAB_DIR/vllm-openai.sif \
  hf download <judge model id> --revision <judge model revision>
```

Each judge job hashes the SIF file it serves the judge from, and the judge identity records that SHA-256 as `server_image_digest`. A new SIF file is therefore a new judge identity.

### 2. Write judge.env

`$JUDGE_HOME/judge.env` names the judge of every job, one `KEY=VALUE` per line, with no shell expansion. A comment must be on its own line: text after a value is part of the value. The model id and the revision must equal the run's `evaluator_model` and `evaluator_model_revision`, or no bundle matches the job:

```bash
JUDGE_MODEL_ID=meta-llama/Llama-3.3-70B-Instruct
JUDGE_MODEL_REVISION=<pinned revision>
# bf16, fp16, fp8, or checkpoint (pre-quantized weights such as gpt-oss-120b MXFP4 or
# Nemotron 3 Super FP8: no quantization flag, vLLM reads the method from the weights)
JUDGE_PRECISION=bf16
# The time budget's rate before the job has scored a row
JUDGE_BOOTSTRAP_ROWS_PER_MINUTE=20
# Optional: the vllm serve arguments that change output. The job refuses the flags
# it sets itself (--model, --revision, --served-model-name, --dtype, --quantization,
# --tensor-parallel-size), and --uds, --host, --port and --api-key.
JUDGE_SERVER_ARGS=--max-model-len 16384
# Optional: the SHA-256 of vllm-openai.sif (sha256sum); the job refuses another image
JUDGE_IMAGE_DIGEST=sha256:<sha256 of vllm-openai.sif>
```

The precision, the vLLM image digest and the server arguments are part of each arm's `ragas_judge_identity_effective`, so a change of any of them starts a new baseline (gate G12). Set the bootstrap rate low, and correct it from the rows per minute of the first job.

### 3. Build the scorer image

The scorer runs in an Apptainer image built from the benchmark image that ran the deferred run. A bundle matches a scorer only when the run's code digest and package digest equal the scorer's, so build the scorer image from that benchmark image, and build it again after each change of archi's `src`. On the dev host, save the benchmark image and copy the file to the cluster:

```bash
docker save <benchmarking image>:<tag> -o archi-benchmark.tar
```

On the cluster:

```bash
bash scripts/benchmarking/slurm/build_scorer_image.sh --dry-run archi-benchmark.tar $HOME/archi-judge
bash scripts/benchmarking/slurm/build_scorer_image.sh archi-benchmark.tar $HOME/archi-judge
```

The script builds `archi-scorer.sif` from `scripts/benchmarking/slurm/archi-scorer.def`, which adds only the three judge scripts to the benchmark image. It then writes `scorer-identity.json` beside the image with `score.py write-identity`: the code digest of the image's `src`, the package digest, the ragas version and the image digest (the SHA-256 of the SIF file). Each judge job hashes the image it runs and compares the digest with the sidecar's, so an image that the sidecar does not describe gives `SCORER_STALE`. A judge job reads the image and the sidecar once, when it starts, so a rebuild while it runs does not change them.

### 4. Make a deferred run and publish it

Set `judge_mode: deferred` and the judge revision in the run's config (see [Deferred judge](#deferred-judge-judge_mode)), and run the benchmark. Then publish the run's bundles to the queue:

```bash
python scripts/benchmarking/judge/publish.py --out-dir <out_dir> --queue <queue>
```

The publish step is idempotent, so a timer can run it every few minutes. The `archi-judge-publish.timer` units are an operator step in `fasrc/archi-config` ([#737](https://github.com/fasrc/archi/issues/737)).

### 5. Submit the judge job

`scripts/benchmarking/slurm/judge_submit.sh` submits one `archi-judge` job when a matching bundle is READY and no judge job exists, and one `archi-judge-merge` job when a result has all its arms SCORED and not MERGED. Every judge job has `--dependency=singleton`, so Slurm runs at most one at a time. The merge job runs in the scorer image and merges only the results of the image's own code, because it rebuilds the leaderboard and the A/B comparisons with that code: a result of an older run waits until a scorer image of its code is configured again. Run it from `scrontab`, every 15 minutes (`scrontab -e`):

```bash
#SCRON -p shared
#SCRON -t 00:10:00
*/15 * * * * JUDGE_LAB=<lab> /path/to/archi/scripts/benchmarking/slurm/judge_submit.sh
```

A person can run one tick by hand, and print the commands of each job without starting it:

```bash
bash scripts/benchmarking/slurm/judge_submit.sh
bash scripts/benchmarking/slurm/archi_judge.sbatch --dry-run
bash scripts/benchmarking/slurm/judge_merge.sbatch --dry-run
```

The judge job copies `judge.env` and pins its images once at its start, so an edit while it runs reaches neither the server nor the judge identity. The scorer image has no Slurm client, so the job also writes a snapshot of `squeue` and `sacct` for the claims and of its own time limit, and the scorer reads it to take over stale claims and to keep its time budget. The judge job checks its scorer image against `scorer-identity.json` and counts its work before it loads a model. With no work it exits in seconds. Then it starts vLLM on a Unix socket in a private folder, with a random per-job API key in the environment and no TCP listener, scores the bundles, and submits the merge job after itself (`--dependency=afterok`). Its log is `archi-judge-<job id>.out` in the repo folder.

### 6. Read the queue

```bash
bash scripts/benchmarking/slurm/judge_submit.sh --status
```

prints one line for each READY bundle that has no `SCORED`, and then the records:

| Line | What it means | What to do |
|---|---|---|
| `available` | A job can claim it | Nothing: the next tick submits a job |
| `claimed by job <id>` | A job holds the claim | Nothing |
| `stale claim of job <id>` | The job ended with no terminal marker | Nothing: the next job takes the claim over and resumes from the checkpoint |
| `not matched: waits for judge <id>@<revision>` | `judge.env` names another judge | Score it with a job for that judge, or leave it |
| `not matched: waits for a scorer with code digest ...` | No scorer image of the run's code | Build the scorer image from the benchmark image of the run (step 3) |
| `FAILED: <reason>` | A problem of the bundle itself | Read the reason. The merge refuses that result |
| `; READY for <n> hours` | READY for more than 24 hours | Check `scrontab -l` and `squeue -u $USER` |
| `INCOMPATIBLE.<token>: ...` | A job found that its live scorer differs from the bundle | Build a scorer image that matches (step 3) |
| `SCORER_STALE.<token>: ...` | `scorer-identity.json` does not describe the scorer image | Build the scorer image again (step 3) |

`INCOMPATIBLE` and `SCORER_STALE` are not terminal: a new scorer image has a new identity digest, so the bundles become available again with no clean-up. In a bundle folder, `READY`, `claim.<gen>`, `scores.<identity digest>.partial.jsonl`, `judge_scores.json`, `SCORED` or `FAILED`, and `MERGED` show its progress. The merge writes `<queue>/results/<basename>.judged.json`, and a judged file is complete only when every arm of its result has `MERGED`.

### 7. Copy the judged file into bench_out/

When every arm of a result has `MERGED`, the publish step copies `<basename>.judged.json` back into the run's output folder, beside the pending `<basename>.json`. Copy the judged file into `bench_out/` and commit it in [`fasrc/archi-bench-out`](https://github.com/fasrc/archi-bench-out). Compare and archive the judged file, never the pending file:

- `compare_runs.py` refuses an arm with `judge_status: pending` (G11), and arms or noise replicates whose `ragas_judge_identity_effective` differ (G12). See [Interpreting benchmark results](interpreting_benchmark_results.md#4-the-gate).
- `scripts/benchmarking/feature_matrix/archive_run.sh` takes the judged file when it is beside the pending file, refuses a pending result and names the judged file to wait for, and records each arm's judge identity in its ledger row. It refuses a run whose judge differs from the campaign's earlier RAGAS rows. A campaign whose rows were archived before the rows recorded a judge identity cannot take a judged run: start a new campaign for the new judge.

---

## Lynx faithfulness (offline)

[PatronusAI Lynx](https://huggingface.co/PatronusAI/Llama-3-Patronus-Lynx-8B-Instruct) is an open-weights model that checks one answer against its retrieved context. For each row it gives one verdict: PASS if the answer is faithful to the context, and FAIL if the answer adds information that is not in the context or contradicts it. Lynx reads the question, the retrieved contexts and the answer. It does not read the reference answer. The Lynx verdict is a metric next to the RAGAS metrics. It is not a RAGAS metric, and Lynx is not the RAGAS judge.

Lynx scores only `judge_mode: deferred` runs (see "Deferred judge" above), because only a deferred run writes a judge bundle. The input is one arm's bundle folder, `<out_dir>/<judge_bundle_dir>/<result basename>-arm<N>/`, with `BUNDLE_COMPLETE`.

### Submit the job

`scripts/benchmarking/slurm/lynx_score.sbatch` runs the scorer on a FASRC GPU node, inside the `vllm/vllm-openai` image at a pinned tag, with Lynx 8B at a pinned revision. The image, the model id, the model revision, the partition, the GPU count, the token limit and the time limit are settings at the top of the script. `GPUS` is the number of GPUs that vLLM splits the model over, and the job passes it to the scorer as `--tensor-parallel-size`. It must equal the `N` of `#SBATCH --gres=gpu:<N>`. `CONTEXT_TOKENS` is the token limit, `8000` for Lynx 8B, and the job passes it to the scorer as `--context-tokens`. The job asks for one full A100 on the `gpu` partition for 2 hours, and it is never requeued, because the scorer cannot resume a half-scored bundle.

1. Set `LYNX_LAB` to your lab folder under `/n/netscratch`. The job keeps the model, the vLLM compile cache and the image cache in `/n/netscratch/<lab>/Lab/<user>/archi-lynx`, not in the home folder. Netscratch deletes files older than 90 days, so a later job can download the model again. To use a different folder, set `LYNX_SCRATCH`.
2. From the repo root, check the command. The dry run prints the `apptainer exec` command, and it starts nothing:

    ```bash
    bash scripts/benchmarking/slurm/lynx_score.sbatch --dry-run <bundle folder> [<out dir>]
    ```

3. From the repo root, submit the job:

    ```bash
    LYNX_LAB=<lab> sbatch scripts/benchmarking/slurm/lynx_score.sbatch <bundle folder> [<out dir>]
    ```

The out dir is the folder of the result JSON. Without the second argument, the job uses the nearest folder above the bundle folder that holds `<result basename>.json`. The job refuses a missing bundle folder, a folder with no `BUNDLE_COMPLETE` (a `READY` queue copy too), an existing Lynx file, a `GPUS` that is not a whole number of 1 or more, and a `CONTEXT_TOKENS` that is not a whole number above 600. The job log is `archi-lynx-<job id>.out` in the repo root. The first job also converts the image into the Apptainer cache, so it takes longer than later jobs.

!!! note "Lynx 70B"
    The script also holds a commented variant for `PatronusAI/Llama-3-Patronus-Lynx-70B-Instruct`. Its weights are 141 GB, more than one GPU holds, so the variant splits the model over two H200 GPUs. To use it, put the four commented `##SBATCH` lines (`-p gpu_h200`, `--gres=gpu:2`, `--mem=256G`, `-t 04:00:00`) in place of the active `#SBATCH` lines with the same options, and put the three commented settings (the 70B `MODEL_ID`, its `MODEL_REVISION`, and `GPUS="2"`) in place of the active ones. The dry run then shows `--tensor-parallel-size 2`. Lynx 70B reads 8,192 tokens, like Lynx 8B, so the variant keeps `CONTEXT_TOKENS="8000"`.

!!! note "Lynx 8B v1.1: long rows"
    Lynx 8B and 70B read at most 8,192 tokens, and a golden-set prompt (the question, every retrieved passage and the answer) is about 9,000 tokens at the median: on five past golden-set runs, only 69 of 425 rows fit the 8,000-token limit. `PatronusAI/Llama-3-Patronus-Lynx-8B-Instruct-v1.1`, at revision `00de9f9062d93a95e4e359d3c92b8ea1d0114738`, reads up to 128,000 tokens. It is Lynx 8B trained again from Llama 3.1, with the same prompt and output form. The script holds it as a second commented variant on one GPU: put its three commented settings (its `MODEL_ID`, its `MODEL_REVISION` and `CONTEXT_TOKENS="32000"`) in place of the active ones. It needs no `##SBATCH` lines. The dry run then shows `--context-tokens 32000`. At 32,000 tokens every one of those 425 rows fits (the longest is 25,610), and vLLM's cache for the limit is about 4 GiB.

### Run the scorer by hand

The job runs this command. You can run it yourself where `vllm` is installed, or with `--backend stub` to test the file flow with no model:

```bash
python -m scripts.benchmarking.lynx.score <bundle folder> \
    --model PatronusAI/Llama-3-Patronus-Lynx-8B-Instruct \
    --revision 5523f869eb5eecb4bca417b6e6d3532e746a9664 \
    --out-dir <folder of the result JSON> [--backend vllm|stub] \
    [--tensor-parallel-size N] [--context-tokens N]
```

`--tensor-parallel-size` is the number of GPUs that vLLM splits the model over, 1 by default. The scorer refuses a value below 1 before it reads the bundle.

`--context-tokens` is the token limit, 8,000 by default: a row whose prompt plus 600 output tokens is more than the limit is skipped. The vLLM backend passes the same limit to vLLM as `max_model_len`, so vLLM sizes its cache for the limit and not for the model's whole window. The scorer refuses a limit of 600 or less before it reads the bundle. vLLM refuses a limit above the model's trained length (8,192 for Lynx 8B and 70B) when it starts, before any row is scored. Never set `VLLM_ALLOW_LONG_MAX_MODEL_LEN` to get past that: vLLM warns that positions past the trained length give wrong numbers. Lynx 8B v1.1 is the Lynx that reads long rows (see the note above); how its verdicts compare with RAGAS faithfulness on golden-set rows is reported on [#773](https://github.com/fasrc/archi/issues/773).

Give the folder of the result JSON as `--out-dir`, outside the bundle folder: `compare_runs.py` looks for the Lynx file beside the result JSON. The scorer refuses an `--out-dir` that is the bundle folder or inside it, and it never changes a file in the bundle folder. It also accepts a `READY` queue copy of a bundle. It never replaces an existing Lynx file: to score a bundle again, remove the old file. The scorer exits 0 when it wrote the file, 1 when it refused, and 2 for a usage error.

### Read the output

The scorer writes `<basename>-arm<N>.lynx.json`, where `<basename>` is the result basename and `N` is the arm index, from 0. For each row, the file records the verdict, the status (`scored`, `skipped_overflow` or `parse_error`), the model's reasoning and the prompt token count. A `parse_error` row also keeps the reason and the raw model output. The file also records the model id, the model revision, the GPU count (`tensor_parallel_size`), the token limit (`token_budget.context_tokens`) and the SHA-256 of the bundle's `rows.jsonl`.

| Count | Meaning |
|---|---|
| `lynx_scored` | Rows with a PASS or a FAIL verdict |
| `lynx_pass` | Rows with a PASS verdict |
| `lynx_skipped_overflow` | Rows whose prompt plus 600 output tokens is more than the token limit (`--context-tokens`, 8,000 by default). The scorer does not send these rows to the model, and it does not cut them |
| `lynx_parse_errors` | Rows whose model output has no `PASS` or `FAIL` verdict that the scorer can read (see below) |

Lynx writes its answer in a form that looks like JSON but is not: the reasoning items are single-quoted, and the verdict is a bare word.

```text
{"REASONING": ['The CONTEXT explicitly states that netscratch is not backed up.', 'The ANSWER claims that netscratch is backed up nightly to tape, which directly contradicts the information provided in the CONTEXT.'], "SCORE": FAIL}
```

The scorer reads this form and JSON (`"SCORE": "FAIL"`). An apostrophe inside a single-quoted item, as in `'The ANSWER's claim'`, stays in the item. The verdict must be exactly `PASS` or `FAIL`. These outputs are parse errors: an answer cut off before its closing `}`, any other verdict (`pass`, `Pass`, `PASS.`), two answers with different verdicts, a bare word anywhere but the verdict, and output with no answer object. An item whose apostrophe is followed by `,`, `]` or `}`, as in `'the users', he said'`, ends early, and the row is a parse error. A parse error never counts as PASS or FAIL, and its row keeps the raw output, so you can see what the model wrote.

`lynx_faithfulness` is `lynx_pass / lynx_scored`, or `null` when no row was scored. The PASS rate is over scored rows only: skipped rows and parse errors are in neither part of the rate. So always read the rate beside the four counts. A run with many long answers can have a high rate over few rows.

`compare_runs.py` finds the Lynx file of arm `@N` beside its result JSON, as `<basename>-arm<N-1>.lynx.json` (`@1` reads `-arm0`). The pending result `<basename>.json` and the judged result `<basename>.judged.json` find the same file. For each arm with a Lynx file, the report shows a "Lynx faithfulness (descriptive)" block with the rate, the four counts and the token limit that the file records. Arms scored with different limits skip different rows, so read the limit beside the rate. A file that does not match its arm shows as refused, with the reason. For each arm against the baseline, the report also gives an exact McNemar test of PASS over the questions that both arms scored, paired on question text. For the rest of the report, see [Interpreting benchmark results](interpreting_benchmark_results.md).

The PASS rate is descriptive, and it gates nothing: it is not in the leaderboard, the A/B winner, the Holm set or any regression gate. A refused Lynx file does not change the exit code of `compare_runs.py`.

---

## Prompt sweep

A *prompt sweep* runs N agent prompts through the RAGAS harness with everything
but the prompt held fixed — model, queries, retriever, and the RAGAS judge all
come from one base config — and ranks the prompts on a **leaderboard** by mean
RAGAS metric. It generalizes a 2-way A/B to the whole prompt field, which is how
we settle "which support prompt do we ship?" with data rather than by eyeballing
one pair at a time (the open question Q5 / Decision 3 in
`docs/docs/notes_response_tuning.md`).

Only `services.benchmarking.agent_md_file` varies across variants. The model and
RAGAS judge are deliberately held fixed; the leaderboard's `shared_context`
cross-checks this and flags any drift.

### 1. Write a manifest

A manifest names one base config and the prompts to sweep. See
`config/benchmarking/prompt_sweep.yaml` for a worked example:

```yaml
base_config: config/benchmarking/ragas.yaml   # supplies model/queries/judge/retriever
out_dir: bench_out/sweep_configs              # optional (this is the default)
primary_metric: faithfulness                  # leaderboard sort key (optional)
prompts:
  - config/agents/fasrc-cannon-v1-strict.md
  - config/agents/fasrc-cannon-v2-lean.md
  - config/agents/fasrc-cannon-v3-cited.md
  - config/agents/fasrc-cannon-v4-linked.md
```

`primary_metric` is one of `answer_relevancy`, `faithfulness`,
`context_precision`, `context_recall`, `answer_correctness`,
`factual_correctness_recall`, `factual_correctness_precision`,
`noise_sensitivity` (ranked lowest-first), `answer_accuracy`,
`response_groundedness` (default `faithfulness` — grounding is the load-bearing property for a "never guess"
support bot). Every enabled metric is reported per variant regardless; this only
sets the ranking key.

Ranking by a metric the run did not enable is not silently tolerated: a variant
with no score for the primary metric is marked `incomplete` and left unranked
rather than being ordered as if it had scored zero.

### 2. Generate the per-prompt configs

```bash
python scripts/benchmarking/generate_prompt_sweep.py -m config/benchmarking/prompt_sweep.yaml
```

This writes one config per prompt into the sweep directory, each identical to
the base except `services.benchmarking.agent_md_file` (the prompt) and `.name`
(the prompt's filename stem). It refuses to write anything if a prompt path is
missing, so a bad manifest never leaves a partial set behind.

### 3. Run the sweep

```bash
archi evaluate --config-dir bench_out/sweep_configs --hostmode
```

The harness runs each config in turn (the existing `--config-dir` path) and,
because 2+ configs ran, emits a `leaderboard` block in the dump JSON.

### Reading the leaderboard

The dump JSON gains a `leaderboard` key:

- `rows` — one per variant: `name`, `agent_md_file`, the mean RAGAS `metrics`,
  `primary_score`, `rank`, `query_count`, `scored_counts`, and `incomplete`. Rows
  are ranked best-first by `primary_metric`; ties share a rank. A metric the
  variant produced no score for (missing or NaN) reads `None` and is never
  treated as a zero.

    `incomplete: true` means a metric this run was *supposed* to produce is
    missing, and such rows sort after all complete ones. It is judged against the
    run's own `enabled_metrics`, so declining an optional metric does not flag the
    run as defective.

    A variant with no score for the **primary** metric is always `incomplete`
    *and* gets `rank: null` — a rank is a claim about the metric being ranked by,
    so there is nothing to claim. Handle a null `rank`: if no variant scored the
    primary metric, every row has one. Unranked rows do not consume rank numbers,
    so the scored variants still read 1..n.
- `shared_context` — the model, provider, judge `evaluator_model`,
  `queries_path`, `corpus_snapshot_id`, and the judge-pressure pair
  `judge_max_workers` / `judge_timeout`, shared by all variants. If any of
  these differ across the swept configs, the discrepancy is recorded in
  `shared_context.warnings` (the sweep is no longer apples-to-apples).

    The two judge-pressure fields hold the **effective** values — the defaults
    substituted, so an arm that omits the key and an arm that sets the default
    explicitly agree. They come from each variant's own `ragas_effective_settings`
    record, never from its configuration block, and they are `null` when no
    judge ran: a SOURCES-only sweep renders the block like any other run, and
    the leaderboard must not report a judge that never started. They are
    recorded because concurrency and the per-row budget decide how often the
    judge times out, and a timed-out row leaves the scored denominator that
    every aggregate is divided by. A difference here **withholds ranks**: every
    scored row's `rank` becomes `null`, the pairwise A/B winners are withheld
    too, and the reason is recorded in `shared_context.warnings`. An arm that
    was judged and one that was not (`ragas_effective_settings: null`) count as
    differing, that being the starkest pressure difference there is.

    This is deliberately stricter than the evidence alone demands. Pressure is
    a proxy for lost scores rather than proof of them, so two arms driven at
    different concurrency that both scored every question are in fact
    comparable and are withheld anyway. Warning only was the previous
    behaviour and it does not work: `rank` is what a consumer reads, and a
    warning in `shared_context` that it never looks at cannot stop it.
    Refusing to rank is recoverable — the metrics are still published, and the
    per-metric `<metric>_scored` counts show whether anything was actually
    lost — whereas publishing a ranking that asserts a controlled comparison
    which did not happen is not.

    `judge_participation` sits beside the pair and records whether a judge ran
    at all: `"judged"`, `"none"`, or a sorted list when the arms disagree. It
    exists because the two pressure fields are `null` when no judge ran, and
    the drift reduction ignores `null` — so without it, one judged arm beside
    an unjudged one reported that arm's worker count as shared by both.

    `judge_identity` records which RAGAS judge scored the arms: the canonical
    JSON form of each arm's `ragas_judge_identity_effective` (sorted keys, and
    a whole-number float such as `0.0` written as `0`), or a sorted list when
    the arms disagree. A difference in any field of the identity also
    **withholds ranks**, and `shared_context.warnings` gets an entry that
    starts `judge_identity differs across swept configs:` and lists the
    identities. Scores from two judges are not on one scale. The pairwise A/B
    winners are withheld too, and the log line says "the arms were scored by
    different RAGAS judges" and names the identity fields that differ (for
    example `precision`). The endpoint is compared as written, so the
    same server spelled two ways (for example with and without a trailing
    slash) also withholds. Arms with no identity (`null`, no judge ran) are
    left to the judge-pressure check, and result files written before the
    field existed still rank.
- `ragas_effective_settings` — on each run record, the judge `timeout` and
  `max_workers` the run actually used, or `null` when no judge ran. That is
  the case when `RAGAS` was not among the run's `modes`, and also when it was
  but every answer in the arm failed or was degraded, so there was nothing to
  score and the judge never started, or when no enabled metric had an
  eligible row (for example, only `context_recall` with draft rows that have
  no reference). In a sweep, such an arm beside a judged
  one withholds the ranking ("one arm was not judged"). A rendered configuration always carries a
  `ragas_settings` block, so its presence does not mean the judge was used.
  `configuration` holds the selected file with each prompt path replaced by
  that file's contents. When an invalid setting was replaced by its default,
  `configuration` and `ragas_effective_settings` deliberately disagree, and
  `ragas_effective_settings` is the one that describes the run.
  `config_version.digest` covers the normalized values for the same reason.
  `config_version.selected_file_digest` is not run provenance: it is the
  audit fingerprint of the file as written, before prompt paths are replaced
  and with any invalid setting left as written, so two different files stay
  distinguishable even when they drive identical runs.

The pairwise `ab_comparisons` are still produced alongside the leaderboard; the
leaderboard is computed independently from each config's aggregates.

---

## Hierarchical-rerank A/B

A two-arm benchmark that measures what the hierarchical-rerank retriever buys
over the baseline — across **three** deltas: answer quality (RAGAS), per-query
latency, and deployment image size. The config pair and grounded question bank
live under `examples/benchmarking/hierarchical_rerank_ab/` (see its `README.md`
for the full A/B contract).

- **Baseline arm** — `CharacterTextSplitter` (flat `character` chunking) +
  `HybridRetriever`.
- **Treatment arm** — `sentence` hierarchical chunking + the hierarchical-rerank
  retriever (FlashRank rerank returning parent context).

Only the chunking strategy, retriever selection, arm name, and data path differ
between the two configs. The embedding model, candidate-generation weights
(`bm25_weight`/`semantic_weight`), system-under-test model, RAGAS judge, and
question bank are held identical, so any measured difference is attributable to
the retrieval treatment.

> **Why two runs, not one `-cd` directory.** Unlike the prompt sweep above, this
> A/B varies *ingestion and retrieval* config (chunking strategy + retriever),
> not the prompt. The `archi evaluate -cd` mode sweeps only `services.benchmarking`
> over a **single, once-ingested corpus** — its loader requires `global` (incl.
> `DATA_PATH`) to be identical across configs, and runtime retriever/chunking come
> from the once-seeded Postgres config. So each arm must be run as its **own**
> deploy + ingest + evaluate pass, and the two results compared offline.

### Run

Run each arm as a separate deployment, re-ingesting between them:

```bash
# Arm 1 — baseline: deploy + ingest with the baseline config, then evaluate
archi evaluate -n hr-ab-baseline -c examples/benchmarking/hierarchical_rerank_ab/baseline_character_hybrid.yaml --hostmode

# Arm 2 — treatment: redeploy + re-ingest with the treatment config, then evaluate
archi evaluate -n hr-ab-treatment -c examples/benchmarking/hierarchical_rerank_ab/treatment_hierarchical_rerank.yaml --hostmode
```

`--name`/`-n` is required by the `evaluate` CLI (it names the deployment). Each
pass ingests its own corpus at its own `DATA_PATH` and writes its own dump JSON;
compare the two runs' RAGAS aggregates offline to get the baseline-vs-treatment
delta.

### Measuring the three deltas

- **Quality** — the RAGAS metrics per arm, reported overall and (using the
  typed `fasrc_ragas_queries.json` bank) sliced by `anchor_type`
  (`easy_retrieve` / `reasoning` / `should_refuse`). The hypothesis is that
  returning parent context helps multi-step `reasoning` questions more than
  simple lookups.
- **Latency** — the treatment's **first** query pays a one-time FlashRank ONNX
  model load (~45s on dev vs ~8s baseline). Report that cold-load cost
  separately and compute **warm** latency by excluding the first treatment query
  (or prepend a throwaway warm-up question), so the steady-state number is honest.
- **Image size** — record the built deployment image size with and without the
  treatment's dependencies (`llama-index-core` + `flashrank`); the difference is
  the image-size delta the feature introduces.

### Sweeping chunk sizes

The hierarchical parent/child target sizes are configurable via
[`data_manager.chunking.parent_chunk_size`/`child_chunk_size`](configuration.md#chunking).
To recommend defaults from data rather than assumption, clone the treatment
config into variants that differ **only** in those two keys (e.g. 1024/256,
2048/512, 4096/512) and run each as its own deploy+ingest+evaluate pass (same
two-run protocol — chunk size changes ingestion), comparing the aggregates
offline. The same pattern sweeps `retrievers.hybrid_retriever.bm25_weight`.

---

## Human grading via Argilla

`archi evaluate --argilla` pushes benchmark results to a self-hosted [Argilla](https://argilla.io/) instance for independent human grading. This is the platform we use to answer the question "is config A better than config B for FASRC users?" with data we trust — RAGAS scores alone can't decide prompt or model choices because the judge LLM has its own biases.

### Operator loop

```
1. Edit questions in   config/benchmarking/queries.json          (or a per-round bank)
2. Run                 archi evaluate --argilla -cd configs/     (sweeps all configs in one snapshot)
3. Email evaluators    https://archi.rc.fas.harvard.edu:3080/    (the Argilla URL)
4. After grading       archi grade --export -o grades.json
5. Analyze             scripts/benchmarking/analyze_grades.ipynb
```

Steps 1, 2, 4, 5 are run by the benchmark operator. Step 3 is the evaluator-facing surface — they grade in the Argilla UI, no CLI access needed.

### CLI flags

```bash
# Run with Argilla push
archi evaluate -n bench-round-N -cd configs/ -e ~/.archi/.env.benchmark --argilla

# Custom Argilla URL (default http://localhost:6900)
archi evaluate ... --argilla --argilla-server http://my-argilla:6900

# Pull grades back to JSON
archi grade --export -o grades.json

# Open the Argilla UI in your browser
archi grade --serve
```

`archi grade --export` reads the last-run dataset name from `~/.archi/.last-benchmark` if `--dataset` isn't specified.

### Judge/SUT split

The RAGAS judge LLM and the system under test (SUT) are decoupled. By default the same model judges itself; this is a known bias problem (a model rates its own style higher). Set `mode_settings.ragas_settings.evaluator_*` to break the symmetry — typically run local Qwen as the SUT and HUIT Bedrock Claude as the judge:

```yaml
services:
  benchmarking:
    # SUT
    provider: local
    model: qwen3:32b
    ollama_url: http://host.containers.internal:7870
    mode_settings:
      ragas_settings:
        # Independent judge — Anthropic Claude via Harvard HUIT's Bedrock proxy
        evaluator_provider: huit_bedrock
        evaluator_model: us.anthropic.claude-sonnet-4-5-20250929-v1:0
```

The `huit_bedrock` provider is Harvard's Anthropic-compatible Bedrock proxy. Pinning Sonnet 4.5 (rather than the rolling-alias 4.6) makes scores reproducible across rounds. Requires `HUIT_API_KEY` in `~/.archi/.env.benchmark`.

The `huggingface` provider names an **unauthenticated** OpenAI-compatible judge endpoint — the convention vLLM and Text Generation Inference (TGI) serve. The endpoint URL is read from `evaluator_ollama_url`; if that key is absent, the provider falls back to the system-under-test `ollama_url`, and then to `http://localhost:8000/v1`. Because the provider always builds an OpenAI-compatible client, it must not be pointed at a native Ollama port (which speaks a different protocol).

There is no way to give this provider a credential: the client is built through the local provider seam, which sends the placeholder token `not-needed`. An endpoint behind bearer authentication rejects every score request. Use `huit_bedrock` for an authenticated judge.

`huggingface` is an evaluator-only provider name. Setting `services.benchmarking.provider: huggingface` for the system under test fails at startup, because the agent providers do not include it.

`evaluator_provider_mode` sets the client dialect of a `local` judge, the way `provider_mode` does for the system under test. It is read only when the judge provider is `local`. It accepts `ollama` (ChatOllama) or `openai_compat` (ChatOpenAI); case and surrounding spaces are ignored. When the key is absent or empty, the judge inherits the system-under-test `provider_mode`; if that is also unset, the mode is auto-detected from the judge URL (`/v1` → `openai_compat`). Any other value, including `false` or `0`, is refused: the run fails with a `ValueError` when it builds the judge, instead of falling back to auto-detection.

```yaml
      ragas_settings:
        evaluator_provider: local
        evaluator_model: qwen3:32b
        evaluator_ollama_url: http://host.containers.internal:7870
        evaluator_provider_mode: ollama
```

Each run record carries `ragas_judge_identity_effective`, or `null` when no judge scored the arm. It starts with the `provider`, `model`, `base_url`, and `mode` of the judge the run actually built. The endpoint is the one the client received, with the defaults filled in (`OLLAMA_HOST` or `http://127.0.0.1:11434` for an Ollama-mode judge with no URL, the local provider's OpenAI-compatible default for an `openai_compat` judge with no URL). Result files written since #732 also record these fields:

- `model_revision`, `precision`, `server_image_digest`, and `server_args`: the pinned model revision, the weight precision, the vLLM image, and the `vllm serve` arguments that change output, for the offline judge. An API judge such as `huit_bedrock` has none of these, so they are `null`.
- `decoding`: the `temperature`, `top_p`, and `max_tokens` that the built judge object sends.
- `timeout`, `max_workers`, and `batch_size`: the ragas call settings after defaults. `chunk_size` is the number of rows that the offline scorer gives to one ragas call (`null` for an inline run).
- `embedding`: the `class`, `model`, `revision`, and `endpoint` (the base URL that the client sends to, `null` for a local model) of the embedding object that ragas used, read from the object and not from the config value.
- `metrics`: the enabled RAGAS metrics.
- `scorer`: the `code_digest` of the `src` package that scored, its `package_digest` (from `pip freeze`), the scorer `image_digest`, and the `ragas_version`. For an inline run, the scorer is the benchmark image.

In a sweep, arms whose identities differ in any field are not ranked: every `rank` in the leaderboard is `null` and the difference is listed under `judge_identity` in `shared_context.warnings`. The comparison uses canonical JSON, so `temperature: 0` and `temperature: 0.0` are equal. Result files written before #618 have no identity and still rank. Result files written between #618 and #732 keep the four-field record.

#### Answering with a Bedrock model: `huit_bedrock_converse`

To benchmark a Bedrock model as the system under test, name the Converse provider and a
Bedrock model id, and give the provider a block under `services.chat_app.providers`:

```yaml
services:
  benchmarking:
    provider: huit_bedrock_converse
    model: nvidia.nemotron-nano-3-30b
  chat_app:
    providers:
      huit_bedrock_converse:
        enabled: true
        extra_kwargs:
          max_tokens: 4096
```

`archi evaluate` then requires the `HUIT_API_KEY` secret, as it does for a `huit_bedrock`
judge. Do not set `temperature` for Claude Haiku 5.5 or Sonnet 5.5: they reject it, so those
arms answer at the model's default sampling. Say so when comparing them with an arm that
ran at a set temperature.

The result file stores the answering model's token counts: `usage` on each question and
`answer_usage` on each arm, beside `judge_usage`. See
[Price a run from recorded tokens](evaluation.md#price-a-run-from-recorded-tokens).

#### Tool calling and structured output on `huit_bedrock`

The provider supports **bound tools for a single request-and-response round**, which is
what `with_structured_output` needs. That is why the same judge pinned above can also be
named in a QA evaluation console evaluator profile: the console's scorer classifies each
gold atom through `with_structured_output`, so before tool support existed it could not use
this provider at all. RAGAS never hit that limit because it parses judge output itself.

Two limits are deliberate and worth knowing:

- **Multi-turn tool loops do not work on this provider.** Use `huit_bedrock_converse`
  (above) to run the agent on a Bedrock model. Here, an assistant turn is serialized back to the
  proxy as plain text, so an `AIMessage` carrying `tool_calls` loses its `tool_use` blocks
  and the following `tool_result` references an id the proxy cannot match. Single-shot
  structured output is unaffected; an agent tool loop is not.
- **`supports_tools` stays `false` in the model catalog** for exactly that reason. The flag
  is what the chat app's model picker shows an operator choosing a model *for the agent*,
  and the agent is the caller whose tool use still breaks. It flips when history
  serialization is fixed, not before.

A profile's `timeout` is honored, fractional values included: `get_chat_model` accepts it as an alias for the
transport's `request_timeout`, so a judge profile asking for 300 seconds gets 300 rather
than silently keeping the 120-second default. An explicit `request_timeout` still wins.

### Argilla configuration

```yaml
services:
  benchmarking:
    argilla:
      # Number of distinct evaluators that must grade each record before it is
      # marked complete. Drives inter-rater reliability sample size.
      # Default 2; bump to 3 for high-stakes adoption decisions.
      min_submitted: 2
```

See `argilla/README.md` for the self-hosted Argilla setup, including secret generation, workspace bootstrap, and user account creation.

---

## Scientific-rigor conventions

These exist to make eval rounds trustworthy as an adoption signal, not just a vibes check.

> **Before you report a result as an improvement, read
> [Interpreting Benchmark Results](interpreting_benchmark_results.md).** This page
> covers how to *run* a benchmark; that one covers how to tell whether the number
> that came out means anything. It defines a mandatory gate for any result used to
> justify shipping a change.

### Pre-registration

Before each eval round, write a pre-reg using the template at `docs/eval/preregs/_template.md`. Capture: primary hypothesis, the metric that decides, the decision rule (incl. what would make us NOT adopt the change), and any planned secondary analyses. **Lock the pre-reg before running the eval** — committing it on the benchmarking branch is the time-stamp.

The pre-reg defends against running the eval, seeing the results, and then post-hoc choosing whichever metric makes the preferred config look best.

### Anchor questions

`examples/benchmarking/anchor_questions.json` holds 3-5 questions of three types that are run on **every** round:

- **Easy-retrieve:** specific FASRC fact like a partition name or a quota. Should always score high; if it regresses, the retrieval pipeline broke.
- **Reasoning:** a multi-step troubleshooting question that needs synthesis across multiple docs. Best signal for prompt/model changes.
- **Should-refuse:** an out-of-scope question (e.g. about a non-FASRC system). The right answer is "I don't know" or a referral, not a hallucination.

Anchors detect cross-round regressions and ground the comparison. They should NOT be in the main question bank — that's a separate per-round set.

### Annotation rubric and calibration

See `docs/eval/rubric.md` for the four-widget annotation rubric (winner / quality / failure-mode tags / notes), the binary-vs-Likert rationale, and the calibration-round protocol (group-grade the first 10 records, discuss, then go independent).

### Inter-rater reliability

The analysis notebook computes pairwise Cohen's kappa (per pair of graders), Fleiss' kappa (overall), and per-grader bias distribution. Aim for κ ≥ 0.4 ("moderate agreement") before treating round-N's winner as decisive.

---

## Maintaining the golden set (`coverage` / `orphans` / `drift` / `report`)

The question bank falls out of step with the knowledge base in three directions: the KB grows
pages nobody wrote a question for, it removes pages some question still cites, and it rewrites
pages a confirmed answer was checked against. Three read-only subcommands find each:

```bash
# Which ingested pages does no bank row ground against?
python scripts/benchmarking/goldenset_maintenance.py coverage \
    --bank config/benchmarking/fasrc_ragas_queries.json \
    --pg-dsn "postgresql://archi@localhost/archi-db"

# Which bank rows cite a page the live KB no longer publishes?
python scripts/benchmarking/goldenset_maintenance.py orphans \
    --bank config/benchmarking/fasrc_ragas_queries.json \
    --sources config/lists/sources.list \
    --min-pages 150

# Which confirmed rows were grounded in a page that has since changed?
python scripts/benchmarking/goldenset_maintenance.py drift \
    --bank config/benchmarking/fasrc_ragas_queries.json \
    --allowed-hosts docs.rc.fas.harvard.edu slurm.schedmd.com \
    --tripwire-only
```

`--min-pages` is the sitemap **completeness floor** and must match the deployment's
`data_manager.sources.links.sitemap.min_pages` (FASRC: 150). It is **required** whenever the
source list contains a `sitemap-` line, and the command refuses to run without it: the library
default is 1, under which a truncated sitemap expands "successfully" and every bank URL absent
from that partial response is reported as an orphan. `--max-pages` and `--allowed-hosts` take
the same values as the deployment config.

**All three are proposal-only.** They print work lists and leave the bank file byte-unchanged;
adding a question, locking a reference, re-baselining a drifted row, or pruning an orphan is a
separate step you take deliberately. Findings **exit zero** — a gap is work to do, not a broken
run — so a cron job only alarms on an operational failure: an unreadable bank, corpus, or source
list, a missing sitemap floor, or an **abstained** run (below).

### Why the three passes read different sources

They look inconsistent side by side, and the difference is deliberate — each pass asks a
different question, and the right oracle follows from the question:

| Pass | Reads | Because |
| --- | --- | --- |
| `coverage`, `--propose` | the **persisted corpus** | A golden question must be answerable from the text the retriever actually serves. |
| `orphans` | the **live source inventory** | The corpus never prunes, so a removed page still has a row in it. |
| `drift` | a **live re-fetch** | The corpus lags in-place edits, so it would agree with a stale reference and call it clean. |

The corpus is trustworthy for *which URLs were ingested* and for *what the index holds*, and for
nothing else. Ingestion is URL-keyed and skips the content write for a page it already has
(`persist_resource(..., overwrite=False)`), so a page edited in place keeps its old stored text
until someone forces a re-ingest. That single fact is why `drift` must re-fetch and why
`--propose` must not.

### `coverage` — pages with no question

Coverage is re-derived from the bank on **every** run. Drafting candidate questions for a page
does not mark it covered; only an applied bank row citing that URL does. So a page you
greenlit but never finished writing up keeps showing as a gap, which is the honest answer.

Gaps are grouped by **parent source** (the host for a web source, the repository for a git
one) and can be narrowed, so one large git source contributing thousands of per-file URLs
does not bury a handful of real KB gaps:

```bash
--source-type web                     # only web sources
--parent https://docs.rc.fas.harvard.edu
--path-glob 'https://docs.rc.fas.harvard.edu/kb/*'
```

Coverage reads only **retrievable** documents — not soft-deleted, and
`ingestion_status = 'embedded'`. A document still `pending`/`embedding`, or one that `failed`,
has no chunks for the retriever, so a golden question written against it would be unanswerable
and would score as a benchmark failure. A page stuck outside `embedded` is an *ingestion*
problem, not a golden-set gap.

Use `--corpus-json <file>` instead of `--pg-dsn` to run against a JSON dump of the
`documents` rows — useful offline, or to reproduce a report without database access. **Both
inputs apply the same retrievability filter**, so an offline run reproduces the live one rather
than inventing gaps the live report never shows. A dumped row that omits `ingestion_status`
entirely is *kept*: the column cannot be judged if it isn't there, and dropping such rows would
empty the report and read as "fully covered" — a silent false clean. Dump the column if you want
the offline run filtered.

### `coverage --propose` — draft questions for one greenlit page

A gap is a suggestion, not an order. Nothing drafts a question until you name a page — **one page
per invocation, deliberately**. The filters above narrow what you *review*; they never batch a
decision. Drafting for every page under a path glob is the auto-covering this design rejects: a
golden set's value is signal per question, not count, and a hundred machine-drafted rows on a
low-value source is debt someone has to read. Working through a large source is a loop over
single greenlights — which is what the conversational skill does on your behalf.

```bash
python scripts/benchmarking/goldenset_maintenance.py coverage \
    --bank config/benchmarking/fasrc_ragas_queries.json \
    --pg-dsn "postgresql://archi@localhost/archi-db" \
    --propose https://docs.rc.fas.harvard.edu/kb/running-jobs \
    --model anthropic/claude-sonnet-5 \
    --data-path ~/.archi/archi-fasrc-dev/data \
    --count 3
```

Candidates are grounded in the **persisted document** — the converted text on disk at
`documents.file_path`, which is what got chunked, embedded, and is served at query time — and
**never in a live re-fetch**. That distinction is the whole point: ingestion is URL-keyed and
skips the content write for a page it already holds, so the live page can be *ahead* of the
index. Grounding in live text would author a question about a fact the retriever cannot serve —
the same unanswerable-question trap the retrievability filter closes, one layer down. `--data-path`
is the deployment's data root, which `file_path` resolves against; `--propose` refuses without it
rather than falling back to a fetch.

The drafts print as a JSON array ready to paste into the bank — **the run writes nothing**.
Applying a candidate is your edit, and reviewing it before that edit is the point.

Three properties are imposed by the tool, not accepted from the model:

- **`status` is always `draft`.** There is no code path that emits a locked candidate, so a
  confused or hostile reply cannot smuggle one in. Locking stays a human act on an applied row.
- **`sources` is always the page you greenlit.** Whatever URL the model cites, the row cites
  the page you named — grounding is the tool's guarantee.
- **`anchor_type` must be `easy_retrieve` or `reasoning`.** Anything else is rejected with a
  reason printed to stderr rather than silently relabeled. `should_refuse` is rejected too: those
  rows carry **no** `sources` by design, so one "grounded in" a page is a contradiction.

`--propose` drafts for a **gap**, and refuses anything else:

- a URL **already covered** by a bank row — a second question on a covered page adds count, not
  signal, and reads as valid once pasted in;
- a URL that is a **slug near-miss** for a covered one — the tool has said it cannot tell whether
  the page is covered, so drafting on top of that unknown is how a duplicate gets authored under
  the moved slug. Reconcile first;
- a URL not in the **retrievable** corpus, one whose row carries no `file_path`, and one whose
  persisted document is missing or empty.

Every one of those refusals exits non-zero instead of degrading to a live fetch.

It also refuses any `file_path` that resolves **outside `--data-path`** — absolute, `..`-relative,
or via a symlink — before reading a byte. `file_path` comes from the catalog or from a
`--corpus-json` dump you were handed, and its contents are sent to an external model provider, so
an unchecked path is a file-disclosure channel off the machine. The same check catches the dull
case: a stale path that would silently ground a question in an unrelated file. Absolute paths
*inside* the data root are still fine, matching what the catalog itself stores.

Containment is not the only way a `file_path` gets refused. The guard asks the kernel to traverse
the pathname **exactly as the row spelled it**, so a row can name a real, contained, readable file
and still be rejected because that particular *spelling* is not traversable. The case you will
actually meet is a trailing separator or a trailing `.` on a regular file — `safe.md/` or
`safe.md/.` — which the operating system refuses with `ENOTDIR` because only a directory may be
named that way:

```
persisted document '/path/to/data/safe.md/' cannot be resolved: Not a directory
```

Read that as a **malformed row, not a missing file**: `safe.md` itself is fine, and dropping the
trailing `/` or `/.` from the catalog or `--corpus-json` row fixes it. The guard cannot quietly
normalize the spelling away, because the same erasure is what lets a genuinely dangerous pathname
resolve to an innocent neighbour. Spellings that *are* traversable are unaffected — `./safe.md`,
`web/./a.md` and `web/../web/a.md` all still resolve — and a trailing separator on `--data-path`
itself is fine, since the root is always a directory.

If every candidate is rejected the run also exits **non-zero** — a propose run that produced
nothing is a failed run, not a finding, which is the opposite of how gaps and orphans exit.

### The decision ledger — declines only

Some pages will never earn a question. Record that once instead of re-reading it every run:

```bash
# dismiss a page
python scripts/benchmarking/goldenset_maintenance.py coverage \
    --bank config/benchmarking/fasrc_ragas_queries.json \
    --pg-dsn "postgresql://archi@localhost/archi-db" \
    --decline https://docs.rc.fas.harvard.edu/kb/contact \
    --reason "contact page — nothing to ask" \
    --ledger .ralph/log/goldenset-declines.json

# change your mind — the supported reversal
python scripts/benchmarking/goldenset_maintenance.py coverage \
    --bank config/benchmarking/fasrc_ragas_queries.json \
    --undecline https://docs.rc.fas.harvard.edu/kb/contact \
    --ledger .ralph/log/goldenset-declines.json

# later runs suppress it
python scripts/benchmarking/goldenset_maintenance.py coverage \
    --bank config/benchmarking/fasrc_ragas_queries.json \
    --pg-dsn "postgresql://archi@localhost/archi-db" \
    --ledger .ralph/log/goldenset-declines.json
```

`--decline` obeys the **same gap rule as `--propose`**: it needs a corpus, and it refuses a page
that is already covered, is a slug near-miss, or is not in the retrievable corpus. The two flags
are the two dispositions of one decision — "this gap earns a question" and "it does not" — and
neither is a claim you are in a position to make about a page you never reviewed as a gap.
Recording a typo'd or covered URL would sit in the ledger and silently suppress that page if it
ever *became* a gap.

`--propose` **refuses** a page whose decline still stands, pointing you at `--undecline`.
Overriding the decline for just that one run would be worse than useless: the
drafts start out unapplied, so nothing covers the page, and the stale entry would keep hiding it
from every later report — a permanent false-clean with no recovery but hand-editing the file.

The ledger records **declines only** — never "drafted" or "covered". That asymmetry is
deliberate: covered-ness is re-derived from the bank every run, so a page whose candidates you
drafted and then abandoned stays a visible gap until a row actually lands. A ledger that also
suppressed drafted URLs would make that abandoned page read as clean forever.

Suppressed pages are **counted and listed**, not silently filtered — a report that hides pages
without saying so reads as clean when it isn't. Declining is idempotent (declining twice keeps
the first entry and its reason), and undeclining a page that was never declined is a no-op that
says so.

The ledger is the **only** file this tool ever writes, and unlike coverage a decline cannot be
re-derived from anything, so the update is protected twice over:

- **Atomic and durable** — written to a temp file in the same directory, fsynced, `os.replace`d
  over the target, and then the parent directory is fsynced too. A truncate-then-write would lose
  every decline the file held if the write were interrupted; syncing only the file leaves the
  *rename* unpersisted, so a host crash right after an apparently successful run could resurrect
  every dismissed page. Errors are reported relative to that commit point: a failure **before**
  the replace says the ledger could not be written and is safe to retry, while a failure to sync
  the directory **after** it says the change *was* made but is unconfirmed — do not redo it.
- **Locked** — read, merge and replace run under an exclusive lock on a `<ledger>.lock` sidecar,
  so two operators (or two agent sessions) declining at once cannot each read the same state and
  have the second replacement erase the first. The lock is a sidecar rather than the ledger itself
  because `os.replace` swaps the ledger's inode, and a lock on the old inode would not block the
  next writer. Where the platform cannot provide that lock (`fcntl` is POSIX-only), `--decline`
  and `--undecline` **refuse** rather than proceed with a warning — the lost update would happen
  either way and you would have no way to notice. The read-only passes are unaffected.

A missing ledger reads as "nothing declined yet". Anything **malformed fails the run** — bad JSON,
not an array, or a single entry without a usable `url`. That includes one broken entry among good
ones: a dropped decline fails in the visible direction (the page just reappears as a gap) but it
does so silently on an otherwise green run, and a decline is the one record here that cannot be
re-derived from the bank. Declining into a ledger the tool cannot fully read is refused for the
same reason.

### `orphans` — questions whose page is gone

Orphan detection compares the bank against a **freshly expanded live source inventory**, not
against the ingested corpus. This matters: the ingest never prunes. A page deleted upstream
still has a corpus row forever, so "it's still in the corpus" is no evidence the page exists,
and "it's missing from the corpus" is no evidence it was removed. `sitemap-` lines in the
source list are expanded live (the same expansion the ingest uses); every other line is a
hand-listed page. A `URL,depth` suffix is stripped exactly as the ingest strips it, so the
oracle and the corpus agree on what a source line means — otherwise a line like `…/kb/a,2`
would inventory a URL the corpus never stored and its bank row would read as removed.

The full set of typed source prefixes is mirrored from the ingest's router. `sitemap-` expands;
`sso-` is stripped (it only tells the ingest to authenticate, so the line is still one page).
`git-`, `elog-` and `indico-` — plus an unprefixed ELOG/Indico URL the ingest would auto-detect
— **fan out** into many sub-documents (a git source ingests one document *per file*) that this
read-only tool cannot enumerate without cloning or crawling. Those sources contribute no URLs
and are reported as **not enumerable**, which keeps their hosts out of scope so their bank rows
are never proposed for prune. Without that, `git-https://github.com/org/repo` would parse as
host `github.com`, put that host in scope, and turn every bank row citing the repo into a false
orphan.

Three guards keep the pass from crying wolf. Each shows up as its own bucket in the output:

- **Abstention.** Sitemap expansion *fails open* — a sitemap that will not fetch or parse
  contributes zero URLs with only a warning. If any source document failed, the expansion fell
  below its configured floor (`--min-pages`), or the inventory came back empty, the run reports
  `ABSTAINED` on stderr and flags nothing. A partial inventory would make every unlisted page
  look deleted. Abstention **exits non-zero**: no analysis happened, so it is an operational
  failure, not a clean bill of health — a cron that treated it as success would hide a broken
  inventory indefinitely.
- **Out of scope.** The inventory can only speak for the hosts it actually contains. A row
  citing an external authority the KB never ingested — the upstream Slurm docs, say — was
  never in the KB to be removed, so it is listed as out of scope rather than judged.
- **Needs reconciliation.** A URL that matches only by *slug near-miss* — **same host**, plus the
  same final page name after ignoring the path prefix, an `.html` extension, and a
  WordPress-style `-2` collision suffix — is neither an orphan nor a gap. A page that merely moved
  (`/kb/x` → `/docs/x`) or picked up an alias lands here for a human to confirm. A genuine rename
  (`running-jobs` → `submitting-jobs`) deliberately does *not* match, so it stays visible as
  real work.

    The **same-host** requirement matters: the bank cites external authorities (the upstream
    Slurm docs). Without it, `slurm.schedmd.com/mpi` would "reconcile" a KB page `…/kb/mpi` and
    hide a genuine coverage gap behind a bogus pairing — `coverage` has no scope guard of its
    own, unlike `orphans`. When several same-host pages share a leaf slug, **every** candidate is
    listed rather than the pairing being narrowed to one: that ambiguity is exactly what a human
    is being asked to settle.

Nothing is ever deleted. An orphan is reported with its row index and the removed URL so you
can decide whether to re-ground the question, rewrite it, or drop it.

### `drift` — confirmed answers whose page changed

A `locked` row is one a human read and vouched for against a specific page. `drift` asks whether
that page still says what it said. It works in two stages, cheap first:

1. **Hash tripwire.** Re-fetch every `sources` URL of every locked row, extract the text, and
   compare a hash of it against the row's stored `source_hashes` entry. Pure fetch-and-compare —
   no model, no state file, no timestamps.
2. **LLM diff.** *Only* for a source whose hash moved, ask a model whether the recorded
   `reference` still holds against the page as it reads now. The verdict is advisory.

```bash
# tripwire only — cheap enough to run on a schedule
python scripts/benchmarking/goldenset_maintenance.py drift \
    --bank <bank.json> --allowed-hosts docs.rc.fas.harvard.edu \
    --tripwire-only

# escalate every moved hash to a model for triage
python scripts/benchmarking/goldenset_maintenance.py drift \
    --bank <bank.json> --allowed-hosts docs.rc.fas.harvard.edu \
    --model anthropic/claude-sonnet-5
```

`drift` requires naming exactly one of `--tripwire-only` or `--model` — there is no implicit
default, and running neither (or both) exits non-zero naming both flags. The tripwire alone is
already a real finding: "this page changed" is worth knowing even before anyone decides whether
the answer broke. The nightly cron gets this same hash-only pass without asking for it, because
it runs through `report` (below), whose own `--model` is optional and omitted in production —
`report` never needs `--tripwire-only` itself.

#### What gets checked

Only **`locked`** rows. A `draft` row is unconfirmed by definition — no one ever vouched for its
answer against a page — so there is nothing for a hash to be a baseline *of*, and its sources are
not even fetched. A locked row with no `sources` (the `should_refuse` shape) has nothing to check
either; locking one must never require a grounding hash.

A row is flagged when **any** of its sources moved, and the report names which one. A row
grounded in three pages where one was rewritten is exactly as stale as a row grounded in a single
rewritten page.

#### Hashes are taken over extracted text, not markup

The hash is computed over the page's text *after* the ingest's own HTML→Markdown extraction
(`processing.html_to_markdown`, the same function the scraper persists through), then normalized
for line endings, Unicode composition form, runs of spaces, and runs of blank lines. Wording,
case and punctuation are left exactly as written — those are the content.

This is what keeps a theme change, a reflowed paragraph, or a re-indented list from reading as a
fact change. It is not perfect: on a **non-KB** page the extraction keeps site chrome, so a
changed nav or footer can still move the hash. That is the cost of the direction this errs in —
a false positive is one page for a human to glance at, while a false negative is a wrong answer
that stays in the benchmark scoring as correct. The LLM diff exists to make those glances cheap.

#### What `drift` will and will not fetch

`drift` is the one pass that turns a `sources` value into an outbound request, and `sources` is
data read out of a file. So `--allowed-hosts` is **required** — it is the list of hosts drift is
authorized to contact, and there is no allow-everything default:

```bash
python scripts/benchmarking/goldenset_maintenance.py drift \
    --bank <bank.json> --allowed-hosts docs.rc.fas.harvard.edu slurm.schedmd.com \
    --tripwire-only
```

The bank legitimately grounds some questions in external authorities (the upstream Slurm docs),
so the list is usually more than one host — but naming them is the operator's call, not the bank
file's. Every URL is then checked against the ingest's own trust filter (`is_url_allowed`)
*before* it is dialled. Refused unconditionally, allowlisted or not:

- any scheme that is not `https` (see **TLS** below — the ingest permits `http`; drift does not)
- a loopback, private, or link-local address (`127.0.0.1`, `10.0.0.5`, `169.254.169.254`)
- an obfuscated numeric host that resolvers still map to those (`2130706433`, `0177.0.0.1`)
- a malformed or zero port

A refused URL is **never contacted and never shown to a model** — it is reported in its own
bucket, not counted as clean. This matters because reusing the ingest's *fetcher* does not
inherit the ingest's *target policy*: `fetch_sitemap_text` enforces transport limits (no
cross-host redirects, a bounded body, a timeout), while the trust filter lives in
`expand_sitemaps`. Drift applies it itself.

**TLS is verified, and the connection may never leave HTTPS.** The ingest's fetcher defaults to
`verify=False`; drift overrides that. A network attacker who could substitute page content would
otherwise be able to manufacture drift findings, steer the advisory verdict, and put text of their
choosing into a prompt sent to the model provider. There is deliberately no flag to turn
verification off — such a flag ends up in the cron line. A deployment with a private CA sets
`REQUESTS_CA_BUNDLE`.

Verification only protects a hop that is still TLS, so two plaintext routes are closed alongside
it. A `sources` URL written as `http://` is refused by the policy above and named in the report,
even on an allowlisted host — `sources` is repo-committed data, so writing `https` is a
one-character edit. And an `https://` page that redirects to `http://` **on its own host** passes
the fetcher's host check, which compares hosts and not schemes; drift refuses that downgrade at
the transport. Ingestion is unaffected — it still follows such redirects, because it forwards
nothing to a model provider.

**Not covered:** DNS-rebinding-resistant connection pinning. This layer sees only a *hostname* —
nothing resolves DNS or inspects the address actually connected to — so a name that passes the
filter but resolves to an internal address is not caught. That is precisely why the allowlist is
mandatory: it narrows the exposure from "any name the bank happens to contain" to "a host the
operator vouched for", which is the part a hostname check can enforce.

The real fix is docketed against `fetch_sitemap_text` itself
([#143](https://github.com/fasrc/archi/issues/143), §Deferred hardening v2/H1) rather than
reimplemented here, because the same gap applies to `expand_sitemaps` — which fetches URLs it
read out of a **remote** document, a strictly less trusted source than a repo-committed bank —
and a second, divergent fetch path is the failure mode this module is built to avoid.

#### Seeing the evidence

`--show-text` prints the fetched page text behind each finding, delimited per URL:

```bash
python scripts/benchmarking/goldenset_maintenance.py drift \
    --bank <bank.json> --allowed-hosts docs.rc.fas.harvard.edu \
    --model anthropic/claude-sonnet-5 --show-text
```

It is opt-in because the report is a work list and a page body per changed row would bury it —
but with `--model` you would otherwise be reading a one-sentence verdict about text you cannot
see, which is not a review. Note this is the **new** page, not a diff: the tool stores only a
hash of the old one, which is exactly what lets it keep no state between runs.

A very long page is cut, and the cut is marked with `[... page truncated ...]`. The hash still
covers the whole page — only the text kept for review is capped — but the model sees the same
truncated copy you do, so a verdict on a long page is a verdict on its opening section.

#### Stored hashes carry their algorithm

A `source_hashes` value looks like `sha256:9f86d081…`, not a bare hex string. The label is what
lets the tool tell "this baseline was computed a different way" from "this page changed" — a bare
digest cannot say how it was made, and guessing would either flag the whole bank at once or,
worse, agree by coincidence. A stored value the tool does not recognize is reported as
**incomparable** and is never counted as clean.

#### Everything that isn't `unchanged` or `changed` is reported

A page the tool could not check must never read as a page that is fine, so each unjudgeable state
gets its own bucket in the report:

- **No baseline recorded** — the row is locked but has no `source_hashes` entry for that URL.
  Nothing to compare against, so it is neither drifted nor clean.
- **Incomparable baseline** — the stored value is not a well-formed `sha256:` digest (see above):
  an unrecognized algorithm label, or a hand-edited value that kept the label but lost the digest
  (`sha256:9f86d0818`). Either way there is nothing a fresh hash could equal, so it is reported as
  unchecked rather than as a change.
- **Unreachable** — the fetch failed. Explicitly *not* evidence the page is unchanged.
- **Refused** — the URL was rejected by the fetch policy above, so it was never contacted.
- **Stale baselines** — a `source_hashes` entry for a URL the row no longer cites, left behind
  when someone edited `sources`. Harmless on its own, but it means a recorded confirmation
  refers to a page that is no longer part of that question. Reported even when `sources` was
  emptied *completely*, which is the largest version of the same edit — that row is still counted
  as skipped, because nothing was fetched or compared, but its orphaned baselines are named.

#### Recording a baseline

The tool never writes the bank, so `--print-hashes` is how a baseline gets recorded: it prints a
paste-ready block per row.

**Locking a new candidate is a single edit.** Use `--baseline-drafts` to compute hashes for
`draft` rows before locking them, then paste `status: locked` and the `source_hashes` block
together in one commit:

```bash
python scripts/benchmarking/goldenset_maintenance.py drift \
    --bank <bank.json> --allowed-hosts docs.rc.fas.harvard.edu \
    --baseline-drafts --print-hashes --tripwire-only
```

`--baseline-drafts` **requires `--print-hashes`** and exits `2` without it. On its own it would
fetch every draft source and then discard every digest, since only `--print-hashes` emits them —
a burst of requests at the KB in exchange for no output. The two stay separate flags rather than
one implying the other, because `--print-hashes` alone also prints every locked row's block, and
that is a wider run than asking for a draft's hashes.

The output labels draft blocks so you know what to paste alongside them:

```
row 3 (draft — paste with status: locked)
{
  "source_hashes": {
    "https://docs.rc.fas.harvard.edu/kb/gpu-computing": "sha256:9f86d081884c7d65…"
  }
}
```

Open the bank file, find that row, and add both fields in one edit:

```json
{
  "user_input": "…",
  "status": "locked",
  "source_hashes": {
    "https://docs.rc.fas.harvard.edu/kb/gpu-computing": "sha256:9f86d081884c7d65…"
  }
}
```

The two fields belong together: `status: locked` is you vouching for the reference against that
page, and `source_hashes` is the record of what the page said when you vouched. Writing one
without the other is correct but transient — a locked row with no hash shows as *no baseline
recorded* on the next run, and a hash on a draft row is never checked. Both in one commit keeps
the history clean and the intermediate state off the main branch.

Do the same after reviewing a drifted row and deciding the answer still holds — run
`--print-hashes` (no `--baseline-drafts` needed, since the row is already locked) and paste the
new block to re-baseline it. The next run is quiet again. Both acts are deliberate: a tool that
re-baselined a drifted row by itself would erase the finding before anyone read it.

A run that prints no blocks says so and names the reason (e.g. no locked or draft rows with
reachable sources were found).

Pasting replaces the row's whole map, so each block is **complete for its row**: a source that
could not be read this run carries its existing baseline forward rather than vanishing. Where a
source has neither a fresh nor a stored hash there is nothing to carry, and the block is labelled
`INCOMPLETE` — pasting it as-is would drop that source. Baselines for URLs the row no longer
cites are deliberately not carried forward; they are reported separately as stale.

Draft blocks are labelled the same way, and the label matters more there: a locked row can carry a
failed source's stored hash forward, but a draft has none, so an unreadable source is simply absent
from the map you are about to paste. Locking on an `INCOMPLETE` draft block leaves that source
unbaselined — the next run reports it as *without a baseline* rather than checking it. Wait until
the source is reachable and re-run, or lock knowing that one source is not yet covered. A draft
whose every source failed is still listed, named `INCOMPLETE` with no block to paste, so an
unreachable page never looks like a row with nothing to do.

#### Abstention

If **no source was read at all** — every one unreachable or refused — the run reports `ABSTAINED`
on stderr and **exits non-zero**. Nothing was read, so "no drift" would be a clean bill of health
for a check that never happened. Refusals count here too: a mistyped `--allowed-hosts` rejects
every source, and that must not exit zero.

A *single* unreachable page does not abstain — unlike the orphan pass, where one missing sitemap
makes unrelated rows look deleted. A failure here is local: it affects only the rows citing that
URL, and those rows are individually reported as unchecked. Each URL is fetched at most once per
run, failures included, so a bank citing one page from twenty rows makes one request rather than
twenty.

#### Advisory, always

`drift` never edits `reference`, `status`, or `source_hashes`, and a model verdict never removes
a row from the report. The hash mismatch is the fact; the verdict only tells you how urgently to
look. A `holds` reply still leaves the row listed — putting a model in charge of whether a real
change gets reviewed is exactly the failure the tripwire exists to prevent.

### `report` — all three passes, for a cron

`report` runs `coverage`, `orphans` and `drift` in one read-only pass and prints the three work
lists together. It is the shape meant for an unattended nightly job:

```bash
python scripts/benchmarking/goldenset_maintenance.py report \
    --bank config/benchmarking/fasrc_ragas_queries.json \
    --pg-dsn "postgresql://archi@localhost/archi-db" \
    --sources config/lists/sources.list \
    --allowed-hosts docs.rc.fas.harvard.edu slurm.schedmd.com \
    --min-pages 150 \
    --ledger .ralph/goldenset-declines.json
```

It opens with a **confirmation census** — how many rows are `locked` versus `draft`, and the
`anchor_type` distribution — read from the `status` field rather than by parsing `notes`. That is
composition, not a finding: a mostly-draft bank is a project status, so it never triggers a
notification on its own.

The census buckets rows by `anchor_type`, so that field has to be **text or absent** on every row —
a bank where one carries a number, a list, or an object is refused before the passes run, with the
row index in the message:

```
error: cannot census bank.json: row 12 has an `anchor_type` of type int; it must be text or absent
```

That refusal takes the ordinary startup-failure path (`census: null`, `notify: true`, non-zero
exit), so a monitor sees it. Left unchecked the shapes fail in three different ways and none of
them is useful: a list is unhashable and kills the census, a number silently becomes a bucket that
does not exist in the bank, and a number *mixed with* text kills the run at the sort — with a raw
traceback, and before the summary file is refreshed.

`--allowed-hosts` serves both passes that need one — the hosts `drift` may contact and the extra
hosts the sitemap may emit — because in practice they are the same list: hosts the operator
vouched for.

#### Findings exit zero; only a broken pass exits non-zero

A gap, an orphan and a drifted row are work to do, not a failed run. A cron that exits non-zero
whenever it finds something teaches its reader to ignore the alert, which is worse than having no
alert. Non-zero is reserved for a pass that **could not run** — an unreadable corpus or bank, a
missing source list, or a live inventory too incomplete to judge orphans against.

One case the exit code deliberately does **not** fail on is a *partly* complete drift pass: `drift`
abstains (non-zero) only when nothing at all was read, so a run that reached 1 source of 50 still
exits zero (see [Abstention](#abstention) above). That incompleteness is not lost — it is counted
in `--summary-json` as `unchecked_sources` and mailed in the nightly digest — but an **external**
monitor must read those summary counts, not the process exit code, or it will record a
barely-completed run as healthy. The exit code answers "did a pass break?"; the summary answers
"how much did it actually check?", and only the second distinguishes a thorough run from a thin one.

#### The summary JSON — what every run reports

`--summary-json <path>` is **attempted** on every terminating path — including when a pass **fails**
and including when the bank itself fails to load. A completed run separates clean, findings, and a
broken pass (`failed_passes` non-empty); a bank-load failure writes `census: null`, names the error
in `failed_passes`, and sets `notify: true`. It records every count the report can take, and on a
run that *completed* only the **notify buckets** decide whether a human is paged. A **startup
failure overrides that**: no pass ran, so every bucket is zero, and `notify` is set `true` anyway.
Read the `notify` field; do not re-derive it from the buckets, or a bank that failed to load reads
as a clean night.

"Attempted" is the operative word, and the reason a monitor still needs the exit code — see
[the file is not self-certifying](#the-file-is-not-self-certifying) below.

| Key | Type | Notify? | Meaning |
| --- | --- | :---: | --- |
| `census` | object | no | Bank composition — `total`, `locked`, `draft`, and the `anchor_type` distribution. A project status, not an alarm. |
| `gaps` | int | ✅ | Ingested pages no bank row grounds on. |
| `needs_reconciliation` | int | ✅ | Coverage slug near-misses awaiting a human pairing. |
| `orphans` | int | ✅ | Bank rows whose grounding page left the live inventory. |
| `orphans_needs_reconciliation` | int | ✅ | The same near-miss bucket from the orphan pass — its own key so neither pass's count overwrites the other. |
| `drifted` | int | ✅ | Locked rows whose grounding page changed. |
| `unchecked_sources` | int | ✅ | Sources `drift` wanted to check but could not — no baseline, malformed baseline, or unreachable. |
| `refused_sources` | int | ✅ | Sources refused by the URL policy or absent from `--allowed-hosts`. Notifies because an unlisted host is an omission, not a standing decision. |
| `drift_check` | string | no | `"hash-only"` (tripwire alone) or `"reference-compared"` (a model was named). Marks whether a listed drift is a completed staleness check or just a page that moved. |
| `failed_passes` | list | — | Passes that could not run; non-empty ⇒ the run exits non-zero. |
| `notify` | bool | — | `true` iff any notify bucket above is non-zero **or the bank failed to load** (`census: null`) — a startup failure has no buckets to fill, so deriving this field from them alone would silently suppress that alert. Authoritative as written: read it, never recompute it. On an **exit-zero** run this is what the cron wrapper reads to decide whether to speak; a non-zero run alerts on the exit status instead and never consults it. |

On an exit-zero run the nightly wrapper collapses these into one digest line —
`gaps | orphans | drifted | reconcile | unchecked | refused`, where `reconcile` is
`needs_reconciliation + orphans_needs_reconciliation` — and prints it only when `notify` is `true`.
A **non-zero** run is a separate path: the wrapper mails the full report on stderr and never reads
`notify`.

#### The file is not self-certifying

**A monitor must key on the exit code and on run freshness, not on the file alone.** Writing the
summary on the bank-load path closes one specific hole — a run that could not read its bank used to
leave last night's healthy file in place, so the file said "clean" about a run that never started.
It does not make the file self-certifying, because two states still read as success from the file
alone:

- **The refresh itself failed.** `_write_summary` commits with `os.replace`, and deliberately leaves
  the previous file intact if the write cannot complete (a full disk, a denied replace) — a
  truncated summary would be worse than a stale one. The run exits non-zero and prints
  `cannot write <path>`, but the file on disk is still the previous run's, healthy and wrong. When
  the bank *also* failed to load, both errors go to stderr, so the operator sees the bank error and
  not only the write error.
- **The run never reached the write** — killed, OOM-ed, or never scheduled. The file is simply the
  last one written, with nothing to distinguish it from a clean run that finished a minute ago.

So the contract is: **treat a non-zero exit as failure; treat a missing summary as failure; treat a
summary older than the schedule as failure** (compare its mtime against the expected run time, or
read the wrapper's own completion signal). Only once the run is known to have completed is the
file's content the authority on *what it found* — which is the question the exit code cannot answer,
since findings exit zero.

#### One broken pass does not hide the other two

The three passes read three independent things: the corpus catalog, the live source inventory, and
the source pages themselves. If the corpus is unreachable, orphans and drift are still perfectly
answerable, so `report` runs all three regardless and collects the failures. It prints them
together at the end, under `passes that could not run`, and exits non-zero — so the exit code and
the output agree about what happened. Stopping at the first failure would throw away two working
checks in order to report one broken one.

#### No model is called unless you name one

`--model` is accepted but omitted by default, so the nightly run is the cheap hash tripwire alone.
That is still a real finding: the mismatch is the fact, and the LLM diff only triages how urgently
to look. Paying a provider for every drifted row, every night, unattended, should be something an
operator opts into rather than inherits.

#### Read-only, like every other pass

`report` writes nothing — not the bank, not the corpus, not the source list. The decision ledger
is passed so that pages already declined stay suppressed from the nightly gap list; `report` reads
it and never appends to it, because declining a page is an interactive decision.

That contract is **enforced by path, not just by intent**. The tool refuses to start when a flag it
writes (`--summary-json`, `--ledger`) names the same file as one it reads (`--bank`,
`--corpus-json`, `--sources`, or the other output):

```
error: --summary-json and --bank are the same file (/srv/goldenset/bank.json). This run
writes one and reads the other, so it would destroy its own input — give them separate paths.
```

The commit step is `os.replace`, which swaps the target's directory entry — so a `--summary-json`
pointed at the bank does not add a summary, it *replaces the bank with one*, and the run that does
it is the one where the bank was malformed and the operator was about to go repair it. Identity is
compared by device and inode (and by resolved path for a target that does not exist yet), so a
symlinked deployment directory or a second mount path is caught too, not just an exact string
match. The refusal happens before the first read, so a rejected run has changed nothing.

#### Preserved permissions on the files it does write

The ledger and the summary are both replaced through a temp file, and `os.replace` installs that
file's *metadata* along with its bytes. A fresh temp file is `0600`, owned by whoever ran the tool,
with no extended attributes — so without care, the first successful write would revoke every grant
an operator had put on the target. The mode bits, the owning user and group, and any POSIX ACL are
therefore carried across from the existing target. This is what lets `0640 archi:monitor`, or a
`setfacl -m u:monitor:r`, survive a nightly run: a health file the monitor cannot read is
indistinguishable to it from a run with nothing to report.

Each step is best effort — an unprivileged run cannot move a file to a different owner, and not
every filesystem stores extended attributes — because losing the health signal over a metadata
detail would be the worse failure. A **new** file keeps the temp file's `0600`: choosing a mode for
a file that may carry error text is the operator's call, made with `chmod` once, not the tool's.

#### The output's *directory* must be writable, which it did not have to be before

Replacing a file atomically means creating a temp file beside it and renaming over it, so the run
needs create-and-rename permission on the **parent directory** — not just write permission on the
file. A plain `open(path, "w")` needed only the latter, so one deployment shape that used to work
now fails on every run:

```
# report.json is writable; the directory it lives in is not
drwxr-xr-x  root:root    /var/lib/monitoring/
-rw-rw-r--  archi:monitor /var/lib/monitoring/report.json

error: cannot write /var/lib/monitoring/report.json: [Errno 13] Permission denied: ...
```

There is no way to keep the old behaviour and the atomicity: the rename is the commit. Provision
the directory so the writing user can create in it — own it, or group-write it — and keep the file
grants as they are (they are carried across each replacement anyway, see above). This applies to
`--ledger` and `--summary-json` alike.

The failure is loud, not silent: the run reports `cannot write` on stderr and exits non-zero, so a
monitor left on the previous snapshot is accompanied by a failing nightly rather than a quiet one.

#### A symlinked output path is followed, not replaced

Point `--summary-json` or `--ledger` at a **symlink** — the stable path pattern, `current ->
releases/42/report.json` — and the write lands on the *referent*, leaving the link a link. That
takes a deliberate step, because `os.replace` is the one file operation that does **not** follow a
symlink on its destination: it swaps the link's own directory entry, which would turn the
deployment's stable path into a regular file and leave the real report frozen at yesterday's
content. So the output path is resolved before the temp file is created — before, not at the
commit, since a temp file next to the *link* and a commit onto the *referent* would cross a mount
whenever the link does, and `rename(2)` answers a cross-device rename with `EXDEV` instead of
committing. A path that does not exist yet, and a dangling symlink, both resolve through their
parent chain and get created where a plain `open(path, "w")` would have put them.

The ledger's lock sidecar is named after the resolved path for the same reason: two runs reaching
one ledger by different spellings must contend for one lock, or they serialise against nothing and
the second write erases the first decline. That resolution happens **once per transaction** and is
reused for the read and the write, so retargeting the link while a decline is being recorded cannot
leave the command holding one file's lock while it rewrites another.

Each output path is resolved exactly once for the whole run, at the alias check above, and the
writers use that pinned result rather than looking the path up again. Otherwise the refusal would
only describe the instant it ran: `report` spends minutes on its network passes between the check
and the write, and a stable link retargeted at the bank inside that window would be followed by
`os.replace` to a file the check never approved. Pinning is not a general cure for the race —
whoever can retarget the link can swap the resolved file too — but it is what makes the refusal
hold for the run instead of for one moment of it.

#### A hard-linked output path is reported, not followed

A **hard link** is the one output shape that cannot be honoured. Committing atomically means
installing a new inode under the target's name, so any other name for the old inode keeps it — and
keeps yesterday's contents. There is no resolving this the way a symlink resolves: hard links are
not a chain to follow, they are equal names for one file, and a consumer holding the file open
across the write goes stale in exactly the same way.

Writing in place instead would reopen the partial-write window this whole section exists to close,
and refusing the write would leave a monitor reading the last healthy summary forever — the failure
the summary contract exists to prevent, reached by a different route. So the write commits and the
run prints a warning naming the path it just decoupled. Point every consumer at the same path, or
reach it through a symlink.

#### A run that fails leaves nothing staged

Whatever goes wrong between staging the temp file and committing it, the temp file is removed —
not only the `OSError` the run reports as "cannot write". A missing platform API, a warning that
cannot be printed, or a `close()` that fails while flushing what a full disk rejected are all
failures of a different type, and each one would otherwise skip the cleanup on its way out and
leave a `.summary.json.*.tmp` beside the real file. Cleanup is best-effort in turn, so a failure
while closing or unlinking cannot replace the error that caused it.

A self-referential path among the inputs is reported the same ordinary way. Resolution never
raises, so a `--bank` symlinked to itself is refused when the file is *read*, as a failed pass with
a summary written — not as a traceback before the run starts.

An **output** whose path is a symlink loop is refused outright instead. Resolution gives up and
hands the unresolved link back, and `os.replace` does not follow a symlink on its destination — so
committing would swap the link's own directory entry and leave a plausible-looking regular file
where the operator's broken configuration used to be. `open(path, "w")` reported `ELOOP` and
changed nothing, and that is the behaviour kept:

```
error: cannot write the summary /srv/goldenset/current.json: the path is a symlink loop, so it
resolves to nothing. Committing atomically would replace the link with a regular file and destroy
the configuration silently. Repair the link, or name the file directly.
```

A *dangling* link is not a loop and is unaffected — it resolves through to a name that does not
exist yet, which is exactly where `open` would have created the file.

An output that is **not a regular file** is refused for the same reason. A FIFO used to receive the
JSON as a stream; an atomic commit unlinks it and installs an ordinary file in its place, so the
process reading the pipe is disconnected for good while the run reports success. A socket or a
device node is the same question. Nothing is lost by refusing — nothing has been written yet, and
the endpoint is still there to point somewhere else.

#### What an output path may be

Every one of these is settled **before the first read**, alongside the aliasing refusal, and the
path that passes is the one the write uses:

| At the output path | What happens |
|---|---|
| Nothing yet, or a regular file | Written |
| A symlink to a regular file, or a dangling symlink | Followed; the link survives, the referent is updated |
| A symlink loop | **Refused** |
| A FIFO, socket, or device node | **Refused** |
| A regular file with other hard links | Written, with a warning naming it |
| One of this run's own inputs | **Refused** |

Checking at the write instead would be too late twice over. A `--ledger` that is a FIFO is *read*
before it is written, and reading a pipe with no writer never returns — so the tool would hang
rather than refuse. And for `report`, the passes take minutes: resolving again at the write leaves
a window in which retargeting the advertised link moves the write to a file no check ever looked at.

#### Running it nightly

`scripts/benchmarking/goldenset_report_cron.sh` wraps the command above for cron. The settings
live in an **environment file**, not on the cron line, because crontab has no line continuation:
an entry ends at the newline, and a trailing backslash does not join the next line. A multi-line
cron block would install as one truncated command plus several invalid records.

Write `~/.ralph/goldenset-report.env` (the wrapper's default location — override with
`GOLDENSET_ENV_FILE`):

```bash
GOLDENSET_PG_DSN=postgresql://archi@localhost/archi-db
GOLDENSET_SOURCES=/home/archi/archi/config/lists/sources.list
GOLDENSET_ALLOWED_HOSTS="docs.rc.fas.harvard.edu slurm.schedmd.com"
GOLDENSET_MIN_PAGES=150
GOLDENSET_LEDGER=/home/archi/.ralph/goldenset-declines.json
```

**Quote any value containing spaces.** The file is *sourced* by the wrapper, so an unquoted
`GOLDENSET_ALLOWED_HOSTS=host-a host-b` is read by the shell as "run the command `host-b` with
`GOLDENSET_ALLOWED_HOSTS=host-a`" — the allowlist is normally the only multi-value setting, and
so the only one this bites. It fails loudly (`command not found`, exit 127) rather than running
with half a list.

| Variable | Meaning |
| --- | --- |
| `GOLDENSET_BANK` | Bank JSON (defaults to `config/benchmarking/fasrc_ragas_queries.json`) |
| `GOLDENSET_PG_DSN` / `GOLDENSET_CORPUS_JSON` | The corpus — exactly one of the two |
| `GOLDENSET_SOURCES` | Source list the KB ingests from (**required**) |
| `GOLDENSET_ALLOWED_HOSTS` | Space-separated hosts to contact (**required**) |
| `GOLDENSET_MIN_PAGES` / `GOLDENSET_MAX_PAGES` | Sitemap floor/cap — match the deployment |
| `GOLDENSET_LEDGER` | Decision ledger, so declined pages stay suppressed |
| `GOLDENSET_MODEL` | Optional advisory drift diff; unset means no provider calls |
| `GOLDENSET_LOG_DIR` | Where each run's dated log lands (default `~/.ralph/log`) |
| `GOLDENSET_LOG_MAX_BYTES` | Truncate one run's logged output past this size (default 5 MiB) |
| `GOLDENSET_PYTHON` | Interpreter, if `python` is not on cron's minimal `PATH` |

Values in the file win over anything already in the environment, the way systemd's
`EnvironmentFile=` behaves.

**Install** — one line, no environment on it:

```bash
crontab -e
```

```cron
# nightly RAGAS golden-set maintenance report (read-only)
15 6 * * * /home/archi/archi/scripts/benchmarking/goldenset_report_cron.sh
```

Use absolute paths: cron does not expand `$HOME` or `~` in the command, and runs with a minimal
`PATH`. If `python` is not on that `PATH`, set `GOLDENSET_PYTHON` in the env file to the
interpreter's full path.

**Reading the results** — each run writes its own file, named for the run's UTC start time, plus a
symlink to the newest. So the usual question needs no glob and no timestamp arithmetic:

```bash
tail -n 40 ~/.ralph/log/goldenset-report-latest.log   # what did the last run say?
ls -t ~/.ralph/log/goldenset-report-[0-9]*.log | head  # the recent history, newest first
```

```
~/.ralph/log/
  goldenset-report-20260806T061843Z.log
  goldenset-report-20260805T204623Z.log
  goldenset-report-latest.log -> goldenset-report-20260806T061843Z.log
```

Files accumulate — one per run, roughly 60 KB each. That is deliberate: an automatic pruner
would trade immaterial disk for a way to lose history to a config typo, so pruning is yours to
do (`rm` the dates you no longer want; the symlink always names a file that still exists as long
as you keep the newest).

Two runs can start in the same second — a hand-run meeting the timer. The second one takes
`…Z-2.log` rather than sharing the first's file, so one run is always one file. If
`goldenset-report-latest.log` exists as something other than a symlink, the run still writes its
dated file and warns on stderr that the pointer could not be updated; the report is never lost to
a broken pointer.

**Rollback** — delete that line (`crontab -e`, remove, save). The wrapper holds no state, installs
no unit, and writes only its logs, so removing the line is the whole rollback. The env file and
the dated logs in `~/.ralph/log/` can be deleted too, or left as a record.

**Verify without waiting for the timer** by running the wrapper by hand. On a terminal it streams
the full report; under cron it does not.

These properties make it safe unattended, each pinned by
`scripts/benchmarking/test_goldenset_report_cron.sh`:

- **You hear about findings, and only about findings.** There are three outcomes but cron gives
  only two signals — it mails on *any* output and ignores the exit status entirely. So the
  wrapper decides what to say:

    | Outcome | Exit | What cron mails |
    | --- | --- | --- |
    | Clean | 0 | nothing |
    | Findings | 0 | a one-line digest plus the log path |
    | A pass could not run | 1 | the full report on stderr |
    | The wrapper is misconfigured | 2 | the error, *before* anything is invoked |

    "Findings" is wider than gaps, orphans and drifted rows: it also covers every source the
    drift pass could **not** check — no baseline, a malformed baseline, unreachable, or refused
    by the allowlist. `drift` only abstains when *nothing* was read, so one readable page makes
    the pass succeed; counting drifted rows alone would let a run that checked 1 source of 50
    summarise as perfectly clean. Refusals count too, because a host missing from
    `--allowed-hosts` is an omission rather than a decision — the operator listed the hosts they
    thought of, and a row added later citing a new host would otherwise go unchecked forever
    with nobody told.

    Findings exiting zero is the cron contract, so notification cannot key on the exit status —
    that would bury every actionable result in a log nobody tails, and the job would detect
    stale benchmark data indefinitely while telling no one. The wrapper reads `--summary-json`
    instead. Equally, mailing the whole report nightly is how an operator learns to filter the
    mail, which costs the one case that matters. A misconfigured wrapper refuses up front
    because a half-run report reads exactly like a clean one.

- **Each run is its own readable file.** Keeping the history is the point — a page edited a little
  each month only becomes visible across runs — and it lives across the dated files rather than
  inside one growing log, so "what did last night say" is a file you open rather than a banner you
  locate. Each file is bounded: a single run's output is truncated at `GOLDENSET_LOG_MAX_BYTES`
  (default 5 MiB) with a marker saying so, because coverage prints every gap and drift can span
  the whole bank, so one run really can be enormous. When a run fails, its full output still goes
  to stderr untruncated — nothing diagnostic is lost at the moment it matters. The file *count* is
  unbounded on purpose: no logrotate unit and no pruner, so rollback stays "delete the cron line"
  and no config typo can delete history.
- **The evidence is captured when it is detected.** Unlike the interactive `drift` pass, where
  page text is behind `--show-text`, `report` always includes the re-fetched content for each
  drifted row. Interactively you can re-run to see it; unattended you cannot, and by the time
  someone reads "3 drifted" the page may have moved again. The size cap above is what makes this
  safe to do nightly.
- **A hash-only run says so.** The nightly job runs the cheap tripwire, which establishes that a
  source *moved* — not that the recorded answer is now wrong. When such a run lists drifted rows
  it prints a note to that effect and records `"drift_check": "hash-only"` in the summary, so a
  tripwire result is never mistaken for a completed staleness check. Set `GOLDENSET_MODEL` to have
  the run compare each changed page against the stored `reference`.
- **No provider calls unless `GOLDENSET_MODEL` is set.**
