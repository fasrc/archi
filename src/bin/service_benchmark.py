import copy
import json
import math
import os
import time
import uuid
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from itertools import combinations
from pathlib import Path
from typing import Any, Callable, Dict, List, NamedTuple, Optional, Set, Tuple
from urllib import error as url_error
from urllib import request as url_request

import yaml
from langchain_core.messages import AIMessage, HumanMessage, ToolMessage
from langchain_huggingface import HuggingFaceEmbeddings
from langchain_openai import ChatOpenAI, OpenAIEmbeddings

from src.archi.archi import archi
from src.archi.pipelines.agents.agent_spec import AgentSpecError, load_agent_spec
from src.archi.providers import get_model
from src.archi.providers.local_provider import LocalProvider
from src.bin.benchmark_sut import apply_sut_local_provider, resolve_local_mode
from src.utils.benchmark_answer_usage import (
    answer_recorder,
    arm_answer_usage,
    question_usage,
    recording,
)
from src.utils.benchmark_provenance import (
    asserted_config_divergence,
    canonical_source_url,
    category_map_text,
    collect_code_version,
    collection_readiness,
    config_version,
    embedding_tags_unchanged,
    live_category_map,
    live_corpus_fingerprint,
    live_embedding_tag_state,
    prompt_text_sha256,
    retrieval_identity,
    retrieval_record,
)
from src.utils.benchmark_resilience import (
    OK,
    build_failure_entry,
    build_ragas_aggregates,
    build_source_aggregates,
    classify_metadata,
    is_scorable,
    scorable_items,
    source_hits,
)
from src.utils.benchmark_schema import (
    DEFAULT_ENABLED_METRICS,
    LOWER_IS_BETTER_METRICS,
    RAGAS_METRIC_NAMES,
    json_safe,
    metric_winner,
    normalize_bank,
    ragas_effective_settings,
    ragas_run_config_kwargs,
    required_fields_for_modes,
    with_effective_ragas_settings,
)
from src.utils.config_access import get_static_config
from src.utils.env import read_secret
from src.utils.generate_benchmark_report import (
    format_markdown_output,
    parse_benchmark_results,
)
from src.utils.judge_bundle import (
    MODE_DEFERRED,
    MODE_INLINE,
    is_deferred,
    judge_arm_fields,
    plan_judge_run,
    scores_inline,
    write_judge_bundle,
    write_result_complete,
    writes_bundle,
)
from src.utils.judge_identity import (
    canonical_identity,
    differing_fields,
    extended_identity,
    inline_scorer_identity,
)
from src.utils.logging import get_logger, setup_logging
from src.utils.postgres_service_factory import PostgresServiceFactory

# NOTE: `datasets` and `ragas` are heavy, benchmark-only deps that live in the
# benchmarking Docker image but NOT the lean unit-test environment. They are
# imported lazily inside the methods that use them (get_ragas_results, run)
# so that importing this module for its pure helpers (e.g. ResultHandler.
# build_leaderboard / dump, exercised by unit tests) does not require them.


CONFIG_PATH = "/root/archi/config.yaml"
OUTPUT_PATH = "/root/archi/benchmarks"
EXTRA_METADATA_PATH = "/root/archi/git_info.yaml"

# The `src` package as installed in this image. The benchmark builds the agent
# in-process, so these files ARE the code under test -- and they are the baked
# site-packages copy, not a bind mount, which is exactly the code a deploy-time
# commit fails to identify. Derived from this module's own location so it follows
# the package wherever the image puts it.
PACKAGE_DIR = str(Path(__file__).resolve().parent.parent)
OUTPUT_DIR = Path(OUTPUT_PATH)

# The corpus fingerprint and the category map are read through the shared
# routines in src.utils.benchmark_provenance (fingerprint v2, #570): scoped to
# the collection the arm's running config searches, and identical to what the
# QA workflow, the feature-matrix sweep, and the census compute.

#: Distinguishes a provenance field that was never recorded (a result file
#: written before provenance existed) from one recorded as undetermined.
_NOT_RECORDED = object()

setup_logging()
logger = get_logger(__name__)


def _init_runtime() -> None:
    """Load secrets into the environment and open the Postgres connection pool.

    Called only when this module is run as a script (see __main__), NOT at import
    time — importing the module for its pure helpers (e.g. ResultHandler.
    build_leaderboard, exercised by unit tests) must not require live secrets or
    a reachable database.
    """
    os.environ["OPENAI_API_KEY"] = read_secret("OPENAI_API_KEY")
    os.environ["ANTHROPIC_API_KEY"] = read_secret("ANTHROPIC_API_KEY")
    os.environ["HUGGING_FACE_HUB_TOKEN"] = read_secret("HUGGING_FACE_HUB_TOKEN")
    os.environ["HUIT_API_KEY"] = read_secret("HUIT_API_KEY")

    factory = PostgresServiceFactory.from_env(
        password_override=os.environ.get("PG_PASSWORD")
    )
    PostgresServiceFactory.set_instance(factory)


@dataclass
class ABResult:
    """Paired A/B comparison result for a single question."""

    question: str
    reference_answer: str
    answer_a: str
    answer_b: str
    time_a: float
    time_b: float
    ragas_a: Dict[str, float] = field(default_factory=dict)
    ragas_b: Dict[str, float] = field(default_factory=dict)
    sources_a: List[Dict[str, Any]] = field(default_factory=list)
    sources_b: List[Dict[str, Any]] = field(default_factory=list)
    messages_a: List[Dict[str, Any]] = field(default_factory=list)
    messages_b: List[Dict[str, Any]] = field(default_factory=list)
    winner_by_metric: Dict[str, str] = field(default_factory=dict)
    llm_judge_a: Dict[str, Any] = field(default_factory=dict)
    llm_judge_b: Dict[str, Any] = field(default_factory=dict)
    llm_judge_pairwise: Dict[str, Any] = field(default_factory=dict)


def _factory_pool():
    """The pool `_init_runtime` installed on the factory, or a clear error."""
    factory = PostgresServiceFactory.get_instance()
    if factory is None:
        raise RuntimeError(
            "PostgresServiceFactory is not initialized; _init_runtime() "
            "installs it when this module is run as a script"
        )
    return factory.connection_pool


def ragas_judge_identity(config: Dict[str, Any]) -> Tuple[str, Optional[str]]:
    """Return (provider_lower, model) for the ragas judge from config (D7).

    Mirrors the fallback rules in ``get_ragas_llm_evaluator``: explicit
    ``evaluator_provider``/``evaluator_model`` in ``ragas_settings`` win; the
    top-level benchmarking ``provider``/``model`` are the fallback.
    """
    benchmark_cfg = (config.get("services") or {}).get("benchmarking") or {}
    ragas_settings = (benchmark_cfg.get("mode_settings") or {}).get(
        "ragas_settings"
    ) or {}
    provider = ragas_settings.get("evaluator_provider") or benchmark_cfg.get("provider")
    model = ragas_settings.get("evaluator_model") or benchmark_cfg.get("model")
    return str(provider).lower(), model


def ragas_judge_effective_identity(config: Dict[str, Any]) -> Dict[str, Optional[str]]:
    """Return the effective RAGAS judge identity the evaluator builder will use.

    Returns ``{"provider", "model", "base_url", "mode"}`` where:
    - ``base_url`` is the configured endpoint, or ``None`` for providers that use
      library defaults (openai, anthropic, and the unknown fallback).
    - ``mode`` is the resolved local-provider mode for ``provider == "local"``,
      else ``None``.

    The values are the same as those ``get_ragas_llm_evaluator`` computes, so
    storing this dict on the benchmarker and reading from it in the builder
    guarantees the recorded identity equals the identity that selected the client.
    """
    provider, model = ragas_judge_identity(config)
    benchmark_cfg = (config.get("services") or {}).get("benchmarking") or {}
    ragas_configs = (benchmark_cfg.get("mode_settings") or {}).get(
        "ragas_settings"
    ) or {}

    ollama_url = ragas_configs.get("evaluator_ollama_url") or benchmark_cfg.get(
        "ollama_url"
    )

    match provider:
        case "openai":
            return {
                "provider": provider,
                "model": model,
                "base_url": None,
                "mode": None,
            }
        case "ollama":
            resolved_url = (
                ollama_url or os.environ.get("OLLAMA_HOST") or "http://127.0.0.1:11434"
            )
            return {
                "provider": provider,
                "model": model,
                "base_url": resolved_url,
                "mode": None,
            }
        case "local":
            evaluator_mode = ragas_configs.get("evaluator_provider_mode")
            explicit_mode = (
                evaluator_mode
                if evaluator_mode not in (None, "")
                else benchmark_cfg.get("provider_mode")
            )
            mode = resolve_local_mode(ollama_url, explicit_mode)
            if not ollama_url and mode == "openai_compat":
                base_url = LocalProvider.DEFAULT_OPENAI_COMPAT_BASE_URL
            elif not ollama_url:
                base_url = os.environ.get("OLLAMA_HOST") or "http://127.0.0.1:11434"
            else:
                base_url = ollama_url
            return {
                "provider": provider,
                "model": model,
                "base_url": base_url,
                "mode": mode,
            }
        case "huggingface":
            base_url = ollama_url or "http://localhost:8000/v1"
            return {
                "provider": provider,
                "model": model,
                "base_url": base_url,
                "mode": None,
            }
        case "anthropic":
            return {
                "provider": provider,
                "model": model,
                "base_url": None,
                "mode": None,
            }
        case "huit_bedrock":
            base_url = (
                benchmark_cfg.get("base_url")
                or "https://go.apis.huit.harvard.edu/ais-bedrock-llm/v2"
            )
            return {
                "provider": provider,
                "model": model,
                "base_url": base_url,
                "mode": None,
            }
        case _:
            return {
                "provider": provider,
                "model": model,
                "base_url": None,
                "mode": None,
            }


class ResultHandler:
    results = []  # store the results for each config
    # Parallel to `results`: each arm's end-reading category-map records, or None
    # when that reading failed. Kept out of the JSON; dump_artifacts writes them.
    category_map_records_by_arm: List[Optional[List[str]]] = []
    metadata = {}  # store the metadata about the benchmark run
    ab_comparison: Dict[str, Any] = (
        {}
    )  # single-pair compat (populated only in ab_mode with 2 configs)
    ab_comparisons: List[Dict[str, Any]] = (
        []
    )  # multi-pair: list of pair comparison dicts
    leaderboard: Dict[str, Any] = (
        {}
    )  # prompt-sweep leaderboard (populated only when 2+ configs run)
    # Per-invocation identifier shared by every config in this archi-evaluate run.
    # Stamped onto Argilla records as metadata so the analysis notebook can refuse
    # to compute primary-outcome statistics across configs that were NOT run
    # together (different invocations -> different snapshot ids -> different
    # corpus state). Spec: argilla-benchmark-grading "Sweep guarantees same corpus".
    # Initialized lazily on first read or in add_metadata, whichever comes first.
    _corpus_snapshot_id: Optional[str] = None

    @staticmethod
    def get_corpus_snapshot_id() -> str:
        """Return the per-invocation corpus snapshot id, generating it once on first access."""
        if ResultHandler._corpus_snapshot_id is None:
            # Respect an override so re-runs or smoke tests can pin the id.
            override = os.environ.get("ARCHI_CORPUS_SNAPSHOT_ID")
            ResultHandler._corpus_snapshot_id = override or str(uuid.uuid4())
        return ResultHandler._corpus_snapshot_id

    #: Prefix of a fingerprint that records why the corpus could not be read.
    CORPUS_UNAVAILABLE = "<unavailable:"

    @staticmethod
    def corpus_reading_failed(fingerprint: Optional[str]) -> bool:
        """Is *fingerprint* a non-observation rather than a corpus state?"""
        return fingerprint is None or str(fingerprint).startswith(
            ResultHandler.CORPUS_UNAVAILABLE
        )

    @staticmethod
    def arms_incomparability_reason(
        records: List[Dict[str, Any]],
    ) -> Optional[str]:
        """Why these arms' scores cannot be set against each other, or None.

        Returns the reason rather than a bare boolean so the operator-facing
        warnings can name the predicate that actually failed: the A/B message
        used to blame corpus provenance unconditionally, sending an operator
        whose arms were withheld purely over judge pressure to inspect the
        corpus.

        Only when, for every arm, the corpus provenance is established, they all
        observed the same corpus, and the arm actually ran the settings it was
        selected to run. A diverged arm did not test its intended condition, so
        ranking it against the others asserts a controlled comparison that did
        not happen.

        Note what is NOT checked: arm identity (name, model, provider,
        agent_md_file). The harness reads those from the selected file's
        ``services.benchmarking`` and passes them to ``archi()`` as explicit
        keyword arguments, so the file is authoritative for them and the labels
        are accurate. Only ``services.chat_app`` and the rest of what the agent
        reads from Postgres can diverge.

        Used by BOTH comparison artifacts -- the leaderboard and the pairwise
        A/B dump -- because a guard on one of them still lets a reader draw the
        unsupported conclusion from the other.

        Records with no provenance keys at all predate provenance and are left
        comparable: historical sweeps are not retroactively invalidated.
        """
        fingerprints = set()
        # How hard the judge was driven is a condition of the measurement, not a
        # detail of it: `max_workers` decides how often the judge throttles into
        # backoff, the backoff eats the per-row timeout budget, and the row is
        # dropped unscored. Two arms judged at different concurrency therefore
        # differ in score COVERAGE for reasons that have nothing to do with the
        # arms. Recording the drift in the leaderboard's shared context is not a
        # guard -- `rank` is what a consumer reads, and a warning it never sees
        # cannot stop it -- so the pressure has to reach this predicate.
        #
        # `None` is a value here, not an absence: it says no judge ran, which is
        # the starkest pressure difference there is against an arm that was
        # judged. Only a wholly ABSENT key is skipped, and only because it
        # predates the field.
        judge_pressures = set()
        # Which judge scored the arm (#618), extended with nested fields by
        # #732. Compared by canonical JSON: a list or dict value cannot go into
        # a set as a tuple of items. A None identity is skipped: an unjudged arm
        # already fails the pressure check above, so counting it here adds
        # nothing.
        judge_identities: List[Dict[str, Any]] = []
        for record in records:
            stability = record.get("corpus_unchanged_at_endpoints", _NOT_RECORDED)
            if stability is not _NOT_RECORDED and stability is not True:
                return "the corpus was not stable across an arm's own questions"
            tag_stability = record.get(
                "embedding_tags_unchanged_at_endpoints", _NOT_RECORDED
            )
            if tag_stability is not _NOT_RECORDED and tag_stability is not True:
                return "the embedding model tags changed while an arm was running"
            if record.get("configuration_divergence"):
                return "an arm did not run the settings it was selected to run"
            fingerprint = record.get("corpus_fingerprint")
            if fingerprint is not None:
                fingerprints.add(fingerprint)
            identity = record.get("ragas_judge_identity_effective")
            if identity is not None:
                judge_identities.append(identity)
            pressure = record.get("ragas_effective_settings", _NOT_RECORDED)
            if pressure is _NOT_RECORDED:
                continue
            judge_pressures.add(
                None
                if pressure is None
                else (pressure.get("max_workers"), pressure.get("timeout"))
            )
        if len(judge_pressures) > 1:
            return (
                "the arms were scored under different judge pressure "
                "(concurrency, per-row budget, or one arm was not judged), "
                "so their scored denominators are not comparable"
            )
        if len({canonical_identity(i) for i in judge_identities}) > 1:
            return (
                "the arms were scored by different RAGAS judges (these identity "
                f"fields differ: {', '.join(differing_fields(judge_identities))}), "
                "so their scores are not comparable"
            )
        if len(fingerprints) > 1:
            return (
                "corpus provenance does not establish that both arms were "
                "scored against the same documents"
            )
        return None

    @staticmethod
    def arms_comparable(records: List[Dict[str, Any]]) -> bool:
        """The boolean view of ``arms_incomparability_reason``.

        One predicate, two shapes: callers that only gate use this, callers
        that also report use the reason. They cannot drift apart.
        """
        return ResultHandler.arms_incomparability_reason(records) is None

    @staticmethod
    def leaderboard_rank_label(rank: Optional[int]) -> str:
        """A rank rendered for the console table, withheld ranks included.

        The table's positional was ``%-4d``. ``'%d' % None`` raises, and
        ``logging`` catches that in ``handleError`` rather than aborting the
        run, so a withheld rank did not crash -- it made every leaderboard row
        DISAPPEAR from the console, in exactly the incomparable case the
        withholding exists to report. ``ab_summary_line`` documents the same
        failure mode for withheld winners; this is its leaderboard sibling.
        """
        return "-" if rank is None else str(rank)

    # Console header per leaderboard metric; ``noise`` carries a down arrow
    # because lower is better.
    LEADERBOARD_COLUMN_LABELS: Dict[str, str] = {
        "answer_relevancy": "ans_rel",
        "faithfulness": "faith",
        "context_precision": "ctx_prec",
        "context_recall": "ctx_rec",
        "answer_correctness": "ans_corr",
        "factual_correctness_recall": "fc_rec",
        "factual_correctness_precision": "fc_prec",
        "noise_sensitivity": "noise(↓)",
        "answer_accuracy": "ans_acc",
        "response_groundedness": "grounded",
    }

    @staticmethod
    def leaderboard_columns(leaderboard: Dict[str, Any]) -> List[str]:
        """The metrics the console table shows, in registry order.

        A metric is shown when any row scored it, and the primary metric is
        always shown: a rank printed without the score it was ranked by gives
        the operator nothing to check it against.
        """
        primary = leaderboard["primary_metric"]
        rows = leaderboard["rows"]
        return [
            name
            for name in RAGAS_METRIC_NAMES
            if name == primary or any(r["metrics"].get(name) is not None for r in rows)
        ]

    @staticmethod
    def leaderboard_table_lines(leaderboard: Dict[str, Any]) -> List[str]:
        """The console leaderboard: a header, then one line per row.

        A mean over fewer than the answered questions (judge timeouts) carries
        ``@<n>``, so an under-sampled score cannot pass as fully backed.
        """
        columns = ResultHandler.leaderboard_columns(leaderboard)
        labels = [ResultHandler.LEADERBOARD_COLUMN_LABELS[c] for c in columns]
        lines = [
            "  %-4s %-28s " % ("rank", "name")
            + "".join(f"{label:<12} " for label in labels)
            + "%-10s %s" % ("n_q", "prompt")
        ]
        for row in leaderboard["rows"]:
            answered = row["query_count"]
            scored = row.get("scored_counts", {})
            cells = []
            for column in columns:
                value = row["metrics"].get(column)
                if not isinstance(value, float):
                    cells.append("    n/a")
                    continue
                n = scored.get(column, answered)
                cells.append(f"{value:.4f}@{n}" if n < answered else f"{value:.4f}")
            flag = "  (incomplete)" if row["incomplete"] else ""
            lines.append(
                "  %-4s %-28s "
                % (ResultHandler.leaderboard_rank_label(row["rank"]), row["name"][:28])
                + "".join(f"{cell:<12} " for cell in cells)
                + "%-10d %s%s" % (answered, row["agent_md_file"], flag)
            )
        return lines

    @staticmethod
    def ab_summary_line(
        name_a: str,
        name_b: str,
        question_count: int,
        aggregate: Dict[str, Any],
    ) -> str:
        """One operator-facing line for a pair, withheld winners included.

        Withholding sets the tallies to ``None``, and the caller's format string
        was left as ``Wins A=%d, B=%d, Ties=%d``. ``'%d' % None`` raises;
        ``logging`` catches that in ``handleError`` rather than aborting the run,
        so the effect is not a crash but a *lost* line -- the operator gets
        "--- Logging error ---" and a traceback where the pair summary should be,
        in exactly the incomparable case the guard was added to report.

        ``0`` is a tally, not an absence: only ``None`` means withheld.
        """
        head = f"  {name_a} vs {name_b}: {question_count} questions."
        if aggregate.get("wins_a") is None:
            return f"{head} Winners withheld: the arms are not comparable."
        return (
            f"{head} Wins A={aggregate['wins_a']}, "
            f"B={aggregate['wins_b']}, Ties={aggregate['ties']}"
        )

    @staticmethod
    def get_corpus_fingerprint(config: Optional[Dict[str, Any]]) -> str:
        """Digest of the searched corpus, or a marker explaining why it is missing.

        Unlike the per-invocation nonce above, equal digests mean equal corpora,
        so "these arms were scored against the same documents" becomes a
        checkable claim.

        *config* is the running config; it names the collection. The digest is
        ``live_corpus_fingerprint``'s v2 digest -- see ``CORPUS_STATE_V2_QUERY``
        for what is hashed and why. Re-embedding the same text with a different
        model is NOT covered, on purpose: ``retrieval_identity.embedding_model``
        records the model, checked against the chunks' tags.

        Reads through the pool the run actually opened -- the one `_init_runtime`
        installed on PostgresServiceFactory -- and NOT `ConnectionPool.get_instance`.
        The two are unrelated singletons: nothing ever populates
        `ConnectionPool._instance`, and asking it for the pool raised `ValueError`
        on every real run while the unit tests stayed green (#273).

        Never raises: a finished benchmark must not lose its scores because
        provenance could not be collected. It warns, because an artifact key
        nobody thinks to check is how the inert version survived review.
        """
        try:
            return live_corpus_fingerprint(_factory_pool(), config)
        except Exception as exc:  # noqa: BLE001 - provenance is never fatal
            logger.warning(
                "Corpus provenance unavailable: %s. This run cannot be shown to "
                "have scored against the same corpus as any other, so comparisons "
                "involving it will be withheld.",
                exc,
            )
            return f"{ResultHandler.CORPUS_UNAVAILABLE} {exc}>"

    @staticmethod
    def check_collection(config: Optional[Dict[str, Any]]) -> Dict[str, Any]:
        """The start guard: the arm's ``retrieval_identity``, or a fatal error.

        Runs before the arm's first question. Raises ``CollectionNotReadyError``
        when the searched collection is empty, has no vector, or holds chunks
        another model embedded. Unlike the corpus readings this raises: no
        question has run, so there are no scores to lose, and an arm scored
        against the wrong vectors is worse than no arm.
        """
        identity = retrieval_identity(config)
        readiness = collection_readiness(_factory_pool(), identity)
        logger.info(
            "Searching collection %s (embedding_model=%s, source=%s, %d chunks)",
            identity.collection,
            identity.embedding_model,
            readiness["embedding_model_source"],
            readiness["chunk_count"],
        )
        return retrieval_record(identity, readiness)

    @staticmethod
    def get_category_map(
        config: Optional[Dict[str, Any]],
    ) -> Tuple[Optional[List[str]], str]:
        """The searched collection's URL -> category map as records and digest.

        Reads through the same factory pool as ``get_corpus_fingerprint`` and,
        like it, never raises: a failure returns ``(None, "<unavailable: …>")``,
        which the endpoint comparison treats as "not observed" (#538 rule 2).
        """
        try:
            _, records, digest = live_category_map(_factory_pool(), config)
            return records, digest
        except Exception as exc:  # noqa: BLE001 - provenance is never fatal
            logger.warning(
                "Category-map provenance unavailable: %s. This arm gets no "
                "per-category slice.",
                exc,
            )
            return None, f"{ResultHandler.CORPUS_UNAVAILABLE} {exc}>"

    @staticmethod
    def get_embedding_tag_state(config: Optional[Dict[str, Any]]):
        """End-of-arm embedding tag state, or a marker explaining why it is missing.

        Like ``get_corpus_fingerprint``: never raises, warns on failure.
        """
        try:
            return live_embedding_tag_state(_factory_pool(), config)
        except Exception as exc:  # noqa: BLE001 - provenance is never fatal
            logger.warning(
                "Embedding tag provenance unavailable: %s. This arm cannot be "
                "shown to have been searched by the configured embedding model "
                "throughout.",
                exc,
            )
            return f"{ResultHandler.CORPUS_UNAVAILABLE} {exc}>"

    @staticmethod
    def map_prompts(config: Dict[str, Any]):
        prompts = config.get("services", {}).get("benchmarking", {}).get("prompts")
        if not isinstance(prompts, dict):
            return
        for _, section in prompts.items():
            if not isinstance(section, dict):
                continue
            for prompt_name, file_path in section.items():
                if not file_path:
                    continue
                path = Path(file_path)
                if not path.exists():
                    continue
                with open(path, "r") as f:
                    prompt_str = f.read()
                section[prompt_name] = prompt_str

    @staticmethod
    def handle_results(
        config_path: Path,
        results: Dict,
        total_results: Dict,
        *,
        running_config: Optional[Dict[str, Any]],
        corpus_before: Optional[str] = None,
        category_map_before: Optional[str] = None,
        agent_md_sha256: Optional[str] = None,
        ingest_wall_seconds: Optional[float] = None,
        ingest_wall_source: Optional[str] = None,
        modes_executed: Optional[Set[str]] = None,
        retrieval_identity: Optional[Dict[str, Any]] = None,
        judge_usage: Optional[Dict[str, Any]] = None,
        ragas_scored: Optional[bool] = None,
        judge_identity: Optional[Dict[str, Any]] = None,
        judge_bundle: Optional[Dict[str, str]] = None,
        judge_mode: str = MODE_DEFERRED,
    ):
        with open(config_path, "r") as f:
            config = yaml.load(f, Loader=yaml.FullLoader)

        # `map_prompts` swaps each prompt path for that file's text in place.
        # `selected_file_digest` must fingerprint the file as written, so keep
        # an untouched copy before the swap (#521).
        selected_file = copy.deepcopy(config)
        ResultHandler.map_prompts(config)

        # What RAN, which in a sweep is not what this arm's file says. `run()`
        # reads `modes_being_run` once from the FIRST config and reuses it for
        # every arm, so a later SOURCES-only file is judged anyway. Deriving the
        # judge provenance from the arm's own file then records "no judge ran"
        # for a run that was judged, and the reverse ordering claims judge
        # settings for an arm that was not. The caller passes what executed;
        # the file is only the fallback for callers that do not know.
        ragas_ran = "RAGAS" in (
            modes_executed
            if modes_executed is not None
            else set(
                ((config.get("services") or {}).get("benchmarking") or {}).get("modes")
                or []
            )
        )

        # The file above is what the operator SELECTED. The agent reads its
        # configuration from Postgres, and load_new_configuration writes the
        # selected file to CONFIG_PATH -- which archi() never reads. Recording
        # only the file therefore labels the run with settings it may never have
        # used.
        #
        # `running_config` is the snapshot archi.__init__ took when it built the
        # chain (src/archi/archi.py). It is passed in rather than re-queried
        # here: the query would run AFTER the arm's questions, so a config change
        # during the arm would certify settings the chain never held -- and would
        # clear the divergence list while doing it.
        #
        # Scoped to what the file ASSERTS, not the two dicts whole. get_full_config
        # returns the configuration after seeding, defaulting and reshaping, so a
        # whole-dict comparison reported ~192 differences on a deployment seeded
        # from the very file being compared -- making arms_comparable() False on
        # every arm of every run. See asserted_config_divergence.
        if running_config is None:
            divergence = ["<unavailable: the run reported no configuration>"]
        else:
            divergence = asserted_config_divergence(config, running_config)

        if divergence:
            logger.warning(
                "This report may not describe the run: the selected configuration "
                "(%s) and the configuration the agent read disagree at %d "
                "setting(s): %s",
                config_path,
                len(divergence),
                ", ".join(divergence),
            )

        corpus_after = ResultHandler.get_corpus_fingerprint(running_config)
        # None, not False, when either reading is missing or failed. A failure is
        # not an observation: get_corpus_fingerprint reports one as
        # "<unavailable: ...>", and two identical failures compare equal, so
        # plain equality would certify the corpus as stable at exactly the moment
        # nothing about it was actually observed.
        if ResultHandler.corpus_reading_failed(
            corpus_before
        ) or ResultHandler.corpus_reading_failed(corpus_after):
            corpus_unchanged_at_endpoints = None
        else:
            corpus_unchanged_at_endpoints = corpus_before == corpus_after
        if corpus_unchanged_at_endpoints is False:
            logger.warning(
                "The corpus changed while this arm was running (%s -> %s); its "
                "questions were not all scored against the same documents",
                corpus_before,
                corpus_after,
            )

        tags_end = ResultHandler.get_embedding_tag_state(running_config)
        tags_unchanged = embedding_tags_unchanged(retrieval_identity, tags_end)
        if tags_unchanged is False:
            logger.warning(
                "The embedding model tags changed while this arm was running; "
                "some questions searched vectors of another model or of no "
                "recorded model"
            )

        # The same three states for the URL -> category map (#538 rules 1-2).
        category_map_end_records, category_map_after = ResultHandler.get_category_map(
            running_config
        )
        if ResultHandler.corpus_reading_failed(
            category_map_before
        ) or ResultHandler.corpus_reading_failed(category_map_after):
            category_map_unchanged = None
        else:
            category_map_unchanged = category_map_before == category_map_after
        if category_map_unchanged is False:
            logger.warning(
                "The category map changed while this arm was running (%s -> %s); "
                "it gets no per-category slice",
                category_map_before,
                category_map_after,
            )

        current_results = {
            "single_question_results": results,
            "total_results": total_results,
            "configuration_file": str(config_path),
            "configuration": config,
            "running_configuration": running_config,
            "configuration_divergence": divergence,
            # Sampled around the arm, not once per sweep. Ingestion runs
            # continuously in this deployment, so an arm can straddle a
            # re-ingest and score different questions against different
            # corpora; a single reading taken afterwards would report the final
            # state as though it had covered the whole arm.
            # What the arm searched, checked by the start guard (#570).
            "retrieval_identity": retrieval_identity,
            "corpus_fingerprint_before": corpus_before,
            "corpus_fingerprint": corpus_after,
            "corpus_unchanged_at_endpoints": corpus_unchanged_at_endpoints,
            "embedding_tags_end": tags_end,
            "embedding_tags_unchanged_at_endpoints": tags_unchanged,
            # The map a per-category slice may read, bound to this arm: the end
            # records are written by dump_artifacts as `category_map_file`, whose
            # sha256 equals `category_map_sha256_end` by construction.
            "category_map_sha256_start": category_map_before,
            "category_map_sha256_end": category_map_after,
            "category_map_unchanged_at_endpoints": category_map_unchanged,
            # The prompt this arm ran, as load_agent_spec parsed it.
            "agent_md_sha256": agent_md_sha256,
            # What the corpus above COST to build, in seconds. Three readings,
            # kept distinct on purpose: key absent = artifact predates the
            # field; null = not measured (`ingest_wall_source` says why); a
            # float = seconds. Never 0.0 for "not measured". Recorded per arm
            # and nowhere else -- a sweep runs several arms, so a run-level
            # copy would label them all with one.
            # `ingest_wall_source` names which #559 reading the duration came
            # from: `None` (no ingest was observed and the wait found no sign
            # that one ran -- normally a reused corpus), `"harness_observed"`
            # (the wait's own observed span), `"status_timestamps"` (the span
            # of the status payload's visible run), or `"missed"` (an ingest
            # ran but the wait did not watch it; seconds is the timestamp span
            # or null). Key absent = artifact predates the field.
            "ingest_wall_seconds": ingest_wall_seconds,
            "ingest_wall_source": ingest_wall_source,
            # Per arm, not per file. One invocation runs every config in the
            # sweep directory (the `while self.all_config_files` loop), so a
            # single version on the metadata block would label every arm with
            # whichever ran last; bench-sweep-20260610 holds three arms.
            #
            # Divergence above catches a mislabel while both sources are in
            # hand. This digest answers the other question -- "was this the same
            # configuration as that other run?" -- from the finished artifact
            # alone, long after Postgres has moved on.
            # What the judge ACTUALLY ran with, recorded BESIDE the configuration
            # as written rather than folded into it. The validators substitute a
            # default for an invalid setting, and that substitution reached
            # RunConfig and nothing else -- so an artifact recorded `timeout: -1`
            # for a run that used 180. Normalizing `configuration` in place would
            # fix that by falsifying the other half of the record;
            # asserted_config_divergence exists to keep "what was selected" and
            # "what happened" separable, so both are kept. Recomputed from the
            # file just read: the helper is pure, so nothing has to be plumbed
            # through from the Benchmarker.
            # None when no judge ran. A rendered configuration always carries a
            # `ragas_settings` block, so the block's presence cannot stand in for
            # "RAGAS was a mode": a SOURCES-only run would otherwise publish a
            # timeout and a worker count as settings it used, when it never
            # built a RunConfig at all. Null says "no judge ran" and is not the
            # same claim as an absent key.
            #
            # Also None when RAGAS was a mode but every answer in the arm failed
            # or was degraded, so `_process_config` never built a `RunConfig` and
            # the judge never started (#518). `ragas_scored=False` is how the
            # caller reports that; `None` means the caller does not know, which
            # keeps today's behavior.
            "ragas_effective_settings": (
                ragas_effective_settings(
                    (
                        ((config.get("services") or {}).get("benchmarking") or {}).get(
                            "mode_settings"
                        )
                        or {}
                    ).get("ragas_settings")
                )
                if ragas_ran and ragas_scored is not False
                else None
            ),
            # Per-arm token usage from the ragas judge LLM calls (D7). Null when
            # no judge ran; always present on new artifacts so old/new are
            # distinguishable by key presence only.
            "judge_usage": judge_usage if ragas_ran else None,
            # The answering model's tokens, the sum of each question's `usage`
            # (#835). Null when no question recorded a model call.
            "answer_usage": arm_answer_usage(results),
            # The effective judge identity (provider, model, endpoint, mode) for
            # this arm (#618). Null mirrors ragas_effective_settings: no judge ran,
            # or every answer failed so the judge never started.
            "ragas_judge_identity_effective": (
                judge_identity if ragas_ran and ragas_scored is not False else None
            ),
            # The digest is the identity of the settings the run EFFECTIVELY had,
            # so the judge knobs are normalized in the BASIS while `configuration`
            # above keeps the file verbatim. Recording the effective values in a
            # sibling field is not enough on its own: the digest is what a later
            # reader compares, and hashing the unnormalized file gave two runs
            # that both fell back to the same defaults from different typos two
            # different digests.
            #
            # Passed as `effective_selected`, NOT as `selected`. The latter also
            # feeds `selected_file_digest` and the divergence list, which
            # describe the file as written -- two files that differ must
            # fingerprint differently even when they drive identical runs.
            "config_version": config_version(
                running=running_config,
                selected=selected_file,
                effective_selected=with_effective_ragas_settings(
                    config, modes_executed=modes_executed
                ),
                selected_file=str(config_path),
            ),
        }
        # A deferred arm (#731, design D8): `judge_status: pending` and its
        # bundle. An inline+bundle arm: the bundle alone, so it still reads as
        # inline with its scores. An inline arm gets neither key.
        current_results.update(judge_arm_fields(judge_mode, judge_bundle))

        ResultHandler.results.append(current_results)
        ResultHandler.category_map_records_by_arm.append(category_map_end_records)

    @staticmethod
    def add_metadata():
        try:
            with open(EXTRA_METADATA_PATH, "r") as f:
                additional_info = yaml.safe_load(f)
        except OSError as exc:  # noqa: BLE001 - provenance is never fatal
            logger.warning("Could not read %s: %s", EXTRA_METADATA_PATH, exc)
            additional_info = None

        host = (
            additional_info.pop("host", None)
            if isinstance(additional_info, dict)
            else None
        )

        meta_data = {
            "time": str(datetime.now(timezone.utc)),
            "git_info": additional_info,
            # git_info.yaml is written by `archi create` and then frozen. Re-running
            # the benchmark container against an existing deployment reports the
            # commit that was checked out at DEPLOY time, not the code in the image
            # -- every arm of a campaign reports the same commit even when the arms
            # ran different code. Say so in the artifact rather than in a comment.
            "git_info_captured_at": "deploy (`archi create`), not the running image",
            "host": host,
            # host is recorded at deploy time from the machine running `archi create`.
            # A container cannot move to another host, so a --rerun necessarily ran
            # on the same machine. Say so in the artifact rather than in a comment.
            #
            # Conditional, because the sentence is an assertion about a machine and
            # there is no machine to assert when `host` is null -- either the deploy
            # predates the field, or `archi create` refused to capture because the
            # container engine was not provably local. Leaving the same-machine text
            # beside `host: null` keeps exactly the false claim this change exists to
            # remove: the reports guard their host line on `host`, so it never shows
            # there, and it survives in the raw artifact that consumers parse.
            "host_captured_at": (
                "deploy (`archi create`), on the machine this stack runs on"
                " — a container cannot move hosts, so a --rerun ran here too"
                if host
                # Every cause, because this function cannot tell them apart: it
                # reads a git_info.yaml that does not record which one applied.
                # Naming a subset would be a fresh exhaustive claim that is false on
                # the paths it omits — the same overclaim the conditional removed.
                else "no host recorded — the deployment predates the field, or its"
                " hostname was unreadable or blank, or git_info.yaml could not be"
                " read, or `archi create` refused to capture because the container"
                " engine was not provably local"
            ),
            # What the frozen commit above cannot provide: an identity for the
            # code this run actually executed. Digested from the `src` package
            # files in the image, so it is per invocation (one image runs every
            # arm) and independent of which code paths the run happened to take.
            "code_version": collect_code_version(PACKAGE_DIR, additional_info),
            # The config version is per arm and lives on each result record; this
            # only summarises their digests, in the order the arms ran.
            "config_versions": [
                (record.get("config_version") or {}).get("digest")
                for record in ResultHandler.results
            ],
            "corpus_snapshot_id": ResultHandler.get_corpus_snapshot_id(),
            # The collection the last arm searched: v2 is per collection.
            "corpus_fingerprint": ResultHandler.get_corpus_fingerprint(
                (ResultHandler.results[-1] if ResultHandler.results else {}).get(
                    "running_configuration"
                )
            ),
        }

        ResultHandler.metadata.update(meta_data)

    @staticmethod
    def result_timestamp() -> str:
        return datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S")

    @staticmethod
    def dump_artifacts(benchmark_name: Path, *, timestamp: Optional[str] = None):
        """Write the run's JSON artifact and its markdown report.

        The timestamp is captured ONCE so the report is always the JSON's
        `_report.md` sibling — the invariant the backfill script's bulk
        re-render path locates reports by. The JSON is written first (it is
        the source of truth); a report failure is logged and swallowed, and
        `--regenerate-md` on the backfill script rebuilds the report later.
        """
        if timestamp is None:
            timestamp = ResultHandler.result_timestamp()
        ResultHandler.dump_category_maps(benchmark_name, timestamp)
        json_path = ResultHandler.dump(benchmark_name, timestamp)
        try:
            ResultHandler.dump_report(benchmark_name, timestamp)
        except Exception:
            # The hint names the exact artifact: the backfill script's default
            # glob is the repo's bench_out/, which is NOT where OUTPUT_DIR
            # points inside the benchmark container.
            logger.exception(
                f"Markdown report generation failed — the JSON artifact was "
                f"still dumped to {json_path}; rebuild the report with "
                f"scripts/benchmarking/backfill_report_provenance.py "
                f"--regenerate-md {json_path}"
            )

    @staticmethod
    def dump_category_maps(benchmark_name: Path, timestamp: str):
        """Write each arm's end-reading map as ``<stem>_category_map_<N>.tsv``.

        ``<N>`` is the arm's 1-based position, as ``compare_runs`` labels it.
        The file is exactly the text that was hashed, so its sha256 equals the
        arm's ``category_map_sha256_end``. An arm whose end reading failed gets
        ``category_map_file: null``; a result recorded without the category keys
        (none the current harness writes) is left untouched.
        """
        stem = f"{benchmark_name}-{timestamp}"
        by_arm = ResultHandler.category_map_records_by_arm
        for index, entry in enumerate(ResultHandler.results, 1):
            if "category_map_sha256_end" not in entry:
                continue
            records = by_arm[index - 1] if index <= len(by_arm) else None
            if records is None:
                entry["category_map_file"] = None
                continue
            name = f"{stem}_category_map_{index}.tsv"
            os.makedirs(OUTPUT_DIR, exist_ok=True)
            (OUTPUT_DIR / name).write_bytes(category_map_text(records).encode("utf-8"))
            entry["category_map_file"] = name

    @staticmethod
    def dump_report(benchmark_name: Path, timestamp: str):

        config_data, config_name, run_time, questions, total_results, provenance = (
            parse_benchmark_results(ResultHandler.results, ResultHandler.metadata)
        )

        logger.info(config_data)

        markdown_content = format_markdown_output(
            config_data, config_name, run_time, questions, total_results, provenance
        )

        file_path = OUTPUT_DIR / f"{benchmark_name}-{timestamp}_report.md"

        logger.info(f"Dumping results to {file_path}")

        with open(file_path, "w") as f:
            f.write(markdown_content)

        logger.info(f"✅ Markdown report generated: {file_path}")

    @staticmethod
    def dump(benchmark_name: Path, timestamp: str):
        filename = f"{benchmark_name}-{timestamp}.json"
        file_path = OUTPUT_DIR / filename
        logger.info(f"Dumping results to {file_path}")
        logger.debug(f"Full results: {ResultHandler.results}")
        os.makedirs(OUTPUT_DIR, exist_ok=True)
        output: Dict[str, Any] = {
            "benchmarking_results": ResultHandler.results,
            "metadata": ResultHandler.metadata,
        }
        if ResultHandler.ab_comparison:
            output["ab_comparison"] = ResultHandler.ab_comparison
        if ResultHandler.ab_comparisons:
            output["ab_comparisons"] = ResultHandler.ab_comparisons
        if ResultHandler.leaderboard:
            output["leaderboard"] = ResultHandler.leaderboard
        with open(file_path, "w") as f:
            # An artifact that a standard JSON reader refuses to open is not
            # usable as evidence, which is the whole point of the provenance
            # work it carries. `json_safe` copies every non-finite float to
            # `null`; `allow_nan=False` then makes a bare `NaN` impossible
            # rather than merely unlikely — if anything ever slips past the
            # copy, the harness raises here instead of writing invalid JSON.
            # The copy is why `ResultHandler.results` is still NaN-bearing for
            # `pair_ab_results` and `build_leaderboard` afterwards.
            json.dump(json_safe(output), f, indent=4, allow_nan=False)
        return file_path

    @staticmethod
    def pair_ab_results(idx_a: int = 0, idx_b: int = 1) -> List[ABResult]:
        """Pair results from two benchmark configs into ABResult objects."""
        if idx_a >= len(ResultHandler.results) or idx_b >= len(ResultHandler.results):
            raise ValueError(
                f"Result indices ({idx_a}, {idx_b}) out of range for {len(ResultHandler.results)} results"
            )

        results_a = ResultHandler.results[idx_a]["single_question_results"]
        results_b = ResultHandler.results[idx_b]["single_question_results"]

        ragas_metrics = list(RAGAS_METRIC_NAMES)

        paired: List[ABResult] = []
        all_keys = list(results_a.keys()) + [k for k in results_b if k not in results_a]
        for key in all_keys:
            if key not in results_a:
                logger.warning(
                    "Question key %s not found in config A results, skipping.", key
                )
                continue
            if key not in results_b:
                logger.warning(
                    "Question key %s not found in config B results, skipping.", key
                )
                continue
            qa = results_a[key]
            qb = results_b[key]

            # Never pair a failed/degraded row: it carries no real answer and would
            # skew the A/B comparison (blank-answer or truncated-context result).
            if not is_scorable(qa) or not is_scorable(qb):
                logger.warning(
                    "Question key %s is a failed/degraded row in a config; skipping A/B pairing.",
                    key,
                )
                continue

            # Only metrics BOTH arms scored can be compared. Reading a missing
            # side as NaN published a "tie" verdict on a metric one arm never
            # measured, and the aggregate then fabricated a 0.0 mean for it — the
            # WORST possible score — reading as "this arm is bad at it" rather
            # than "this arm did not measure it". Present-but-NaN on both sides is
            # a different case: that is scored-and-failed, and stays a tie.
            shared_metrics = [m for m in ragas_metrics if m in qa and m in qb]
            ragas_a = {m: qa.get(m, float("nan")) for m in shared_metrics}
            ragas_b = {m: qb.get(m, float("nan")) for m in shared_metrics}

            winner_by_metric: Dict[str, str] = {
                m: metric_winner(m, ragas_a[m], ragas_b[m]) for m in ragas_a
            }

            paired.append(
                ABResult(
                    question=qa["question"],
                    reference_answer=qa.get("reference_answer", ""),
                    answer_a=qa.get("answer", ""),
                    answer_b=qb.get("answer", ""),
                    time_a=qa.get("time_elapsed", 0.0),
                    time_b=qb.get("time_elapsed", 0.0),
                    ragas_a=ragas_a,
                    ragas_b=ragas_b,
                    sources_a=qa.get("sources_metadata", []),
                    sources_b=qb.get("sources_metadata", []),
                    messages_a=qa.get("messages", []),
                    messages_b=qb.get("messages", []),
                    winner_by_metric=winner_by_metric,
                    llm_judge_a={
                        k.replace("llm_judge_", ""): v
                        for k, v in qa.items()
                        if k.startswith("llm_judge_")
                    },
                    llm_judge_b={
                        k.replace("llm_judge_", ""): v
                        for k, v in qb.items()
                        if k.startswith("llm_judge_")
                    },
                )
            )

        return paired

    @staticmethod
    def dump_ab_comparison(paired: List[ABResult], idx_a: int = 0, idx_b: int = 1):
        """Build an ab_comparison section from paired results.

        When called with default indices (0, 1), also sets ab_comparison
        for backward compatibility.
        """
        config_a = ResultHandler.results[idx_a].get("configuration", {})
        config_b = ResultHandler.results[idx_b].get("configuration", {})
        bench_a = config_a.get("services", {}).get("benchmarking", {})
        bench_b = config_b.get("services", {}).get("benchmarking", {})

        config_a_meta = {
            "name": bench_a.get("name", f"config_{idx_a}"),
            "agent_class": bench_a.get("agent_class", ""),
            "model": bench_a.get("model", ""),
            "provider": bench_a.get("provider", ""),
            "config_file": ResultHandler.results[idx_a].get("configuration_file", ""),
        }
        config_b_meta = {
            "name": bench_b.get("name", f"config_{idx_b}"),
            "agent_class": bench_b.get("agent_class", ""),
            "model": bench_b.get("model", ""),
            "provider": bench_b.get("provider", ""),
            "config_file": ResultHandler.results[idx_b].get("configuration_file", ""),
        }

        per_question = [asdict(r) for r in paired]

        # Same guard as the leaderboard's: a per-metric winner is a claim that
        # the two arms were measured under the same conditions. Guarding only
        # the leaderboard would still let a reader draw the unsupported
        # conclusion from this artifact.
        reason = ResultHandler.arms_incomparability_reason(
            [ResultHandler.results[idx_a], ResultHandler.results[idx_b]]
        )
        comparable = reason is None

        wins_a: Optional[int] = 0
        wins_b: Optional[int] = 0
        ties: Optional[int] = 0
        all_metrics = set()
        for r in paired:
            for m, w in r.winner_by_metric.items():
                all_metrics.add(m)
                if w == "a":
                    wins_a += 1
                elif w == "b":
                    wins_b += 1
                else:
                    ties += 1

        if not comparable:
            # Withhold the verdict, keep the measurements: per-question ragas_a
            # and ragas_b stay so an operator can still inspect the run.
            for row in per_question:
                row["winner_by_metric"] = {}
            wins_a = wins_b = ties = None
            logger.warning(
                "A/B winners withheld for '%s' vs '%s': %s",
                config_a_meta["name"],
                config_b_meta["name"],
                reason,
            )

        mean_scores_a: Dict[str, float] = {}
        mean_scores_b: Dict[str, float] = {}
        for m in all_metrics:
            vals_a = [
                r.ragas_a[m]
                for r in paired
                if r.ragas_a.get(m) is not None
                and not math.isnan(r.ragas_a.get(m, float("nan")))
            ]
            vals_b = [
                r.ragas_b[m]
                for r in paired
                if r.ragas_b.get(m) is not None
                and not math.isnan(r.ragas_b.get(m, float("nan")))
            ]
            mean_scores_a[m] = sum(vals_a) / len(vals_a) if vals_a else 0.0
            mean_scores_b[m] = sum(vals_b) / len(vals_b) if vals_b else 0.0

        comparison = {
            "config_a": config_a_meta,
            "config_b": config_b_meta,
            "comparable": comparable,
            "per_question": per_question,
            "aggregate": {
                "wins_a": wins_a,
                "wins_b": wins_b,
                "ties": ties,
                "mean_scores_a": mean_scores_a,
                "mean_scores_b": mean_scores_b,
            },
        }

        ResultHandler.ab_comparisons.append(comparison)

        if idx_a == 0 and idx_b == 1:
            ResultHandler.ab_comparison = comparison

    @staticmethod
    def generate_pairwise_combinations(n_configs: int) -> List[Tuple[int, int]]:
        """Generate all pairwise index combinations for N configs."""
        return list(combinations(range(n_configs), 2))

    @staticmethod
    def build_comparisons(primary_metric: str) -> None:
        """Every pairwise A/B comparison, then the leaderboard, of ``results``.

        One path for the run (2+ arms) and for the judge merge (#732), which
        rebuilds both from the judged arms of a deferred result.
        """
        pairs = ResultHandler.generate_pairwise_combinations(len(ResultHandler.results))
        for idx_a, idx_b in pairs:
            paired = ResultHandler.pair_ab_results(idx_a, idx_b)
            ResultHandler.dump_ab_comparison(paired, idx_a, idx_b)
        ResultHandler.build_leaderboard(primary_metric)

    # Leaderboard metric name -> the aggregate key the run loop writes onto
    # total_results (service_benchmark.py RAGAS block). Order is display order.
    LEADERBOARD_METRICS: List[Tuple[str, str]] = [
        (name, f"aggregate_{name}") for name in RAGAS_METRIC_NAMES
    ]

    @staticmethod
    def build_leaderboard(primary_metric: str = "faithfulness") -> Dict[str, Any]:
        """Rank swept prompt variants by mean RAGAS metric.

        Reads each config's per-run aggregates from ResultHandler.results
        (the means the RAGAS block already wrote onto total_results) and
        builds a ranked leaderboard. Independent of the pairwise A/B plumbing:
        it never touches pair_ab_results/ab_comparisons.

        Each row: {name, agent_md_file, metrics{...}, primary_score, rank,
        incomplete, query_count, scored_counts{...}}. A metric is None (and the
        row `incomplete`) when its aggregate key is absent or NaN — never
        silently zeroed. Incomplete rows always sort after complete ones. Ties
        share a rank. `query_count` is the number of questions answered;
        `scored_counts[metric]` is how many non-NaN per-question scores actually
        backed that metric's mean (a judge timeout shrinks the sample without
        making the aggregate NaN).

        shared_context records the run context common to all variants and
        flags any drift (a hand-edited config that breaks apples-to-apples).
        """
        metric_names = [name for name, _ in ResultHandler.LEADERBOARD_METRICS]
        if primary_metric not in metric_names:
            logger.warning(
                "Leaderboard primary_metric '%s' is not a known RAGAS metric %s; "
                "falling back to 'faithfulness'.",
                primary_metric,
                metric_names,
            )
            primary_metric = "faithfulness"

        def _benchmarking(record: Dict[str, Any]) -> Dict[str, Any]:
            return (
                record.get("configuration", {})
                .get("services", {})
                .get("benchmarking", {})
            )

        rows: List[Dict[str, Any]] = []
        primary_was_enabled = False
        # Accumulate shared-context candidates to detect drift across configs.
        ctx_fields: Dict[str, set] = {
            "model": set(),
            "provider": set(),
            "evaluator_model": set(),
            # How hard the judge was pushed, and how long each row was given.
            # Not cosmetic: concurrency drives the judge's throttling, throttling
            # spends the one timeout budget that covers every retry, and a row
            # that runs out of budget comes back unscored -- leaving the scored
            # denominator. Arms judged under different pressure therefore carry
            # aggregates over different question sets. Both knobs, not just the
            # new one: singling out max_workers would leave the same hole open
            # one field along.
            "judge_max_workers": set(),
            "judge_timeout": set(),
            # Whether a judge ran at all, as a non-None token so the reduction
            # cannot drop it: `None` is filtered before comparison, which is how
            # a mixed sweep passed as "shared".
            "judge_participation": set(),
            "judge_identity": set(),
            "queries_path": set(),
            "corpus_fingerprint": set(),
        }
        corpus_warnings: List[str] = []

        for record in ResultHandler.results:
            bench = _benchmarking(record)
            total = record.get("total_results", {}) or {}

            agent_md_file = bench.get("agent_md_file", "") or ""
            name = bench.get("name") or (
                Path(agent_md_file).stem if agent_md_file else ""
            )

            # ``incomplete`` means "a metric this run was SUPPOSED to produce is
            # missing" — it flags the row in the console table and sorts it last.
            # LEADERBOARD_METRICS is a static SUPERSET of what any one run scores,
            # so judge only the metrics this run actually enabled; otherwise every
            # run that declines an optional metric reads as a defective run. A
            # config that omits the list runs the template default, which
            # DEFAULT_ENABLED_METRICS mirrors.
            ragas_settings = (bench.get("mode_settings") or {}).get(
                "ragas_settings"
            ) or {}
            expected = ragas_settings.get("enabled_metrics") or DEFAULT_ENABLED_METRICS

            metrics: Dict[str, Optional[float]] = {}
            incomplete = False
            for metric_name, agg_key in ResultHandler.LEADERBOARD_METRICS:
                value = total.get(agg_key)
                if value is None or (isinstance(value, float) and math.isnan(value)):
                    metrics[metric_name] = None
                    if metric_name in expected:
                        incomplete = True
                else:
                    metrics[metric_name] = float(value)

            # A rank is a claim about the metric being ranked BY, so a row with no
            # value for the primary metric cannot be ordered against one that has
            # it — whatever the run enabled. The sort reads a None primary score
            # as 0.0, so without this the row would take a normal numeric rank in
            # the complete tier instead of sorting last.
            if metrics[primary_metric] is None:
                incomplete = True

            # A record with no metric list but a real score for the primary metric
            # demonstrably ran it, so an observed score counts as evidence. Warning
            # "never enabled" there would be false, and a false warning teaches the
            # operator to ignore the real one.
            if primary_metric in expected or metrics[primary_metric] is not None:
                primary_was_enabled = True

            # Per-metric sample size actually behind each mean. The RAGAS block
            # computes aggregate_* via pandas .mean(), which skips NaN, so a
            # judge timeout on one question silently shrinks the sample for that
            # metric without making the aggregate NaN. Count the non-NaN
            # per-question scores so the leaderboard can show, e.g., a
            # faithfulness mean taken over 4 of 9 answered questions instead of
            # implying all 9 backed it. query_count is the answered count.
            single_question_results = record.get("single_question_results") or {}
            scored_counts: Dict[str, int] = {}
            for metric_name, _agg_key in ResultHandler.LEADERBOARD_METRICS:
                # Publish a sample size unless we are making no claim at all
                # about this metric: not enabled AND no score. A static list would
                # report 0 for a metric nobody enabled, which reads identically to
                # an enabled metric whose every judge call failed. A metric that
                # DID produce a score always keeps its count, even when it is
                # absent from `expected` (which falls back to the template
                # default when a record carries no metric list).
                if metric_name not in expected and metrics[metric_name] is None:
                    continue
                count = 0
                for q in single_question_results.values():
                    if not isinstance(q, dict):
                        continue
                    v = q.get(metric_name)
                    if v is not None and not (isinstance(v, float) and math.isnan(v)):
                        count += 1
                scored_counts[metric_name] = count

            if incomplete:
                logger.warning(
                    "Leaderboard: variant '%s' (%s) is incomplete — missing/NaN metrics: %s",
                    name,
                    agent_md_file,
                    [m for m in metric_names if metrics[m] is None and m in expected],
                )
            # Surface under-sampling even when the aggregate is a valid float.
            answered = len(single_question_results)
            undersampled = [
                f"{m}={scored_counts.get(m, 0)}/{answered}"
                for m in metric_names
                if metrics[m] is not None and scored_counts.get(m, 0) < answered
            ]
            if undersampled:
                logger.warning(
                    "Leaderboard: variant '%s' (%s) has under-sampled metrics "
                    "(mean over fewer than %d answered questions): %s",
                    name,
                    agent_md_file,
                    answered,
                    undersampled,
                )

            rows.append(
                {
                    "name": name,
                    "agent_md_file": agent_md_file,
                    "metrics": metrics,
                    "primary_score": metrics[primary_metric],
                    "incomplete": incomplete,
                    "query_count": answered,
                    "scored_counts": scored_counts,
                }
            )

            ctx_fields["model"].add(bench.get("model"))
            ctx_fields["provider"].add(bench.get("provider"))
            ctx_fields["evaluator_model"].add(ragas_settings.get("evaluator_model"))
            # From the RECORD, never recomputed from the block. The block is
            # always rendered, so recomputing claimed judge pressure for a
            # SOURCES-only sweep whose every record said no judge ran. The
            # record already holds the effective values, defaults substituted,
            # or None when no judge ran -- and None adds nothing, so an absent
            # judge stays absent instead of turning into a default.
            judge_pressure = record.get("ragas_effective_settings")
            if judge_pressure is not None:
                ctx_fields["judge_max_workers"].add(judge_pressure["max_workers"])
                ctx_fields["judge_timeout"].add(judge_pressure["timeout"])
            # Whether a judge ran at all is its own swept field. The reduction
            # below drops None before comparing, so adding pressure only for the
            # judged record let a mixed sweep -- a RAGAS arm beside a
            # SOURCES-only one -- see a single worker count and report it as
            # shared, when one arm never built a RunConfig. A non-None token on
            # every record keeps that difference visible, and stays a single
            # value (so silent) when every arm agrees.
            ctx_fields["judge_participation"].add(
                "none" if judge_pressure is None else "judged"
            )
            judge_identity = record.get("ragas_judge_identity_effective")
            if judge_identity is not None:
                ctx_fields["judge_identity"].add(canonical_identity(judge_identity))
            ctx_fields["queries_path"].add(bench.get("queries_path"))
            # The corpus is a swept-context field like any other: ranking arms
            # scored against different documents asserts controlled conditions
            # the run cannot support.
            ctx_fields["corpus_fingerprint"].add(record.get("corpus_fingerprint"))
            # An ABSENT key means the record predates corpus provenance and has
            # nothing to say; a key present and None means provenance ran and
            # came back undetermined. Only the latter is a finding.
            stability = record.get("corpus_unchanged_at_endpoints", _NOT_RECORDED)
            if stability is False:
                corpus_warnings.append(
                    f"the corpus changed while variant '{name}' was running; its "
                    "questions were not all scored against the same documents"
                )
            elif stability is None:
                corpus_warnings.append(
                    f"corpus stability is unknown for variant '{name}'; it was "
                    "not observed before and after the run"
                )
            tag_stability = record.get(
                "embedding_tags_unchanged_at_endpoints", _NOT_RECORDED
            )
            if tag_stability is False:
                corpus_warnings.append(
                    f"the embedding model tags changed while variant '{name}' was "
                    "running; some questions searched vectors of another model or "
                    "of no recorded model"
                )
            elif tag_stability is None:
                corpus_warnings.append(
                    f"embedding tag stability is unknown for variant '{name}'"
                )
            divergence = record.get("configuration_divergence") or []
            if divergence:
                corpus_warnings.append(
                    f"variant '{name}' did not run the settings it was selected "
                    f"to run; these differ: {', '.join(divergence)}"
                )

        # Complete rows first, then rows that scored the primary metric, then
        # best primary score first (descending, or ascending for a
        # lower-is-better metric). A missing score sorts on its own key: any
        # stand-in value is the best noise score, or ties a scored 0.0.
        best_first = 1.0 if primary_metric in LOWER_IS_BETTER_METRICS else -1.0
        rows.sort(
            key=lambda r: (
                1 if r["incomplete"] else 0,
                1 if r["primary_score"] is None else 0,
                best_first * (r["primary_score"] or 0.0),
            )
        )

        # A rank is a machine-readable claim that these variants were measured
        # under the same conditions. When corpus provenance says they were not,
        # withhold the ranking rather than manufacture an ordering a consumer
        # would read from rows[*].rank without ever seeing the warnings. The
        # metrics stay, so an operator can still inspect the run.
        comparable = ResultHandler.arms_comparable(ResultHandler.results)

        # Withholding every rank is correct but silent on its own; say why, or the
        # only symptom an operator sees is a leaderboard of null ranks.
        if rows and not primary_was_enabled:
            logger.warning(
                "Leaderboard: primary_metric '%s' was not enabled by any swept "
                "config, so no variant scored it and every rank is withheld "
                "(null). Add it to "
                "services.benchmarking.mode_settings.ragas_settings.enabled_metrics, "
                "or rank by a metric the run actually scored.",
                primary_metric,
            )

        # Dense ranking: equal primary scores share a rank.
        rank = 0
        prev_score: Any = object()
        for row in rows:
            score = row["primary_score"]
            if score is None:
                # A rank is a claim ABOUT the primary metric, so a row with no
                # score for it carries no rank — not a number a consumer would
                # compare. Sorting it last is not enough: the number itself is
                # what gets read out of the JSON. It also does not consume a rank,
                # so the scored rows keep 1..n.
                row["rank"] = None
                continue
            if score != prev_score:
                rank += 1
                prev_score = score
            row["rank"] = rank if comparable else None

        warnings: List[str] = []
        shared_context: Dict[str, Any] = {
            "corpus_snapshot_id": ResultHandler.get_corpus_snapshot_id(),
        }
        for field_name, values in ctx_fields.items():
            present = {v for v in values if v is not None}
            if len(present) <= 1:
                shared_context[field_name] = next(iter(present), None)
            else:
                shared_context[field_name] = sorted(str(v) for v in present)
                warnings.append(
                    f"{field_name} differs across swept configs: {sorted(str(v) for v in present)}"
                )
        warnings.extend(corpus_warnings)
        if warnings:
            for w in warnings:
                logger.warning("Leaderboard shared-context drift: %s", w)
        shared_context["warnings"] = warnings

        ResultHandler.leaderboard = {
            "shared_context": shared_context,
            "primary_metric": primary_metric,
            "comparable": comparable,
            "rows": rows,
        }
        return ResultHandler.leaderboard


class _IngestWaitBudgets(NamedTuple):
    """The three knobs that bound the benchmark's wait for the data-manager.

    ``stall_seconds`` is time since the *last successful* status poll, not total
    runtime -- an ingest that keeps answering can take as long as it needs.
    ``max_wait_seconds`` is the absolute backstop for an ingest that is alive
    but stuck; ``0`` disables it.
    """

    stall_seconds: int
    max_wait_seconds: int
    poll_interval_seconds: int


#: States that can count as evidence the ingest is working. Deliberately
#: narrow: `ingestion_status.py:29-33` starts the endpoint at "pending" and
#: only the ingestion thread moves it on, so an endpoint answering "pending"
#: (or anything unrecognized) forever means the ingest never got going.
_INGEST_PROGRESS_STATES = frozenset({"running"})

#: The step published *before* `ingestion_lock` is acquired
#: (`ingestion_status.py:46-48`). Every later step comes from inside the lock
#: (`data_manager.py:90-109`), so this is the one step that proves work has NOT
#: started.
_INGEST_PRELOCK_STEP = "initializing"

#: Steps a scheduled source refresh (``scheduled:<source>``) or an upload
#: (``upload``) publishes. They change the corpus, so the wait blocks on them,
#: but they are not the corpus build whose cost ``ingest_wall_seconds`` records.
_INGEST_REFRESH_STEP_PREFIX = "scheduled:"
_INGEST_UPLOAD_STEP = "upload"


def _is_refresh_step(step: Any) -> bool:
    step = str(step).strip().lower()
    return step == _INGEST_UPLOAD_STEP or step.startswith(_INGEST_REFRESH_STEP_PREFIX)


def _parse_aware_ingest_timestamp(value: Any) -> Optional[datetime]:
    """Parse an ISO-8601 ingest timestamp to an aware datetime, or `None`.

    `None` covers a parse failure (`TypeError`, `ValueError`) and a naive
    (offset-less) result -- the wait must never fail a benchmark on a
    malformed optional status field.
    """
    try:
        parsed = datetime.fromisoformat(value)
    except (TypeError, ValueError):
        return None
    if parsed.tzinfo is None:
        return None
    return parsed


def _ingest_progress_done(payload: Dict[str, Any]) -> Optional[int]:
    """Return `progress.done` from a status payload, or `None` if absent or malformed.

    Malformed means: `progress` is not a dict, `done` is missing, is a bool,
    is not an int, or is negative. A malformed counter is treated as absent so
    an old data manager without the counter field falls back to the pre-counter
    stall rule and is never falsely killed.
    """
    progress = payload.get("progress")
    if not isinstance(progress, dict):
        return None
    done = progress.get("done")
    if isinstance(done, bool) or not isinstance(done, int) or done < 0:
        return None
    return done


def _ingest_is_progressing(
    state: str,
    step: Any,
    done: Optional[int] = None,
    last_done: Optional[int] = None,
) -> bool:
    """Is this status payload evidence the ingest is actually doing work?

    Only payloads this accepts restart the stall budget. Rules applied in order:

    1. Any state but "running" → False. Notably the initial "pending", which
       persists forever if the ingestion thread never starts.
    2. Step "initializing" → False. Published before the ingest's work starts
       (and before `ingestion_lock` is taken when no other run holds it), so it
       never proves work. A scheduled refresh or an upload publishes its own
       ``scheduled:<source>`` or ``upload`` step instead.
    3. `done is None` → True. No counter present (older data manager, or a phase
       outside the embedding loop); fall back to the pre-counter rule where any
       running poll restarts the budget.
    4. Otherwise → `done != last_done`. The counter advanced → True; frozen → False.
       The first poll that carries a counter is always accepted (0 != None).
    """
    if state not in _INGEST_PROGRESS_STATES:
        return False
    if str(step).strip().lower() == _INGEST_PRELOCK_STEP:
        return False
    if done is None:
        return True
    return done != last_done


def _ingest_wait_budgets() -> _IngestWaitBudgets:
    return _IngestWaitBudgets(
        stall_seconds=int(os.environ.get("BENCH_INGEST_WAIT_TIMEOUT", "7200")),
        max_wait_seconds=int(os.environ.get("BENCH_INGEST_MAX_WAIT", "21600")),
        poll_interval_seconds=int(os.environ.get("BENCH_INGEST_POLL_INTERVAL", "5")),
    )


def _fetch_ingestion_status(url: str) -> Dict[str, Any]:
    """Read one ingestion-status payload. The injection seam for the wait loop."""
    with url_request.urlopen(url, timeout=5) as response:
        return json.loads(response.read().decode("utf-8"))


def _ingest_wait_timeout_message(
    reason: str,
    *,
    candidate_urls: List[str],
    last_ok_url: Optional[str],
    last_state: Optional[str],
    last_step: Any,
    errors_by_url: Dict[str, BaseException],
) -> str:
    """Explain an ingest timeout in terms of what the harness actually observed.

    Errors are kept per URL and reported against the URL they belong to, which
    is what issue #378's defect 2 needed in both its forms. The first form was
    a single `last_error` surviving a later candidate's success, so a timeout
    quoted a connection failure from a URL that was working around it. The
    second is subtler: when the URL that *had* been serving status goes down,
    the loop falls through the remaining candidates too, and one shared
    `last_error` ends up holding whatever the final fallback raised -- often an
    unrelated DNS failure for `host.containers.internal`. The operator needs
    the failure of the endpoint that was working, so that is what this reports.
    """
    if last_ok_url is None:
        # Nothing ever answered, so every candidate's error is current and each
        # one is a distinct fact about a distinct host. Label them.
        tried = "; ".join(
            f"{url}: {errors_by_url[url]}"
            for url in dict.fromkeys(candidate_urls)
            if url in errors_by_url
        )
        observed = f"none of the candidate status URLs ever answered ({tried})"
        return f"Timed out waiting for data-manager ingestion: {reason}. {observed}."

    observed = (
        f"last successful poll was {last_ok_url} -> "
        f"state={last_state} step={last_step}"
    )
    message = f"Timed out waiting for data-manager ingestion: {reason}. {observed}."
    serving_error = errors_by_url.get(last_ok_url)
    if serving_error is not None:
        message = f"{message} That URL now fails with: {serving_error}"
    return message


class Benchmarker:

    def __init__(self, configs: Path, q_to_a: dict[str, str]):
        self.queries_to_answers = normalize_bank(q_to_a)
        self.required_fields = ["user_input"]
        self.benchmark_name = os.environ["container_name"]
        self.all_config_files = self.get_all_configs(configs)
        self.judge_plan = plan_judge_run(
            self.all_config_files,
            package_dir=PACKAGE_DIR,
            git_info_path=EXTRA_METADATA_PATH,
        )
        self.all_config_files.append("FINISHED")
        self.previous_input_list = []
        self.chain = None
        self.config = None
        self.current_config = None

        self.load_new_configuration()
        self.data_path = self.config["global"]["DATA_PATH"]

    def get_all_configs(self, configs_dir):
        all_paths = []
        for root, _, filenames in os.walk(configs_dir):
            for file in filenames:
                full_path = os.path.join(root, file)
                all_paths.append(full_path)
        return all_paths

    def load_new_configuration(self):
        self.current_config = self.all_config_files.pop(0)
        if self.current_config == "FINISHED":
            return
        with open(self.current_config, "r") as f:
            config = yaml.safe_load(f)

        with open(CONFIG_PATH, "w") as f:
            yaml.dump(config, stream=f)

        del self.chain
        self.config = config
        self.benchmarking_configs = config["services"]["benchmarking"]
        # Schema validation is per-mode and SEPARATE from metric eligibility:
        # user_input is always required, SOURCES additionally requires `sources`,
        # and RAGAS requires nothing extra (an empty `reference` is a valid draft
        # row that per-metric eligibility, not load validation, excludes from the
        # context metrics). Recomputed fresh per config (never accumulated).
        self.required_fields = required_fields_for_modes(self.benchmarking_configs)

        # for now it only uses one pipeline (the first one) but maybe later we make this work for mulitple
        logger.info(f"loaded new configuration: {self.current_config}")
        benchmark_cfg = (
            config.get("services", {}).get("benchmarking", {})
            if isinstance(config, dict)
            else {}
        )
        pipeline = benchmark_cfg.get("agent_class")
        provider = benchmark_cfg.get("provider")
        model = benchmark_cfg.get("model")
        agent_md_file = benchmark_cfg.get("agent_md_file")
        ollama_url = benchmark_cfg.get("ollama_url")
        missing = [
            k
            for k, v in {
                "agent_class": pipeline,
                "provider": provider,
                "model": model,
                "agent_md_file": agent_md_file,
            }.items()
            if not v
        ]
        if missing:
            raise ValueError(
                f"Missing required benchmarking runtime fields in services.benchmarking: {', '.join(missing)}"
            )
        if str(provider).lower() == "local" and not ollama_url:
            raise ValueError(
                "Missing required benchmarking runtime field in services.benchmarking: ollama_url (required when provider is local)"
            )
        if ollama_url:
            os.environ["OLLAMA_HOST"] = str(ollama_url)

        # Bridge a `provider: local` SUT into the config the agent reads
        # (services.chat_app.providers.local), so an OpenAI-compatible endpoint
        # (e.g. the FASRC vLLM at .../v1) builds a ChatOpenAI client instead of the
        # Ollama client. No-op for non-local providers. See issue #73.
        apply_sut_local_provider(benchmark_cfg, get_static_config())

        agent_spec = None
        # Hashed at load time, from the text load_agent_spec parses, so the arm
        # record names the prompt this chain was built with.
        self.agent_md_sha256 = prompt_text_sha256(agent_md_file)
        try:
            agent_spec = load_agent_spec(Path(str(agent_md_file)))
        except AgentSpecError as exc:
            raise ValueError(
                f"Failed to load benchmark agent spec '{agent_md_file}': {exc}"
            ) from exc

        self._chain_kwargs = dict(
            pipeline=pipeline,
            agent_spec=agent_spec,
            default_provider=provider,
            default_model=model,
            prompt_overrides={},
        )
        self.chain = archi(
            pipeline,
            agent_spec=agent_spec,
            default_provider=provider,
            default_model=model,
            prompt_overrides={},
        )

    # Phase 1 audit (2026-06-01): archi() is NOT safe for parallel instantiation
    # due to three shared-global-state blockers:
    #   1. AsyncLoopThread MCP singleton at src/utils/mcp_utils.py:20
    #   2. PostgresServiceFactory.set_instance at src/utils/postgres_service_factory.py:169
    #   3. HuggingFaceEmbeddings singleton at src/data_manager/vectorstore_connector.py:33
    # Until those are fixed, the parallel chain pool MUST be invoked with
    # n_workers=1. The guard below is intentional — callers can lift it after a
    # follow-up "thread-safe archi" change resolves the three blockers.
    _PARALLEL_SAFE_MAX_WORKERS = 1

    def _create_chain_pool(self, n_workers: int) -> list:
        """Create a pool of independent chain instances for parallel execution."""
        if n_workers > self._PARALLEL_SAFE_MAX_WORKERS:
            raise RuntimeError(
                f"archi() is not thread-safe yet (Phase 1 audit identified 3 shared-state blockers); "
                f"n_workers={n_workers} would risk data corruption. Set n_workers=1 until blockers are fixed."
            )
        chains = [self.chain]
        kw = self._chain_kwargs
        for _ in range(n_workers - 1):
            chains.append(
                archi(
                    kw["pipeline"],
                    agent_spec=kw["agent_spec"],
                    default_provider=kw["default_provider"],
                    default_model=kw["default_model"],
                    prompt_overrides=kw["prompt_overrides"],
                )
            )
        logger.info(
            "Created pool of %d chain instances for parallel execution.", n_workers
        )
        return chains

    def _prefetch_questions_parallel(
        self,
        n_workers,
        config_num,
        total_configs,
        total_questions,
        run_start,
    ):
        """Run all questions in parallel using a pool of independent chain instances.

        Returns a dict mapping 1-based question_id to (result, elapsed_seconds).
        """
        if n_workers > self._PARALLEL_SAFE_MAX_WORKERS:
            raise RuntimeError(
                f"_prefetch_questions_parallel called with n_workers={n_workers}; "
                f"only n_workers=1 is safe today (see _create_chain_pool comment)."
            )
        chains = self._create_chain_pool(n_workers)
        logger.info(
            "Prefetching %d questions with %d parallel workers...",
            total_questions,
            n_workers,
        )

        def _ask(chain, question_id, question_text):
            formatted = [("User", question_text)]
            start = time.perf_counter()
            result = chain(history=formatted)
            elapsed = time.perf_counter() - start
            logger.info(
                "[Config %d/%d] Question %d/%d finished (%.2fs)",
                config_num,
                total_configs,
                question_id,
                total_questions,
                elapsed,
            )
            return question_id, result, elapsed

        results = {}
        with ThreadPoolExecutor(max_workers=n_workers) as executor:
            futures = {}
            for idx, question_item in enumerate(self.queries_to_answers):
                if type(question_item) is not dict:
                    continue
                if not all(f in question_item for f in self.required_fields):
                    continue
                qid = idx + 1
                chain = chains[idx % n_workers]
                future = executor.submit(_ask, chain, qid, question_item["user_input"])
                futures[future] = qid

            for future in as_completed(futures):
                try:
                    qid, result, elapsed = future.result()
                    results[qid] = (result, elapsed)
                except Exception:
                    qid = futures[future]
                    logger.exception("Question %d failed in parallel execution", qid)

        wall_elapsed = time.perf_counter() - run_start
        mins, secs = divmod(int(wall_elapsed), 60)
        logger.info(
            "Parallel prefetch complete: %d/%d questions in %dm%02ds wall time.",
            len(results),
            total_questions,
            mins,
            secs,
        )
        return results

    def get_ragas_llm_evaluator(self):
        from src.utils.ragas_scoring import build_ragas_judge_llm

        identity = ragas_judge_effective_identity(self.config)
        self._ragas_judge_identity = identity
        return build_ragas_judge_llm(
            identity,
            chat_openai=ChatOpenAI,
            get_model=get_model,
        )

    def get_ragas_embedding_model(self):
        from src.utils.ragas_scoring import build_ragas_embeddings

        ragas_configs = self.config["services"]["benchmarking"]["mode_settings"][
            "ragas_settings"
        ]
        embedding_model = ragas_configs["embedding_model"]
        return build_ragas_embeddings(
            embedding_model,
            openai_embeddings=OpenAIEmbeddings,
            huggingface_embeddings=HuggingFaceEmbeddings,
        )

    def prepare_match_fields(self, question_item):

        # either grab the match field(s) from the question item or use the default
        match_fields = question_item.get("source_match_field")
        if not match_fields:
            match_fields = self.benchmarking_configs["mode_settings"][
                "sources_settings"
            ]["default_match_field"]

        # make it to a list if it's passed as a string
        if isinstance(match_fields, str):
            match_fields = [match_fields] if match_fields else []

        n_sources = len(question_item.get("sources", []))
        if n_sources == 0:
            # Nothing to pair. A zero-reference row (e.g. a `should_refuse` anchor)
            # declares no sources, so a declared match field has nothing to match
            # against — that is not the count mismatch the raise below guards. See
            # `source_hits`, which already scores an empty match list as a clean
            # row rather than a failure.
            return []
        if not match_fields:
            # hardcode a default if nothing is provided
            match_fields = ["file_name"] * n_sources
        elif len(match_fields) == 1 and n_sources > 1:
            # expand single field to all sources
            match_fields = match_fields * n_sources
        elif len(match_fields) != n_sources:
            logger.error(
                "Number of match fields (%s) does not align with number of reference sources (%s); reusing the last field for the remaining references.",
                len(match_fields),
                n_sources,
            )
            raise ValueError(
                "Mismatch between number of match fields and reference sources."
            )

        return match_fields

    def _resolve_reference_match_fields(
        self, question_item, reference_sources, modes_being_run
    ):
        """Reference source match fields, computed only when SOURCES mode runs.

        ``prepare_match_fields`` requires the per-question match-field count to
        equal the number of reference sources. RAGAS-only banks legitimately
        carry zero-source rows (e.g. ``should_refuse`` questions), so computing
        match fields for them would raise even though SOURCES scoring is off.
        Returning empty lists for non-SOURCES runs keeps such banks consumable.
        """
        if "SOURCES" not in modes_being_run:
            return [], []
        match_fields_list = self.prepare_match_fields(question_item)
        formatted = self.prepare_reference_sources(reference_sources, match_fields_list)
        return match_fields_list, formatted

    def prepare_reference_sources(self, reference_sources, match_fields):

        # Clean and prepare reference sources
        raw_references: List[str] = []
        if isinstance(reference_sources, str):
            cleaned = reference_sources.strip()
            if cleaned and cleaned != "N/A":
                raw_references = [reference_sources]
        elif isinstance(reference_sources, list):
            raw_references = [ref for ref in reference_sources if ref not in (None, "")]
        elif reference_sources is None:
            raw_references = []
        else:
            raw_references = [reference_sources]
        reference_sources_list: List[str] = []
        for ref in raw_references:
            ref_str = str(ref).strip()
            if ref_str and ref_str != "N/A":
                reference_sources_list.append(ref_str)

        formatted_reference_sources = []
        for field, reference in zip(match_fields, reference_sources_list):
            formatted_reference_sources.append({field: reference})

        return formatted_reference_sources

    @staticmethod
    def _canonical_source(value: Any) -> str:
        """Canonical form of a gold/retrieved source value, for comparison only.

        Strips surrounding whitespace and a single trailing ``/`` from the URL
        *path* — the one difference that actually occurs between an authored bank
        URL and the ingested ``documents.url``. Deliberately conservative: it does
        NOT lowercase (paths are case-sensitive), normalize the scheme, or drop the
        query/fragment, because over-matching would silently conflate distinct
        pages — a worse failure than the miss it fixes, and an invisible one.

        The slash is stripped from the path only, so a query or fragment that
        legitimately ends in ``/`` (e.g. ``...?redirect=/kb/foo/``) is preserved.
        A value with no scheme (e.g. a ``file_name`` match field) parses as a bare
        path, so the same one-trailing-slash rule applies without special-casing.

        The rule lives in ``benchmark_provenance`` so the category-map records and
        the category slice join canonicalize exactly as matching does.
        """
        return canonical_source_url(value)

    def prepare_messages(self, raw_messages):
        """Format the langchain Messages into something we can store and view later."""
        formatted_messages = []
        for msg in raw_messages:
            if type(msg) is AIMessage:
                # there are two types of AI messages, content and tool calls
                # e.g. tool_calls=[{'name': 'search_vectorstore', 'args': {'query': 'CMSTRANSF-1078'}, 'id': '4a73724f-db40-41eb-9843-7f325df76f58', 'type': 'tool_call'}]
                if hasattr(msg, "tool_calls") and msg.tool_calls:
                    for tool_call in msg.tool_calls:
                        formatted_messages.append(
                            {
                                "type": "tool_call",
                                "tool_name": tool_call.get("name"),
                                "tool_args": tool_call.get("args", {}).get(
                                    "query", "No query found."
                                ),
                                "total_duration": getattr(
                                    msg, "response_metadata", {}
                                ).get("total_duration", None),
                            }
                        )
                elif hasattr(msg, "content"):
                    formatted_messages.append(
                        {
                            "type": "ai_message",
                            "content": msg.content,
                            "total_duration": getattr(msg, "response_metadata", {}).get(
                                "total_duration", None
                            ),
                        }
                    )
            elif type(msg) is HumanMessage:
                # we don't store these...
                pass
            elif type(msg) is ToolMessage:
                # we don't store these?
                logger.debug(msg)
                pass
            else:
                logger.warning(f"Unexpected message type: {type(msg)}")
        return formatted_messages

    def get_source_results(
        self,
        result: Dict,
        formatted_reference_sources: List[Dict[str, str]],
    ) -> List[bool]:
        """
        For each reference source, check the specified metadata field in the retrieved documents.
        The reference sources and match fields are paired one-to-one; a single string field is
        expanded to cover all provided sources. Returns summary information and whether all
        reference sources were found.

        Comparison is on the canonical form of both sides (see ``_canonical_source``):
        banks author the canonical page URL with a trailing slash, while the
        sitemap-driven ingest stores it without one, and an exact compare scored
        every gold source as a miss regardless of retrieval quality.
        """
        sources = result.get("source_documents", [])
        logger.info("Agent found %s sources.", len(sources))

        matches: List[bool] = []
        for source in formatted_reference_sources:
            field, reference = list(source.items())[0]
            canonical_reference = self._canonical_source(reference)
            logger.debug(
                "Checking for reference source '%s' in field '%s'", reference, field
            )
            for document in sources:
                metadata = getattr(document, "metadata", {}) or {}
                value = metadata.get(field)
                if value is None:
                    continue
                if isinstance(value, list):
                    values = [self._canonical_source(v) for v in value if v is not None]
                else:
                    values = [self._canonical_source(value)]
                logger.info("Returned source '%s': %s", field, values)
                logger.debug(
                    "Checking reference '%s' against document metadata field '%s': %s",
                    reference,
                    field,
                    values,
                )
                if canonical_reference in values:
                    logger.debug(
                        "Matched reference source '%s' in document metadata.", reference
                    )
                    matches.append(True)
                    break
            else:
                matches.append(False)

        # match is determined if at least once source is found
        logger.info("Source matching result: %s", matches)
        return matches

    def get_ragas_results(self, rows, keys, results_by_key):
        """Score each enabled RAGAS metric over its OWN eligible subset, attaching
        each per-row score back to its question by key.

        ``rows`` are the modern-dialect ragas records
        (``user_input``/``retrieved_contexts``/``response``/``reference``) for the
        scorable questions; ``keys`` are their per-question keys (from #92's
        ``scorable_items``) in the same order; ``results_by_key`` is the keyed
        result dict each score is written onto. A context metric skips rows whose
        ``reference`` is empty (a draft row) and a metric with no eligible row
        records ``n/a`` WITHOUT invoking ragas — so each aggregate is a mean over
        real rows, not a skip-NaN mean over a hidden partial denominator. Returns
        the per-metric ``aggregate_<metric>`` + ``<metric>_scored`` dict.

        WARNING: mutates ``results_by_key`` in place (adds each metric's score to
        the matching question entry).
        """
        from src.utils.ragas_scoring import RagasScoreOutcome, score_ragas

        enabled_metrics = self.benchmarking_configs["mode_settings"]["ragas_settings"][
            "enabled_metrics"
        ]
        ragas_settings = self.config["services"]["benchmarking"]["mode_settings"][
            "ragas_settings"
        ]
        verbosity = self.config.get("global", {}).get("verbosity", 0)
        judge_provider, judge_model = ragas_judge_identity(self.config)

        outcome = RagasScoreOutcome()
        self._ragas_scored = False
        try:
            score_ragas(
                rows,
                keys,
                results_by_key,
                enabled_metrics=enabled_metrics,
                ragas_settings=ragas_settings,
                verbosity=verbosity,
                judge_factory=self.get_ragas_llm_evaluator,
                embeddings_factory=self.get_ragas_embedding_model,
                judge_provider=judge_provider,
                judge_model=judge_model,
                outcome=outcome,
            )
            return outcome.aggregates
        finally:
            self._ragas_scored = outcome.scored
            self._judge_usage = outcome.usage
            # The D10 fields of this arm's judge (#732); run() merges them into
            # the four-field identity it records. None when no judge was built.
            self._ragas_judge_extension = (
                None
                if outcome.decoding is None
                else {
                    "model_revision": None,
                    "precision": None,
                    "server_image_digest": None,
                    "server_args": None,
                    "decoding": outcome.decoding,
                    "run_config": ragas_run_config_kwargs(ragas_settings, verbosity),
                    "batch_size": ragas_settings["batch_size"] or None,
                    "chunk_size": None,
                    "embedding": outcome.embedding,
                    "metrics": [m for m in RAGAS_METRIC_NAMES if m in enabled_metrics],
                }
            )

    def _recorded_judge_identity(self):
        """The judge identity this arm records: #618's four fields plus D10's.

        The four-field ``_ragas_judge_identity`` alone when no judge was built
        or the arm has no extension. The scorer of an inline run is the
        benchmark image; its identity is computed once per run (``pip freeze``).
        """
        base = getattr(self, "_ragas_judge_identity", None)
        fields = getattr(self, "_ragas_judge_extension", None)
        if base is None or fields is None:
            return base
        if getattr(self, "_inline_scorer", None) is None:
            self._inline_scorer = inline_scorer_identity(PACKAGE_DIR)
        return extended_identity(base, scorer=self._inline_scorer, **fields)

    def _source_scorable_count(self) -> int:
        """The source-accuracy denominator: questions that declare expected sources.

        A zero-source row — the `should_refuse` anchor is the reason this exists —
        has nothing to retrieve, so it is neither a hit nor a miss and must not sit
        in the denominator. Every other row does, so a failed retrieval still
        registers as a miss rather than quietly vanishing from the average.
        """
        return sum(
            1
            for q in self.queries_to_answers
            if isinstance(q, dict) and q.get("sources")
        )

    def _process_config(self, modes_being_run):
        """Answer + score every question for the current config.

        Returns ``(question_wise_results, total_results)``. Per-question failures
        are isolated (see ``_answer_and_score_question``) so one bad question never
        aborts the run; an all-failed config yields ``n/a`` aggregates rather than
        an empty RAGAS dataset.
        """
        question_id = 0
        question_wise_results: Dict[str, Any] = {}
        total_results: Dict[str, Any] = {}
        ragas_input: List[Dict[str, Any]] = []
        relative_source_accuracy = 0.0
        source_accuracy = 0.0

        for question_item in self.queries_to_answers:

            logger.info("")
            logger.info("====================================")
            logger.info(f"Answering question: {question_id + 1}")

            if type(question_item) is not dict:
                logger.error(
                    f"Each item in the question to answer list must be a dictionary, but got {type(question_item)}"
                )
                continue
            if not all(field in question_item for field in self.required_fields):
                logger.error(
                    f"Each item in the question to answer list must contain the following fields: {self.required_fields}, but got {question_item.keys()}"
                )
                continue

            logger.info(f"Question: {question_item['user_input']}")
            logger.info(f"Reference Answer: {question_item.get('reference') or 'N/A'}")
            logger.info(f"Reference Sources: {question_item.get('sources', 'N/A')}")

            question_id += 1
            # Answer + score is isolated: a failure returns a marked entry instead
            # of aborting the run (see _answer_and_score_question).
            bundle = self._answer_and_score_question(
                question_item, question_id, modes_being_run
            )
            q_results = bundle["q_results"]
            question_wise_results[f"question_{question_id}"] = q_results

            # Only clean successes contribute RAGAS input and source matches;
            # failed/degraded rows return None for both.
            if bundle["dataset_result"] is not None:
                ragas_input.append(bundle["dataset_result"])

            rel_hit, strict_hit = source_hits(
                bundle["matches"], q_results.get("reference_sources_metadata", [])
            )
            relative_source_accuracy += rel_hit
            source_accuracy += strict_hit

            logger.info("====================================")
            logger.info("")

        if "RAGAS" in modes_being_run:
            # Whether the judge scored anything for this arm. `run()` passes it
            # to `handle_results`, which records no judge settings when it is
            # False (#518). get_ragas_results sets it True only when a metric
            # invokes the judge. Left untouched when RAGAS is not a mode.
            self._ragas_scored = False
            plan = getattr(self, "judge_plan", None)
            if writes_bundle(plan):
                # Deferred (#731, design D6): write this arm's judge bundle in
                # place of the judge. No judge or embedding object is built and
                # no aggregate is written; _ragas_scored stays False, so
                # handle_results records the #518 null judge fields. An arm with
                # no scorable row still writes a bundle: the merge waits for
                # every arm. inline+bundle writes the same bundle and then falls
                # through to the inline judge below, so a judge failure never
                # costs the bundle.
                self._judge_bundle = write_judge_bundle(
                    OUTPUT_DIR / plan.bundle_dir,
                    result_basename=self.result_basename,
                    arm_index=self._arm_index,
                    arm_count=plan.arm_count,
                    rows=ragas_input,
                    keys=list(scorable_items(question_wise_results).keys()),
                    enabled_metrics=self.benchmarking_configs["mode_settings"][
                        "ragas_settings"
                    ]["enabled_metrics"],
                    ragas_settings=self.config["services"]["benchmarking"][
                        "mode_settings"
                    ]["ragas_settings"],
                    verbosity=self.config.get("global", {}).get("verbosity", 0),
                    code_version=plan.code_version,
                    package_digest=plan.package_digest,
                    judge_mode=plan.mode,
                )
            if scores_inline(plan) and ragas_input:
                logger.info("Starting to collect RAGAS results")
                # scorable_items carries #92's per-question keys in ragas_input
                # order; get_ragas_results scores each metric over its own
                # eligible subset and attaches scores back BY KEY (never
                # positionally — Codex #93 F5).
                scorable = scorable_items(question_wise_results)
                total_results.update(
                    self.get_ragas_results(ragas_input, list(scorable.keys()), scorable)
                )
            elif scores_inline(plan):
                # No scorable input (all failed/degraded): #92's config-level n/a
                # guard emits NaN for every metric, with no empty-Dataset ragas call.
                # Tolerant read: this is the FAILURE path, so an unreadable or
                # absent metric list must not turn a degraded run into a crash.
                # None falls back to emitting every known metric, the behaviour
                # before the list was threaded through.
                enabled = (
                    (
                        (getattr(self, "benchmarking_configs", None) or {}).get(
                            "mode_settings"
                        )
                        or {}
                    ).get("ragas_settings")
                    or {}
                ).get("enabled_metrics")
                total_results.update(
                    build_ragas_aggregates(
                        None, enabled_metrics=enabled or DEFAULT_ENABLED_METRICS
                    )
                )

        if "SOURCES" in modes_being_run:
            # Denominator is the questions that DECLARE expected sources, not the
            # total count. A failed/degraded row still counts as a miss, but a
            # zero-source row (a `should_refuse` anchor) has no source to hit or
            # miss — counting it would either fabricate a hit or dilute the score.
            # The count is emitted alongside so the report stops re-deriving it
            # from len(questions).
            total_results.update(
                build_source_aggregates(
                    relative_source_accuracy,
                    source_accuracy,
                    self._source_scorable_count(),
                )
            )

        return question_wise_results, total_results

    def _answer_and_score_question(self, question_item, question_id, modes_being_run):
        """Answer and score one question, isolating failures.

        Isolation boundary (openspec harden-benchmark-and-agent-resilience): any
        exception from answering OR per-question scoring is caught and returned as a
        marked failure entry, so one bad question never aborts the whole run. A
        context-overflow *degraded* answer (marked by the agent in
        ``PipelineOutput.metadata``) is recorded with ``status="degraded"`` and
        excluded from the RAGAS input and source scoring, so it is never counted as a
        clean success.

        Returns a dict with keys ``q_results`` (always), ``dataset_result`` (RAGAS
        input for this question, or ``None``), and ``matches`` (source-match booleans,
        or ``None``).
        """
        question = question_item["user_input"]
        reference_answer = question_item.get("reference", "")
        reference_sources = question_item.get("sources", "N/A")
        # The answering model's tokens for this question (#835).
        recorder = answer_recorder(getattr(self, "_chain_kwargs", None))
        try:
            formatted_question = [("User", question)]
            start = time.perf_counter()
            with recording(recorder):
                result = self.chain(history=formatted_question, callbacks=[recorder])
            end = time.perf_counter()
            logger.info(
                f"Finished answering question: {question_id} ({end - start:.2f}s)"
            )

            status = classify_metadata(
                result.get("metadata") if hasattr(result, "get") else None
            )

            q_results: Dict[str, Any] = {}
            q_results["time_elapsed"] = end - start
            q_results["question"] = question
            # reference_answer is "" for a draft row (empty reference). That raw
            # empty drives context-metric eligibility in dataset_result below, but
            # the human-facing result / Argilla record needs a non-empty value
            # (its reference_answer field is a required TextField), so store an
            # "N/A" sentinel for display while the ragas payload keeps the raw "".
            q_results["reference_answer"] = reference_answer or "N/A"
            q_results["answer"] = result["answer"]
            q_results["status"] = status
            q_results["messages"] = self.prepare_messages(result.get("messages", []))
            q_results["usage"] = question_usage(recorder)

            match_fields_list, formatted_reference_sources = (
                self._resolve_reference_match_fields(
                    question_item, reference_sources, modes_being_run
                )
            )
            q_results["reference_sources_match_fields"] = match_fields_list
            q_results["reference_sources_metadata"] = formatted_reference_sources

            # A degraded (context-overflow) answer must not be scored as a clean
            # success: skip source matching AND RAGAS input for it, so it neither
            # stamps `matched` onto its sources (Codex F4) nor feeds aggregates.
            scorable = status == OK

            matches = None
            if "SOURCES" in modes_being_run and scorable:
                matches = self.get_source_results(result, formatted_reference_sources)
                for idx, source in enumerate(q_results["reference_sources_metadata"]):
                    source["matched"] = matches[idx]

            sources_metadata: List[Dict[str, Any]] = []
            sources_trunc_content: List[str] = []
            for document in result["source_documents"]:
                metadata = getattr(document, "metadata", {}) or {}
                sources_metadata.append(metadata)
                sources_trunc_content.append(
                    getattr(document, "page_content", "")[:300]
                )
            q_results["sources_metadata"] = sources_metadata
            q_results["sources_trunc_content"] = sources_trunc_content
            q_results["anchor_type"] = (
                question_item.get("anchor_type", "")
                if isinstance(question_item, dict)
                else ""
            )
            if isinstance(question_item, dict) and "difficulty" in question_item:
                q_results["difficulty"] = question_item["difficulty"]

            dataset_result = None
            if "RAGAS" in modes_being_run and scorable:
                contexts = [s.page_content for s in result["source_documents"]]
                # ragas 0.3.5 modern dialect: the agent's answer is `response`;
                # the bank's ground-truth answer is `reference` (never `response`).
                dataset_result = {
                    "user_input": question,
                    "retrieved_contexts": contexts,
                    "response": result["answer"],
                    "reference": reference_answer,
                }

            return {
                "q_results": q_results,
                "dataset_result": dataset_result,
                "matches": matches,
            }
        except Exception as exc:  # isolate: one question must not abort the run
            logger.error(
                "Question %s failed; recording a failure entry and continuing: %s",
                question_id,
                exc,
            )
            failure = build_failure_entry(
                question=question,
                reference_answer=reference_answer,
                error=exc,
                question_item=question_item,
            )
            # The calls made before the failure were still spent.
            failure["usage"] = question_usage(recorder)
            return {"q_results": failure, "dataset_result": None, "matches": None}

    def run(self):
        _result_ts = ResultHandler.result_timestamp()
        self.result_basename = f"{self.benchmark_name}-{_result_ts}"

        ingest_wall_seconds = self.wait_for_ingestion_completion()

        modes_being_run = set(self.benchmarking_configs["modes"])

        # Merge anchor questions, if any. Anchors live in a separate JSON so
        # they can be versioned independently of the per-round query bank.
        # Each anchor carries an `anchor_type` ("easy_retrieve", "reasoning",
        # "should_refuse"); we propagate that into per-question results below
        # so the Argilla push and analysis notebook can surface it as
        # metadata only (graders see no "anchor" marker in any field).
        self._merge_anchor_questions()

        logger.info("")
        logger.info("====== Starting benchmark: %s ======", self.benchmark_name)
        logger.info("Modes being run: %s", modes_being_run)
        logger.info(
            f"Processing {len(self.queries_to_answers)} questions and {len(self.all_config_files)} configuration(s)."
        )
        logger.info("")

        # 0-based position of the arm in benchmarking_results; a deferred arm
        # names its judge bundle with it (#731, design D5).
        arm_index = 0
        # One judge mode per run (D8a); handle_results picks the arm's judge
        # fields from it. A bench built without a plan is inline.
        arm_judge_mode = getattr(getattr(self, "judge_plan", None), "mode", MODE_INLINE)
        while self.all_config_files:
            # Read the corpus BEFORE the arm's questions, so the report can show
            # whether they were all scored against the same documents.
            arm_config = getattr(self.chain, "config", None)
            arm_identity = ResultHandler.check_collection(arm_config)
            corpus_before = ResultHandler.get_corpus_fingerprint(arm_config)
            _, category_map_before = ResultHandler.get_category_map(arm_config)
            self._judge_usage = None
            self._ragas_judge_identity = None
            self._ragas_judge_extension = None
            self._ragas_scored = None
            self._judge_bundle = None
            self._arm_index = arm_index
            question_wise_results, total_results = self._process_config(modes_being_run)
            ResultHandler.handle_results(
                Path(self.current_config),
                question_wise_results,
                total_results,
                corpus_before=corpus_before,
                category_map_before=category_map_before,
                agent_md_sha256=getattr(self, "agent_md_sha256", None),
                # The chain's own snapshot, taken by archi.__init__ before these
                # questions ran -- not a fresh query, which would report the
                # config as it stands now rather than as the arm used it.
                running_config=getattr(self.chain, "config", None),
                # What this invocation actually ran, not what this arm's file
                # declares: one `modes_being_run` is applied to every arm.
                modes_executed=modes_being_run,
                # Measured once, before the sweep, and stamped on every arm --
                # there is one ingest wait per invocation, not one per arm.
                # Ingestion can continue in the background, so a later arm may
                # score a corpus this number did not build. The signal for that
                # is `corpus_fingerprint` differing ACROSS arms, not
                # `corpus_unchanged_at_endpoints`: a re-ingest landing wholly
                # between two arms leaves that boolean True on both sides.
                ingest_wall_seconds=ingest_wall_seconds,
                ingest_wall_source=getattr(self, "ingest_wall_source", None),
                retrieval_identity=arm_identity,
                judge_usage=getattr(self, "_judge_usage", None),
                ragas_scored=getattr(self, "_ragas_scored", None),
                judge_identity=self._recorded_judge_identity(),
                judge_bundle=getattr(self, "_judge_bundle", None),
                judge_mode=arm_judge_mode,
            )
            self.load_new_configuration()
            arm_index += 1

        ResultHandler.add_metadata()

        # A/B comparison: pair results across configs when 2+ were run, then
        # the prompt-sweep leaderboard, which ranks every config by mean RAGAS
        # metric. Auto-enabled — no explicit flag — because there's no useful
        # "skip pairing" case when the user gave us multiple configs.
        if len(ResultHandler.results) >= 2:
            primary_metric = str(
                self.config.get("services", {})
                .get("benchmarking", {})
                .get("primary_metric", "faithfulness")
            )
            ResultHandler.build_comparisons(primary_metric)
            for comp in ResultHandler.ab_comparisons:
                logger.info(
                    ResultHandler.ab_summary_line(
                        comp["config_a"]["name"],
                        comp["config_b"]["name"],
                        len(comp["per_question"]),
                        comp["aggregate"],
                    )
                )
            leaderboard = ResultHandler.leaderboard
            logger.info(
                "Prompt-sweep leaderboard (ranked by %s):",
                leaderboard["primary_metric"],
            )
            for line in ResultHandler.leaderboard_table_lines(leaderboard):
                logger.info("%s", line)

        # Push to Argilla when ARCHI_ARGILLA=1 in the benchmarks container env.
        # The CLI flag --argilla on `archi evaluate` sets this (see Task 2.5).
        argilla_enabled = os.environ.get("ARCHI_ARGILLA", "").strip().lower() in (
            "1",
            "true",
            "yes",
        )
        if argilla_enabled:
            try:
                from src.utils.benchmark_argilla import (
                    generate_dataset_name,
                    push_ab_results_to_argilla,
                    push_multi_ab_results_to_argilla,
                    push_single_results_to_argilla,
                    write_state_file,
                )

                corpus_id = ResultHandler.get_corpus_snapshot_id()
                # services.benchmarking.argilla.min_submitted (default 2) drives
                # inter-rater reliability sample size by configuring rg.TaskDistribution.
                argilla_cfg = (
                    self.config.get("services", {})
                    .get("benchmarking", {})
                    .get("argilla", {})
                    or {}
                )
                min_submitted = int(argilla_cfg.get("min_submitted", 2))
                if (
                    ResultHandler.ab_comparisons
                    and len(ResultHandler.ab_comparisons) > 1
                ):
                    dataset_names = push_multi_ab_results_to_argilla(
                        ResultHandler.ab_comparisons,
                        self.benchmark_name,
                        corpus_snapshot_id=corpus_id,
                        min_submitted=min_submitted,
                    )
                    write_state_file(
                        dataset_name=dataset_names[0] if dataset_names else "",
                        dataset_names=dataset_names,
                    )
                    ResultHandler.metadata["argilla_datasets"] = dataset_names
                    logger.info(
                        "Argilla export complete. %d datasets created (corpus_snapshot_id=%s). "
                        "Open Argilla to grade: archi grade --serve",
                        len(dataset_names),
                        corpus_id,
                    )
                elif ResultHandler.ab_comparison:
                    argilla_dataset_name = generate_dataset_name(self.benchmark_name)
                    benchmark_output = {
                        "benchmarking_results": ResultHandler.results,
                        "ab_comparison": ResultHandler.ab_comparison,
                    }
                    push_ab_results_to_argilla(
                        benchmark_output,
                        argilla_dataset_name,
                        corpus_snapshot_id=corpus_id,
                        min_submitted=min_submitted,
                    )
                    write_state_file(argilla_dataset_name)
                    ResultHandler.metadata["argilla_dataset"] = argilla_dataset_name
                    logger.info(
                        "Argilla export complete. Dataset: '%s' (corpus_snapshot_id=%s). "
                        "Open Argilla to grade: archi grade --serve",
                        argilla_dataset_name,
                        corpus_id,
                    )
                else:
                    argilla_dataset_name = generate_dataset_name(self.benchmark_name)
                    benchmark_output = {
                        "benchmarking_results": ResultHandler.results,
                    }
                    push_single_results_to_argilla(
                        benchmark_output,
                        argilla_dataset_name,
                        corpus_snapshot_id=corpus_id,
                        min_submitted=min_submitted,
                    )
                    write_state_file(argilla_dataset_name)
                    ResultHandler.metadata["argilla_dataset"] = argilla_dataset_name
                    logger.info(
                        "Argilla export complete. Dataset: '%s' (corpus_snapshot_id=%s). "
                        "Open Argilla to grade: archi grade --serve",
                        argilla_dataset_name,
                        corpus_id,
                    )
            except Exception:
                logger.exception(
                    "Argilla push failed — results were still dumped to disk."
                )

        ResultHandler.dump_artifacts(self.benchmark_name, timestamp=_result_ts)
        if is_deferred(getattr(self, "judge_plan", None)):
            write_result_complete(OUTPUT_DIR, self.result_basename)
        return

    def _merge_anchor_questions(self) -> None:
        """Splice anchor questions into the run's question set.

        Anchors are per-FASRC reference questions of three types
        (easy_retrieve, reasoning, should_refuse) that run on every round.
        They detect cross-round regressions and ground the comparison —
        they should NOT live in the main per-round question bank.

        Config knobs (all under services.benchmarking.anchors, all optional):
          enabled (bool, default True)   — disable entirely with `false`
          path (str)                     — override the default JSON path
        Default path: examples/benchmarking/anchor_questions.json

        Each anchor gets `anchor_type` set on the merged question dict; this
        flows through to the per-question result, then onto the Argilla
        record as metadata (NOT a visible field). Graders see anchors as
        ordinary records.
        """
        anchor_cfg = self.benchmarking_configs.get("anchors", {}) or {}
        if anchor_cfg.get("enabled", True) is False:
            logger.info("Anchor merging disabled by config; skipping.")
            return

        path_str = (
            anchor_cfg.get("path") or "examples/benchmarking/anchor_questions.json"
        )
        anchor_path = Path(path_str)
        if not anchor_path.is_absolute():
            # Resolve relative to the data path (matches how queries_path is read).
            candidates = [Path(self.data_path) / anchor_path, anchor_path]
            anchor_path = next((p for p in candidates if p.exists()), candidates[-1])

        if not anchor_path.exists():
            logger.warning(
                "Anchor questions file not found at %s; running without anchors.",
                anchor_path,
            )
            return

        try:
            anchors = json.loads(anchor_path.read_text())
        except (OSError, json.JSONDecodeError) as exc:
            logger.warning("Failed to read anchor file %s: %s", anchor_path, exc)
            return

        if not isinstance(anchors, list) or not anchors:
            logger.warning("Anchor file %s is empty or malformed.", anchor_path)
            return

        # The anchor file is a load path separate from queries_path; normalize it
        # onto the modern dialect so migrated (or legacy) anchors dedup and merge
        # on `user_input` rather than being silently skipped (Codex #93 F1).
        anchors = normalize_bank(anchors)

        existing_questions = {
            q.get("user_input")
            for q in self.queries_to_answers
            if isinstance(q, dict) and q.get("user_input")
        }
        merged = list(self.queries_to_answers)
        added = 0
        for a in anchors:
            if not isinstance(a, dict) or not a.get("user_input"):
                continue
            if a["user_input"] in existing_questions:
                continue  # Anchor already in the bank — don't duplicate.
            merged.append(a)
            added += 1
        self.queries_to_answers = merged
        logger.info(
            "Merged %d anchor questions from %s (%d total questions).",
            added,
            anchor_path,
            len(merged),
        )

    def wait_for_ingestion_completion(
        self,
        *,
        fetch: Optional[Callable[[str], Dict[str, Any]]] = None,
        clock: Callable[[], float] = time.monotonic,
        sleep: Callable[[float], None] = time.sleep,
        wall_now: Callable[[], datetime] = lambda: datetime.now(timezone.utc),
    ) -> Optional[float]:
        """Block until the data-manager reports ingestion complete.

        Returns the wall-clock seconds this ingest was observed working, or
        `None` when it was never observed working at all -- the run found the
        corpus already built. Never `0.0`: that would put a fabricated
        measurement where "not measured" belongs (issue #417).

        The span runs from the first poll `_ingest_is_progressing` accepts to
        the one reporting `completed`, so queue time behind another holder of
        `ingestion_lock` is excluded but everything after work starts is
        included. It approximates the ingest rather than measuring it, and errs
        in both directions: ingestion that ran before this container started
        polling cannot be seen at all, and non-ingest time after polling began
        is counted.

        When the `completed` payload carries usable `started_at`/`finished_at`
        timestamps (both parse to aware datetimes, `finished_at >= started_at`,
        no refresh or upload step was seen on any answered poll, and its
        `run_id` is the one of the first progressing poll when both are
        known), those timestamps give the duration of the visible run instead.
        A refresh or upload that no poll sampled stays inside that span. `self.ingest_wall_source`
        records which measurement was used: `"status_timestamps"` (the
        timestamps), `"harness_observed"` (the polled span), `"missed"` (an
        ingest ran but this wait never saw it progressing -- detected by a
        `run_id` change or a first poll already `completed` after this wait
        started), or `None` (nothing was measured, e.g. a reused corpus).

        `fetch`, `clock`, `sleep`, and `wall_now` are injection seams for the
        tests only; production calls this with no arguments.

        Neither bound on this wait is a total-runtime deadline on a *healthy*
        ingest. `BENCH_INGEST_WAIT_TIMEOUT` is a **stall** budget: it restarts
        on every poll reporting `state=running`, so an ingest that keeps
        reporting progress is never killed merely for being slow. That was
        issue #378 -- a 106-minute embedding phase aborted at exactly 7200s
        while all 1433 of its status polls were succeeding, two minutes short
        of finishing. `BENCH_INGEST_MAX_WAIT` is the absolute backstop for the
        other failure: an ingest that reports progress forever without ever
        completing.

        Two judgement calls, both deliberate:

        - Restart on *progress*, not on a **changing `step`**.
          `data_manager.py:108-109` emits "Updating vectorstore" once for the
          whole embedding phase, so the step string is constant for hours on a
          healthy run; a step-change rule would kill exactly the runs this
          exists to protect. When the data manager publishes a `progress`
          counter, the budget instead restarts on each advancing `done` value.
        - Restart on *progress* only, not on any **answered** poll --
          `_ingest_is_progressing` decides. An endpoint stuck at `pending`, or
          at `running`/`initializing` because this ingest is queued behind
          another holder of `ingestion_lock`, is answering happily while
          nothing of ours is happening; the stall budget must end those,
          exactly as the old absolute deadline did. A `progress` counter on
          those excluded payloads does not override the exclusion.
        """
        budgets = _ingest_wait_budgets()
        fetch = fetch or _fetch_ingestion_status
        dm_cfg = self.config.get("services", {}).get("data_manager", {})
        # external_port is the HOST-side mapping (e.g. 7881 for benchmarks);
        # internal_port is what the data-manager listens on INSIDE the compose
        # network (e.g. 7871). The container-to-container URL must use the
        # internal port; the host-network fallbacks use the external port.
        dm_external_port = dm_cfg.get("external_port", 7871)
        dm_internal_port = dm_cfg.get("internal_port", 7871)
        # Order matters: try the cheap-success cases first. In bridge mode the
        # in-network hostname resolves; in --hostmode the container shares the
        # host network so the data-manager is reachable at localhost on its
        # *internal* port (it binds directly to the host, no port mapping).
        status_urls = [
            f"http://data-manager:{dm_internal_port}/api/ingestion/status",
            f"http://localhost:{dm_internal_port}/api/ingestion/status",
            f"http://localhost:{dm_external_port}/api/ingestion/status",
            f"http://host.containers.internal:{dm_external_port}/api/ingestion/status",
        ]
        self.ingest_wall_source: Optional[str] = None
        harness_start_wall = wall_now()
        start_time = clock()
        last_ok_at = start_time
        last_ok_url: Optional[str] = None
        last_state: Optional[str] = None
        last_step: Any = None
        # Per URL, not one shared "last error": an error belongs to the host
        # that raised it, and only the serving URL's failure explains a timeout.
        errors_by_url: Dict[str, BaseException] = {}
        # When this ingest was first seen actually working -- NOT when the
        # waiting started. A run queued behind another holder of
        # `ingestion_lock` sits at `running`/`initializing` while nothing of its
        # own happens, and charging that queue time to the corpus would make the
        # campaign's cost table depend on what else the data-manager was doing.
        # Still None at the completed poll = no ingest was observed at all (#417).
        ingest_started_at: Optional[float] = None
        # The first refresh or upload step seen after the ingest started. The
        # data manager holds "completed" back while such a run is queued, so
        # the ingest ended here, not at the completed poll.
        ingest_ended_at: Optional[float] = None
        last_done: Optional[int] = None
        attempt = 0
        # The run identity of the very first answered poll (any state), and
        # whether that poll was itself already `completed` -- D3's two tells
        # for an ingest this wait never saw progressing.
        first_poll_seen = False
        first_poll_run_id: Any = None
        first_poll_state: Optional[str] = None
        first_poll_finished_at: Any = None
        # Set on ANY answered poll, not just ones inside the observed ingest
        # span -- D2's third rule taints the timestamps even if the refresh
        # was seen before the ingest's own first progressing poll.
        saw_refresh_or_upload_step = False
        # The run identity at the first progressing poll. A failed upload can
        # publish `error` mid-ingest, and the ingest's next step then starts a
        # new identity; the `completed` timestamps then cover only the tail.
        observed_run_id: Any = None

        logger.info(
            "Waiting for data-manager ingestion to complete before benchmarking..."
        )
        if not budgets.max_wait_seconds:
            # When the data manager publishes a progress counter the stall
            # budget catches a wedged ingest. Without it (older data manager,
            # or phases outside the embedding loop), an ingest wedged inside
            # `update_vectorstore()` still answers "running" forever and only
            # the ceiling can end it. Disabling the ceiling is a legitimate
            # choice for a corpus larger than the default 6h -- but an
            # unattended run that hangs silently burns its allocation, so it
            # must not be a quiet one.
            logger.warning(
                "BENCH_INGEST_MAX_WAIT=0: no absolute ceiling on this wait. An "
                "ingest that wedges while still reporting state=running will "
                "block the benchmark indefinitely."
            )
        while True:
            attempt += 1
            for status_url in status_urls:
                try:
                    payload = fetch(status_url)
                except (
                    url_error.URLError,
                    TimeoutError,
                    ValueError,
                    json.JSONDecodeError,
                ) as exc:
                    errors_by_url[status_url] = exc
                    continue

                state = str(payload.get("state", "")).lower()
                step = payload.get("step")
                done = _ingest_progress_done(payload)
                logger.info(
                    "Ingestion status check #%s via %s -> state=%s step=%s progress=%s",
                    attempt,
                    status_url,
                    state,
                    step,
                    done,
                )
                # THIS URL answered, so only ITS own recorded failure is stale.
                # Another candidate's error is still that candidate's business
                # and stays on the books against it (defect 2). Reachability
                # facts update on any answer; the stall budget restarts only on
                # evidence of actual progress.
                errors_by_url.pop(status_url, None)
                last_ok_url = status_url
                last_state = state
                last_step = step
                if not first_poll_seen:
                    first_poll_seen = True
                    first_poll_run_id = payload.get("run_id")
                    first_poll_state = state
                    first_poll_finished_at = payload.get("finished_at")
                if _is_refresh_step(step):
                    saw_refresh_or_upload_step = True
                if _ingest_is_progressing(state, step, done=done, last_done=last_done):
                    last_ok_at = clock()
                    last_done = done
                    if not _is_refresh_step(step):
                        if ingest_started_at is None:
                            ingest_started_at = last_ok_at
                            observed_run_id = payload.get("run_id")
                    elif ingest_started_at is not None and ingest_ended_at is None:
                        ingest_ended_at = last_ok_at

                if state == "completed":
                    logger.info("Data-manager ingestion completed; starting benchmark.")
                    started_dt = _parse_aware_ingest_timestamp(
                        payload.get("started_at")
                    )
                    finished_dt = _parse_aware_ingest_timestamp(
                        payload.get("finished_at")
                    )
                    timestamp_duration: Optional[float] = None
                    if (
                        started_dt is not None
                        and finished_dt is not None
                        and finished_dt >= started_dt
                    ):
                        timestamp_duration = (finished_dt - started_dt).total_seconds()
                    completed_run_id = payload.get("run_id")
                    timestamps_usable = (
                        timestamp_duration is not None
                        and not saw_refresh_or_upload_step
                        and (
                            observed_run_id is None
                            or completed_run_id is None
                            or completed_run_id == observed_run_id
                        )
                    )

                    if ingest_started_at is None:
                        missed = (
                            completed_run_id is not None
                            and completed_run_id != first_poll_run_id
                        )
                        if not missed and first_poll_state == "completed":
                            first_finished_dt = _parse_aware_ingest_timestamp(
                                first_poll_finished_at
                            )
                            missed = (
                                first_finished_dt is not None
                                and first_finished_dt > harness_start_wall
                            )
                        if missed:
                            self.ingest_wall_source = "missed"
                            return timestamp_duration if timestamps_usable else None
                        self.ingest_wall_source = None
                        return None

                    if timestamps_usable:
                        self.ingest_wall_source = "status_timestamps"
                        return timestamp_duration
                    if ingest_ended_at is None:
                        ingest_ended_at = clock()
                    self.ingest_wall_source = "harness_observed"
                    return ingest_ended_at - ingest_started_at
                if state == "error":
                    raise RuntimeError(
                        f"Data-manager ingestion failed at step '{step}': "
                        f"{payload.get('error')}"
                    )
                break

            now = clock()
            stalled_for = now - last_ok_at
            elapsed = now - start_time
            if stalled_for >= budgets.stall_seconds:
                raise TimeoutError(
                    _ingest_wait_timeout_message(
                        f"no progress reported for {stalled_for:.0f}s "
                        f"(BENCH_INGEST_WAIT_TIMEOUT={budgets.stall_seconds}s; "
                        "the budget restarts whenever the ingest reports "
                        "progress, never on total runtime)",
                        candidate_urls=status_urls,
                        last_ok_url=last_ok_url,
                        last_state=last_state,
                        last_step=last_step,
                        errors_by_url=errors_by_url,
                    )
                )
            if budgets.max_wait_seconds and elapsed >= budgets.max_wait_seconds:
                raise TimeoutError(
                    _ingest_wait_timeout_message(
                        f"still not complete after {elapsed:.0f}s "
                        f"(BENCH_INGEST_MAX_WAIT={budgets.max_wait_seconds}s)",
                        candidate_urls=status_urls,
                        last_ok_url=last_ok_url,
                        last_state=last_state,
                        last_step=last_step,
                        errors_by_url=errors_by_url,
                    )
                )

            sleep(budgets.poll_interval_seconds)


if __name__ == "__main__":

    _init_runtime()

    query_file = Path("QandA.txt")
    configs_folder = Path("configs")

    with open(Path(query_file), "r") as f:
        question_to_answer = json.load(f)

    benchmarker = Benchmarker(configs_folder, question_to_answer)
    benchmarker.run()
    logger.info("\n\nFINISHED RUNNING\n\n")
