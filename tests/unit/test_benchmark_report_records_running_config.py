"""``handle_results`` must record the configuration the agent actually used.

Two sources were wrong, in sequence:

1. It re-read the YAML file from disk at report time, but the agent reads
   Postgres. When those diverged the report labelled the run with settings it
   never used -- an 8192-token run was written up as 32768.
2. Reading Postgres at report time is still wrong. ``archi.__init__`` snapshots
   ``get_full_config()`` when the chain is constructed, which happens before the
   arm's questions run. A config change during the arm would make a fresh query
   certify settings the chain never held -- and would *clear* the divergence
   list at the same time, turning a detectable fault into a silent one. In the
   incident that prompted this work the re-seed landed 59 seconds after the
   report was written; a slightly different ordering would have produced a
   confidently wrong report.

So the run's configuration is handed in from the chain that produced the
answers. The file is still recorded -- it is what the operator selected, and
what a sweep varies -- but it is no longer the only account of the run.
"""

import pytest
import yaml

import src.bin.service_benchmark as sb
from src.bin.service_benchmark import ResultHandler
from src.utils.benchmark_provenance import config_version


@pytest.fixture(autouse=True)
def _reset_results(monkeypatch):
    monkeypatch.setattr(ResultHandler, "results", [])
    monkeypatch.setattr(ResultHandler, "category_map_records_by_arm", [])
    # These tests are about the configuration and the corpus; a real map reading
    # would find no factory and warn, which is covered in
    # test_benchmark_category_map.py rather than asserted on here.
    monkeypatch.setattr(
        ResultHandler,
        "get_category_map",
        staticmethod(lambda _config: ([], "sha256:map")),
    )


def _write(tmp_path, config):
    tmp_path.mkdir(parents=True, exist_ok=True)
    path = tmp_path / "config.yaml"
    path.write_text(yaml.safe_dump(config))
    return path


def _pin_corpus(monkeypatch, value):
    """Fix the corpus reading so a test can be about the configuration alone.

    Without this the real reader runs, finds no initialized factory, and warns --
    which is correct behaviour, but it is not what the caller is asserting on.
    """
    monkeypatch.setattr(
        ResultHandler, "get_corpus_fingerprint", staticmethod(lambda _config: value)
    )
    monkeypatch.setattr(
        ResultHandler,
        "get_embedding_tag_state",
        staticmethod(
            lambda _config: {"embedding_model_tags": [], "untagged_chunk_count": 0}
        ),
    )


FILE_CONFIG = {
    "services": {"chat_app": {"context_editing": {"context_window": 32768, "keep": 1}}}
}
CHAIN_CONFIG = {
    "services": {"chat_app": {"context_editing": {"context_window": 8192, "keep": 1}}}
}


def _ragas_config(modes=("RAGAS",), **settings):
    return {
        "services": {
            "benchmarking": {
                "modes": list(modes),
                "mode_settings": {"ragas_settings": dict(settings)},
            }
        }
    }


def test_records_the_judge_settings_the_run_actually_used(tmp_path):
    """An invalid judge setting is substituted; the artifact must say what ran.

    The validators replace a bad ``timeout`` or ``max_workers`` with the default
    on the way into ``RunConfig``, and that substitution reached ragas and
    nothing else -- so a run configured ``timeout: -1`` published evidence
    claiming -1 when it used 180, and two runs that fell back from different
    typos carried different config digests while behaving identically.

    Writing the normalized values back over the in-memory config does NOT fix
    this: ``handle_results`` re-reads the selected file from disk, so it never
    sees such a mutation. The effective values have to be recorded here.
    """
    ResultHandler.handle_results(
        _write(tmp_path, _ragas_config(timeout=-1, max_workers="many")),
        {},
        {},
        running_config=None,
    )

    record = ResultHandler.results[0]
    assert record["ragas_effective_settings"] == {"timeout": 180, "max_workers": 16}
    # The configuration as SELECTED is kept verbatim beside it. Normalizing it in
    # place would fix the record of what ran by falsifying the record of what was
    # asked for, and asserted_config_divergence exists to keep the two apart.
    selected = record["configuration"]["services"]["benchmarking"]["mode_settings"]
    assert selected["ragas_settings"] == {"timeout": -1, "max_workers": "many"}


def test_judge_provenance_follows_what_executed_not_the_arms_own_file(tmp_path):
    """In a sweep, the file's ``modes`` are not what the arm actually ran.

    ``run()`` reads ``modes_being_run`` once from the FIRST config and reuses it
    for every arm, so a later SOURCES-only file is judged anyway. Deriving the
    judge provenance from the arm's own file then records
    ``ragas_effective_settings: null`` for a run that really was judged -- and
    the reverse ordering claims judge settings for an arm that never was.
    The caller passes what executed; the file is not the authority here.
    """
    sources_only = _write(
        tmp_path / "a",
        _ragas_config(modes=("SOURCES",), timeout=600, max_workers=6),
    )
    ResultHandler.handle_results(
        sources_only, {}, {}, running_config=None, modes_executed={"RAGAS"}
    )
    judged = ResultHandler.results[-1]
    assert judged["ragas_effective_settings"] == {"timeout": 600, "max_workers": 6}

    # ...and the reverse: a RAGAS file in a SOURCES-only sweep was not judged.
    ragas_file = _write(tmp_path / "b", _ragas_config(modes=("RAGAS",), timeout=600))
    ResultHandler.handle_results(
        ragas_file, {}, {}, running_config=None, modes_executed={"SOURCES"}
    )
    assert ResultHandler.results[-1]["ragas_effective_settings"] is None


def test_two_runs_that_fell_back_to_the_same_defaults_share_a_digest(tmp_path):
    """The config digest is the identity of the EFFECTIVE settings, not the file.

    Recording the effective values in a sibling field is not enough on its own:
    the digest is what a later reader compares. While it hashed the file as
    written, ``max_workers: 0`` and ``max_workers: many`` -- which run
    identically at 16 -- carried different digests.
    """
    ResultHandler.handle_results(
        _write(tmp_path / "a", _ragas_config(timeout=-1, max_workers=0)),
        {},
        {},
        running_config=None,
    )
    ResultHandler.handle_results(
        _write(tmp_path / "b", _ragas_config(timeout="many", max_workers="many")),
        {},
        {},
        running_config=None,
    )

    first, second = ResultHandler.results
    assert first["config_version"]["digest"] == second["config_version"]["digest"]
    # And the two files are still recorded as the operator wrote them.
    assert (
        first["configuration"]["services"]["benchmarking"]["mode_settings"][
            "ragas_settings"
        ]["max_workers"]
        == 0
    )
    assert (
        second["configuration"]["services"]["benchmarking"]["mode_settings"][
            "ragas_settings"
        ]["max_workers"]
        == "many"
    )


def test_effective_judge_settings_are_recorded_for_a_valid_config(tmp_path):
    ResultHandler.handle_results(
        _write(tmp_path, _ragas_config(timeout=600, max_workers=4)),
        {},
        {},
        running_config=None,
    )

    assert ResultHandler.results[0]["ragas_effective_settings"] == {
        "timeout": 600,
        "max_workers": 4,
    }


def test_effective_judge_settings_survive_a_config_with_no_ragas_block(tmp_path):
    """A RAGAS run whose config omits the block still records the defaults it used."""
    ResultHandler.handle_results(
        _write(tmp_path, {"services": {"benchmarking": {"modes": ["RAGAS"]}}}),
        {},
        {},
        running_config=None,
    )

    assert ResultHandler.results[0]["ragas_effective_settings"] == {
        "timeout": 180,
        "max_workers": 16,
    }


def test_no_judge_settings_are_claimed_when_ragas_was_not_a_mode(tmp_path):
    """A SOURCES-only run builds no RunConfig, so it used no judge settings.

    A rendered configuration always carries a ``ragas_settings`` block, so the
    block's presence cannot stand in for "RAGAS ran". Reporting a timeout and a
    worker count for a run that never called the judge is evidence of something
    that did not happen.
    """
    ResultHandler.handle_results(
        _write(tmp_path, _ragas_config(modes=("SOURCES",), timeout=600, max_workers=4)),
        {},
        {},
        running_config=None,
    )

    record = ResultHandler.results[0]
    assert record["ragas_effective_settings"] is None, (
        "null says no judge ran; it is not the same claim as reporting the "
        "settings a RunConfig would have been given"
    )
    # The file is still recorded as written, judge block included.
    assert record["configuration"]["services"]["benchmarking"]["mode_settings"][
        "ragas_settings"
    ] == {"timeout": 600, "max_workers": 4}


def test_unjudged_ragas_arm_records_no_settings(tmp_path):
    """RAGAS was a mode, but every answer failed, so the judge never scored (#518).

    ``_process_config`` takes the ``build_ragas_aggregates(None, ...)`` branch for
    an arm whose every answer failed or was degraded, and never builds a
    ``RunConfig``. The caller reports this with ``ragas_scored=False``; the
    record must not claim judge settings for a judge that never started.
    """
    ResultHandler.handle_results(
        _write(tmp_path, _ragas_config(timeout=600, max_workers=4)),
        {},
        {},
        running_config=None,
        modes_executed={"RAGAS"},
        ragas_scored=False,
    )

    assert ResultHandler.results[0]["ragas_effective_settings"] is None


def test_judged_ragas_arm_records_settings_when_told_it_was_scored(tmp_path):
    """``ragas_scored=True`` is the normal case: the judge ran, so settings are recorded."""
    ResultHandler.handle_results(
        _write(tmp_path, _ragas_config(timeout=600, max_workers=4)),
        {},
        {},
        running_config=None,
        modes_executed={"RAGAS"},
        ragas_scored=True,
    )

    assert ResultHandler.results[0]["ragas_effective_settings"] == {
        "timeout": 600,
        "max_workers": 4,
    }


# --- #618: ragas_judge_identity_effective on the arm record ---

_JUDGE_IDENTITY = {
    "provider": "openai",
    "model": "gpt-4o",
    "base_url": None,
    "mode": "openai_compat",
}


def test_judge_identity_is_recorded_when_ragas_scored(tmp_path):
    """handle_results records judge_identity_effective when the judge ran."""
    ResultHandler.handle_results(
        _write(tmp_path, _ragas_config(timeout=600, max_workers=4)),
        {},
        {},
        running_config=None,
        modes_executed={"RAGAS"},
        ragas_scored=True,
        judge_identity=_JUDGE_IDENTITY,
    )
    assert ResultHandler.results[0]["ragas_judge_identity_effective"] == _JUDGE_IDENTITY


def test_judge_identity_is_none_when_not_scored(tmp_path):
    """When ragas_scored=False, ragas_judge_identity_effective is None."""
    ResultHandler.handle_results(
        _write(tmp_path, _ragas_config(timeout=600, max_workers=4)),
        {},
        {},
        running_config=None,
        modes_executed={"RAGAS"},
        ragas_scored=False,
        judge_identity=_JUDGE_IDENTITY,
    )
    assert ResultHandler.results[0]["ragas_judge_identity_effective"] is None


def test_judge_identity_is_none_on_sources_only_run(tmp_path):
    """A SOURCES-only run records None for ragas_judge_identity_effective."""
    ResultHandler.handle_results(
        _write(tmp_path, _ragas_config(modes=("SOURCES",), timeout=600, max_workers=4)),
        {},
        {},
        running_config=None,
        modes_executed={"SOURCES"},
        judge_identity=_JUDGE_IDENTITY,
    )
    assert ResultHandler.results[0]["ragas_judge_identity_effective"] is None


def test_config_version_digest_unchanged_when_judge_identity_changes(tmp_path):
    """judge_identity does not feed the config_version digest."""
    identity_a = {
        "provider": "openai",
        "model": "gpt-4o",
        "base_url": None,
        "mode": "openai_compat",
    }
    identity_b = {
        "provider": "anthropic",
        "model": "claude-3",
        "base_url": None,
        "mode": "openai_compat",
    }
    ResultHandler.handle_results(
        _write(tmp_path / "a", _ragas_config(timeout=600, max_workers=4)),
        {},
        {},
        running_config=None,
        modes_executed={"RAGAS"},
        judge_identity=identity_a,
    )
    ResultHandler.handle_results(
        _write(tmp_path / "b", _ragas_config(timeout=600, max_workers=4)),
        {},
        {},
        running_config=None,
        modes_executed={"RAGAS"},
        judge_identity=identity_b,
    )
    first, second = ResultHandler.results
    assert first["config_version"]["digest"] == second["config_version"]["digest"]


def test_omitting_ragas_scored_keeps_recording_settings(tmp_path):
    """A caller that does not know whether the judge scored keeps today's behavior."""
    ResultHandler.handle_results(
        _write(tmp_path, _ragas_config(timeout=600, max_workers=4)),
        {},
        {},
        running_config=None,
        modes_executed={"RAGAS"},
    )

    assert ResultHandler.results[0]["ragas_effective_settings"] == {
        "timeout": 600,
        "max_workers": 4,
    }


def test_unjudged_and_unspecified_ragas_arms_share_a_digest(tmp_path):
    """``ragas_scored=False`` must not change the configuration digest (#518).

    Only ``modes_executed`` feeds the digest basis (``with_effective_ragas_settings``);
    ``ragas_scored`` only gates what ``ragas_effective_settings`` reports.
    """
    ResultHandler.handle_results(
        _write(tmp_path / "a", _ragas_config(timeout=600, max_workers=4)),
        {},
        {},
        running_config=None,
        modes_executed={"RAGAS"},
        ragas_scored=False,
    )
    ResultHandler.handle_results(
        _write(tmp_path / "b", _ragas_config(timeout=600, max_workers=4)),
        {},
        {},
        running_config=None,
        modes_executed={"RAGAS"},
    )

    unjudged, unspecified = ResultHandler.results
    assert (
        unjudged["config_version"]["digest"] == unspecified["config_version"]["digest"]
    )


def test_two_files_that_differ_keep_different_selected_file_digests(tmp_path):
    """Normalizing the DIGEST basis must not reach the file's own fingerprint.

    ``selected_file_digest`` and the divergence list describe the configuration
    as it was written; that is their audit purpose. Two files that differ must
    fingerprint differently even when they drive identical runs -- which is
    exactly the pair that now shares a ``config_version.digest``.
    """
    ResultHandler.handle_results(
        _write(tmp_path / "a", _ragas_config(max_workers=0)),
        {},
        {},
        running_config=None,
    )
    ResultHandler.handle_results(
        _write(tmp_path / "b", _ragas_config(max_workers="many")),
        {},
        {},
        running_config=None,
    )

    first, second = ResultHandler.results
    assert (
        first["config_version"]["digest"] == second["config_version"]["digest"]
    ), "both ran at 16, so they are the same configuration"
    assert (
        first["config_version"]["selected_file_digest"]
        != second["config_version"]["selected_file_digest"]
    ), "but the two files are not the same file"


def test_records_the_configuration_the_chain_held(tmp_path):
    ResultHandler.handle_results(
        _write(tmp_path, FILE_CONFIG), {}, {}, running_config=CHAIN_CONFIG
    )

    record = ResultHandler.results[0]
    assert record["configuration"] == FILE_CONFIG
    assert record["running_configuration"] == CHAIN_CONFIG


def test_records_the_very_object_the_chain_held(tmp_path):
    """Identity, not equality: nothing re-derives or re-reads the config."""
    ResultHandler.handle_results(
        _write(tmp_path, FILE_CONFIG), {}, {}, running_config=CHAIN_CONFIG
    )

    assert ResultHandler.results[0]["running_configuration"] is CHAIN_CONFIG


def test_does_not_read_the_config_at_report_time(tmp_path, monkeypatch):
    """A config change during the arm must not rewrite the run's own history.

    Reading the config here would report it as it stands after the questions
    ran, not as the chain held it -- and would silently clear the divergence
    list at the same time. Any read through the module's config accessors fails
    this test, not just the one that used to be here.
    """

    def _forbidden(*args, **kwargs):
        raise AssertionError("handle_results must not read config at report time")

    monkeypatch.setattr(sb, "get_static_config", _forbidden)
    assert not hasattr(sb, "get_full_config")

    ResultHandler.handle_results(
        _write(tmp_path, FILE_CONFIG), {}, {}, running_config=CHAIN_CONFIG
    )

    assert ResultHandler.results[0]["running_configuration"] is CHAIN_CONFIG


def test_names_the_setting_the_report_would_have_misattributed(tmp_path):
    ResultHandler.handle_results(
        _write(tmp_path, FILE_CONFIG), {}, {}, running_config=CHAIN_CONFIG
    )

    assert ResultHandler.results[0]["configuration_divergence"] == [
        "services.chat_app.context_editing.context_window"
    ]


def test_divergence_is_empty_when_the_file_describes_the_run(tmp_path):
    ResultHandler.handle_results(
        _write(tmp_path, FILE_CONFIG), {}, {}, running_config=FILE_CONFIG
    )

    assert ResultHandler.results[0]["configuration_divergence"] == []


def test_warns_when_the_run_did_not_use_the_selected_configuration(tmp_path, caplog):
    with caplog.at_level("WARNING"):
        ResultHandler.handle_results(
            _write(tmp_path, FILE_CONFIG), {}, {}, running_config=CHAIN_CONFIG
        )

    assert "context_window" in caplog.text


def test_no_warning_when_the_configurations_agree(tmp_path, monkeypatch, caplog):
    _pin_corpus(monkeypatch, "sha256:corpus")

    with caplog.at_level("WARNING"):
        ResultHandler.handle_results(
            _write(tmp_path, FILE_CONFIG), {}, {}, running_config=FILE_CONFIG
        )

    assert caplog.text == ""


def test_an_unavailable_running_config_does_not_discard_the_results(tmp_path):
    """A finished benchmark must not lose its scores because provenance failed."""
    ResultHandler.handle_results(
        _write(tmp_path, FILE_CONFIG), {"q": 1}, {"total": 2}, running_config=None
    )

    record = ResultHandler.results[0]
    assert record["single_question_results"] == {"q": 1}
    assert record["running_configuration"] is None
    assert record["configuration_divergence"] == [
        "<unavailable: the run reported no configuration>"
    ]


def test_records_the_corpus_each_arm_was_scored_against(tmp_path, monkeypatch):
    """Per arm, not once per sweep -- a corpus change between arms must show."""
    _pin_corpus(monkeypatch, "sha256:deadbeef")

    ResultHandler.handle_results(
        _write(tmp_path, FILE_CONFIG),
        {},
        {},
        running_config=FILE_CONFIG,
        corpus_before="sha256:deadbeef",
    )

    record = ResultHandler.results[0]
    assert record["corpus_fingerprint"] == "sha256:deadbeef"
    assert record["corpus_fingerprint_before"] == "sha256:deadbeef"
    assert record["corpus_unchanged_at_endpoints"] is True


def test_detects_a_corpus_that_changed_while_the_arm_was_running(
    tmp_path, monkeypatch, caplog
):
    """Sampling only after the questions would report the final state as if it
    had covered the whole arm. Ingestion runs continuously in this deployment,
    so an arm can straddle a re-ingest and score different questions against
    different corpora.
    """
    _pin_corpus(monkeypatch, "sha256:after")

    with caplog.at_level("WARNING"):
        ResultHandler.handle_results(
            _write(tmp_path, FILE_CONFIG),
            {},
            {},
            running_config=FILE_CONFIG,
            corpus_before="sha256:before",
        )

    record = ResultHandler.results[0]
    assert record["corpus_unchanged_at_endpoints"] is False
    assert record["corpus_fingerprint_before"] == "sha256:before"
    assert record["corpus_fingerprint"] == "sha256:after"
    assert "corpus" in caplog.text.lower()


def test_two_failed_corpus_readings_are_not_a_stable_corpus(tmp_path, monkeypatch):
    """A failure is not an observation.

    get_corpus_fingerprint reports failures as "<unavailable: ...>". Two
    identical failures compare equal, so plain equality would certify the corpus
    as stable at exactly the moment nothing about it was actually observed.
    """
    _pin_corpus(monkeypatch, "<unavailable: connection refused>")

    ResultHandler.handle_results(
        _write(tmp_path, FILE_CONFIG),
        {},
        {},
        running_config=FILE_CONFIG,
        corpus_before="<unavailable: connection refused>",
    )

    assert ResultHandler.results[0]["corpus_unchanged_at_endpoints"] is None


def test_a_failed_reading_on_either_side_leaves_stability_unknown(
    tmp_path, monkeypatch
):
    _pin_corpus(monkeypatch, "<unavailable: connection refused>")

    ResultHandler.handle_results(
        _write(tmp_path, FILE_CONFIG),
        {},
        {},
        running_config=FILE_CONFIG,
        corpus_before="sha256:aaa",
    )

    assert ResultHandler.results[0]["corpus_unchanged_at_endpoints"] is None


def test_an_unsampled_corpus_is_unknown_rather_than_stable(tmp_path, monkeypatch):
    """Absent a before-reading, stability is undetermined -- never assumed true."""
    _pin_corpus(monkeypatch, "sha256:after")

    ResultHandler.handle_results(
        _write(tmp_path, FILE_CONFIG),
        {},
        {},
        running_config=FILE_CONFIG,
        corpus_before=None,
    )

    assert ResultHandler.results[0]["corpus_unchanged_at_endpoints"] is None


def test_prompts_are_mapped_in_the_file_config_as_before(tmp_path):
    """The existing prompt-inlining behaviour is unchanged by the new fields."""
    prompt = tmp_path / "p.txt"
    prompt.write_text("PROMPT BODY")
    config = {
        "services": {"benchmarking": {"prompts": {"main": {"greet": str(prompt)}}}}
    }

    ResultHandler.handle_results(
        _write(tmp_path, config), {}, {}, running_config=config
    )

    recorded = ResultHandler.results[0]["configuration"]
    assert (
        recorded["services"]["benchmarking"]["prompts"]["main"]["greet"]
        == "PROMPT BODY"
    )


def test_a_missing_prompt_file_is_left_as_its_path(tmp_path):
    """A prompt that cannot be read stays a path rather than failing the report."""
    missing = str(tmp_path / "absent.txt")
    config = {"services": {"benchmarking": {"prompts": {"main": {"greet": missing}}}}}

    ResultHandler.handle_results(
        _write(tmp_path, config), {}, {}, running_config=config
    )

    recorded = ResultHandler.results[0]["configuration"]
    assert recorded["services"]["benchmarking"]["prompts"]["main"]["greet"] == missing


def _prompt_config(prompt_path):
    return {
        "services": {"benchmarking": {"prompts": {"main": {"greet": str(prompt_path)}}}}
    }


def test_selected_file_digest_differs_for_different_prompt_paths(tmp_path):
    """Two files naming different prompt paths are different files (#521).

    The digest fingerprints the file as written, so equal prompt contents
    behind different paths must not make the two files look the same.
    """
    first_prompt = tmp_path / "one.txt"
    second_prompt = tmp_path / "two.txt"
    first_prompt.write_text("SAME BODY")
    second_prompt.write_text("SAME BODY")

    for name, prompt in (("a", first_prompt), ("b", second_prompt)):
        config = _prompt_config(prompt)
        ResultHandler.handle_results(
            _write(tmp_path / name, config), {}, {}, running_config=config
        )

    first, second = ResultHandler.results
    assert (
        first["config_version"]["selected_file_digest"]
        != second["config_version"]["selected_file_digest"]
    )


def test_selected_file_digest_ignores_prompt_file_edits(tmp_path):
    """The same file reported twice keeps one digest when a prompt file changes."""
    prompt = tmp_path / "p.txt"
    prompt.write_text("FIRST BODY")
    config = _prompt_config(prompt)
    path = _write(tmp_path / "cfg", config)

    ResultHandler.handle_results(path, {}, {}, running_config=config)
    prompt.write_text("SECOND BODY")
    ResultHandler.handle_results(path, {}, {}, running_config=config)

    first, second = ResultHandler.results
    assert (
        first["config_version"]["selected_file_digest"]
        == second["config_version"]["selected_file_digest"]
    )


def test_selected_file_digest_unchanged_without_prompts(tmp_path):
    """A config with no prompts gets the same digest as before the fix."""
    path = _write(tmp_path, FILE_CONFIG)

    ResultHandler.handle_results(path, {}, {}, running_config=CHAIN_CONFIG)

    expected = config_version(
        running=CHAIN_CONFIG, selected=FILE_CONFIG, selected_file=str(path)
    )["selected_file_digest"]
    recorded = ResultHandler.results[0]["config_version"]["selected_file_digest"]
    assert recorded == expected


def test_records_ingest_wall_seconds_on_the_arm(tmp_path, monkeypatch):
    """The campaign's cost table reads this off the arm, beside the corpus id.

    Two of the #396 toggles (`processing.categorization`, `chunking.strategy`)
    are paid for almost entirely at ingest, so the arm record has to carry what
    the ingest cost -- there is nowhere else to get it from a finished
    artifact.
    """
    _pin_corpus(monkeypatch, "sha256:corpus")

    ResultHandler.handle_results(
        _write(tmp_path, FILE_CONFIG),
        {},
        {},
        running_config=FILE_CONFIG,
        ingest_wall_seconds=7351.2,
    )

    assert ResultHandler.results[0]["ingest_wall_seconds"] == 7351.2


def test_records_null_not_zero_when_no_ingest_was_observed(tmp_path, monkeypatch):
    """`null` says "no ingest was observed"; `0` would claim one took no time."""
    _pin_corpus(monkeypatch, "sha256:corpus")

    ResultHandler.handle_results(
        _write(tmp_path, FILE_CONFIG),
        {},
        {},
        running_config=FILE_CONFIG,
        ingest_wall_seconds=None,
    )

    record = ResultHandler.results[0]
    assert "ingest_wall_seconds" in record
    assert record["ingest_wall_seconds"] is None


def test_records_ingest_wall_source_on_the_arm(tmp_path, monkeypatch):
    """The source names which of the four #559 readings the duration came from."""
    _pin_corpus(monkeypatch, "sha256:corpus")

    ResultHandler.handle_results(
        _write(tmp_path, FILE_CONFIG),
        {},
        {},
        running_config=FILE_CONFIG,
        ingest_wall_seconds=300.0,
        ingest_wall_source="status_timestamps",
    )

    assert ResultHandler.results[0]["ingest_wall_source"] == "status_timestamps"


def test_ingest_wall_source_is_null_when_not_passed(tmp_path, monkeypatch):
    """The key is present even for a caller that does not know the source."""
    _pin_corpus(monkeypatch, "sha256:corpus")

    ResultHandler.handle_results(
        _write(tmp_path, FILE_CONFIG),
        {},
        {},
        running_config=FILE_CONFIG,
    )

    record = ResultHandler.results[0]
    assert "ingest_wall_source" in record
    assert record["ingest_wall_source"] is None


def test_ingest_wall_seconds_is_not_copied_onto_the_run_metadata(tmp_path, monkeypatch):
    """One source of truth. The value is per arm; a sweep runs several arms."""
    _pin_corpus(monkeypatch, "sha256:corpus")
    monkeypatch.setattr(
        ResultHandler, "get_corpus_snapshot_id", staticmethod(lambda: "snap-1")
    )
    monkeypatch.setattr(ResultHandler, "metadata", {})

    ResultHandler.handle_results(
        _write(tmp_path, FILE_CONFIG),
        {},
        {},
        running_config=FILE_CONFIG,
        ingest_wall_seconds=7351.2,
    )
    ResultHandler.add_metadata()

    assert "ingest_wall_seconds" not in ResultHandler.metadata


# --- #582: judge_usage on the arm record ---


def test_judge_usage_is_recorded_when_ragas_ran(tmp_path):
    """handle_results records the judge_usage dict when RAGAS ran."""
    usage = {
        "input_tokens": 100,
        "output_tokens": 20,
        "calls": 2,
        "unreported_calls": 0,
        "by_model": [
            {
                "provider": "openai",
                "model": "gpt-4o",
                "input_tokens": 100,
                "output_tokens": 20,
                "calls": 2,
                "unreported_calls": 0,
            }
        ],
    }
    ResultHandler.handle_results(
        _write(tmp_path, _ragas_config(modes=("RAGAS",), timeout=60)),
        {},
        {},
        running_config=None,
        modes_executed={"RAGAS"},
        judge_usage=usage,
    )
    record = ResultHandler.results[0]
    assert "judge_usage" in record
    assert record["judge_usage"] == usage


def test_judge_usage_is_none_when_ragas_did_not_run(tmp_path):
    """When RAGAS was not a mode, judge_usage is null regardless of the arg passed."""
    usage = {
        "input_tokens": 100,
        "output_tokens": 20,
        "calls": 2,
        "unreported_calls": 0,
        "by_model": [],
    }
    ResultHandler.handle_results(
        _write(tmp_path, _ragas_config(modes=("SOURCES",))),
        {},
        {},
        running_config=None,
        modes_executed={"SOURCES"},
        judge_usage=usage,
    )
    record = ResultHandler.results[0]
    assert "judge_usage" in record
    assert record["judge_usage"] is None


def _usage(input_tokens, output_tokens, calls=1, unreported=0):
    entry = {
        "provider": "openrouter",
        "model": "openai/gpt-5-mini",
        "input_tokens": input_tokens,
        "output_tokens": output_tokens,
        "calls": calls,
        "unreported_calls": unreported,
    }
    return {
        **{k: v for k, v in entry.items() if k not in ("provider", "model")},
        "by_model": [entry],
    }


def test_the_arm_records_the_answering_models_usage(tmp_path):
    """#835: an arm stores the answering model's tokens beside the judge's."""
    results = {
        "question_1": {"status": "ok", "usage": _usage(900, 40)},
        "question_2": {"status": "failed", "usage": _usage(300, 0, calls=2)},
        "question_3": {"status": "failed"},
    }

    ResultHandler.handle_results(
        _write(tmp_path, _ragas_config(modes=("SOURCES",))),
        results,
        {},
        running_config=None,
        modes_executed={"SOURCES"},
    )

    usage = ResultHandler.results[0]["answer_usage"]
    assert (usage["input_tokens"], usage["output_tokens"]) == (1200, 40)
    assert (usage["calls"], usage["unreported_calls"]) == (3, 0)


def test_an_arm_with_no_answering_usage_records_null(tmp_path):
    ResultHandler.handle_results(
        _write(tmp_path, _ragas_config(modes=("SOURCES",))),
        {"question_1": {"status": "failed"}},
        {},
        running_config=None,
        modes_executed={"SOURCES"},
    )

    record = ResultHandler.results[0]
    assert "answer_usage" in record
    assert record["answer_usage"] is None
