"""Unit tests for `Benchmarker.wait_for_ingestion_completion` (issue #378).

The benchmark harness blocks on the data-manager's `/api/ingestion/status`
endpoint before it scores anything. Two defects made that wait hostile:

1. the deadline was absolute, so an ingest that was demonstrably advancing was
   killed at exactly `BENCH_INGEST_WAIT_TIMEOUT` seconds (observed 2026-08-27:
   1433 consecutive successful polls, all `state=running`, then `TimeoutError`
   at 7200s -- and the ingest finished two minutes later);
2. `last_error` was never cleared when a later candidate URL succeeded, so the
   timeout quoted a connection failure from a URL the loop had already fallen
   past, sending the operator hunting a network fault that did not exist.

These tests drive the real function through injected `fetch`/`clock`/`sleep`
seams: no live data-manager, no patching of the shared `time` module, and no
test that sleeps for real.
"""

from __future__ import annotations

import io
import json
from datetime import datetime, timedelta, timezone
from urllib import error as url_error

import pytest

from src.bin import service_benchmark
from src.bin.service_benchmark import Benchmarker

DM_INTERNAL = "http://data-manager:7871/api/ingestion/status"
LOCAL_INTERNAL = "http://localhost:7871/api/ingestion/status"

T0 = datetime(2026, 1, 1, 12, 0, 0, tzinfo=timezone.utc)


def _iso(dt):
    return dt.isoformat()


class FakeClock:
    """A monotonic clock that only moves when the code under test sleeps."""

    def __init__(self) -> None:
        self.now = 1000.0
        self.slept: list[float] = []

    def __call__(self) -> float:
        return self.now

    def sleep(self, seconds: float) -> None:
        self.slept.append(seconds)
        self.now += seconds


def _bench():
    """A Benchmarker with just enough state for the ingest wait.

    `object.__new__` skips `__init__` (which would build a live chain); the wait
    only reads `self.config`. Same pattern as test_benchmark_ragas_dialect.py.
    """
    bench = object.__new__(Benchmarker)
    bench.config = {
        "services": {"data_manager": {"internal_port": 7871, "external_port": 7881}}
    }
    return bench


def _budget_env(monkeypatch, *, stall="30", max_wait="0", poll="5"):
    monkeypatch.setenv("BENCH_INGEST_WAIT_TIMEOUT", stall)
    monkeypatch.setenv("BENCH_INGEST_MAX_WAIT", max_wait)
    monkeypatch.setenv("BENCH_INGEST_POLL_INTERVAL", poll)


def _running(step="Updating vectorstore"):
    return {"state": "running", "step": step, "error": None}


def _running_with(done, total=100):
    return {**_running(), "progress": {"done": done, "total": total}}


def _scripted(responses):
    """A fetch that walks `responses`, sticking on the last entry forever.

    Each entry is either a payload dict (returned for any URL) or a callable
    taking the URL, so a test can make one candidate URL fail and another
    succeed.
    """
    calls = []

    def fetch(url):
        calls.append(url)
        entry = responses[min(len(calls) - 1, len(responses) - 1)]
        if callable(entry):
            return entry(url)
        return entry

    fetch.calls = calls
    return fetch


def test_healthy_running_ingest_outlives_the_stall_budget(monkeypatch):
    """Defect 1: polls that keep succeeding must not be killed by the clock."""
    _budget_env(monkeypatch, stall="30", max_wait="0", poll="5")
    clock = FakeClock()
    # 20 healthy polls == 100 simulated seconds, well past the 30s budget.
    fetch = _scripted([_running()] * 20 + [{"state": "completed", "step": "done"}])

    _bench().wait_for_ingestion_completion(fetch=fetch, clock=clock, sleep=clock.sleep)

    assert clock.now - 1000.0 > 30, "the fake clock must have passed the budget"
    assert len(fetch.calls) == 21


def test_endpoint_that_never_answers_times_out_within_the_budget(monkeypatch):
    """Fast-fail is preserved: nothing reachable still ends inside the budget."""
    _budget_env(monkeypatch, stall="30", max_wait="0", poll="5")
    clock = FakeClock()

    def fetch(url):
        raise url_error.URLError("[Errno 111] Connection refused")

    with pytest.raises(TimeoutError) as excinfo:
        _bench().wait_for_ingestion_completion(
            fetch=fetch, clock=clock, sleep=clock.sleep
        )

    assert clock.now - 1000.0 <= 35, "must not run far past the stall budget"
    message = str(excinfo.value)
    assert "Connection refused" in message
    assert "ever answered" in message


def test_endpoint_that_goes_silent_after_progress_times_out_on_stall(monkeypatch):
    """The stall clock starts at the last good poll, not at the first."""
    _budget_env(monkeypatch, stall="30", max_wait="0", poll="5")
    clock = FakeClock()
    calls = {"n": 0}

    def fetch(url):
        calls["n"] += 1
        if calls["n"] <= 3:
            return _running("Splitting documents")
        raise url_error.URLError("[Errno 111] Connection refused")

    with pytest.raises(TimeoutError) as excinfo:
        _bench().wait_for_ingestion_completion(
            fetch=fetch, clock=clock, sleep=clock.sleep
        )

    # Three good polls (10s of sleeps) then 30s of silence -- so the total is
    # past the budget, which an absolute deadline would have caught earlier.
    assert clock.now - 1000.0 > 30
    message = str(excinfo.value)
    assert "Splitting documents" in message
    assert "state=running" in message


def test_state_error_raises_runtime_error_naming_the_step(monkeypatch):
    """A real ingest failure must still fail loudly and immediately."""
    _budget_env(monkeypatch)
    clock = FakeClock()
    fetch = _scripted(
        [{"state": "error", "step": "Updating vectorstore", "error": "CUDA OOM"}]
    )

    with pytest.raises(RuntimeError) as excinfo:
        _bench().wait_for_ingestion_completion(
            fetch=fetch, clock=clock, sleep=clock.sleep
        )

    message = str(excinfo.value)
    assert "Updating vectorstore" in message
    assert "CUDA OOM" in message
    assert not isinstance(excinfo.value, TimeoutError)


def test_timeout_message_does_not_quote_a_fallen_through_url(monkeypatch):
    """Defect 2: an error from a candidate URL the loop fell past is not news."""
    # Stall never trips (every poll succeeds); the absolute ceiling ends it.
    _budget_env(monkeypatch, stall="3600", max_wait="60", poll="5")
    clock = FakeClock()

    def fetch(url):
        if "data-manager" in url:
            raise url_error.URLError("[Errno 111] Connection refused")
        return _running()

    with pytest.raises(TimeoutError) as excinfo:
        _bench().wait_for_ingestion_completion(
            fetch=fetch, clock=clock, sleep=clock.sleep
        )

    message = str(excinfo.value)
    assert "Connection refused" not in message
    # The unreachable candidate must not be named at all -- "data-manager" on
    # its own appears legitimately in the phrase "data-manager ingestion".
    assert DM_INTERNAL not in message
    assert "data-manager:7871" not in message
    assert LOCAL_INTERNAL in message
    assert "state=running" in message
    assert "Updating vectorstore" in message


def test_the_timeout_names_the_error_from_the_url_that_had_been_serving(monkeypatch):
    """Defect 2, second form: the LAST candidate tried is not the interesting one.

    In `--hostmode` candidate #1 never resolves and #2 serves status. When #2
    goes down, the loop falls through #3 and #4 as well, and a single
    `last_error` ends up holding #4's DNS failure -- so the message names #2 as
    the last good URL and then quotes an error from a host that was never
    involved. That is the same misdiagnosis this issue exists to remove, one
    layer down: the operator needs to know why *the URL that was working*
    stopped.
    """
    _budget_env(monkeypatch, stall="30", max_wait="0", poll="5")
    clock = FakeClock()
    serving = {"n": 0}

    def fetch(url):
        if url == DM_INTERNAL:
            raise url_error.URLError("DNS lookup failed for data-manager")
        if url == LOCAL_INTERNAL:
            serving["n"] += 1
            if serving["n"] <= 3:
                return _running()
            raise url_error.URLError("[Errno 104] Connection reset by peer")
        if url == "http://localhost:7881/api/ingestion/status":
            raise url_error.URLError("[Errno 111] Connection refused")
        raise url_error.URLError("Temporary failure in name resolution")

    with pytest.raises(TimeoutError) as excinfo:
        _bench().wait_for_ingestion_completion(
            fetch=fetch, clock=clock, sleep=clock.sleep
        )

    message = str(excinfo.value)
    assert LOCAL_INTERNAL in message
    assert "Connection reset by peer" in message, "the serving URL's own failure"
    # None of the three URLs the loop merely fell through may be quoted.
    assert "Temporary failure in name resolution" not in message
    assert "Connection refused" not in message
    assert "DNS lookup failed" not in message


def test_absolute_ceiling_stops_an_ingest_that_never_completes(monkeypatch):
    """ "Alive but stuck" still ends -- BENCH_INGEST_MAX_WAIT is the backstop."""
    _budget_env(monkeypatch, stall="3600", max_wait="100", poll="5")
    clock = FakeClock()
    fetch = _scripted([_running()])

    with pytest.raises(TimeoutError) as excinfo:
        _bench().wait_for_ingestion_completion(
            fetch=fetch, clock=clock, sleep=clock.sleep
        )

    assert clock.now - 1000.0 >= 100
    message = str(excinfo.value)
    assert "BENCH_INGEST_MAX_WAIT" in message
    assert "state=running" in message


def test_pending_forever_still_trips_the_stall_budget(monkeypatch):
    """An endpoint that answers but never starts is not "progress".

    `ingestion_status.py:29-33` initializes the endpoint to `state="pending"`
    and only the ingestion thread advances it. If that thread dies before its
    first line, the endpoint answers `pending` forever -- and treating "the URL
    replied" as progress would hold the benchmark until the absolute ceiling,
    or forever with `BENCH_INGEST_MAX_WAIT=0`.
    """
    # Ceiling is far away, so only the stall budget can end this.
    _budget_env(monkeypatch, stall="30", max_wait="600", poll="5")
    clock = FakeClock()
    fetch = _scripted([{"state": "pending", "step": None, "error": None}])

    with pytest.raises(TimeoutError) as excinfo:
        _bench().wait_for_ingestion_completion(
            fetch=fetch, clock=clock, sleep=clock.sleep
        )

    assert clock.now - 1000.0 <= 35, "the stall budget must end this, not the ceiling"
    message = str(excinfo.value)
    assert "BENCH_INGEST_WAIT_TIMEOUT" in message
    assert "state=pending" in message


def test_queued_behind_the_ingestion_lock_still_trips_the_stall_budget(monkeypatch):
    """`running` + `initializing` means the ingest has NOT started yet.

    `ingestion_status.py:46-48` publishes `state=running step=initializing`
    *before* acquiring `ingestion_lock`, and other paths hold that same lock
    without touching this status dict (`service_data_manager.py:70-83`,
    `run_locked` / `trigger_update`). So a benchmark queued behind a scheduled
    task sees `running` forever while nothing of its own is happening -- the
    one `running` payload that must not restart the stall budget.
    """
    _budget_env(monkeypatch, stall="30", max_wait="600", poll="5")
    clock = FakeClock()
    fetch = _scripted([_running("initializing")])

    with pytest.raises(TimeoutError) as excinfo:
        _bench().wait_for_ingestion_completion(
            fetch=fetch, clock=clock, sleep=clock.sleep
        )

    assert clock.now - 1000.0 <= 35, "the stall budget must end this, not the ceiling"
    assert "step=initializing" in str(excinfo.value)


def test_a_step_past_initializing_is_progress(monkeypatch):
    """Every step after `initializing` is emitted from inside the lock."""
    _budget_env(monkeypatch, stall="30", max_wait="600", poll="5")
    clock = FakeClock()
    # 3 polls queued, then work starts and stays on one step for a long time.
    fetch = _scripted(
        [_running("initializing")] * 3
        + [_running("Fetching ticket data onto filesystem")] * 20
        + [{"state": "completed", "step": "done"}]
    )

    _bench().wait_for_ingestion_completion(fetch=fetch, clock=clock, sleep=clock.sleep)

    assert clock.now - 1000.0 > 30, "the post-lock steps must have reset the budget"


def test_unknown_state_does_not_reset_the_stall_budget(monkeypatch):
    """A state the harness does not recognize is not evidence of progress."""
    _budget_env(monkeypatch, stall="30", max_wait="600", poll="5")
    clock = FakeClock()
    fetch = _scripted([{"state": "quiescing", "step": "who knows", "error": None}])

    with pytest.raises(TimeoutError) as excinfo:
        _bench().wait_for_ingestion_completion(
            fetch=fetch, clock=clock, sleep=clock.sleep
        )

    assert clock.now - 1000.0 <= 35
    assert "state=quiescing" in str(excinfo.value)


def test_disabling_the_ceiling_is_warned_about_loudly(monkeypatch, caplog):
    """`BENCH_INGEST_MAX_WAIT=0` is an escape hatch, not a default worth hiding.

    With the ceiling off, an ingest wedged inside `update_vectorstore()` keeps
    answering `state=running` and nothing bounds the wait. That is a deliberate
    operator choice for a corpus larger than six hours -- but an unattended run
    that hangs silently burns an allocation, so say so at the top of the wait.
    """
    _budget_env(monkeypatch, stall="30", max_wait="0", poll="5")
    clock = FakeClock()
    fetch = _scripted([_running(), {"state": "completed", "step": "done"}])

    with caplog.at_level("WARNING", logger="src.bin.service_benchmark"):
        _bench().wait_for_ingestion_completion(
            fetch=fetch, clock=clock, sleep=clock.sleep
        )

    warnings = [r.getMessage() for r in caplog.records if r.levelname == "WARNING"]
    assert any("BENCH_INGEST_MAX_WAIT" in w for w in warnings), warnings


def test_an_enabled_ceiling_is_not_warned_about(monkeypatch, caplog):
    _budget_env(monkeypatch, stall="30", max_wait="600", poll="5")
    clock = FakeClock()
    fetch = _scripted([{"state": "completed", "step": "done"}])

    with caplog.at_level("WARNING", logger="src.bin.service_benchmark"):
        _bench().wait_for_ingestion_completion(
            fetch=fetch, clock=clock, sleep=clock.sleep
        )

    assert [r.getMessage() for r in caplog.records if r.levelname == "WARNING"] == []


def test_budgets_come_from_the_environment(monkeypatch):
    for name in (
        "BENCH_INGEST_WAIT_TIMEOUT",
        "BENCH_INGEST_MAX_WAIT",
        "BENCH_INGEST_POLL_INTERVAL",
    ):
        monkeypatch.delenv(name, raising=False)

    defaults = service_benchmark._ingest_wait_budgets()
    assert defaults.stall_seconds == 7200
    assert defaults.max_wait_seconds == 21600
    assert defaults.poll_interval_seconds == 5

    _budget_env(monkeypatch, stall="45", max_wait="900", poll="2")
    tuned = service_benchmark._ingest_wait_budgets()
    assert tuned.stall_seconds == 45
    assert tuned.max_wait_seconds == 900
    assert tuned.poll_interval_seconds == 2

    monkeypatch.setenv("BENCH_INGEST_MAX_WAIT", "0")
    assert service_benchmark._ingest_wait_budgets().max_wait_seconds == 0


def test_returns_observed_ingest_wall_seconds(monkeypatch):
    """The wait already knows how long the ingest took -- issue #417 keeps it.

    Harness-observed, not data-manager-reported: the status payload carries no
    timestamps, so this spans the first poll to the completed one and includes
    data-manager start-up.
    """
    _budget_env(monkeypatch, stall="3600", max_wait="0", poll="5")
    clock = FakeClock()
    fetch = _scripted([_running(), _running(), {"state": "completed", "step": "done"}])

    elapsed = _bench().wait_for_ingestion_completion(
        fetch=fetch, clock=clock, sleep=clock.sleep
    )

    assert elapsed == 10.0


def test_returns_none_not_zero_when_ingest_was_already_complete(monkeypatch):
    """No ingest was observed -- that is not the same as an ingest of 0s.

    A run that reuses an existing corpus finds `completed` on its first poll.
    Recording 0.0 there would put a fabricated measurement into the campaign's
    cost table; `None` says "not measured", which is the truth.
    """
    _budget_env(monkeypatch, stall="3600", max_wait="0", poll="5")
    clock = FakeClock()
    fetch = _scripted([{"state": "completed", "step": "done"}])

    elapsed = _bench().wait_for_ingestion_completion(
        fetch=fetch, clock=clock, sleep=clock.sleep
    )

    assert elapsed is None
    assert clock.slept == []


def test_queue_time_is_not_counted_as_ingest_cost(monkeypatch):
    """The clock starts when the ingest starts, not when the waiting starts.

    A benchmark queued behind another holder of `ingestion_lock` sees
    `running`/`initializing` while nothing of its own is happening. Counting
    that as ingest cost would make the campaign's cost table depend on what
    else the data-manager happened to be doing.
    """
    _budget_env(monkeypatch, stall="60", max_wait="0", poll="5")
    clock = FakeClock()
    fetch = _scripted(
        [_running("initializing")] * 3
        + [_running()] * 2
        + [{"state": "completed", "step": "done"}]
    )

    elapsed = _bench().wait_for_ingestion_completion(
        fetch=fetch, clock=clock, sleep=clock.sleep
    )

    assert clock.now - 1000.0 == 25.0, "the whole wait was 25s"
    assert elapsed == 10.0, "but only 10s of it was this ingest"


def test_no_progressing_poll_means_no_observed_ingest(monkeypatch):
    """Polls that never showed work cannot be turned into a measurement."""
    _budget_env(monkeypatch, stall="60", max_wait="0", poll="5")
    clock = FakeClock()
    fetch = _scripted(
        [{"state": "pending", "step": None, "error": None}] * 2
        + [{"state": "completed", "step": "done"}]
    )

    assert (
        _bench().wait_for_ingestion_completion(
            fetch=fetch, clock=clock, sleep=clock.sleep
        )
        is None
    )


def test_an_unreachable_first_url_does_not_count_as_an_observed_ingest(monkeypatch):
    """ "First successful poll" -- a candidate URL that raised is not a poll."""
    _budget_env(monkeypatch, stall="3600", max_wait="0", poll="5")
    clock = FakeClock()

    def fetch(url):
        if "data-manager" in url:
            raise url_error.URLError("[Errno 111] Connection refused")
        return {"state": "completed", "step": "done"}

    assert (
        _bench().wait_for_ingestion_completion(
            fetch=fetch, clock=clock, sleep=clock.sleep
        )
        is None
    )


def test_frozen_counter_trips_the_stall_budget(monkeypatch):
    """A progress counter that does not advance is not evidence of progress."""
    _budget_env(monkeypatch, stall="30", max_wait="0", poll="5")
    clock = FakeClock()
    fetch = _scripted([_running_with(5)])

    with pytest.raises(TimeoutError) as excinfo:
        _bench().wait_for_ingestion_completion(
            fetch=fetch, clock=clock, sleep=clock.sleep
        )

    assert "no progress reported" in str(excinfo.value)


def test_advancing_counter_outlives_the_stall_budget(monkeypatch):
    """Each advancing poll resets the stall budget; the run must not be killed."""
    _budget_env(monkeypatch, stall="30", max_wait="0", poll="5")
    clock = FakeClock()
    # 10 advancing polls = 50 simulated seconds, well past the 30s stall budget.
    responses = [_running_with(i) for i in range(10)] + [
        {"state": "completed", "step": "done"}
    ]
    fetch = _scripted(responses)

    elapsed = _bench().wait_for_ingestion_completion(
        fetch=fetch, clock=clock, sleep=clock.sleep
    )

    assert clock.now - 1000.0 > 30
    assert elapsed is not None


def test_counter_that_freezes_after_advancing_trips_stall_budget(monkeypatch):
    """A counter that stops advancing after progress trips the stall budget."""
    _budget_env(monkeypatch, stall="30", max_wait="0", poll="5")
    clock = FakeClock()
    # 3 advancing polls, then frozen at done=3.
    responses = [_running_with(i) for i in range(3)] + [_running_with(3)]
    fetch = _scripted(responses)

    with pytest.raises(TimeoutError) as excinfo:
        _bench().wait_for_ingestion_completion(
            fetch=fetch, clock=clock, sleep=clock.sleep
        )

    assert "no progress reported" in str(excinfo.value)


def test_malformed_progress_falls_back_to_today_stall_rule(monkeypatch):
    """Malformed or absent progress falls back to the pre-counter stall rule."""
    malformed_shapes = [
        {},  # no progress key
        {"progress": None},
        {"progress": "x"},
        {"progress": {"done": True}},
        {"progress": {"done": -1}},
        {"progress": {"done": "3"}},
        {"progress": {}},
    ]
    for extra in malformed_shapes:
        _budget_env(monkeypatch, stall="30", max_wait="0", poll="5")
        clock = FakeClock()
        base = {**_running(), **extra}
        responses = [base] * 20 + [{"state": "completed", "step": "done"}]
        fetch = _scripted(responses)

        _bench().wait_for_ingestion_completion(
            fetch=fetch, clock=clock, sleep=clock.sleep
        )

        assert clock.now - 1000.0 > 30, f"outlives stall with {extra!r}"


def test_state_and_step_exclusions_override_advancing_counter(monkeypatch):
    """`pending` and `running`/`initializing` still trip the stall budget."""
    _budget_env(monkeypatch, stall="30", max_wait="600", poll="5")

    for payload_fn in (
        lambda i: {
            "state": "pending",
            "step": None,
            "error": None,
            "progress": {"done": i, "total": 10},
        },
        lambda i: {**_running("initializing"), "progress": {"done": i, "total": 10}},
    ):
        clock = FakeClock()
        fetch = _scripted([payload_fn(i) for i in range(100)])

        with pytest.raises(TimeoutError):
            _bench().wait_for_ingestion_completion(
                fetch=fetch, clock=clock, sleep=clock.sleep
            )

        assert clock.now - 1000.0 <= 35


def test_ingest_progress_done_helper():
    """_ingest_progress_done returns the done count or None for each input shape."""
    pd = service_benchmark._ingest_progress_done

    assert pd({"progress": {"done": 5, "total": 10}}) == 5
    assert pd({"progress": {"done": 0, "total": 10}}) == 0
    assert pd({"progress": {"done": 0, "total": None}}) == 0

    assert pd({}) is None  # no progress key
    assert pd({"progress": None}) is None
    assert pd({"progress": "x"}) is None
    assert pd({"progress": {"done": True}}) is None  # bool rejected
    assert pd({"progress": {"done": -1}}) is None  # negative rejected
    assert pd({"progress": {"done": "3"}}) is None  # string rejected
    assert pd({"progress": {}}) is None  # missing done


def test_ingest_is_progressing_rules_with_counter():
    """_ingest_is_progressing applies the four counter rules from D5."""
    ip = service_benchmark._ingest_is_progressing

    # rule 1: state not in running
    assert ip("pending", "step", done=5, last_done=0) is False
    # rule 2: initializing step
    assert ip("running", "initializing", done=5, last_done=0) is False
    # rule 3: done is None -> True (pre-counter path)
    assert ip("running", "some step", done=None, last_done=None) is True
    assert ip("running", "some step", done=None, last_done=5) is True
    # rule 4: done != last_done -> True
    assert (
        ip("running", "some step", done=0, last_done=None) is True
    )  # first counter poll
    assert ip("running", "some step", done=1, last_done=0) is True  # advancing
    # done == last_done -> False
    assert ip("running", "some step", done=5, last_done=5) is False  # frozen


def test_observed_ingest_start_is_first_counter_accepted_poll(monkeypatch):
    """Queue time (initializing) is excluded from the observed ingest span."""
    _budget_env(monkeypatch, stall="60", max_wait="0", poll="5")
    clock = FakeClock()
    # 3 initializing polls (not accepted), then 2 advancing counter polls, then done.
    responses = (
        [{**_running("initializing"), "progress": {"done": 0, "total": 10}}] * 3
        + [_running_with(0)]
        + [_running_with(1)]
        + [{"state": "completed", "step": "done"}]
    )
    fetch = _scripted(responses)

    elapsed = _bench().wait_for_ingestion_completion(
        fetch=fetch, clock=clock, sleep=clock.sleep
    )

    assert clock.now - 1000.0 == 25.0, "total wait was 25s"
    assert elapsed == 10.0, "only 10s of it was the observed ingest"


def test_default_fetch_parses_the_status_payload(monkeypatch):
    """The real fetch decodes the endpoint's JSON body into a dict."""
    captured = {}

    class _Response(io.BytesIO):
        def __enter__(self):
            return self

        def __exit__(self, *exc):
            self.close()
            return False

    def fake_urlopen(url, timeout=None):
        captured["url"] = url
        captured["timeout"] = timeout
        return _Response(
            json.dumps({"state": "running", "step": "Flushing indices"}).encode("utf-8")
        )

    monkeypatch.setattr(service_benchmark.url_request, "urlopen", fake_urlopen)

    payload = service_benchmark._fetch_ingestion_status(LOCAL_INTERNAL)

    assert payload == {"state": "running", "step": "Flushing indices"}
    assert captured["url"] == LOCAL_INTERNAL
    assert captured["timeout"] == 5


def test_a_refresh_is_waited_for_but_not_counted_as_ingest_cost(monkeypatch):
    """Scheduled refreshes and uploads now report running; they are not the corpus build.

    The wait must block on them (the corpus is changing), and they must keep the
    stall budget alive, but their duration is not `ingest_wall_seconds`.
    """
    _budget_env(monkeypatch, stall="12", max_wait="0", poll="5")
    clock = FakeClock()
    fetch = _scripted(
        [_running("scheduled:git")] * 3
        + [_running("upload")] * 2
        + [{"state": "completed", "step": "done"}]
    )

    elapsed = _bench().wait_for_ingestion_completion(
        fetch=fetch, clock=clock, sleep=clock.sleep
    )

    assert clock.now - 1000.0 == 25.0, "the wait blocked on the refresh"
    assert elapsed is None


def test_ingest_cost_starts_at_the_first_non_refresh_step(monkeypatch):
    _budget_env(monkeypatch, stall="60", max_wait="0", poll="5")
    clock = FakeClock()
    fetch = _scripted(
        [_running("scheduled:links")] * 2
        + [_running()] * 2
        + [{"state": "completed", "step": "done"}]
    )

    elapsed = _bench().wait_for_ingestion_completion(
        fetch=fetch, clock=clock, sleep=clock.sleep
    )

    assert elapsed == 10.0


def test_a_refresh_queued_behind_the_ingest_is_not_counted_as_ingest_cost(
    monkeypatch,
):
    """A refresh that runs after the ingest, before completed, ends the timing.

    The data manager keeps the state running while a refresh is queued, so the
    completed poll arrives only after the refresh. The ingest ended when the
    refresh step first appeared.
    """
    _budget_env(monkeypatch, stall="60", max_wait="0", poll="5")
    clock = FakeClock()
    fetch = _scripted(
        [_running()] * 2
        + [_running("scheduled:git")] * 3
        + [{"state": "completed", "step": "done"}]
    )

    elapsed = _bench().wait_for_ingestion_completion(
        fetch=fetch, clock=clock, sleep=clock.sleep
    )

    assert clock.now - 1000.0 == 25.0, "the wait blocked on the refresh"
    assert elapsed == 10.0


# -- Run identity and timestamp duration (issue #559, design.md D1-D4) ------


def test_completed_timestamps_give_the_exact_duration(monkeypatch):
    """D2: usable started_at/finished_at beat the harness-observed span."""
    _budget_env(monkeypatch, stall="3600", max_wait="0", poll="5")
    clock = FakeClock()
    finished = T0 + timedelta(seconds=300)
    fetch = _scripted(
        [_running(), _running()]
        + [
            {
                "state": "completed",
                "step": "done",
                "started_at": _iso(T0),
                "finished_at": _iso(finished),
            }
        ]
    )

    bench = _bench()
    elapsed = bench.wait_for_ingestion_completion(
        fetch=fetch, clock=clock, sleep=clock.sleep
    )

    assert elapsed == 300.0
    assert bench.ingest_wall_source == "status_timestamps"


def test_completed_without_timestamps_falls_back_to_harness_observed(monkeypatch):
    """D2: no timestamps on the payload -- the polled span is all there is."""
    _budget_env(monkeypatch, stall="3600", max_wait="0", poll="5")
    clock = FakeClock()
    fetch = _scripted([_running(), _running(), {"state": "completed", "step": "done"}])

    bench = _bench()
    elapsed = bench.wait_for_ingestion_completion(
        fetch=fetch, clock=clock, sleep=clock.sleep
    )

    assert elapsed == 10.0
    assert bench.ingest_wall_source == "harness_observed"


@pytest.mark.parametrize(
    "started_at, finished_at",
    [
        ("not-a-timestamp", _iso(T0 + timedelta(seconds=300))),
        (
            _iso(T0).replace("+00:00", ""),
            _iso(T0 + timedelta(seconds=300)).replace("+00:00", ""),
        ),
        (_iso(T0 + timedelta(seconds=300)), _iso(T0)),
    ],
    ids=["unparsable", "naive", "finished-before-started"],
)
def test_completed_with_unusable_timestamps_falls_back_without_raising(
    monkeypatch, started_at, finished_at
):
    """D2: a malformed optional field never fails the benchmark."""
    _budget_env(monkeypatch, stall="3600", max_wait="0", poll="5")
    clock = FakeClock()
    fetch = _scripted(
        [_running(), _running()]
        + [
            {
                "state": "completed",
                "step": "done",
                "started_at": started_at,
                "finished_at": finished_at,
            }
        ]
    )

    bench = _bench()
    elapsed = bench.wait_for_ingestion_completion(
        fetch=fetch, clock=clock, sleep=clock.sleep
    )

    assert elapsed == 10.0
    assert bench.ingest_wall_source == "harness_observed"


def test_completed_with_usable_timestamps_but_a_refresh_step_uses_harness_observed(
    monkeypatch,
):
    """D2's third rule: a refresh inside the visible run taints the timestamps."""
    _budget_env(monkeypatch, stall="60", max_wait="0", poll="5")
    clock = FakeClock()
    finished = T0 + timedelta(seconds=300)
    fetch = _scripted(
        [_running(), _running("scheduled:git"), _running("upload")]
        + [
            {
                "state": "completed",
                "step": "done",
                "started_at": _iso(T0),
                "finished_at": _iso(finished),
            }
        ]
    )

    bench = _bench()
    elapsed = bench.wait_for_ingestion_completion(
        fetch=fetch, clock=clock, sleep=clock.sleep
    )

    assert elapsed == 5.0, "the observed span up to the refresh, not the timestamps"
    assert bench.ingest_wall_source == "harness_observed"


def test_missed_ingest_by_differing_run_id_returns_the_timestamp_duration_when_usable(
    monkeypatch,
):
    """D3 rule 1: the completed run_id differs from the first poll's -- missed."""
    _budget_env(monkeypatch, stall="3600", max_wait="0", poll="5")
    clock = FakeClock()
    finished = T0 + timedelta(seconds=120)
    fetch = _scripted(
        [{"state": "pending", "step": None, "error": None, "run_id": None}]
        + [
            {
                "state": "completed",
                "step": "done",
                "run_id": "r2",
                "started_at": _iso(T0),
                "finished_at": _iso(finished),
            }
        ]
    )

    bench = _bench()
    elapsed = bench.wait_for_ingestion_completion(
        fetch=fetch, clock=clock, sleep=clock.sleep
    )

    assert elapsed == 120.0
    assert bench.ingest_wall_source == "missed"


def test_missed_ingest_by_differing_run_id_without_usable_timestamps_returns_none(
    monkeypatch,
):
    """D3 rule 1, without timestamps: still "missed", but nothing to measure."""
    _budget_env(monkeypatch, stall="3600", max_wait="0", poll="5")
    clock = FakeClock()
    fetch = _scripted(
        [{"state": "pending", "step": None, "error": None, "run_id": None}]
        + [{"state": "completed", "step": "done", "run_id": "r2"}]
    )

    bench = _bench()
    elapsed = bench.wait_for_ingestion_completion(
        fetch=fetch, clock=clock, sleep=clock.sleep
    )

    assert elapsed is None
    assert bench.ingest_wall_source == "missed"


def test_missed_ingest_when_first_poll_already_completed_after_harness_start(
    monkeypatch,
):
    """D3 rule 2: the first poll is already `completed`, finished after we started watching."""
    _budget_env(monkeypatch, stall="3600", max_wait="0", poll="5")
    clock = FakeClock()
    wall_now = T0 + timedelta(seconds=60)
    finished = T0 + timedelta(seconds=120)
    fetch = _scripted(
        [
            {
                "state": "completed",
                "step": "done",
                "started_at": _iso(T0),
                "finished_at": _iso(finished),
            }
        ]
    )

    bench = _bench()
    elapsed = bench.wait_for_ingestion_completion(
        fetch=fetch, clock=clock, sleep=clock.sleep, wall_now=lambda: wall_now
    )

    assert elapsed == 120.0
    assert bench.ingest_wall_source == "missed"


def test_completed_before_harness_start_is_not_missed(monkeypatch):
    """D3 rule 2, negative: finished before we started watching -- a reused corpus."""
    _budget_env(monkeypatch, stall="3600", max_wait="0", poll="5")
    clock = FakeClock()
    wall_now = T0 + timedelta(seconds=600)
    finished = T0 + timedelta(seconds=120)
    fetch = _scripted(
        [
            {
                "state": "completed",
                "step": "done",
                "started_at": _iso(T0),
                "finished_at": _iso(finished),
            }
        ]
    )

    bench = _bench()
    elapsed = bench.wait_for_ingestion_completion(
        fetch=fetch, clock=clock, sleep=clock.sleep, wall_now=lambda: wall_now
    )

    assert elapsed is None
    assert bench.ingest_wall_source is None


def test_a_run_id_change_after_observed_progress_falls_back_to_harness_observed(
    monkeypatch,
):
    """D2: the timestamps must belong to the run whose progress the wait saw.

    A failed upload collection publishes `error` while the initial ingestion
    runs; the ingestion's next step then starts a new run identity
    (`set_ingestion_status`, src/utils/ingestion_status.py). If no poll lands on
    the `error`, the `completed` payload carries the second identity, whose
    `started_at` is mid-ingest: its span is NOT the observed ingest.
    """
    _budget_env(monkeypatch, stall="3600", max_wait="0", poll="5")
    clock = FakeClock()
    fetch = _scripted(
        [
            {**_running(), "run_id": "run-a", "started_at": _iso(T0)},
            {
                **_running("Chunking"),
                "run_id": "run-b",
                "started_at": _iso(T0 + timedelta(seconds=280)),
            },
            {
                "state": "completed",
                "step": "done",
                "run_id": "run-b",
                "started_at": _iso(T0 + timedelta(seconds=280)),
                "finished_at": _iso(T0 + timedelta(seconds=300)),
            },
        ]
    )

    bench = _bench()
    elapsed = bench.wait_for_ingestion_completion(
        fetch=fetch, clock=clock, sleep=clock.sleep
    )

    assert elapsed == 10.0, "the observed span, not run-b's 20 s partial span"
    assert bench.ingest_wall_source == "harness_observed"


def test_the_same_run_id_from_observed_progress_to_completed_keeps_the_timestamps(
    monkeypatch,
):
    """D2, positive twin: one run identity throughout -- the timestamps stand."""
    _budget_env(monkeypatch, stall="3600", max_wait="0", poll="5")
    clock = FakeClock()
    fetch = _scripted(
        [
            {**_running(), "run_id": "run-a", "started_at": _iso(T0)},
            {**_running("Chunking"), "run_id": "run-a", "started_at": _iso(T0)},
            {
                "state": "completed",
                "step": "done",
                "run_id": "run-a",
                "started_at": _iso(T0),
                "finished_at": _iso(T0 + timedelta(seconds=300)),
            },
        ]
    )

    bench = _bench()
    elapsed = bench.wait_for_ingestion_completion(
        fetch=fetch, clock=clock, sleep=clock.sleep
    )

    assert elapsed == 300.0
    assert bench.ingest_wall_source == "status_timestamps"
