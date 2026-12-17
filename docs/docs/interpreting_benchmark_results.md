# Interpreting Benchmark Results

**Audience:** anyone who runs an Archi benchmark round or reads its output. No
background in retrieval systems, machine learning, or statistics is assumed.
Every term is defined the first time it appears.

**What this document is for.** [`benchmarking.md`](benchmarking.md) tells you how
to *run* a benchmark. This document tells you how to know whether the result
*means anything*. Those are different skills, and the second one is where eval
programmes usually go wrong.

**The problem in one sentence.** A number went up. Did the system get better, or
did the number just move?

Answering that is harder than it sounds, because Archi's benchmark scores move on
their own even when nothing about the system changes. This document explains why,
and defines the procedure that separates a real improvement from a wobble.

!!! warning "This document is a gate, not a suggestion"
    Section 4 defines a **mandatory checklist**. A benchmark result may not be
    reported as an improvement, or used to justify shipping a change, unless
    every item passes. This exists because we have already made exactly this
    mistake — see [The +0.017 that meant nothing](#a-worked-example-the-0017-that-meant-nothing).

---

## 1. What Archi does, and what a benchmark measures

Skip this section if you already know what retrieval-augmented generation is.

### 1.1 The system under test

Archi answers questions about FASRC documentation. It does not know those answers
in advance. Instead, when a user asks a question, Archi:

1. **Searches a corpus.** The *corpus* is our collection of documents — the FASRC
   documentation pages we have downloaded. Each page is split into small pieces
   called *chunks*, because a whole page is usually too big to feed a language
   model at once.

2. **Retrieves the chunks that look relevant.** Every chunk is converted into a
   list of numbers called an *embedding*, which captures its meaning; chunks with
   similar meanings have similar numbers. *Retrieval* means finding the chunks
   whose numbers are closest to the question's numbers. Archi also *reranks* —
   takes the top candidates and re-scores them more carefully with a slower,
   more accurate model.

3. **Writes an answer using those chunks.** The retrieved chunks are pasted into
   the prompt given to a language model (currently Qwen 3.6, running locally),
   which composes the final answer.

Steps 1–3 together are called **RAG**, or retrieval-augmented generation. The
important consequence: **Archi's answer quality depends on two separable things**
— whether retrieval found the right documents, and whether the model wrote a good
answer from them. A benchmark that cannot tell those apart cannot tell you what
to fix.

Throughout this document the thing being tested is called the **SUT**, for
*system under test*.

### 1.2 What a benchmark run does

A benchmark run takes a **question bank** — a JSON file of questions, each with a
known-good reference answer and a list of source URLs the answer should have come
from — and, for each question:

1. asks the SUT the question and records its answer and the chunks it retrieved;
2. hands the question, the answer, the retrieved chunks, and the reference answer
   to a second language model called the **judge**;
3. records the judge's scores.

Our question bank is `config/benchmarking/ragas-jeopardy-master.json` (73
questions). Our judge is Anthropic's Claude Sonnet 4.5, reached through Harvard
HUIT's Bedrock proxy.

### 1.3 Why a language model grades a language model

This looks circular, and it is worth being uneasy about. Two safeguards make it
defensible.

First, **the judge is a different model from the SUT**. If a model grades its own
output it reliably rates its own writing style higher. Using Claude to grade Qwen
breaks that symmetry. This is the *judge/SUT split*, described in
[`benchmarking.md`](benchmarking.md#judgesut-split).

Second, **the judge is pinned to an exact version**
(`us.anthropic.claude-sonnet-4-5-20250929-v1:0`, not a rolling alias), so the
grader does not silently change between rounds.

The judge is still not perfect, and it is not deterministic — ask it the same
question twice and it may score differently. That non-determinism is the central
subject of Section 3.

For decisions that actually matter, LLM scores are supplemented by **human
grading** in Argilla. See [`benchmarking.md`](benchmarking.md#human-grading-via-argilla).

---

## 2. The metrics, in plain words

Archi reports two families of scores. All are between 0 and 1. Higher is better for
every score except `noise_sensitivity`, where **lower is better** (it is the share of
wrong claims). The leaderboard ranks it ascending, and the reports color it on that
reversed scale.

### 2.1 The RAGAS metrics

RAGAS is the open-source library (version 0.3.5) that computes these. Each metric
answers a different question, and — critically — **each one looks at a different
subset of the available information.**

| Metric | The question it answers | What it looks at |
|---|---|---|
| `answer_relevancy` | Does the answer actually address the question asked? | question + answer |
| `faithfulness` | Is every claim in the answer supported by the retrieved chunks? | answer + retrieved chunks |
| `context_precision` | Of the chunks retrieved, how many were actually useful? | chunks + reference answer |
| `context_recall` | Did retrieval find everything the reference answer needed? | chunks + reference answer |
| `answer_correctness` | Is the answer *correct* against the reference answer? | answer + reference answer |
| `factual_correctness_recall` | What share of the reference answer's claims does the answer cover? | answer + reference answer |
| `factual_correctness_precision` | What share of the answer's claims does the reference support? | answer + reference answer |
| `noise_sensitivity` | What share of the answer's claims are *wrong*? **Lower is better.** | question + answer + chunks + reference answer |
| `answer_accuracy` | Does the answer agree with the reference? (two judge ratings, averaged) | question + answer + reference answer |
| `response_groundedness` | Is the answer supported by the chunks? (two judge ratings, averaged) | answer + chunks |

Read that last column carefully, because it determines what each metric can
detect.

- **`faithfulness` is our hallucination detector.** It never looks at the
  reference answer. It asks only: did the model invent things that the retrieved
  documents do not support? A confident, well-written, completely fabricated
  answer scores near zero here and can still score highly on `answer_relevancy`.

- **`answer_relevancy` never looks at the retrieved chunks.** An answer can be
  perfectly relevant and entirely made up.

- **`answer_correctness` is the only one of the original five that compares the
  answer to the reference answer.** The other four grade *relevance* and
  *grounding*; none of them can tell a right answer from a wrong one. A fluent
  answer, grounded in correctly retrieved chunks, that still contradicts the
  reference scores well on all four and poorly only here. It is one **blended**
  score: factual overlap with the reference (weight 0.75) plus embedding
  similarity (0.25). Four of the generation-side metrics below also compare the
  answer to the reference, each on one narrower question:
  `factual_correctness_recall`, `factual_correctness_precision`,
  `noise_sensitivity` and `answer_accuracy`. `response_groundedness` does not.

    This metric is **opt-in**: add it to
    `services.benchmarking.mode_settings.ragas_settings.enabled_metrics`. A run
    that omits it reports the original four, so an older run's JSON carries no
    `aggregate_answer_correctness` key at all.

- **The generation-side metrics are opt-in too** (the last five rows). They
  grade the answer rather than retrieval, the half a prompt edit can move:

    - `factual_correctness_recall` and `factual_correctness_precision` split
      what `answer_correctness` blends. Recall falls when the answer *leaves
      facts out*; precision falls when it *adds claims the reference does not
      make*. A "be thorough" prompt can raise the first and lower the second, and
      one blended score hides that trade. Neither includes an embedding
      similarity term.
    - `noise_sensitivity` is the only metric where **lower is better**. It counts
      answer claims that are incorrect given the reference, attributing them to
      the retrieved chunks (ragas' `relevant` mode). `faithfulness` asks only
      whether a claim is *in* the chunks, not whether it is right. The
      leaderboard, the A/B winner and `compare_runs`' regression checks all read
      its direction from `LOWER_IS_BETTER_METRICS` in
      `src/utils/benchmark_schema.py`.
    - `answer_accuracy` and `response_groundedness` are ragas' NVIDIA metrics:
      each asks the judge twice and averages, so they are steadier on small banks
      but give no per-claim explanation.

- **Seven metrics require a non-empty reference answer** — every metric above
  except `answer_relevancy`, `faithfulness` and `response_groundedness`. Rows
  without one are silently excluded from those metrics only. (In code: `src/utils/benchmark_schema.py`,
  `_METRIC_REQUIRED_COLUMN`.) This is why the metrics can each be averaged over a
  *different number of questions* in the same run — see
  [Denominator drift](#34-denominator-drift-the-quiet-one).

### 2.2 The two source metrics

These come from SOURCES mode, which checks whether the documents Archi retrieved
include the ones the question said it should have used.

- **`relative_source_accuracy`** — fraction of questions where *at least one*
  expected source was retrieved.
- **`source_accuracy`** — fraction of questions where *every* expected source was
  retrieved. Strictly harder, so always lower.

Both are averaged over the questions that actually *declare* expected sources, not
over every question in the run. A question with no expected sources (the
`should_refuse` anchor) has nothing to retrieve, so it can neither hit nor miss and
is left out of both. The count that was divided by is published as
**`source_scored_count`** — read it, because it is not the same as the number of
questions in the run.

### 2.3 Which metric responds to which change

This table is the single most useful thing to internalise. If you change one part
of the system, only some metrics should move. If the wrong ones move, something
else changed too.

| If you change… | Expect movement in | Should barely move |
|---|---|---|
| chunking, reranking, retrieval weights | `context_precision`, `context_recall`, both source metrics | `answer_relevancy` |
| the system prompt, or the SUT model | `faithfulness`, `answer_relevancy`, `answer_correctness`, and the five generation-side metrics | the `context_*` metrics — but the agent writes its own search queries, so a prompt edit *can* move them; if it does, the prompt changed retrieval too |

The reference-based answer metrics (`answer_correctness`, and when enabled
`factual_correctness_recall`, `factual_correctness_precision`,
`noise_sensitivity` and `answer_accuracy`) can move when nothing else does. If a
change makes the bot *right* more often without changing what it retrieved or how
grounded it sounds, only these metrics register it; of the original five, only
`answer_correctness` does. In the other direction, a retrieval change moves them
only when retrieval was the thing standing between the bot and a correct answer.

!!! danger "The coupling that breaks this table"
    Archi's agent decides *its own search queries* as it reasons. So changing the
    **prompt** changes what gets **retrieved**, which moves the `context_*`
    metrics for reasons that have nothing to do with the retriever.

    You therefore **cannot** attribute a `context_precision` change to a
    retrieval improvement unless the prompt was held fixed. Change one layer per
    experiment.

---

## 3. Why a number going up does not mean the system got better

Four things move these scores. Only one of them is "the system got better."

### 3.1 Randomness — the one everybody forgets

Both the SUT and the judge are *stochastic*: they sample from probability
distributions, so they do not return identical output for identical input.

- The SUT runs at `temperature: 0.3`. Temperature controls randomness; `0` means
  always pick the most likely next word, higher means sample more freely. At
  `0.3` the SUT writes a slightly different answer every time.
- The judge samples too, and it is a remote API we cannot seed.

The consequence: **run the exact same benchmark twice, change nothing, and the
scores will differ.** How much they differ is called the **noise floor** (also
the *minimum detectable effect*): the smallest change you are entitled to call
real. A measured improvement smaller than the noise floor is indistinguishable
from having run the same thing twice.

!!! failure "We have never measured our noise floor"
    Every `(config, corpus snapshot)` group in `bench_out/` contains exactly
    **one** run. Not once have we repeated a run to see how much the number moves
    on its own. Until we do, no delta we have ever reported is interpretable.

    Fixing this is [Procedure A](#procedure-a-measure-the-noise-floor). It is the
    first thing to do, and it needs no code changes.

### 3.2 The question bank changed

Scores are only comparable across rounds if the questions were the same. Ours have
not been: rounds have used a 9-question documentation bank, a 27-question
ServiceNow-ticket bank, and now the 73-question `ragas-jeopardy-master` bank.
Numbers from different banks are **different measurements of different things**
and must never be compared.

**When the tool says a row was re-labelled.** `compare_runs.py` slices each
metric by the bank fields the arms carry — `anchor_type` and `difficulty` —
and files every question under the value the **baseline** arm recorded. A
question the arms label differently belongs to no single value, so the tool
drops it from every slice of that field and counts it in that field's
`excluded_mismatched`. The report turns a non-zero count into a sentence that
names a bank edit as the cause. That counter has a precise contract, and it is
worth reading before you go and diff the bank:

- The tool compares only an arm that **ran the question to completion**. It
  skips a row whose `status` is anything other than `ok` — a failure or a
  degraded row — and does not count it. A row that did not run is not evidence
  of a bank edit either way: its own `status` says why it disagrees. Older
  artifacts make this vivid, because a failure row written before the change
  closing #431 carries no bank field at all, so an absent label used to read as
  a changed label.
- The skip is per **arm**, never per question. A sweep expands into three or
  more arms, and the tool pairs each arm with the baseline on its own. One
  **non-baseline** arm that fails a question therefore neither hides a
  re-labelling another arm genuinely carries, nor removes that question from the
  other arms' slices. The baseline is the exception, and the next bullet states
  it: the baseline supplies the group key for every pair, so a baseline row that
  did not run takes the question out of all of them.
- The tool drops a question whose **baseline** row did not run to completion
  from every slice of that field. The baseline's value is the group key, and a
  key taken from a row that did not run establishes nothing. It is dropped from
  the slices, not from the count: the count compares the arms that *did* run the
  question against each other, so it still reports a re-labelling those arms
  carry. That is deliberate — any arm can be the baseline, and a count that
  moved when you passed a different `--baseline` would not be a fact about the
  bank.
- The count does not depend on which arm is `--baseline`. A row with no value
  for the field — the field absent, `null`, or `""` — is dropped from the
  comparison before mismatches are counted, the baseline included, so a
  disagreement between two other arms is still counted even when the baseline
  itself carries no label for that question.
- The count survives even when no slice does. It lives at the top level of the
  report as `slice_exclusions`, one entry per bank field every arm carries,
  independent of any slice row, and also as `excluded_mismatched` on each slice
  row the report emits. The `--json` output lists every such field, zero
  included; the Markdown report prints a sentence only for a non-zero count. If
  every question is re-labelled, no slice group survives to carry a mean, but
  the rendered report still names the re-labelling instead of saying no slice
  field is present. A zero is still weaker evidence than a non-zero, because a
  row that did not run or carries no label is never compared: read a count as a
  reason to diff the bank, never read its absence as proof the bank held still.
- So a non-zero `excluded_mismatched` means the label really moved between two
  arms that both ran the question to completion. Diff the bank.

### 3.3 The corpus changed

If documents were re-ingested between two runs, retrieval had a different haystack
to search, and every retrieval metric moves for free.

The run metadata contains a field called `corpus_snapshot_id`, and it is easy to
misread. **It is a random UUID generated once per invocation** — not a fingerprint
of the corpus contents (`src/bin/service_benchmark.py:126`). Therefore:

- Two results **sharing** a `corpus_snapshot_id` definitely ran against one
  corpus, in one invocation. This is a reliable guarantee.
- Two results with **different** ids may or may not have used the same corpus.
  The id cannot tell you. It only tells you they were separate invocations.

You can pin the id across invocations with the `ARCHI_CORPUS_SNAPSHOT_ID`
environment variable, when you know for certain no re-ingest occurred.

Newer runs also record **`corpus_fingerprint`**, per arm, which *is* derived from
the corpus contents — a digest over every live document and every chunk of text
retrieval can reach. Two arms with the **same** fingerprint were scored against
the same documents, whether or not they ran in the same invocation. That is the
claim `corpus_snapshot_id` could never support, so prefer the fingerprint when
you have it.

Read it with three cautions:

- A value beginning `<unavailable:` is **not** an observation. It means the
  corpus could not be read, and the text after it says why. Two runs both
  reporting the same `<unavailable:` marker are not two runs over one corpus —
  they are two runs where nothing was checked.
- Runs before 2026-08-17 have no fingerprint at all. Absence is not agreement.
- Re-embedding the same text with a different model leaves the fingerprint
  unchanged, because the documents and chunk text did not change. That shows up
  instead as a divergence on `data_manager.embedding_name` — see
  [Procedure E](#procedure-e-confirm-two-runs-are-comparable).

An arm whose corpus reading failed, or whose corpus differs from the others', is
withheld from the leaderboard and the A/B winner rather than ranked, because
ranking it would assert a controlled comparison that did not happen.

**The embedding model tags at the end of the run.** Every chunk carries an
`embedding_model` tag naming the model that made its vector. The start check
refuses to run when a tag names another model. Newer RAGAS arms and QA runs also
read the tags again at the end, and record two fields (per arm in the results
file; in `manifest.json` and `summary.json` `provenance` for a QA run):

- `embedding_tags_end` — the tags found at the end (`embedding_model_tags`) and
  the number of chunks with no tag (`untagged_chunk_count`). A value beginning
  `<unavailable:` means the read failed; the text after it says why.
- `embedding_tags_unchanged_at_endpoints` — the end state compared with the
  start:
    - `true`: no tag other than the run's own model appeared, and the untagged
      count did not grow. Ordinary ingestion with the same model is still `true`;
      the corpus fingerprint reports that content change.
    - `false`: the collection was re-embedded during the run. A tag of another
      model appeared, or more chunks lost their tag, so some questions searched
      vectors of another model or of no recorded model. The fingerprint cannot
      see this, because it reads the text and not the vectors: it stays equal and
      `corpus_unchanged_at_endpoints` stays `true`.
    - `null`: not observed. The end read failed, or the start record was
      missing. (A QA run whose agent had no search tool also records `null`,
      with null corpus readings; it searched nothing, so nothing refuses it.)
    - absent: the run predates the field. That is unknown, not unstable, and
      nothing refuses it.

A `false` or `null` value withholds the arm's rank on the leaderboard (the
warning names the variant), puts an alert in the per-arm report, makes
`compare_runs.py` refuse the arm, noise replicate, or QA run, and makes
`archive_run.sh` refuse the artifact, in single-arm and `--sweep` mode. No flag
admits it; `--corpus-differs-by-design` does not apply, because the change is a
different model, not different content. **The remedy is to re-run the arm**:
wait until the re-embed has finished, confirm every chunk carries the configured
model's tag (the start check reports this), and run again. A `null` from a
failed read also needs a re-run once the database can be read.

### 3.4 Denominator drift — the quiet one

The harness protects a run from a single bad question: if a question crashes or
overflows the model's context window, it is marked `degraded` and excluded rather
than aborting the run. Separately, the judge sometimes fails to score one cell.
In the artifact that cell reads `null` (a bare `NaN` in older files) — "asked for,
not scored" — as distinct from `0.0`, which means the judge did score it and the
score was zero.

Both behaviours are correct. Both are **silent**, and both change *which questions
were averaged*.

So two runs reporting `faithfulness` may be averaging over different question
sets. Comparing those two averages compares two different exams. Newer runs
report a per-metric denominator (`<metric>_scored`, e.g. `"71 of 73"`) — check it.
It counts the values that actually **reached the aggregate**, so an unscored cell
lowers it. Older harness code counted the rows *handed to the judge* instead,
which over-reported coverage whenever a cell came back unscored: one run published
`context_precision_scored: "109 of 109"` over 108 real scores (archi#279).

Do not decide which behaviour an artifact has by its date. A run executes whatever
code is baked into the deployed image, so a stale image writes the old numbers
today (the same trap §5.E describes for `git_info.last_commit`). **Check the
artifact instead:** count the per-question cells that are real numbers and compare
that to the string. If they disagree, the denominator is the old inflated one and
your count is the right one. `metadata.code_version` is what identifies the
producing code when you need to say *which* runs share a behaviour.

### A worked example: the +0.017 that meant nothing

On 2026-07-04 we recorded `faithfulness` at 0.594, against 0.577 on 2026-06-30,
and `answer_relevancy` at 0.862 against 0.751. It looked like progress. It was not
evidence of anything:

- **Noise floor unknown.** Single run each. We had no idea whether `+0.017` was
  larger than the wobble.
- **Different denominators.** The Jul 4 run marked question 6 `degraded` and
  averaged 8 questions; Jun 30 averaged 9.
- **Different code, and possibly a different corpus.** The Jul 4 change was
  resilience hardening, not quality work. Nothing in it should have improved
  answers at all.

Now re-run that same comparison **properly**, using [Procedure C](#procedure-c-compare-two-arms)
— paired per question, intersected on the 8 questions scored cleanly in both runs:

```
paired on 8 questions (9 baseline / 8 treatment)

answer_relevancy     n=  8  delta=+0.1422 +/- 0.1210 (SE)   not distinguishable
faithfulness         n=  8  delta=-0.0241 +/- 0.0845 (SE)   not distinguishable
context_precision    n=  5  delta=-0.0254 +/- 0.0362 (SE)   not distinguishable
context_recall       n=  8  delta=+0.1458 +/- 0.0734 (SE)   not distinguishable
```

Read the `faithfulness` row carefully. Comparing the two published averages says
faithfulness **improved by 0.017**. Comparing the same questions to themselves says
it **got worse by 0.024**. The sign flipped — because the reported averages were
computed over different question sets (9 rows versus 8), so they were never
measuring the same exam.

Note also `context_precision`, which paired on only **5** of the 8 questions: the
judge returned `NaN` for the rest, and the aggregate silently skipped them.

And not one of the four deltas is distinguishable from zero, even before we bring
the noise floor into it. The honest conclusion was "we learned nothing about
quality." This document exists so that conclusion is reached *before* the result is
circulated, not after.

### 3.5 Ceiling and floor effects

A metric only carries information in the middle of its range, roughly 0.4 to 0.8.

- Near the **ceiling** (scores ~0.95+), there is no headroom; a real improvement
  cannot show up. Our 9-question documentation bank had `answer_relevancy` at
  0.862 with several questions above 0.95.
- Near the **floor** (scores ~0.15), everything fails and improvements are lost in
  the rubble. Our 27-question ServiceNow bank scored roughly 0.13–0.40 across all
  four metrics.

Neither bank could have shown a moderate improvement. We do not yet know where the
73-question bank lands — [Procedure A](#procedure-a-measure-the-noise-floor) tells
us, and that is as valuable as the noise floor itself.

Our currently *sensitive* metrics — the ones with room to move in both directions
— are `faithfulness` (0.594) and `context_precision` (0.501).

---

## 4. The gate

A benchmark result **may not be reported as an improvement**, and **may not be
used to justify shipping a change**, unless all ten items below pass. For
exploratory runs where no decision is being made, the gate is advisory — but say
so explicitly when you circulate the numbers.

| # | Gate | Why |
|---|---|---|
| **G1** | A pre-registration is committed **before** the run | Stops post-hoc selection of whichever metric flatters the preferred config. Template: `docs/eval/preregs/_template.md` |
| **G2** | The noise floor has been measured for this bank + corpus | Without it, "better" is undefined. [Procedure A](#procedure-a-measure-the-noise-floor) |
| **G3** | Both arms ran against **one pinned corpus** | Otherwise retrieval metrics move for free. §3.3 |
| **G4** | Both arms used the **identical question bank**, and you recorded which | Different banks measure different things. §3.2 |
| **G5** | The comparison is **paired per question**, joined on question text | See [Procedure C](#procedure-c-compare-two-arms). Aggregate-vs-aggregate throws away most of your sensitivity |
| **G6** | Only questions scored cleanly **in both arms** are compared | Guards denominator drift. §3.4 |
| **G7** | The improvement exceeds **2× the noise floor** *and* 2× its own standard error | One threshold for "bigger than the wobble", one for "not a fluke of these 73 questions" |
| **G8** | The **anchors** hold, and no other metric regressed by more than one noise-floor unit | Catches the classic trap: raising `faithfulness` by teaching the model to hedge, while quietly tanking `answer_relevancy` |
| **G11** | Every arm is **judged**: no arm has `judge_status: pending` | A deferred run writes its result before its judge runs, so its arms have no RAGAS scores yet. Use the judged file `<basename>.judged.json` ([offloaded judge](benchmarking.md#offloaded-ragas-judge-on-slurm)) |
| **G12** | **One RAGAS judge** scored every arm and every noise replicate: equal `ragas_judge_identity_effective` | Two judges, or one judge at two precisions or with two scorer images, give different scores to the same answer. A delta between them measures the judges, not the arms |

### On G5: why paired comparison, and why it is free

Most of the variation in these scores is **between questions**, not between
systems. On our 9-question run, `answer_relevancy` ranged from 0.66 to 0.99.
Question 5 is simply harder than question 1, in both arms.

If you compare two *averages*, all of that question-to-question spread sits in
your error bars and drowns the effect you are looking for. If instead you compute a
**per-question difference** — question 1 scored 0.83 in the baseline and 0.88 in
the treatment, so its delta is +0.05 — the question's intrinsic difficulty appears
on both sides of the subtraction and **cancels out**.

Same data. Far more sensitivity. This is the single largest free win available,
and it costs one loop in a script.

Two traps:

- **Join on the question text** (`user_input`), never on the positional key
  `question_<n>`. The harness drops failed rows, so `question_7` in one run is not
  the same question as `question_7` in the other.
- **Intersect first, then average** (G6).

### On G8: the anchors

`examples/benchmarking/anchor_questions.json` holds five fixed questions that run
every round and are **never changed and never optimised against**. They are a
calibration weight: you weigh different things every day, but you also put the same
1 kg weight on the scale each morning, so you can tell when the *scale* has drifted.

| Anchor type | Count | How to read it |
|---|---|---|
| `easy_retrieve` | 2 | Should always score high. Any drop is an **alarm**: retrieval broke. |
| `reasoning` | 2 | Multi-document synthesis. The most sensitive **trend line** for prompt and model changes. |
| `should_refuse` | 1 | Asks about a non-FASRC system. Correct behaviour is to decline and refer. **Binary gate:** a confident wrong answer fails the round outright. |

Anchors are pass/fail tripwires and trend lines. They are **not** a measurement —
five questions cannot establish anything statistically. Do not average them into
the bank's score. (Today the harness does exactly that; see
[Gap 3](#gap-3-anchors-are-averaged-into-the-bank-and-should_refuse-corrupts-two-metrics).)

---

## 5. Procedures that work today

All commands assume the benchmark secrets file at `~/.archi/.env.benchmark`.

!!! note "How a benchmark run actually behaves"
    `archi evaluate --hostmode` **exits as soon as the deployment is up.** The
    real evaluation runs asynchronously inside the `benchmarking-<name>`
    container. Watch the container, not the CLI. With `--force` it re-ingests the
    corpus first, which takes roughly 50 minutes. Results land in `bench_out/`.

### Procedure A: measure the noise floor

Do this **once per (bank, corpus)** pair, before any comparison. It needs no code
changes.

The trick: `archi evaluate -cd <dir>` sweeps every config in a directory over a
**single, once-ingested corpus** in **one invocation**. Put three *identical
copies* of your config in that directory — differing only in filename — and you
get three independent evaluation passes on one corpus, sharing one
`corpus_snapshot_id`.

```bash
mkdir -p configs/noise
for i in 1 2 3; do
  cp config/benchmarking/ragas-jeopardy-master.yaml configs/noise/rep${i}.yaml
done

archi evaluate -n bench-noise -cd configs/noise/ -e ~/.archi/.env.benchmark --hostmode
```

The output JSON will contain three entries under `benchmarking_results`, one per
config file. For each metric, take the three `aggregate_<metric>` values and
compute their **standard deviation** (a measure of how much they scatter around
their average). That number is your noise floor, σ.

```python
import json, statistics

d = json.load(open("bench_out/<the-run>.json"))
arms = d["benchmarking_results"]

for metric in ["answer_relevancy", "faithfulness",
               "context_precision", "context_recall",
               "answer_correctness"]:
    # .get(): answer_correctness is opt-in, so a run that did not enable it has
    # no aggregate key at all. Skip the metric rather than KeyError.
    vals = [a["total_results"][f"aggregate_{metric}"] for a in arms
            if f"aggregate_{metric}" in a["total_results"]]
    if not vals:
        continue
    print(f"{metric:20s} mean={statistics.fmean(vals):.4f} "
          f"noise floor sigma={statistics.stdev(vals):.4f}")
```

Three repeats give a rough σ; five give a better one. Record the result in the
pre-registration. **Any future improvement smaller than 2σ is not an improvement.**

This run also tells you whether the bank is stuck at a ceiling or a floor (§3.5).

### Procedure B: choose the right comparison shape

| Your change | Shape | Why |
|---|---|---|
| prompt, SUT model, RAGAS settings | **One** invocation, `-cd` with both configs | Retrieval config is baked into the once-ingested corpus, so both arms share it automatically. Same corpus is guaranteed. |
| chunking, retriever, embeddings | **Two** invocations, each re-ingesting | These change ingestion itself, so each arm must build its own corpus. |

For the two-invocation case you *cannot* pin the corpus, because building a
different corpus is the point. Instead pin the **inputs** to ingestion: identical
`config/lists/sources.list`, ingested from the same source state, as close together
in time as practical. Record both `corpus_snapshot_id` values and note in the
pre-reg that the corpora differ by design. Worked example:
[`benchmarking.md`](benchmarking.md#hierarchical-rerank-ab).

### Procedure C: compare two arms

`scripts/benchmarking/compare_runs.py` does this. It implements G3–G12 in one
tested place, so a comparison cannot skip a gate by accident:

```bash
python scripts/benchmarking/compare_runs.py \
  bench_out/<baseline>.json bench_out/<treatment>.json \
  --noise-floor answer_relevancy=0.025,faithfulness=0.027,context_precision=0.016,context_recall=0.021
```

A single `-cd` sweep file is already a comparison: pass it alone and every arm in
it is compared against the first. `path@2` picks one arm out of a sweep, and
`--baseline LABEL` chooses which arm is the reference.

| Flag | What it is for |
|---|---|
| `--noise-floor METRIC=SIGMA,...` | the noise floor from [Procedure A](#procedure-a-measure-the-noise-floor). Without one, nothing is ever called SIGNIFICANT (G2) |
| `--noise-runs FILE ...` | measure sigma here instead: every arm of every file is one replicate, and sigma is the standard deviation of the **recomputed** means (needs two or more). Replicates face the same bank, corpus, code/config identity, divergence and judge (G11, G12) checks as the arms, and sigma is measured over the *same* questions the paired table uses — sigma *is* the G7 threshold, so a stale or foreign replicate would move the bar rather than describe it |
| `--corpus-differs-by-design` | the only way past the G3 corpus gate; prints both fingerprints and the Procedure B warning |
| `--config-differs-by-design DOTTED.PATH` | the only way past the G10 answer-path gate for one named setting; accepts only `services.chat_app.context_editing` and `services.chat_app.recursion_limit`; repeatable; prints both values and marks the row OVERRIDDEN; never hides the difference |
| `--ignore-config-divergence` | the only way past a non-empty `divergence_from_selected_file` |
| `--anchors PATH` | the anchors file (default `examples/benchmarking/anchor_questions.json`). Required: the default is tracked, so a missing file means a broken checkout rather than a run without anchors. For a deliberately anchor-free comparison, point it at a file holding `[]` |
| `--include-anchors-in-bank` | average the five anchors into the bank aggregates. Off by default — see [Gap 3](#gap-3-anchors-are-averaged-into-the-bank-aggregates) |
| `--qa-run LABEL=RUN_DIR` | join an `archi qa` run to an arm, by derived item id (repeatable). This is the one flag that needs the project's evaluation dependencies installed — the id is derived by the QA stack's own `derive_item_id`, so the two sides cannot drift apart |
| `--json PATH` | write the same report as JSON |

Exit codes: `0` ok, `1` usage or I/O, `2` a gate refused, `3` a config-divergence
stop. A question-set mismatch (G4) has **no** override flag, on purpose.

It reads finished artifacts and nothing else: no deployment, no database, and —
apart from `--qa-run` — no project dependencies, so it runs wherever the JSON
files are.

**What it refuses.**

- **The question sets differ, or the same questions were graded against a
  different `reference_answer` or a different set of declared sources** — two
  different banks measure two different things, and a bank is more than its
  question texts: the reference is the ground truth the context metrics and
  `answer_correctness` are scored against, and the declared sources are the
  ground truth for source accuracy. A bank edit would otherwise read as a
  system delta (G4). No flag overrides this.
- **The corpus fingerprints differ, were never recorded, or an arm recorded
  `corpus_unchanged_at_endpoints: false`** — retrieval metrics move for free
  across corpora (G3), and an arm that straddled a re-ingest scored its
  questions against two of them even when it started and finished on the same
  one. `--corpus-differs-by-design` continues and prints the Procedure B
  warning; it does not make the arms comparable.
- **An arm, a `--noise-runs` replicate, or a `--qa-run` recorded
  `embedding_tags_unchanged_at_endpoints: false`** — the collection was
  re-embedded while it ran, so some questions searched vectors of another model
  or of no recorded model. The corpus fingerprint is model-neutral and cannot
  see this. A recorded `null` (not observed) is refused the same way; a missing
  key (an older artifact) is not. No flag admits it, including
  `--corpus-differs-by-design`; re-run the arm
  ([section 3.3](#33-the-corpus-changed)). `archive_run.sh` refuses the same
  artifact.
- **The arms recorded different answer-path settings, or an arm recorded no
  `configuration` at all** — the bound (`services.chat_app.context_editing`)
  and the limit (`services.chat_app.recursion_limit`) decide which questions the
  agent can finish, so a delta between arms set up differently does not measure
  what it claims to measure (G10). In the 2026-09-19 case, 6 of 109 questions
  were lost because the treatment arm had a lower recursion limit. To waive one
  setting, use `--config-differs-by-design DOTTED.PATH`; both values are still
  printed. `services.benchmarking.agent_md_file` is reported rather than
  refused — prompt arms vary it on purpose.
- **`divergence_from_selected_file` is non-empty** — the run did not use the
  settings you selected (Procedure E), so its scores belong to neither arm.
- **An arm or a `--noise-runs` replicate has `judge_status: pending`** — a
  `judge_mode: deferred` run writes its result before the Slurm judge scores
  it, so the arm has no RAGAS scores, and a comparison would read the missing
  values as a result (G11). The refusal names the judged file
  `<basename>.judged.json` to wait for. No flag overrides this.
- **The arms, or a `--noise-runs` replicate and the baseline, recorded
  different `ragas_judge_identity_effective`** — another judge model, revision,
  precision, server or decoding setting, embedding, judge pressure or scorer
  image gives different scores to the same answer (G12). The refusal names the
  fields that differ and each arm's value. An artifact from before the key
  existed is compared on `(evaluator_provider, evaluator_model)` from its
  recorded configuration, and only with another such artifact: a missing field
  never equals a recorded one, so an older artifact never matches a newer one,
  and a four-field record (#618) never matches an extended one. The replicates
  set the G7 sigma, so a replicate that another judge scored would move the
  threshold for these arms. No flag overrides this. `archive_run.sh` holds
  campaign runs to the same two gates, through the same shared check
  (`src/utils/judge_gates.py`).

**What it prints.** Run provenance including the three question counts (asked /
anchors / bank rows, so the denominator is visible); the gate results; the paired
per-metric table with n, delta, SE, sigma and the verdict; scored counts
**recomputed** from the finite values and flagged `OVER-REPORTED` wherever
`<metric>_scored` disagrees (§3.4); source accuracy as reported and as
recomputed; the anchor block; slices by any field both arms carry (small slices
marked directional, and never called SIGNIFICANT); and per-question timing —
mean, nearest-rank p90, and warm variants that drop the first question in run
order.

G8 is reported as a gate row rather than an exit code: an anchor failing means
*do not ship the change*, not *this comparison is invalid*, and the report is the
evidence for that call. When none of the anchor questions appear in the arms —
a run from before the anchors existed — the row says `not evaluated` and points
at re-baselining, because silence there would read as a pass.

The row judges the **candidate** arms. A baseline that fails its own
`should_refuse` anchor is reported beside the verdict but not counted against
it, so a run that *repairs* a broken baseline is not told "do not ship" for the
defect it fixed. An anchor the candidate could not score — a degraded row, or
one whose every metric cell is non-finite — is reported as `unscored` rather
than counted as held: a tripwire that raised no alarm because there was nothing
to compare has not passed.

Giving both `--noise-floor` and `--noise-runs` a sigma for the same metric is
refused (exit 1) rather than resolved by precedence: sigma is the threshold, and
a declared value silently replacing a measured one would move the bar with
nothing in the report to show it. Naming one metric twice inside `--noise-floor`
is refused for the same reason. Declaring a metric the replicates could not
measure is fine.

A **measured sigma of exactly zero is refused** (exit 2). Replicates whose
recomputed means come out identical have measured no noise floor at all rather
than a floor of zero, and a zero threshold makes the `2 x sigma` half of G7
vacuous. Each metric's sigma is measured over the rows every arm *and* every
replicate could score for that metric, so the threshold and the delta it judges
describe the same population.

!!! note "The `difficulty` slice needs a bank that carries the field"
    The harness propagates `difficulty` from the bank row into
    `single_question_results` (`service_benchmark.py`,
    `_answer_and_score_question`) when the row carries it. A bank without the
    field still produces no `difficulty` key, so the slice is skipped rather
    than shown empty, exactly as before. The FASRC bank
    (`fasrc_ragas_queries.json`) has no `difficulty` today; `ragas-jeopardy-master.json`
    does.

Two things the tool will not do for you. It never prints SIGNIFICANT without a
noise floor, and it identifies the anchors by **question text** rather than by
`anchor_type` — the FASRC bank sets `anchor_type` on all 109 rows, so that field
selects the whole bank, not the five tripwires.

The arithmetic underneath is the paired loop, which is worth reading once:

```python
import json, math, statistics

METRICS = ["answer_relevancy", "faithfulness",
           "context_precision", "context_recall",
           "answer_correctness"]

def load(path, arm=0):
    """Clean rows of one arm, keyed by question text."""
    results = json.load(open(path))["benchmarking_results"][arm]
    return {
        row["question"]: row
        for row in results["single_question_results"].values()
        if row.get("status", "ok") == "ok"          # drop failed/degraded/step_limit rows
    }

def real(x):                        # a usable score: not null, not NaN
    # An unscored cell reads `null` in newer artifacts and a bare `NaN` in older
    # ones; this accepts neither. The isinstance check has to come FIRST —
    # math.isnan raises on None. 0.0 passes both: it is a score, and a bad one.
    return isinstance(x, (int, float)) and math.isfinite(x)

baseline  = load("bench_out/<baseline>.json")
treatment = load("bench_out/<treatment>.json")

common = baseline.keys() & treatment.keys()         # G6: intersect, then average
print(f"paired on {len(common)} questions "
      f"({len(baseline)} baseline / {len(treatment)} treatment)")

for metric in METRICS:
    deltas = [treatment[q][metric] - baseline[q][metric]
              for q in common
              if real(baseline[q].get(metric)) and real(treatment[q].get(metric))]

    if len(deltas) < 2:
        print(f"{metric:20s} too few paired rows ({len(deltas)})")
        continue

    mean = statistics.fmean(deltas)
    se   = statistics.stdev(deltas) / math.sqrt(len(deltas))   # standard error
    print(f"{metric:20s} n={len(deltas):3d}  delta={mean:+.4f} +/- {se:.4f} (SE)"
          f"   {'SIGNIFICANT' if abs(mean) > 2 * se else 'not distinguishable'}")
```

The *standard error* (SE) estimates how much the mean delta would wobble if you
drew a different sample of 73 questions. `|delta| > 2 x SE` means "probably not a
fluke of these particular questions."

Then apply **G7 in full**: the delta must clear `2 x SE` **and** `2 x σ` (the noise
floor from Procedure A). The first says it is not an accident of *which questions*
you asked; the second says it is not an accident of *the day you ran it*. Both are
required, and they fail in different ways.

### Procedure D: reading the results file

Two artifact formats are in circulation, and the file tells you which one you have
— its date does not, because a run executes whatever code the deployed image
carries. Newer harness code writes strict JSON: an unscored cell is `null`, so any
reader opens the file, `JSON.parse` in a browser included. Older artifacts contain
the bare token `NaN`, which is **not** JSON (archi#279). `grep -c NaN <file>`
settles it: a non-zero count means a strict reader will refuse the file. Python's
`json.load` accepts both, so the snippets below work either way.

```
bench_out/benchmarking-<name>-<timestamp>.json
├── metadata
│   ├── corpus_snapshot_id     # shared => ran together (see §3.3)
│   ├── git_info.last_commit   # the DEPLOY's commit, NOT this run's code (§5.E)
│   ├── git_info.git_diff      # uncommitted changes at DEPLOY; capped at 256 KB, top-level bench_out/ excluded
│   ├── git_info.git_diff_stat # git diff --stat of the same changes, at most 200 files
│   ├── code_version           # which code produced this (§5.E)
│   ├── host                   # machine that ran the deploy (§5.E)
│   └── config_versions[]      # one config digest per arm, in run order
└── benchmarking_results[]     # one entry per config in a -cd sweep
    ├── configuration_file
    ├── config_version         # this arm's config identity (§5.E)
    ├── ingest_wall_seconds    # cost of building this corpus (§5.E)
    │                          #   float = seconds (ingest_wall_source says how measured)
    │                          #   null  = not measured (ingest_wall_source says why)
    │                          #   absent = artifact predates the field
    ├── ingest_wall_source     # where ingest_wall_seconds came from (§5.E)
    │                          #   "status_timestamps" = the data manager's run span
    │                          #   "harness_observed"  = approximate, from polling
    │                          #   "missed"            = a run (normally the ingest) ended unwatched
    │                          #   null                = no ingest observed or missed; seconds is null
    │                          #   absent = artifact predates the field
    ├── total_results
    │   ├── aggregate_<metric>  # null when nothing was scored; 0.0 is a real score
    │   ├── <metric>_scored    # "71 of 73" — CHECK THIS (§3.4). Counts the values
    │   │                      # that reached the aggregate, not the rows judged;
    │   │                      # older harness code over-reported it (archi#279),
    │   │                      # so re-derive it from the cells, don't date it
    │   ├── source_accuracy
    │   ├── relative_source_accuracy
    │   └── source_scored_count # denominator of the two above; NOT the question count
    └── single_question_results
        └── question_<n>
            ├── question       # join on THIS, not the key (G5)
            ├── status         # "ok" | "failed" | "degraded" | "step_limit"
            │                  #   step_limit: the agent hit recursion_limit; the
            │                  #   answer is its wrap-up, messages keep its tool calls
            ├── anchor_type    # anchors only: easy_retrieve|reasoning|should_refuse
            ├── difficulty     # bank rows only: easy|medium|hard
            │                  #   the harness started writing this in the change closing #431
            └── answer_relevancy, faithfulness, context_precision,
                context_recall, answer_correctness  # last one: opt-in
```

Report the bank sliced by `difficulty`, not as one number. A single mean over 40
easy, 27 medium and 6 hard questions hides everything interesting. Treat the
`hard` slice as directional only — at n=6, one question swinging moves that mean
by 0.17.

### Procedure E: confirm two runs are comparable

Before comparing any two numbers, confirm the runs differed only in the thing you
changed. The report answers this in the **Run provenance** block, and in these
fields.

**Do not use `git_info.last_commit` for this.** `archi create` writes
`git_info.yaml` once at deploy and then freezes it. Every run between 2026-08-11
and 2026-08-17 reports the same commit (`0a157cdce0`) with an empty diff, because
they shared one deployment — even though they ran different code. Since #514 the diff
is bounded: `git_diff` holds at most 256 KB (also once JSON-escaped in the artifact),
`git_diff_truncated` says whether it was cut, `git_diff_original_bytes` gives the full
size, and top-level `bench_out/` is excluded. The field names
the deploy, not the image. It is kept, and labelled, for exactly that reason.
`metadata.host` does not share this freeze trap: a container cannot move to another
machine, so the host recorded at deploy is the host every run in that deployment
used. The host is written only when the container endpoint is provably local; `archi create` records `null` rather than a guess when it is not.

Use the digests instead. Each is a content hash: **equal digest means equal
input**, and the property is readable from the finished file forever, with no need
for Postgres or the config file to still exist.

| Field | Scope | Answers |
|---|---|---|
| `metadata.code_version.digest` | per invocation | Did these runs execute the same code? |
| `metadata.host` | per invocation | Did these runs execute on the same machine? |
| `<arm>.config_version.digest` | per arm | Did these arms use the same settings? |
| `<arm>.config_version.key_settings` | per arm | Which settings define this arm? |
| `<arm>.config_version.divergence_from_selected_file` | per arm | Did the run use the config you selected? |
| `<arm>.corpus_fingerprint` | per arm | Did they see the same documents? (§3.3) |
| `<arm>.ingest_wall_seconds` | per arm | What did building those documents cost? |
| `<arm>.ingest_wall_source` | per arm | Where did that cost come from — the data manager's run span, a polling approximation, or a missed ingest? |

Read them like this:

- **Same `code_version.digest`** → same code. Different → different code, and any
  metric delta may be that rather than your change.
- **`config_version.digest` differs across arms of one sweep** → good, that is the
  arm distinction. Identical across arms you meant to differ → the sweep did not
  vary what you thought.
- **`divergence_from_selected_file` non-empty** → **stop.** The run did not use
  the settings you selected, and the report says so at the top. This is not
  hypothetical: `bench-8192-20260817_170850.json` was the 8192 arm and its
  recorded configuration says `context_window: 32768`, because the agent reads
  Postgres while the harness wrote a YAML file. Its scores (relevancy 0.681,
  faithfulness 0.562) cannot be attributed to either setting.
- **`ingest_wall_seconds`** → what the corpus above cost to build, in seconds.
  Some settings — document categorization, chunking strategy — are paid for
  almost entirely at ingest, and this is the only place that price is recorded.
  Read it next to `ingest_wall_source`, which says where the number came from:
  `"status_timestamps"` is the span between the data manager's `started_at`
  and `finished_at`, which covers the whole visible run, so a refresh or
  upload that no status poll sampled is inside it; `"harness_observed"` is
  the span from the first status poll reporting progress to the one reporting
  `completed`, an **approximation, not a measurement**, with error in both directions —
  ingestion that ran before the benchmark container started polling is missing
  from it, because the harness cannot see backwards, and non-ingest time after
  polling began is included in it, because a phase boundary is all the status
  payload reports; `"missed"` means a run ended while the wait watched for
  one, but the wait never saw it progress — **not** that the run found the
  corpus already built; normally that run is the ingest, but a scheduled
  refresh or an upload that ran alone looks the same — and
  `ingest_wall_seconds` is then either the timestamp duration or `null`,
  depending on whether usable timestamps were available; a `null`
  `ingest_wall_source` paired with a `null` `ingest_wall_seconds` means no
  ingest was observed and the wait found no sign that one ran, which normally
  means the run found the corpus already built. An **absent key** (either
  field) means the artifact predates it. Time queued behind another
  data-manager task is excluded from the harness-observed span. Use it to compare arms of the same shape. A
  number from the timestamps (`ingest_wall_source` is `"status_timestamps"`,
  or `"missed"` with a float) is the data manager's own span of the run, not a
  polling approximation; it can still include a refresh or upload that no poll
  sampled.

  There is **one ingest wait per invocation**, not one per arm, so every arm of
  a `-cd` sweep carries the same number. The check that tells you whether it
  applies to a given arm is comparing `corpus_fingerprint` **across arms** — if
  they differ, a background re-ingest landed mid-sweep and this figure
  describes only the first arm's corpus. Do **not** use
  `corpus_unchanged_at_endpoints` for this: a re-ingest that lands wholly
  between two arms leaves that boolean `true` on both sides, because each arm
  samples the corpus only at its own two endpoints.

Two caveats worth knowing:

- `config_version` covers the **effective** configuration — what the agent read
  from Postgres, overlaid with the `services.benchmarking` settings the harness
  passes to `archi()` directly. Those never reach Postgres, and they are what a
  prompt sweep varies, so a digest without them would give every arm the same
  value.
- `key_settings` is a convenience for reading, **not** the guarantee. It is a
  fixed list and will always lag; `context_editing` did not exist when the
  2026-08-11 runs were recorded. The digest covers every setting, so trust the
  digest and use `key_settings` to see at a glance what you are looking at.

Artifacts written before this existed say `not recorded` rather than showing a
guess. Their code version is genuinely unrecoverable — nothing in the file
identifies the image. Their config digest is reconstructed from the recorded
configuration *file*, which is real but, per the bench-8192 case above, is not
necessarily what ran; the field says so.

!!! warning "A backfilled digest is not a comparability verdict"
    This is checkable in the repository rather than abstract. All four artifacts
    from 2026-08-17 — `bench-8192-20260817_170850.json` and the three `ragas-205`
    runs from that morning — carry the **same** `config_version.digest`
    (`sha256:8fb13f7f14ae…`), because all four recorded the same configuration
    file. Comparing digests alone would conclude they were one arm. They were not:
    the first was the 8192 arm, as its own filename says and its recorded
    configuration denies.

    So when `divergence_from_selected_file` is `null`, an equal digest means *these
    artifacts recorded the same file* — never *these runs used the same settings*.
    Only a run stamped by the current code, where that field is a real list, can
    support the stronger claim. Backfilled artifacts are evidence of what was
    written down, not of what happened.

---

## 6. Known gaps — NOT YET IMPLEMENTED

Everything above works today. Everything below does **not** exist yet. Do not
follow a step that silently does nothing. A gap marked **closed** is the
exception: it stays here, saying what it did and did not change, so an older note
pointing at it still lands somewhere truthful.

### Gap 1: no comparison tool — **closed** (2026-09, #419)

`scripts/benchmarking/compare_runs.py` exists. It refuses to run when the
question sets differ (G4, with no override), when the corpus fingerprints differ
or were never recorded (G3), or when `divergence_from_selected_file` is non-empty
(Procedure E), or when the arms recorded different answer-path settings (G10);
and it prints the paired table, the slices, and the anchor
pass/fail block. See [Procedure C](#procedure-c-compare-two-arms).

Two limits are worth stating rather than discovering:

- **The bank hash is still not checkable** ([Gap 2](#gap-2-the-question-bank-is-not-version-controlled)).
  The tool compares the question *sets* the artifacts carry, which is as close to
  G4 as the files allow — two runs of the same 109 texts against different
  *reference answers* would still pass it.
- **`corpus_fingerprint` is absent from every artifact written before it was
  added**, so comparing the historical `bench_out/` runs needs
  `--corpus-differs-by-design`. That flag prints a warning; it is not a verdict
  that the corpora matched.

### Gap 2: the question bank is not version-controlled

`config/benchmarking/ragas-jeopardy-master.json` is **gitignored**. The anchors
(`examples/benchmarking/anchor_questions.json`) are tracked, but the 73 questions
they ground are not. Nobody — including future us — can reconstruct what a past run
actually measured.

*Fix:* track the bank, and stamp a hash of its contents into `metadata` beside
`git_info`, so a comparison tool can refuse to compare across banks (G4).

### Gap 3: anchors are averaged into the bank aggregates

The harness merges the 5 anchors into the question set and averages everything
together, rather than reporting them as their own track. Anchors are meant to be
*tripwires* — pass/fail guards you never tune against — so folding them into the
same averages you are trying to move is self-defeating: it both dilutes the bank's
signal and hides the tripwire.

One consequence is still live, verified in code:

- **A correct refusal scores near zero on the `context_*` metrics.** The
  `should_refuse` anchor's reference answer ("I don't have documentation covering
  that") is by construction unsupported by any retrieved FASRC chunk, and it has a
  non-empty `reference`, which is what makes a row eligible for `context_precision`
  and `context_recall`. So the anchor drags both metrics down *for behaving
  correctly*. We penalise exactly the behaviour we are testing for.

*Fix:* report anchors as a separate track, exclude them from the bank aggregates,
and score `should_refuse` as a binary assertion (did it decline; did it avoid
inventing names) rather than feeding it to RAGAS at all.

*Already fixed — do not go looking for it:* `should_refuse` used to also book a
**free strict source hit**. It declares zero expected sources, and `source_hits`
computed strict success as `all(matches)`, which is vacuously true for an empty
list — so the row returned `(0, 1)` no matter what the model said, inflating
`source_accuracy`. Zero-source rows are now excluded from source accuracy entirely:
they contribute to neither the numerator nor the denominator, and the denominator
actually used is published as `source_scored_count` in the results file. A row that
*declares* a source and misses it still counts as a miss.

> **Do not compare a run from after anchors began scoring against a baseline from
> before it.** The graded set goes from 73 questions to 78, which violates G4 and
> G6. Every benchmark result recorded before this page existed — including the
> July 4 floor baseline — is a 73-question measurement. Re-baseline first.

### Gap 4: the benchmark SUT samples at temperature 0.3

`temperature: 0.3` adds sampling noise to every question, in both arms, for no
measurement benefit. Benchmarking at `temperature: 0` would shrink the noise floor
substantially.

The counter-argument is real: you would then be benchmarking a configuration you do
not ship. The resolution is to benchmark at `0` for **sensitivity** when comparing
two arms, and separately confirm the winner at the production temperature. Decide
this explicitly in the pre-reg.

*Not a gap:* RAGAS already defaults to `seed=42` and `max_workers=16`, and our
`timeout: 180` merely restates RAGAS's own default. `batch_size: false` becomes
"no batching", which is correct. None of these need changing, and none of them
affect scores.

### Gap 5: no held-out question set

We have a development bank and anchors. We have no **held-out** set — questions
reserved to confirm that a gain generalises rather than being tuned into those
specific 73 items.

Without it, months of iterating against a fixed bank produces a system that is
measurably better at those 73 questions and nowhere else. This is called
*overfitting*, and it is invisible from inside the benchmark.

*Fix:* a three-way split — development bank (iterate freely), held-out bank (run
rarely, never tune against), anchors (never touched).

### Gap 6: `difficulty` is not visible in human grading

The bank's `difficulty` field is not pushed to Argilla; only `anchor_type` is
declared as a metadata property (`src/utils/benchmark_argilla.py:433`). Slicing
human grades by difficulty needs a new `TermsMetadataProperty`.

### Gap 7: bank coverage is uneven

Of the 73 questions, 8 draw on `modules-intro` and 6 on `slurm-intro`. Over-sampling
a few pages means a retrieval change touching those pages swings the whole score
disproportionately. Spread the sources when the bank is next revised.

### Gap 8: `code_version` cannot name a commit

`metadata.code_version.digest` tells you whether two runs executed the *same* code.
It cannot tell you *which* code, because nothing stamps a commit into the image at
build time — `git_info.yaml` is written on the host at deploy and then frozen
(§5.E). So you can say "these two arms ran identical code" or "these two arms ran
different code", but not "this arm ran commit abc123".

Closing this needs a build-time change: bake the commit (or a `git describe`) into
the image and have the benchmark read it from there rather than from the deploy's
frozen file.

---

## 7. Glossary

**Anchor** — a fixed question, never edited and never optimised against, run every
round to detect drift. See §4/G8.

**Bank** — the JSON file of benchmark questions with reference answers and
expected sources.

**Ceiling / floor effect** — when scores are so high (or so low) that a real
improvement cannot show up in the number. §3.5.

**Chunk** — a small piece of a document; retrieval operates on chunks, not whole
pages.

**Corpus** — the full collection of ingested documents Archi searches.

**Denominator drift** — when two runs average their scores over different numbers
of questions, making the averages incomparable. §3.4.

**Embedding** — a list of numbers representing a piece of text's meaning, so that
similar texts have similar numbers.

**Ingestion** — downloading, chunking, and embedding the corpus. Takes ~50 minutes.

**Judge** — the language model that scores the SUT's answers. Ours is Claude
Sonnet 4.5, pinned.

**Noise floor (σ)** — how much a score moves when you re-run the identical
benchmark and change nothing. The smallest difference you may call real is 2σ.
Procedure A.

**Paired comparison** — comparing per-question differences rather than two overall
averages, which cancels out how hard each question intrinsically is. §4/G5.

**Pre-registration** — writing down the hypothesis, the deciding metric, and the
decision rule *before* running the eval, and committing it. `docs/eval/preregs/_template.md`.

**RAG** — retrieval-augmented generation: search a corpus, then write an answer
from what you found. §1.1.

**Reranking** — re-scoring the top retrieval candidates with a slower, more
accurate model.

**Standard deviation** — a measure of how spread out a set of numbers is around
their average.

**Standard error (SE)** — how much an average would wobble if you had sampled a
different set of questions. Shrinks as the bank grows.

**SUT** — system under test; the Archi configuration being benchmarked.

**Temperature** — how randomly a language model picks its next word. `0` is
deterministic; higher is more varied.

---

## See also

- [`benchmarking.md`](benchmarking.md) — how to run a benchmark, the CLI, Argilla,
  the prompt sweep, and the retrieval A/B.
- `docs/eval/rubric.md` — the human annotation rubric and calibration protocol.
- `docs/eval/preregs/_template.md` — the pre-registration template (G1).
