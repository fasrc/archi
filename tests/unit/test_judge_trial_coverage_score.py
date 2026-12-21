"""Reference coverage: the share of a reference answer's claims that the answer supports.

No ragas and no server: the two judge steps (split a reference into claims, verify claims
against an answer) are stubs.
"""

from __future__ import annotations

import asyncio
import json
import sys
import types

import pytest

from scripts.benchmarking.judge_trial import coverage_score as cs
from src.utils.judge_bundle import write_judge_bundle

ENV = {
    "JUDGE_MODEL_ID": "openai/gpt-oss-120b",
    "JUDGE_MODEL_REVISION": "b5c939de",
    "JUDGE_PRECISION": "checkpoint",
}


class _Steps:
    """Stub judge. A reference "a. b. c" has the claims a, b and c; a claim is supported
    when the answer contains it."""

    def __init__(self, wrong_counts=0, fail=False, no_claims=False):
        self.split_calls = 0
        self.verify_calls = 0
        self.wrong_counts = wrong_counts
        self.fail = fail
        self.no_claims = no_claims

    async def split(self, reference):
        self.split_calls += 1
        if self.no_claims:
            return []
        return [part.strip() for part in reference.split(".") if part.strip()]

    async def verify(self, answer, claims):
        self.verify_calls += 1
        if self.fail:
            raise RuntimeError("the judge server stopped")
        if self.wrong_counts:
            self.wrong_counts -= 1
            return [True]
        return [claim in answer for claim in claims]


def _cover(row, steps, cache=None):
    cache = cache if cache is not None else cs.ClaimsCache(None)
    return asyncio.run(cs.cover_row(row, cache, steps.split, steps.verify))


# --- one row ---------------------------------------------------------------------------------


def test_coverage_is_the_share_of_reference_claims_the_answer_supports():
    row = {"reference": "three days. gpu partition", "response": "it is three days"}
    record = _cover(row, _Steps())
    assert record["value"] == 0.5
    assert record["claims"] == ["three days", "gpu partition"]
    assert record["verdicts"] == [True, False]
    assert (record["supported"], record["total"]) == (1, 2)


def test_extra_statements_in_the_answer_do_not_change_the_score():
    short = {"reference": "three days", "response": "three days"}
    long = {
        "reference": "three days",
        "response": "three days. serial jobs are allowed. always request a time limit",
    }
    assert _cover(short, _Steps())["value"] == _cover(long, _Steps())["value"] == 1.0


def test_a_reference_that_gives_no_claims_has_no_score():
    record = _cover(
        {"reference": "x", "response": "y"},
        _Steps(no_claims=True),
    )
    assert record["value"] is None
    assert "no claims" in record["error"]


def test_a_missing_reference_has_no_score():
    steps = _Steps()
    record = _cover({"reference": " ", "response": "y"}, steps)
    assert record["value"] is None and "no reference" in record["error"]
    assert steps.split_calls == 0


def test_an_empty_answer_supports_nothing_and_asks_the_judge_nothing():
    steps = _Steps()
    record = _cover({"reference": "a. b", "response": "  "}, steps)
    assert record["value"] == 0.0
    assert record["verdicts"] == [False, False]
    assert steps.verify_calls == 0


def test_a_wrong_number_of_verdicts_is_asked_again_once():
    steps = _Steps(wrong_counts=1)
    record = _cover({"reference": "a. b", "response": "a b"}, steps)
    assert record["value"] == 1.0
    assert steps.verify_calls == 2


def test_a_wrong_number_of_verdicts_twice_has_no_score():
    steps = _Steps(wrong_counts=2)
    record = _cover({"reference": "a. b", "response": "a b"}, steps)
    assert record["value"] is None
    assert "1 verdicts for 2 claims" in record["error"]


def test_a_judge_error_has_no_score_and_keeps_the_reason():
    record = _cover({"reference": "a", "response": "a"}, _Steps(fail=True))
    assert record["value"] is None
    assert "RuntimeError: the judge server stopped" in record["error"]


# --- the claims of a reference are split once ------------------------------------------------


def test_a_reference_is_split_once_and_the_claims_are_kept(tmp_path):
    path = tmp_path / "reference_claims.json"
    steps = _Steps()
    cache = cs.ClaimsCache(path)
    _cover({"reference": "a. b", "response": "a"}, steps, cache)
    _cover({"reference": "a. b", "response": "b"}, steps, cache)
    assert steps.split_calls == 1
    # A later job (another bundle, another arm) reads the same claims back.
    again = _Steps()
    _cover({"reference": "a. b", "response": "a"}, again, cs.ClaimsCache(path))
    assert again.split_calls == 0
    stored = json.loads(path.read_text())
    assert [entry["claims"] for entry in stored.values()] == [["a", "b"]]


def test_two_jobs_that_split_the_same_reference_end_with_the_same_claims(tmp_path):
    """Two scoring jobs share one claims file but each loads its own snapshot (#890)."""
    path = tmp_path / "reference_claims.json"
    first, second = cs.ClaimsCache(path), cs.ClaimsCache(
        path
    )  # both loaded while empty

    async def split_first(reference):
        return ["a", "b"]

    async def split_second(reference):
        return ["a and b"]  # the same reference, split differently by the other job

    kept = asyncio.run(first.claims("a. b", split_first))
    other = asyncio.run(second.claims("a. b", split_second))
    assert kept == ["a", "b"]
    assert other == ["a", "b"]  # the first job's saved claims win
    stored = json.loads(path.read_text())
    assert [entry["claims"] for entry in stored.values()] == [["a", "b"]]


def test_a_job_does_not_drop_claims_another_job_saved(tmp_path):
    path = tmp_path / "reference_claims.json"
    first, second = cs.ClaimsCache(path), cs.ClaimsCache(path)
    steps = _Steps()
    asyncio.run(second.claims("x. y", steps.split))
    asyncio.run(
        first.claims("a. b", steps.split)
    )  # first still holds its empty snapshot
    stored = json.loads(path.read_text())
    assert sorted(entry["claims"] for entry in stored.values()) == [
        ["a", "b"],
        ["x", "y"],
    ]


def test_a_failed_save_reaches_every_row_waiting_on_that_reference(monkeypatch):
    """A save that fails must not leave rows that share the reference waiting forever."""
    cache = cs.ClaimsCache(None)

    def full_disk(key, entry):
        raise OSError("disk quota exceeded")

    monkeypatch.setattr(cache, "_keep", full_disk)

    async def split(reference):
        await asyncio.sleep(0)  # let the second row start waiting on the first
        return ["a", "b"]

    async def both():
        rows = [cache.claims("a. b", split), cache.claims("a. b", split)]
        return await asyncio.wait_for(
            asyncio.gather(*rows, return_exceptions=True), timeout=5
        )

    results = asyncio.run(both())
    assert [type(r) for r in results] == [OSError, OSError]


def test_an_unreadable_claims_file_is_refused(tmp_path):
    path = tmp_path / "reference_claims.json"
    path.write_text("{not json")
    with pytest.raises(cs.Refused, match="reference_claims.json"):
        cs.ClaimsCache(path)


# --- a bundle --------------------------------------------------------------------------------


def _bundle(tmp_path, name, answers):
    rows = [
        {
            "user_input": f"q{i}",
            "retrieved_contexts": ["c"],
            "response": answer,
            "reference": "three days. gpu partition",
        }
        for i, answer in enumerate(answers, 1)
    ]
    write_judge_bundle(
        tmp_path / "bundles",
        result_basename=name,
        arm_index=0,
        arm_count=1,
        rows=rows,
        keys=[f"question_{i}" for i in range(1, len(rows) + 1)],
        enabled_metrics=["faithfulness"],
        ragas_settings={"timeout": 600, "max_workers": 6, "batch_size": False},
        verbosity=0,
        code_version={"digest": "sha256:" + "a" * 64},
        package_digest="x",
        judge_mode="deferred",
    )
    return tmp_path / "bundles" / f"{name}-arm0"


def _score(bundle, out, steps, env=ENV, **kwargs):
    return cs.score_coverage_bundle(
        bundle, out, env, steps=(steps.split, steps.verify), **kwargs
    )


def test_a_bundle_gets_a_scores_file_in_the_trial_shape(tmp_path):
    bundle = _bundle(
        tmp_path, "run-a", ["three days on the gpu partition", "three days", "no idea"]
    )
    out = tmp_path / "out"
    out.mkdir()
    target = _score(bundle, out, _Steps(), job_id="42")
    assert target == out / "run-a-arm0.judge_scores.json"
    doc = json.loads(target.read_text())
    assert doc["metrics"] == ["reference_coverage"]
    assert doc["result_basename"] == "run-a"
    assert doc["row_count"] == 3
    assert doc["scores"] == {
        "question_1": {"reference_coverage": 1.0},
        "question_2": {"reference_coverage": 0.5},
        "question_3": {"reference_coverage": 0.0},
    }
    assert doc["aggregates"]["reference_coverage"] == pytest.approx(0.5)
    assert doc["nan_counts"] == {"reference_coverage": 0}
    assert doc["details"]["question_2"]["claims"] == ["three days", "gpu partition"]
    assert doc["details"]["question_2"]["verdicts"] == [True, False]
    assert doc["claims_per_reference"] == {"mean": 2.0, "one_claim_share": 0.0}
    assert doc["judge"]["model"] == "openai/gpt-oss-120b"
    assert doc["judge"]["revision"] == "b5c939de"
    assert doc["settings"]["atomicity"] == "high"
    assert doc["settings"]["coverage"] == "high"
    assert doc["judge_execution"]["job_id"] == "42"


def test_a_row_without_a_score_is_left_out_and_counted(tmp_path):
    bundle = _bundle(tmp_path, "run-b", ["three days"])
    out = tmp_path / "out"
    out.mkdir()
    doc = json.loads(_score(bundle, out, _Steps(fail=True)).read_text())
    assert doc["scores"] == {}
    assert doc["aggregates"]["reference_coverage"] is None
    assert doc["nan_counts"] == {"reference_coverage": 1}
    assert doc["errors"]["reference_coverage"] == [
        "RuntimeError: the judge server stopped"
    ]


def test_a_scored_bundle_is_not_scored_again(tmp_path):
    bundle = _bundle(tmp_path, "run-c", ["three days"])
    out = tmp_path / "out"
    out.mkdir()
    _score(bundle, out, _Steps())
    again = _Steps()
    _score(bundle, out, again)
    assert again.verify_calls == 0


def test_two_bundles_share_the_claims_of_a_reference(tmp_path):
    out = tmp_path / "out"
    out.mkdir()
    steps = _Steps()
    _score(_bundle(tmp_path, "arm-1", ["three days", "x"]), out, steps)
    _score(_bundle(tmp_path, "arm-2", ["gpu partition"]), out, steps)
    assert steps.split_calls == 1
    assert (out / "reference_claims.json").is_file()


def test_a_run_resumes_from_its_checkpoint(tmp_path):
    bundle = _bundle(tmp_path, "run-d", ["three days", "gpu partition"])
    out = tmp_path / "out"
    out.mkdir()
    checkpoint = cs.checkpoint_path(out, bundle, ENV)
    done = {
        "key": "question_1",
        "value": 0.25,
        "error": None,
        "claims": ["three days", "gpu partition"],
        "verdicts": [True, False],
        "supported": 1,
        "total": 2,
    }
    checkpoint.write_text(json.dumps(done) + "\n")
    steps = _Steps()
    doc = json.loads(_score(bundle, out, steps).read_text())
    assert steps.verify_calls == 1
    assert doc["scores"]["question_1"] == {"reference_coverage": 0.25}
    assert doc["judge_execution"]["rows_resumed_from_checkpoint"] == 1


DONE_ROW = {
    "key": "question_1",
    "value": 0.25,
    "error": None,
    "claims": ["three days", "gpu partition"],
    "verdicts": [True, False],
    "supported": 1,
    "total": 2,
}


def test_a_checkpoint_from_another_judge_revision_is_not_resumed(tmp_path):
    """A checkpoint belongs to one judge and one scorer; a changed judge starts over (#890)."""
    bundle = _bundle(tmp_path, "run-e", ["three days", "gpu partition"])
    out = tmp_path / "out"
    out.mkdir()
    cs.checkpoint_path(out, bundle, ENV).write_text(json.dumps(DONE_ROW) + "\n")
    other = {**ENV, "JUDGE_MODEL_REVISION": "ffffffff"}
    assert cs.checkpoint_path(out, bundle, other) != cs.checkpoint_path(
        out, bundle, ENV
    )
    steps = _Steps()
    doc = json.loads(_score(bundle, out, steps, env=other).read_text())
    assert steps.verify_calls == 2
    assert doc["judge_execution"]["rows_resumed_from_checkpoint"] == 0
    assert doc["scores"]["question_1"] != {"reference_coverage": 0.25}


def test_a_torn_last_checkpoint_line_is_dropped_and_the_run_resumes(tmp_path):
    """A job stopped mid-write leaves half a record; the next job must still resume (#890)."""
    bundle = _bundle(tmp_path, "run-f", ["three days", "gpu partition"])
    out = tmp_path / "out"
    out.mkdir()
    checkpoint = cs.checkpoint_path(out, bundle, ENV)
    good = json.dumps(DONE_ROW) + "\n"
    checkpoint.write_text(good + '{"key": "question_2", "val')
    steps = _Steps()
    doc = json.loads(_score(bundle, out, steps).read_text())
    assert steps.verify_calls == 1
    assert doc["judge_execution"]["rows_resumed_from_checkpoint"] == 1
    lines = checkpoint.read_text().splitlines()
    assert len(lines) == 2 and all(json.loads(line)["key"] for line in lines)


def test_a_broken_line_before_the_last_one_is_refused(tmp_path):
    bundle = _bundle(tmp_path, "run-g", ["three days", "gpu partition"])
    out = tmp_path / "out"
    out.mkdir()
    checkpoint = cs.checkpoint_path(out, bundle, ENV)
    checkpoint.write_text("{not json\n" + json.dumps(DONE_ROW) + "\n")
    with pytest.raises(cs.Refused, match="line 1"):
        _score(bundle, out, _Steps())


def test_the_output_folder_must_exist_outside_the_bundle(tmp_path):
    bundle = _bundle(tmp_path, "run-e", ["x"])
    with pytest.raises(cs.Refused, match="not a folder"):
        _score(bundle, tmp_path / "missing", _Steps())
    with pytest.raises(cs.Refused, match="outside the bundle"):
        _score(bundle, bundle, _Steps())


def test_a_broken_bundle_is_refused(tmp_path):
    bundle = _bundle(tmp_path, "run-f", ["x"])
    (bundle / "rows.jsonl").write_text("{}\n")
    out = tmp_path / "out"
    out.mkdir()
    with pytest.raises(cs.Refused, match="digest"):
        _score(bundle, out, _Steps())


# --- the ragas steps -------------------------------------------------------------------------


def test_the_ragas_steps_use_the_library_prompts(monkeypatch):
    seen = {}

    class _Prompt:
        def __init__(self, result):
            self.result = result

        async def generate(self, data, llm, callbacks):
            seen.setdefault("calls", []).append((data, llm, callbacks))
            return self.result

    class _FactualCorrectness:
        def __init__(self, llm, atomicity, coverage):
            seen["init"] = (llm, atomicity, coverage)
            self.llm = llm
            self.claim_decomposition_prompt = _Prompt(
                types.SimpleNamespace(claims=["a", "b"])
            )
            self.nli_prompt = _Prompt(
                types.SimpleNamespace(
                    statements=[
                        types.SimpleNamespace(verdict=1),
                        types.SimpleNamespace(verdict=0),
                    ]
                )
            )

    fake = types.ModuleType("ragas.metrics._factual_correctness")
    fake.FactualCorrectness = _FactualCorrectness
    fake.ClaimDecompositionInput = lambda response: ("split", response)
    faith = types.ModuleType("ragas.metrics._faithfulness")
    faith.NLIStatementInput = lambda context, statements: ("nli", context, statements)
    monkeypatch.setitem(sys.modules, "ragas.metrics._factual_correctness", fake)
    monkeypatch.setitem(sys.modules, "ragas.metrics._faithfulness", faith)

    split, verify = cs.build_ragas_steps("the llm", callbacks=["recorder"])
    assert seen["init"] == ("the llm", "high", "high")
    assert asyncio.run(split("the reference")) == ["a", "b"]
    assert asyncio.run(verify("the answer", ["a", "b"])) == [True, False]
    assert seen["calls"][0] == (("split", "the reference"), "the llm", ["recorder"])
    assert seen["calls"][1] == (
        ("nli", "the answer", ["a", "b"]),
        "the llm",
        ["recorder"],
    )


# --- the command line ------------------------------------------------------------------------


def test_main_refuses_a_folder_without_a_manifest(tmp_path, capsys):
    env = tmp_path / "judge.env"
    env.write_text("".join(f"{k}={v}\n" for k, v in ENV.items()))
    (tmp_path / "out").mkdir()
    code = cs.main(
        [
            "--bundle",
            str(tmp_path),
            "--out-dir",
            str(tmp_path / "out"),
            "--judge-env",
            str(env),
            "--socket",
            "/tmp/none.sock",
        ]
    )
    assert code == 1
    assert "no manifest.json" in capsys.readouterr().err


def test_main_scores_a_bundle_with_the_given_steps(tmp_path, monkeypatch, capsys):
    bundle = _bundle(tmp_path, "run-g", ["three days"])
    env = tmp_path / "judge.env"
    env.write_text("".join(f"{k}={v}\n" for k, v in ENV.items()))
    (tmp_path / "out").mkdir()
    steps = _Steps()
    monkeypatch.setattr(
        cs, "live_steps", lambda *a, **k: ((steps.split, steps.verify), None)
    )
    code = cs.main(
        [
            "--bundle",
            str(bundle),
            "--out-dir",
            str(tmp_path / "out"),
            "--judge-env",
            str(env),
            "--base-url",
            "http://localhost:1/v1",
            "--metrics",
            "manifest",
            "--chunk-size",
            "8",
            "--max-workers",
            "4",
        ]
    )
    assert code == 0
    assert "wrote" in capsys.readouterr().err
    assert (tmp_path / "out" / "run-g-arm0.judge_scores.json").is_file()
