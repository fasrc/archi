"""Tests for the `redact` argument of CommandRunner (issue #862).

Each test runs a real child process (`python -c`) that prints a fake secret to
stdout and stderr. The secret is also in the command text, so the logged
command line must be masked too.
"""

import logging
import shlex
import sys

import pytest

from src.cli.utils.command_runner import CommandRunner

FAKE_KEY = "sk-test-FAKE-0123456789"
LOGGER = "src.cli.utils.command_runner"

_CODE = (
    "import sys; "
    f"print('token={FAKE_KEY}'); "
    f"print('error: bad key {FAKE_KEY}', file=sys.stderr)"
)
COMMAND = f"{shlex.quote(sys.executable)} -c {shlex.quote(_CODE)}"
RAW_STDOUT = f"token={FAKE_KEY}\n"
RAW_STDERR = f"error: bad key {FAKE_KEY}\n"

RUNNERS = [
    pytest.param(CommandRunner.run_streaming, id="run_streaming"),
    pytest.param(CommandRunner.run_simple, id="run_simple"),
]


def _messages(caplog):
    return [record.getMessage() for record in caplog.records]


@pytest.mark.parametrize("run", RUNNERS)
def test_redact_masks_the_returned_text(run):
    stdout, stderr, exit_code = run(COMMAND, redact=[FAKE_KEY])

    assert exit_code == 0
    assert stdout == "token=[REDACTED]\n"
    assert stderr == "error: bad key [REDACTED]\n"


@pytest.mark.parametrize("run", RUNNERS)
def test_redact_masks_every_log_record(run, caplog):
    caplog.set_level(logging.DEBUG, logger=LOGGER)

    run(COMMAND, redact=[FAKE_KEY])

    messages = _messages(caplog)
    assert any("Executing command:" in m for m in messages), messages
    assert any("[REDACTED]" in m for m in messages), messages
    assert not any(FAKE_KEY in m for m in messages), messages


def test_run_streaming_logs_each_output_line_masked(caplog):
    caplog.set_level(logging.DEBUG, logger=LOGGER)

    CommandRunner.run_streaming(COMMAND, redact=[FAKE_KEY])

    messages = _messages(caplog)
    assert "token=[REDACTED]" in messages, messages
    assert "error: bad key [REDACTED]" in messages, messages


@pytest.mark.parametrize("run", RUNNERS)
def test_without_redact_the_returned_text_is_unchanged(run):
    assert run(COMMAND) == (RAW_STDOUT, RAW_STDERR, 0)
    assert run(COMMAND, redact=()) == (RAW_STDOUT, RAW_STDERR, 0)


def test_without_redact_the_streamed_log_is_unchanged(caplog):
    # This proves that the log capture above can see the value: without
    # `redact`, the logged command and output lines still carry it.
    caplog.set_level(logging.DEBUG, logger=LOGGER)

    CommandRunner.run_streaming(COMMAND)

    messages = _messages(caplog)
    assert f"Executing command: {COMMAND}" in messages, messages
    assert RAW_STDOUT.rstrip() in messages, messages
    assert RAW_STDERR.rstrip() in messages, messages


@pytest.mark.parametrize("run", RUNNERS)
def test_redact_never_changes_the_command_that_runs(run):
    # The child gets the value as its argument and compares it with the value
    # spelled backwards in its code, so the mask cannot rewrite the code's copy.
    reversed_key = FAKE_KEY[::-1]
    code = f"import sys; sys.exit(0 if sys.argv[1] == {reversed_key!r}[::-1] else 7)"
    command = (
        f"{shlex.quote(sys.executable)} -c {shlex.quote(code)} {shlex.quote(FAKE_KEY)}"
    )

    _, _, exit_code = run(command, redact=[FAKE_KEY])

    assert exit_code == 0


def test_run_streaming_masks_each_line_of_a_multi_line_value(caplog):
    # run_streaming logs each output line on its own, so no single log record
    # holds the whole value.
    value = "-----BEGIN FAKE KEY-----\nAAAAFAKELINE0123\n-----END FAKE KEY-----"
    code = f"print({value!r})"
    command = f"{shlex.quote(sys.executable)} -c {shlex.quote(code)}"
    caplog.set_level(logging.DEBUG, logger=LOGGER)

    stdout, _, _ = CommandRunner.run_streaming(command, redact=[value])

    messages = _messages(caplog)
    assert "[REDACTED]" in messages, messages
    assert not any("AAAAFAKELINE0123" in m for m in messages), messages
    assert stdout == "[REDACTED]\n"


def test_redact_keeps_a_nonzero_exit_code():
    code = f"import sys; print('{FAKE_KEY}', file=sys.stderr); sys.exit(3)"
    command = f"{shlex.quote(sys.executable)} -c {shlex.quote(code)}"

    stdout, stderr, exit_code = CommandRunner.run_streaming(command, redact=[FAKE_KEY])

    assert (stdout, stderr, exit_code) == ("", "[REDACTED]\n", 3)
