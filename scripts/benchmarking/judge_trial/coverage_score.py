#!/usr/bin/env python3
"""Reference coverage of one judge bundle: did each answer say what its reference says?

    coverage_score.py --bundle <bundle folder> --out-dir <folder> --judge-env <file> \
        (--socket <unix socket> | --base-url <url>) [--max-workers 8] \
        [--server-image-digest D] [--scorer-image-digest D] [--job-id ID]

Per row the judge does two things. It splits the REFERENCE answer into claims, once per
reference text: the claims are kept in ``<out-dir>/reference_claims.json`` and reused for
every bundle scored into that folder, so every arm is measured against the same claims.
Then it reads the model's answer and marks each claim as supported or not. The score is

    reference_coverage = claims the answer supports / claims in the reference

Statements the answer adds beyond the reference are not counted at all. That is the point:
RAGAS ``answer_correctness`` counts them as false positives, so a longer correct answer
scores lower (measured on the 2026-12 hosted-model pilot). Whether those extra statements
are backed by the retrieved documents is what ``faithfulness`` measures; read the two
together.

The two judge steps are the prompts of ragas ``FactualCorrectness`` (claim decomposition at
high atomicity and high coverage, then its NLI check with the answer as the premise). Its
own ``mode="recall"`` is not used: it counts matches from the answer's claims and misses
from the reference's claims, so an answer that restates one fact three times scores higher.

The job runs this file through ``judge_trial.sbatch`` with ``TRIAL_SCORER_SCRIPT=
coverage_score.py``. It takes the options of ``trial_score.py`` (``--metrics`` and
``--chunk-size`` are accepted and ignored) and writes ``<bundle name>.judge_scores.json``
in the same shape (``scores``, ``aggregates``, ``nan_counts``, ``errors``), plus the claims
and verdicts of every row under ``details``. A row with no usable verdict has NO score and
a reason; it is never scored 0 or 1. Use an output folder of its own: a bundle that already
has a scores file there is skipped. Exit codes: 0 scored (or already scored), 1 refused,
2 usage.
"""

from __future__ import annotations

import argparse
import asyncio
import fcntl
import hashlib
import json
import os
import socket
import sys
import time
from pathlib import Path
from typing import Any, Awaitable, Callable, Dict, List, Optional, Sequence, Tuple

if __package__:
    from . import trial_score as _ts
else:  # run as a file: in the repo, or bind-mounted from a trial package
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    import trial_score as _ts  # type: ignore[no-redef]

from src.utils.benchmark_schema import json_safe  # noqa: E402
from src.utils.judge_identity import ragas_version  # noqa: E402
from src.utils.judge_scorer import BundleFailed, load_bundle  # noqa: E402

Refused = _ts.Refused
METRIC = "reference_coverage"
ATOMICITY = "high"  # one fact per claim, so partial credit is counted per fact
COVERAGE = "high"  # every fact of the reference becomes a claim
VERDICT_RETRIES = 1
DEFAULT_MAX_WORKERS = 8
CLAIMS_FILE = "reference_claims.json"

Split = Callable[[str], Awaitable[List[str]]]
Verify = Callable[[str, List[str]], Awaitable[List[bool]]]


class ClaimsCache:
    """The claims of each reference text, split once and kept in one JSON file.

    Keyed by the SHA-256 of the reference text. ``path`` of ``None`` keeps them in memory.

    Several scoring jobs may share one file, each holding its own snapshot of it. A save
    therefore re-reads the file under a lock and merges: claims already saved for a
    reference win, so every job scores a reference against the same claims and no job
    drops what another saved.
    """

    def __init__(self, path: Optional[Path]):
        self.path = path
        self._entries: Dict[str, Dict[str, Any]] = {}
        self._pending: Dict[str, "asyncio.Future[List[str]]"] = {}
        if path is not None:
            self._entries = self._load()

    def _load(self) -> Dict[str, Dict[str, Any]]:
        if self.path is None or not self.path.is_file():
            return {}
        try:
            loaded = json.loads(self.path.read_text())
        except ValueError as exc:
            raise Refused(f"{self.path} does not load: {exc}") from exc
        if not isinstance(loaded, dict):
            raise Refused(f"{self.path} is not a JSON object")
        return loaded

    @staticmethod
    def key(reference: str) -> str:
        return hashlib.sha256(reference.encode("utf-8")).hexdigest()

    async def claims(self, reference: str, split: Split) -> List[str]:
        key = self.key(reference)
        if key in self._entries:
            return list(self._entries[key]["claims"])
        if key in self._pending:  # another row with this reference is being split
            return list(await self._pending[key])
        future: "asyncio.Future[List[str]]" = asyncio.get_running_loop().create_future()
        self._pending[key] = future
        try:
            claims = [str(c).strip() for c in await split(reference) if str(c).strip()]
            if claims:  # an empty split is not kept: a later run may ask again
                # Saving is inside the guarded block: a failed save must reach the
                # rows waiting on this reference, or they would wait forever.
                claims = self._keep(key, {"reference": reference, "claims": claims})
        except BaseException as exc:
            future.set_exception(exc)
            future.exception()  # mark it retrieved: the caller below re-raises it
            raise
        finally:
            del self._pending[key]
        future.set_result(claims)
        return list(claims)

    def _keep(self, key: str, entry: Dict[str, Any]) -> List[str]:
        """Save *entry* unless the file already has this reference; return the kept claims."""
        if self.path is None:
            self._entries[key] = entry
            return list(entry["claims"])
        lock = self.path.with_suffix(self.path.suffix + ".lock")
        with open(lock, "w") as handle:
            fcntl.flock(handle, fcntl.LOCK_EX)
            try:
                merged = self._load()
                merged.update(
                    {k: v for k, v in self._entries.items() if k not in merged}
                )
                merged.setdefault(key, entry)
                tmp = self.path.with_suffix(self.path.suffix + f".{os.getpid()}.tmp")
                tmp.write_text(json.dumps(merged, sort_keys=True, indent=1) + "\n")
                os.replace(tmp, self.path)
                self._entries = merged
            finally:
                fcntl.flock(handle, fcntl.LOCK_UN)
        return list(self._entries[key]["claims"])


def _no_score(error: str, claims: Sequence[str] = ()) -> Dict[str, Any]:
    return {
        "value": None,
        "error": error,
        "claims": list(claims),
        "verdicts": [],
        "supported": 0,
        "total": len(claims),
    }


async def cover_row(
    row: Dict[str, Any], cache: ClaimsCache, split: Split, verify: Verify
) -> Dict[str, Any]:
    """The coverage record of one row. Never raises for a judge error: the row then has
    ``value`` ``None`` and the reason in ``error``."""
    reference = str(row.get("reference") or "").strip()
    response = str(row.get("response") or "").strip()
    if not reference:
        return _no_score("the row has no reference")
    try:
        claims = await cache.claims(reference, split)
    except Exception as exc:
        return _no_score(f"{type(exc).__name__}: {str(exc)[:300]}")
    if not claims:
        return _no_score("the reference gave no claims")
    if not response:
        verdicts = [False] * len(claims)
    else:
        verdicts = []
        for _ in range(1 + VERDICT_RETRIES):
            try:
                verdicts = [bool(v) for v in await verify(response, claims)]
            except Exception as exc:
                return _no_score(f"{type(exc).__name__}: {str(exc)[:300]}", claims)
            if len(verdicts) == len(claims):
                break
        if len(verdicts) != len(claims):
            return _no_score(
                f"the judge returned {len(verdicts)} verdicts for {len(claims)} claims",
                claims,
            )
    supported = sum(verdicts)
    return {
        "value": supported / len(claims),
        "error": None,
        "claims": claims,
        "verdicts": verdicts,
        "supported": supported,
        "total": len(claims),
    }


def build_ragas_steps(
    llm: Any, callbacks: Optional[List[Any]] = None
) -> Tuple[Split, Verify]:
    """The two judge steps, from the prompts of ragas ``FactualCorrectness``."""
    from ragas.metrics._factual_correctness import (
        ClaimDecompositionInput,
        FactualCorrectness,
    )
    from ragas.metrics._faithfulness import NLIStatementInput

    metric = FactualCorrectness(llm=llm, atomicity=ATOMICITY, coverage=COVERAGE)

    async def split(reference: str) -> List[str]:
        result = await metric.claim_decomposition_prompt.generate(
            data=ClaimDecompositionInput(response=reference),
            llm=llm,
            callbacks=callbacks,
        )
        return list(result.claims)

    async def verify(answer: str, claims: List[str]) -> List[bool]:
        result = await metric.nli_prompt.generate(
            data=NLIStatementInput(context=answer, statements=claims),
            llm=llm,
            callbacks=callbacks,
        )
        return [bool(s.verdict) for s in result.statements or []]

    return split, verify


def live_steps(
    env: Dict[str, Optional[str]],
    socket_path: Optional[str],
    base_url: Optional[str],
    timeout: int = 600,
) -> Tuple[Tuple[Split, Verify], Any]:
    """The judge steps against the served judge, and the recorder of its token usage."""
    from ragas import RunConfig
    from ragas.llms import LangchainLLMWrapper

    from src.utils.llm_usage import UsageRecorder

    judge = _ts.judge_factory_for(env, socket_path=socket_path, base_url=base_url)()
    recorder = UsageRecorder("vllm", env["JUDGE_MODEL_ID"] or "")
    llm = LangchainLLMWrapper(judge, run_config=RunConfig(timeout=timeout))
    return build_ragas_steps(llm, callbacks=[recorder]), recorder


def _scorer_sha256() -> str:
    return "sha256:" + hashlib.sha256(Path(__file__).read_bytes()).hexdigest()


def checkpoint_path(
    out_dir: Path,
    bundle: Path,
    env: Dict[str, Optional[str]],
    *,
    server_image_digest: Optional[str] = None,
    scorer_image_digest: Optional[str] = None,
) -> Path:
    """Where *bundle*'s saved rows live for this judge and this scorer.

    The name carries a digest of everything that decides a verdict: the judge model,
    revision, precision, server arguments and request options, the two image digests,
    this script and its settings. A run under a different judge or scorer gets its own
    file, so rows judged one way are never resumed as if judged another.
    """
    identity = {
        "model": env.get("JUDGE_MODEL_ID"),
        "revision": env.get("JUDGE_MODEL_REVISION"),
        "precision": env.get("JUDGE_PRECISION"),
        "server_args": env.get("JUDGE_SERVER_ARGS"),
        "request_options": _ts.request_options(env),
        "server_image_digest": server_image_digest,
        "scorer_image_digest": scorer_image_digest,
        "script_sha256": _scorer_sha256(),
        "atomicity": ATOMICITY,
        "coverage": COVERAGE,
        "verdict_retries": VERDICT_RETRIES,
    }
    digest = hashlib.sha256(
        json.dumps(json_safe(identity), sort_keys=True).encode("utf-8")
    ).hexdigest()[:16]
    return Path(out_dir) / f"{Path(bundle).name}.coverage.{digest}.partial.jsonl"


def _read_checkpoint(path: Path) -> Dict[str, Dict[str, Any]]:
    """The rows already scored, keyed by row key.

    A last line with no newline that is not valid JSON is a write cut short by a stopped
    job: the file is truncated to the end of the last complete line. Any other invalid
    line is refused with its line number.
    """
    if not path.is_file():
        return {}
    data = path.read_bytes()
    body, newline, tail = data.rpartition(b"\n")
    lines = body.split(b"\n") if newline else []
    keep = len(body) + len(newline)
    done: Dict[str, Dict[str, Any]] = {}
    for number, raw in enumerate(lines, 1):
        if not raw.strip():
            continue
        try:
            record = json.loads(raw)
        except ValueError as exc:
            raise Refused(f"{path} line {number} does not load: {exc}") from exc
        done[record["key"]] = record
    if tail.strip():
        try:
            record = json.loads(tail)
        except ValueError:
            with open(path, "r+b") as handle:
                handle.truncate(keep)
                handle.flush()
                os.fsync(handle.fileno())
        else:  # a complete record that only lacks its newline
            done[record["key"]] = record
            with open(path, "ab") as handle:
                handle.write(b"\n")
    return done


async def _cover_rows(
    rows: List[Dict[str, Any]],
    keys: List[str],
    cache: ClaimsCache,
    steps: Tuple[Split, Verify],
    done: Dict[str, Dict[str, Any]],
    checkpoint: Path,
    max_workers: int,
    label: str,
) -> None:
    gate = asyncio.Semaphore(max_workers)
    todo = [(row, key) for row, key in zip(rows, keys) if key not in done]

    async def one(row: Dict[str, Any], key: str) -> None:
        async with gate:
            record = {"key": key, **await cover_row(row, cache, *steps)}
        with open(checkpoint, "a") as handle:
            handle.write(json.dumps(json_safe(record), sort_keys=True) + "\n")
        done[key] = record
        print(
            f"coverage_score: {label} {len(done)}/{len(keys)} rows",
            file=sys.stderr,
            flush=True,
        )

    await asyncio.gather(*(one(row, key) for row, key in todo))


def score_coverage_bundle(
    bundle: Path,
    out_dir: Path,
    env: Dict[str, Optional[str]],
    *,
    steps: Tuple[Split, Verify],
    recorder: Any = None,
    max_workers: int = DEFAULT_MAX_WORKERS,
    server_image_digest: Optional[str] = None,
    scorer_image_digest: Optional[str] = None,
    job_id: Optional[str] = None,
) -> Path:
    """Score *bundle* and write ``<out_dir>/<bundle name>.judge_scores.json``.

    Resumes from ``checkpoint_path(...)``, a file named for this judge and this scorer;
    reference claims come from (and go to) ``<out_dir>/reference_claims.json``.
    """
    bundle, out_dir = Path(bundle), Path(out_dir)
    if not out_dir.is_dir():
        raise Refused(f"--out-dir {out_dir} is not a folder")
    if (
        out_dir.resolve() == bundle.resolve()
        or bundle.resolve() in out_dir.resolve().parents
    ):
        raise Refused(f"--out-dir {out_dir} must be outside the bundle folder")
    target = _ts.scores_path(out_dir, bundle)
    if target.exists():
        print(f"coverage_score: {target} exists; nothing to do", file=sys.stderr)
        return target
    try:
        manifest, rows, keys = load_bundle(bundle)
    except BundleFailed as exc:
        raise Refused(f"{bundle}: {exc}") from exc

    started = _ts._utc_now()
    t0 = time.monotonic()
    cache = ClaimsCache(out_dir / CLAIMS_FILE)
    checkpoint = checkpoint_path(
        out_dir,
        bundle,
        env,
        server_image_digest=server_image_digest,
        scorer_image_digest=scorer_image_digest,
    )
    done = _read_checkpoint(checkpoint)
    resumed = len(done)
    asyncio.run(
        _cover_rows(
            rows, keys, cache, steps, done, checkpoint, max_workers, bundle.name
        )
    )

    values = [done[key]["value"] for key in keys if done[key]["value"] is not None]
    totals = [done[key]["total"] for key in keys if done[key]["total"]]
    elapsed = round(time.monotonic() - t0, 1)
    result = {
        "bundle": bundle.name,
        "rows_sha256": manifest["rows_sha256"],
        "result_basename": manifest.get("result_basename"),
        "bundle_judge_mode": manifest.get("judge_mode"),
        "row_count": len(rows),
        "metrics": [METRIC],
        "judge": {
            "provider": "vllm",
            "model": env["JUDGE_MODEL_ID"],
            "revision": env["JUDGE_MODEL_REVISION"],
            "precision": env["JUDGE_PRECISION"],
            "server_args": env.get("JUDGE_SERVER_ARGS"),
            "request_options": _ts.request_options(env),
            "server_image_digest": server_image_digest,
        },
        "settings": {
            "atomicity": ATOMICITY,
            "coverage": COVERAGE,
            "verdict_retries": VERDICT_RETRIES,
            "max_workers": max_workers,
        },
        "scorer": {
            "script_sha256": _scorer_sha256(),
            "image_digest": scorer_image_digest,
            "ragas_version": ragas_version(),
        },
        "judge_execution": {
            "job_id": job_id,
            "node": socket.gethostname(),
            "started_at": started,
            "finished_at": _ts._utc_now(),
            "elapsed_seconds_this_attempt": elapsed,
            "rows_resumed_from_checkpoint": resumed,
            "rows_judged_this_run": len(rows) - resumed,
            "requeue_count": int(os.environ.get("SLURM_RESTART_COUNT") or 0),
        },
        "judge_usage_this_attempt": recorder.snapshot() if recorder else None,
        "scores": {
            key: {METRIC: done[key]["value"]}
            for key in keys
            if done[key]["value"] is not None
        },
        "aggregates": {METRIC: sum(values) / len(values) if values else None},
        "nan_counts": {METRIC: len(keys) - len(values)},
        "errors": {
            METRIC: sorted({done[key]["error"] for key in keys if done[key]["error"]})
        },
        "claims_per_reference": {
            "mean": sum(totals) / len(totals) if totals else None,
            "one_claim_share": (
                sum(1 for t in totals if t == 1) / len(totals) if totals else None
            ),
        },
        "details": {
            key: {
                k: done[key][k]
                for k in ("claims", "verdicts", "supported", "total", "error")
            }
            for key in keys
        },
    }
    data = json.dumps(json_safe(result), sort_keys=True, indent=2, allow_nan=False)
    tmp = target.with_suffix(target.suffix + ".tmp")
    tmp.write_text(data + "\n")
    os.replace(tmp, target)
    return target


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = argparse.ArgumentParser(
        description="Reference coverage of one judge bundle, with the judge a trial job serves."
    )
    parser.add_argument("--bundle", required=True, type=Path)
    parser.add_argument("--out-dir", required=True, type=Path)
    parser.add_argument("--judge-env", required=True, type=Path)
    parser.add_argument("--socket", help="the vLLM Unix socket (the Slurm job)")
    parser.add_argument(
        "--base-url", help="an OpenAI-compatible URL instead of --socket (smoke tests)"
    )
    parser.add_argument("--metrics", help="accepted for the job's command; ignored")
    parser.add_argument("--chunk-size", help="accepted for the job's command; ignored")
    parser.add_argument("--max-workers", type=int, default=DEFAULT_MAX_WORKERS)
    parser.add_argument("--server-image-digest")
    parser.add_argument("--scorer-image-digest")
    parser.add_argument("--job-id", default=os.environ.get("SLURM_JOB_ID"))
    args = parser.parse_args(argv)
    if args.max_workers < 1:
        print("coverage_score: --max-workers must be 1 or more", file=sys.stderr)
        return 2
    try:
        if bool(args.socket) == bool(args.base_url):
            raise Refused("give exactly one of --socket and --base-url")
        env = _ts.read_judge_env(args.judge_env)
        if not (args.bundle / "manifest.json").is_file():
            raise Refused(f"{args.bundle} has no manifest.json")
        steps, recorder = live_steps(env, args.socket, args.base_url)
        target = score_coverage_bundle(
            args.bundle,
            args.out_dir,
            env,
            steps=steps,
            recorder=recorder,
            max_workers=args.max_workers,
            server_image_digest=args.server_image_digest,
            scorer_image_digest=args.scorer_image_digest,
            job_id=args.job_id,
        )
    except Refused as exc:
        print(f"coverage_score: refused: {exc}", file=sys.stderr)
        return 1
    print(f"coverage_score: wrote {target}", file=sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main())
