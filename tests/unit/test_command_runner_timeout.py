"""``CommandRunner.run_streaming`` can stop a command at a time limit (issue #905).

The #902 foreign-container lookup runs ``docker ps`` (or ``podman ps``). An
engine that accepts the connection but never answers made that call wait with
no limit, so ``archi create --force`` waited with no message. With ``timeout``
(seconds), ``run_streaming`` stops a command that has not ended in time
(terminate, then kill after 5 s) and raises ``subprocess.TimeoutExpired``.
With no ``timeout`` it waits until the command ends, as before.
"""

import io
import os
import shlex
import signal
import subprocess
import sys
import textwrap
import time
from pathlib import Path

import pytest

from src.cli.utils import command_runner
from src.cli.utils.command_runner import CommandRunner

SECRET = "s3cr3t-value-0123"
REPO_ROOT = Path(__file__).resolve().parents[2]
# One process, no child: terminate stops it and closes its pipes.
SLEEP = f"{sys.executable} -c 'import time; time.sleep(30)'"


@pytest.fixture
def started(monkeypatch):
    """Record each process that run_streaming starts."""
    processes = []

    class _Recording(subprocess.Popen):
        def __init__(self, *args, **kwargs):
            super().__init__(*args, **kwargs)
            processes.append(self)

    monkeypatch.setattr(command_runner.subprocess, "Popen", _Recording)
    return processes


class _FakeProcess:
    """A process with no output that records each call made on it.

    ``wait`` with a time limit times out until ``kill``, as for a process
    that ignores terminate. ``interrupt`` makes the first ``wait`` raise
    ``KeyboardInterrupt``.
    """

    interrupt = False
    instances = []

    def __init__(self, *args, **kwargs):
        self.stdout = io.StringIO("")
        self.stderr = io.StringIO("")
        self.calls = []
        self.killed = False
        _FakeProcess.instances.append(self)

    def wait(self, timeout=None):
        self.calls.append(("wait", timeout))
        if self.interrupt and len(self.calls) == 1:
            raise KeyboardInterrupt
        if self.killed or timeout is None or self.interrupt:
            return -9
        raise subprocess.TimeoutExpired("fake", timeout)

    def terminate(self):
        self.calls.append(("terminate",))

    def kill(self):
        self.calls.append(("kill",))
        self.killed = True


@pytest.fixture
def fake_process(monkeypatch):
    _FakeProcess.instances = []
    _FakeProcess.interrupt = False
    monkeypatch.setattr(command_runner.subprocess, "Popen", _FakeProcess)
    return _FakeProcess


def test_a_command_that_outlives_the_limit_is_stopped_and_raises(started):
    begin = time.monotonic()

    with pytest.raises(subprocess.TimeoutExpired) as error:
        CommandRunner.run_streaming(SLEEP, timeout=0.5)

    assert time.monotonic() - begin < 10
    assert error.value.timeout == 0.5
    assert len(started) == 1
    # The process is stopped: no child stays alive.
    assert started[0].poll() is not None


def test_the_time_limit_error_masks_the_secret_values(started):
    with pytest.raises(subprocess.TimeoutExpired) as error:
        CommandRunner.run_streaming(f"{SLEEP} {SECRET}", redact=[SECRET], timeout=0.5)

    assert SECRET not in str(error.value)
    # Each argument is masked, then the command is quoted again.
    masked = shlex.join(shlex.split(SLEEP) + ["[REDACTED]"])
    assert str(error.value) == f"Command '{masked}' timed out after 0.5 seconds"
    # The error of Popen.wait holds the raw command: it is not chained.
    assert error.value.__suppress_context__


def test_the_time_limit_error_masks_a_value_that_shell_quoting_changes(started):
    # Codex review of PR #908, round 2: shlex.quote writes an apostrophe as
    # '"'"', so a mask of the quoted command string missed the value.
    secret = "ab'cd-0123456789"
    path = shlex.quote(f"/srv/{secret}/archi-alpha")

    with pytest.raises(subprocess.TimeoutExpired) as error:
        CommandRunner.run_streaming(f"{SLEEP} {path}", redact=[secret], timeout=0.5)

    text = str(error.value)
    assert secret not in text
    assert secret.replace("'", "'\"'\"'") not in text
    assert "/srv/[REDACTED]/archi-alpha" in text


def test_a_value_across_arguments_is_masked_with_a_quoted_one(started):
    # One value is inside a quoted argument, and another one holds a space, so
    # it spans two arguments. The per-argument mask alone missed the second.
    quoted = "ab'cd-0123456789"
    spaced = "word-one word-two"
    path = shlex.quote(f"/srv/{quoted}/archi-alpha")

    with pytest.raises(subprocess.TimeoutExpired) as error:
        CommandRunner.run_streaming(
            f"{SLEEP} {path} {spaced}", redact=[quoted, spaced], timeout=0.5
        )

    text = str(error.value)
    assert "/srv/[REDACTED]/archi-alpha" in text
    assert spaced not in text, text


def test_a_process_that_ignores_terminate_is_killed(fake_process):
    with pytest.raises(subprocess.TimeoutExpired):
        CommandRunner.run_streaming("docker ps -a", timeout=15)

    assert fake_process.instances[0].calls == [
        ("wait", 15),
        ("terminate",),
        ("wait", 5.0),
        ("kill",),
        ("wait", None),
    ]


def test_an_interrupt_still_stops_the_process(fake_process):
    fake_process.interrupt = True

    with pytest.raises(KeyboardInterrupt):
        CommandRunner.run_streaming("docker compose up")

    assert fake_process.instances[0].calls == [
        ("wait", None),
        ("terminate",),
        ("wait", 5.0),
    ]


def test_a_command_that_ends_in_time_returns_its_output():
    assert CommandRunner.run_streaming("echo ok", timeout=10) == ("ok\n", "", 0)


def test_with_no_time_limit_the_call_is_unchanged():
    assert CommandRunner.run_streaming("echo ok") == ("ok\n", "", 0)


def test_a_child_that_holds_the_pipes_does_not_keep_python_open(tmp_path):
    # Codex review of PR #908: terminate stops only the process. A child of
    # it can keep the pipes open, and the reader threads then kept Python
    # open after the TimeoutExpired, until that child ended.
    pid_file = tmp_path / "child.pid"
    command = f"sh -c 'sleep 60 & echo $! > {pid_file}; exec sleep 60'"
    code = textwrap.dedent(
        f"""
        import subprocess
        from src.cli.utils.command_runner import CommandRunner
        try:
            CommandRunner.run_streaming({command!r}, timeout=0.3)
        except subprocess.TimeoutExpired:
            print("timed out", flush=True)
        """
    )
    begin = time.monotonic()
    try:
        result = subprocess.run(
            [sys.executable, "-c", code],
            cwd=REPO_ROOT,
            capture_output=True,
            text=True,
            timeout=30,
        )
    except subprocess.TimeoutExpired:
        pytest.fail("Python did not exit in 30 s after the time limit")
    finally:
        if pid_file.exists() and pid_file.read_text().strip():
            try:
                os.kill(int(pid_file.read_text()), signal.SIGKILL)
            except ProcessLookupError:
                pass

    assert result.stdout == "timed out\n", result.stderr
    assert time.monotonic() - begin < 20
