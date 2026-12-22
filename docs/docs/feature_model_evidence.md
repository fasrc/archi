# Which features help which models

This page records, feature by feature, which answering models it helps, by how much, and what the
evidence is. Use it before adding a feature, before switching a deployment to a different model,
and before turning a setting on for a model it was not tested with.

The short lesson behind it: **a setting tuned for one model can be wrong for another.** archi's
defaults were tuned on Qwen 3.6 served from local GPUs, a model with a small context window that
searches again when its first search is thin. Several hosted models have very large windows and
answer from the first search only. The same setting can help one kind and hurt the other.

## How to read this page

**Evidence levels.** Every row carries one.

| Level | Meaning |
|---|---|
| **Confirmed** | Beyond noise in at least two separate runs, or in one run of the 109-question golden set. |
| **Supported** | Beyond noise in one run of the 35-question pilot set. Expect the size to move. |
| **Suggestive** | Same direction for several models, but not beyond noise for any single one. |
| **No effect** | Tested; no difference beyond noise. |
| **Hurts** | Tested; worse, beyond noise. |
| **Not tested** | No evidence either way. Do not assume it carries over from another model. |

**"Beyond noise"** means the paired difference is more than twice its standard error.

**Scores used.**

- **Coverage** (reference coverage): the share of the reference answer's claims that the model's
  answer supports. Extra true statements do not lower it. This is the main answer-quality score in
  the 2026-12 work.
- **Faithfulness**: the share of the answer's claims that the text shown to the model supports.
- **Shown-text support**: the share of the reference answer's claims supported by the text the
  search tool actually hands the model. Measured without any answering model.
- **Context precision / recall, source accuracy**: retrieval scores from the benchmark. They are
  computed on whole stored documents, **not** on the text shown to the model. See
  [What the benchmark's retrieval scores do not see](#what-the-benchmarks-retrieval-scores-do-not-see).

**Limits that apply to every 2026-12 row.**

- 35 questions (14 "hard", where the first search missed part of the reference, and 21 "easy").
  A single model's change has to be about 0.08 over all 35, or about 0.15 on the hard 14, to stand
  out.
- Results move between runs. The same check gained +0.13 on the hard questions in one run and
  +0.07 in the next, with the same code and judge. Where two runs exist, both figures are given.
- Features were applied by a script wrapped around archi's agent, not by shipped code. None of the
  2026-12 features is built. Each needs the golden set before a build decision.
- Judge: gpt-oss-120b at revision `b5c939de`, the trial's pinned judge.

## The two kinds of model

What a model does after archi's forced first search decides which features can help it.

| Kind | Models seen so far | Context window | After the first search |
|---|---|---|---|
| **Follows up** | Qwen 3.6 (local, 4-bit) | 32,768 tokens | Searches again or opens a page when the result is thin: about 3 tool calls on hard questions. |
| **Follows up** | Amazon Ergo 1.0 (hosted, Bedrock) | 1,000,000 tokens | Searches again on its own: 2.5 searches per question unchanged, 0.6 when shown whole parent blocks. |
| **Follows up** | DeepSeek V4.1 Flash 1214 (hosted, OpenRouter, DeepInfra fp8; Chinese-developed, run by exception to the no-Chinese-models rule) | 1,048,576 tokens | Searches again and opens pages on its own: 4.7 tool calls per question unchanged (7 of 35 questions reached the cap of 10), 2.6 when shown whole parent blocks. |
| **One search** | Gemma 4 26B, Gemma 4 31B, Mistral Large 3, Llama 4 Scout | 256,000 to 1,300,000 tokens | Answers from the first result. 0 calls to the page-opening tool in 140 unchanged answers. |

Claude Haiku 5.5, Claude Sonnet 5.5, GPT-5-mini, GPT-5.6 Luna, Nemotron 3 Super and Nova 2 Lite
were in the 2026-12 screen as answering models and do search again, but **none of the features
below has been tested on them**. Treat every row as "not tested" for those models.

## Features that change what the model is shown

archi stores each page as fixed-size **parent blocks** of about 2,048 tokens (about 6,000
characters), cut at sentence boundaries without regard to headings, and searches smaller passages
inside them. By default the search tool shows the model, for each of 5 results, the matched
passage cut at 1,200 characters, and holds the whole reply of one search under 8,000 characters
(headers included). Those limits are constants in
`src/archi/pipelines/agents/tools/retriever.py` (`create_retriever_tool`), not config.

Offline, the default text supports 0.53 of the reference answers' claims; the 5 whole parent blocks
support 0.79. In between, support follows the amount of text shown around the match, with
diminishing returns (about 0.68 at 15,000 characters, 0.73 at 21,000, 0.75 at 26,000), and it does
not matter whether the text is cut by headings or by a plain window
([#873](https://github.com/fasrc/archi/issues/873)).

| Feature | Gemma 4 26B | Gemma 4 31B | Llama 4 Scout | Mistral Large 3 | Qwen 3.6 | Cost | Evidence |
|---|---|---|---|---|---|---|---|
| **Whole parent block** for each of the 5 results | **Confirmed.** Coverage +0.09, +0.13, +0.11 in three runs (about 0.50 → 0.61) | **Confirmed.** +0.12, +0.14, +0.16 in three runs (about 0.48 → 0.62) | No effect (+0.06, then −0.03) | No effect (−0.01, +0.02) | Not tested. Likely unaffordable: three such results exceed a 32,768-token window | 3× input tokens, about +1 s, no extra call | [#867](https://github.com/fasrc/archi/issues/867), [#873](https://github.com/fasrc/archi/issues/873) |
| **Window of text centred on the match**, 6,000 characters per result | Suggestive. +0.09; not better than the whole block | Supported. +0.15; not better than the whole block | Not tested | Not tested | Not tested | 2.7× input tokens (11 % fewer than whole blocks) | [#873](https://github.com/fasrc/archi/issues/873) |
| **Window centred on the match**, 3,000 characters per result | Suggestive. +0.04 | Supported. +0.10 | Not tested | Not tested | Not tested | 1.7× input tokens; about half the whole-block gain | [#873](https://github.com/fasrc/archi/issues/873) |
| **Wider candidate pool** (80, default 20) with 10 uncut passages | Supported. +0.07; +0.18 on hard | Suggestive. +0.05 | Suggestive. +0.05; +0.11 on hard | No effect | Not tested | 2× input tokens, about +6 s (slower search) | [#867](https://github.com/fasrc/archi/issues/867) |
| **Matched passage not cut** at 1,200 characters | No effect on coverage; faithfulness up for all four (pooled +0.07) | same | same | same | Not tested | +20 % input tokens | [#867](https://github.com/fasrc/archi/issues/867) |
| **`num_documents_to_retrieve: 8`** with the tool as coded | **Hurts what is shown**: shown-text support 0.53 → 0.40. Each passage shrinks from 1,200 to about 850 characters to fit the ceiling. No live run. | same | same | same | Source accuracy 0.88 → 0.96 on the golden set, but measured in 2026-09 **before** the tool showed every result | none | [#867](https://github.com/fasrc/archi/issues/867), [#498](https://github.com/fasrc/archi/issues/498) |
| More passages from the default pool of 20 (8, 10 or all, each at 1,200) | No effect on the hard questions offline | same | same | same | Not tested | more tokens | [#867](https://github.com/fasrc/archi/issues/867) |
| Show the matched passage of every result (was: first 800 characters of the block, 4 of 5 results) | Not tested | Not tested | Not tested | Not tested | **Confirmed** with [#669](https://github.com/fasrc/archi/issues/669): faithfulness +0.089, golden set. This is the current default. | none | [#672](https://github.com/fasrc/archi/issues/672) |
| Heading-based section around the match | **No effect beyond a plain window of the same size** (offline: 0.73 by heading against 0.73 by window at about 21,000 characters; whole block 0.79 at 31,000). Not run live. | same | same | same | Not tested | needs the page text at answer time, and a cap: sections range from a few hundred to 229,000 characters | [#873](https://github.com/fasrc/archi/issues/873) |

**How to turn whole parent blocks on.** Set `services.chat_app.forced_retrieval_whole_blocks: true`
([#883](https://github.com/fasrc/archi/issues/883)). It applies to the forced first search only; a search the
model makes itself still shows 1,200-character passages. It is off unless declared. The numbers in the table
came from an experiment that showed whole blocks on every search. Run as standard benchmark arms with the
setting (2026-12-21, 35 questions, pinned judge), Gemma 4 26B went from 0.489 to 0.601 coverage (+0.111 ± 0.051)
and Gemma 4 31B from 0.479 to 0.618 (+0.138 ± 0.050), level with Qwen 3.6 on the V100s (0.608). Faithfulness
held (0.819 and 0.763). Input tokens rose from about 3,200 to about 9,800 per question with no slowdown.

**Amazon Ergo 1.0** (a model that follows up; one 35-question run, 2026-12-20): the whole parent
block has **no effect**. Coverage 0.64 unchanged, +0.05 ± 0.04 with whole blocks; faithfulness and
answer correctness unchanged. It makes fewer searches of its own (2.5 → 0.6 per question) and
answers faster (22 s → 16 s), so it already fetches the extra text itself. No other feature on this
page has been tested with it. Raw data: `pilot/logs/ergo_live_a.json` and
`judge-trial/scores-ergo*` in the 2026-12 hosted-model screen.

**DeepSeek V4.1 Flash 1214** (a model that follows up; one 35-question run per arm, 2026-12-22): the whole parent block has **no effect** on coverage. 0.797 unchanged, +0.042 ± 0.028 with whole blocks (0.839); faithfulness (0.772 → 0.745) and answer correctness within noise. Like Ergo, it makes fewer searches of its own (4.7 → 2.6 per question) and answers faster (39 s → 30 s). No other feature on this page has been tested with it. Raw data: `pilot/compare_deepseek.py` and `judge-trial/scores-dsflash*` in the 2026-12 hosted-model screen.

## Features that make the model search again

| Feature | Gemma 4 26B | Gemma 4 31B | Llama 4 Scout | Mistral Large 3 | Cost | Evidence |
|---|---|---|---|---|---|---|
| **Sufficiency check by a separate small model** (Claude Haiku 5.5), then one targeted second search | Suggestive. +0.07, then +0.03 | Supported in one run (+0.08), then +0.03 | Suggestive. +0.08, then +0.01; hard questions +0.17, then +0.11 | Suggestive. +0.05, then +0.02; hard questions +0.16, then +0.05 | one small call (about 2.5 s, 3,000 tokens), a second search on about 16 of 35 questions, +4 to 6 s, 1.25× input tokens | [#868](https://github.com/fasrc/archi/issues/868) |
| Sufficiency check by the answering model itself | No effect | No effect | No effect; flags 23 of 35 questions | No effect | one small call, +3 to 5 s | [#868](https://github.com/fasrc/archi/issues/868) |
| **Require one search, naming the search tool**, on the first turn | Suggestive. +0.02; +0.08 on hard | Supported. +0.07 (0.47 → 0.54) | No effect overall; +0.08 on hard | No effect | one full model call, about +10 s, 2.5× input tokens | [#866](https://github.com/fasrc/archi/issues/866) |
| Require "any tool call" on the first turn | No effect. The model often opens a page it already found or runs a keyword search | No effect | No effect | No effect | same | [#866](https://github.com/fasrc/archi/issues/866) |
| Prompt wording asking the model to search again | No effect | No effect | No effect | No effect | none | [#842](https://github.com/fasrc/archi/issues/842) |

Pooled over the four models, the Haiku check gained +0.13 ± 0.06 on the hard questions in its own
run and +0.07 ± 0.05 in the combined run.

Claude Sonnet 5.5 rejects a forced tool choice through Bedrock Converse (HTTP 400), so "require a
search" cannot be used with it. The other ten hosted models in the screen accept it.

## Combinations

| Combination | Result | Evidence |
|---|---|---|
| Whole parent blocks **and** the Haiku sufficiency check | **They overlap.** Pooled coverage +0.08 together against +0.07 for whole blocks alone. Reading whole blocks, the checker asks for a second search on 4 or 5 of 35 questions instead of 14 to 16. | [#867](https://github.com/fasrc/archi/issues/867), [#868](https://github.com/fasrc/archi/issues/868) |

## Retrieval and ingest features (tested with Qwen 3.6 only)

These come from the 2026-09 feature-matrix campaign and earlier A/B runs on the 109-question
golden set. All used Qwen 3.6 as the answering model. **None has been re-tested with a one-search
model.**

| Feature | Qwen 3.6 | Evidence |
|---|---|---|
| Parent-and-child chunking with reranking (default) | Confirmed. About +19 % on RAGAS in the original A/B | ADR 0003, PR #31 |
| Reranker on or off | Open. 45 % of latency for no measurable context-precision effect in one campaign arm | [#497](https://github.com/fasrc/archi/issues/497) |
| Heading-based chunking (`chunking.strategy: markdown`) | Hurts the retrieval scores (context precision 0.62 → 0.52, recall 0.87 → 0.72); in one exploratory run the answers carried more required facts (0.475 → 0.551), 37 % faster, with half the searches. [#873](https://github.com/fasrc/archi/issues/873) found no reason to re-chunk on headings for what the model is shown | [Feature-matrix results](feature_matrix_results_2026_09.md), section 3.8; [#490](https://github.com/fasrc/archi/issues/490) |
| Forced first search (`force_initial_retrieval`, default on) | Kept on. Llama 4 Scout is usable only with it: unprompted, it writes its tool call as prose | [#841](https://github.com/fasrc/archi/issues/841) |

See [Feature-Matrix Results (2026-09)](feature_matrix_results_2026_09.md) for the full campaign.

## Model settings

| Setting | Model | Finding | Evidence |
|---|---|---|---|
| Reasoning effort | GPT-5-mini | Keep the default. Low is the fallback if speed matters. `minimal`, `low`, `medium` and `high` are accepted; `none` is rejected | [#844](https://github.com/fasrc/archi/issues/844) |
| Reasoning effort | Amazon Ergo 1.0 | Fixed; it cannot be tuned. `low` to `max` are accepted and change nothing (AWS model card; confirmed by probes: same thinking-token count at every level). `none` is rejected. Through Bedrock Converse the field is silently ignored | AWS Bedrock model card for Ergo 1.0 |
| Reply allowance | Amazon Ergo 1.0 | Set at least 8,192 output tokens. It reasons before answering (about 600 to 2,100 thinking tokens per call, billed as output); at 400 the answers come back empty | AWS Bedrock model card for Ergo 1.0 |
| `temperature` | Amazon Ergo 1.0 through Bedrock Converse | Rejected; omit it | 2026-12 hosted-model screen |
| Context window in config | all hosted models | Set each model's real window, not 32,768 | [#845](https://github.com/fasrc/archi/issues/845) |
| `temperature` | Claude Haiku 5.5 through Bedrock Converse | Rejected by the model ("temperature is deprecated"); omit it | [#866](https://github.com/fasrc/archi/issues/866) |
| Reply allowance for a small check call | Claude Haiku 5.5 | Needs `max_tokens` well above 400: it spends output tokens on thinking, and 11 of 35 replies were cut mid-JSON at 400 | [#868](https://github.com/fasrc/archi/issues/868) |
| Reasoning on (`extra_kwargs.extra_body.reasoning: {enabled: true}` through OpenRouter, DeepInfra fp8), with whole parent blocks | Gemma 4 26B, Gemma 4 31B | **No effect** on coverage (35 questions, one run each, pinned judge, 2026-12-22). 26B: +0.003 ± 0.026 against the same-day run with reasoning off, +0.024 ± 0.028 against the first whole-block run. 31B: −0.059 ± 0.024 and −0.018 ± 0.026; the first figure is beyond noise, but its control was the higher of two identical runs, so a loss is not established. Faithfulness and answer correctness within noise. Output tokens about double (350 → 650 to 800 per question); 26B +3.4 s per answer, 31B no slower. Gemma searched again on its own for 3 of 70 answers. Not tested: passing the thoughts back between tool calls, which archi's `ChatOpenAI` client drops | 2026-12 hosted-model screen: `pilot/compare_reason.py`, `judge-trial/scores-gemreason*` |
| Reply allowance with reasoning on | Gemma 4 26B through OpenRouter, DeepInfra fp8 | Leave `max_tokens` unset; DeepInfra caps output at 16,384 tokens. With a 4,000-token cap, one ambiguous probe question came back empty 4 times out of 4; uncapped, it finished after 6,224 and 14,082 thinking tokens. In the 35-question run no answer came back empty and the largest output was 2,790 tokens | 2026-12 hosted-model screen: `pilot/gemma_reasoning_probe.py`, `pilot/reason_check.py` |

## What the benchmark's retrieval scores do not see

The benchmark gives the judge the **whole stored documents** behind each search result. The model
is shown far less: one matched passage per result, cut at 1,200 characters. So context precision,
context recall and source accuracy describe which pages were found, not what the model could read.

Two consequences:

- A change to what the model is shown (whole blocks, uncut passages, more results) does not move
  those scores, even when it changes the answers.
- A result that says "retrieval got worse" or "retrieval is already complete" may not hold for the
  text the model actually read. On the 21 "easy" pilot questions, retrieval looked complete, yet the
  shown text supported only 0.72 of the reference answers' claims.

When judging such a feature, measure shown-text support and answer coverage as well.

## Using this page for a decision

**Before switching a deployment to a different answering model:**

1. Find the model's kind in [The two kinds of model](#the-two-kinds-of-model). If it is not
   listed, run the pilot set unchanged and count its own tool calls per question.
2. Read every row for that model. "Not tested" means exactly that.
3. For a one-search model with a large window, the confirmed lever is the whole parent block. If
   its token cost is too high, a smaller amount of text centred on the match gives a smaller gain
   in proportion. For a small-window model that follows up, leave the search reply small.
4. Compare models with the same settings on both sides. If one model is given a larger search
   reply, run the reference model the same way before comparing.

**Before adding a feature:**

1. Check whether a row here already covers the idea, including the "No effect" rows.
2. Decide which kind of model it is for, and test it on at least one model of each kind.
3. Keep it off by default and make it fail open, so an unset key changes nothing for any model.
4. Record the cost per question (extra calls, tokens, seconds) next to the gain.

## Adding to this page

Add or change a row in the same pull request that reports the result. Each row needs:

- the feature, named by its config key where one exists;
- the models tested, each with its evidence level, the size of the change and the score used;
- the question set and how many runs;
- the cost per question;
- a link to the issue or report that holds the tables and where the raw data lives.

Give both figures when two runs disagree. Do not upgrade a row to **Confirmed** on a single
35-question run. Move a row to "Not tested" for a model if the feature's code changed in a way that
could alter the result.
