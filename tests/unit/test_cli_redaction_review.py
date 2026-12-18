"""Tests for the post-PR review fixes of the secret-value mask (issue #862, PR #865).

Two known values can overlap in the text: the end of one is the start of the
other, and neither holds the other. Each value must still be masked as a whole.
A warning about a deployment file that cannot be decoded must not quote the
file's content.
"""

import logging
import shlex
import sys

import pytest

from src.cli.utils.command_runner import CommandRunner
from src.cli.utils.redaction import deployment_secret_values, mask_secret_values

FAKE_KEY = "sk-test-FAKE-0123456789"
FAKE_TOKEN = "ghp-test-FAKE-token-abcdef"

OVERLAP_A = "sk-test-FAKE-AAAA"
OVERLAP_B = "AAAA-FAKE-tail-0123"
OVERLAP_TEXT = "value=sk-test-FAKE-AAAA-FAKE-tail-0123"

RUNNER_LOGGER = "src.cli.utils.command_runner"
REDACTION_LOGGER = "src.cli.utils.redaction"


def test_two_overlapping_values_are_masked_as_one():
    assert (
        mask_secret_values(OVERLAP_TEXT, [OVERLAP_A, OVERLAP_B]) == "value=[REDACTED]"
    )


def test_an_overlap_where_the_longer_value_comes_first_is_masked():
    text = "abcdefgh1234wxyzQQ end"

    assert mask_secret_values(text, ["abcdefgh1234", "1234wxyzQQ"]) == "[REDACTED] end"


def test_adjacent_values_keep_one_marker_each():
    text = f"{FAKE_KEY}{FAKE_TOKEN} and {FAKE_KEY}"

    assert (
        mask_secret_values(text, [FAKE_KEY, FAKE_TOKEN])
        == "[REDACTED][REDACTED] and [REDACTED]"
    )


def test_a_value_inside_the_marker_text_is_not_masked_again():
    assert mask_secret_values(f"x {FAKE_KEY} y", [FAKE_KEY, "REDACTED"]) == (
        "x [REDACTED] y"
    )


@pytest.mark.parametrize(
    "run",
    [
        pytest.param(CommandRunner.run_streaming, id="run_streaming"),
        pytest.param(CommandRunner.run_simple, id="run_simple"),
    ],
)
def test_a_runner_masks_overlapping_values(run, caplog):
    code = (
        "import sys; "
        f"print({OVERLAP_TEXT!r}); "
        f"print({OVERLAP_TEXT!r}, file=sys.stderr)"
    )
    command = f"{shlex.quote(sys.executable)} -c {shlex.quote(code)}"
    caplog.set_level(logging.DEBUG, logger=RUNNER_LOGGER)

    stdout, stderr, exit_code = run(command, redact=[OVERLAP_A, OVERLAP_B])

    assert exit_code == 0
    assert stdout == "value=[REDACTED]\n"
    assert stderr == "value=[REDACTED]\n"
    messages = [record.getMessage() for record in caplog.records]
    assert not any("sk-test-FAKE" in m for m in messages), messages
    assert not any("tail-0123" in m for m in messages), messages


def test_an_undecodable_secret_file_warning_hides_its_content(tmp_path, caplog):
    deployment_dir = tmp_path / "archi-smoke"
    (deployment_dir / "secrets").mkdir(parents=True)
    (deployment_dir / "secrets" / "git_token.txt").write_bytes(
        FAKE_TOKEN.encode("utf-8") + b"\xff"
    )
    caplog.set_level(logging.WARNING, logger=REDACTION_LOGGER)

    assert deployment_secret_values(deployment_dir) == ()

    warnings = [record.getMessage() for record in caplog.records]
    assert any("git_token.txt" in m for m in warnings), warnings
    assert any("UnicodeDecodeError" in m for m in warnings), warnings
    assert not any(FAKE_TOKEN in m for m in warnings), warnings


def test_an_undecodable_env_file_warning_hides_its_content(tmp_path, caplog):
    deployment_dir = tmp_path / "archi-smoke"
    deployment_dir.mkdir()
    (deployment_dir / ".env").write_bytes(
        f"OPENAI_API_KEY={FAKE_KEY}\n".encode("utf-8") + b"\xff\n"
    )
    caplog.set_level(logging.WARNING, logger=REDACTION_LOGGER)

    assert deployment_secret_values(deployment_dir) == ()

    warnings = [record.getMessage() for record in caplog.records]
    assert any(".env" in m for m in warnings), warnings
    assert any("UnicodeDecodeError" in m for m in warnings), warnings
    assert not any(FAKE_KEY in m for m in warnings), warnings
