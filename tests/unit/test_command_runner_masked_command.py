"""The logged and timed-out command masks a value across two arguments (issue #912).

``CommandRunner.run_streaming`` logs ``Executing command: ...`` and puts the same
text in the ``subprocess.TimeoutExpired`` that it raises. PR #908 built that text
from the arguments, each one masked, then quoted again with ``shlex.join``. The
new quotes changed the text between two arguments, so a value that spans two
arguments was not found any more, but the mask of the raw command found it.
"""

import logging
import shlex
import subprocess
from types import SimpleNamespace

import pytest

from src.cli.utils import command_runner
from src.cli.utils.command_runner import CommandRunner, _masked_command
from src.cli.utils.redaction import secret_values_to_mask

LOGGER = "src.cli.utils.command_runner"


def _logged_command(caplog):
    lines = [
        record.getMessage()
        for record in caplog.records
        if record.getMessage().startswith("Executing command:")
    ]
    assert len(lines) == 1, lines
    return lines[0]


def _masked(command, redact):
    return _masked_command(command, shlex.split(command), secret_values_to_mask(redact))


@pytest.mark.parametrize(
    "command, redact",
    [
        pytest.param(
            "echo alpha123 bravo456$ other-secret",
            ["alpha123 bravo456$", "other-secret"],
            id="shell-quoting-changes-the-second-argument",
        ),
        pytest.param(
            "echo alpha123 bravo456",
            ["alpha123 bravo456", "bravo456"],
            id="a-shorter-value-inside-the-longer-one",
        ),
    ],
)
def test_the_logged_command_masks_a_value_across_two_arguments(caplog, command, redact):
    caplog.set_level(logging.DEBUG, logger=LOGGER)

    CommandRunner.run_streaming(command, redact=redact)

    line = _logged_command(caplog)
    assert "alpha123" not in line, line
    assert "bravo456" not in line, line


def test_the_time_limit_error_masks_a_value_across_two_arguments():
    with pytest.raises(subprocess.TimeoutExpired) as error:
        CommandRunner.run_streaming(
            "sh -c 'sleep 5' alpha123 bravo456$ other-secret",
            redact=["alpha123 bravo456$", "other-secret"],
            timeout=0.3,
        )

    text = str(error.value)
    assert "alpha123" not in text, text
    assert "bravo456" not in text, text


def test_each_part_of_a_value_across_arguments_becomes_a_marker():
    # The value starts and ends inside an argument: only its characters are
    # masked, one marker in each argument, then the command is quoted again.
    command = "echo pre-alpha123 bravo456-post other-secret"

    text = _masked(command, ["alpha123 bravo456", "other-secret"])

    assert text == "echo 'pre-[REDACTED]' '[REDACTED]-post' '[REDACTED]'"


@pytest.mark.parametrize("separator", ["  ", "\t"])
def test_a_value_whose_space_is_not_one_space_is_masked(separator):
    # shlex splits at each run of space, tab, CR and LF; the arguments are
    # joined with one space, so the value is looked for in that form too.
    value = f"alpha123{separator}bravo456"
    command = f"echo {value} other-secret"

    text = _masked(command, [value, "other-secret"])

    assert "alpha123" not in text, text
    assert "bravo456" not in text, text


def test_a_value_with_a_tab_inside_one_argument_is_masked():
    # Inside quotes the tab stays in the argument, so the value is looked for
    # as it is too, not only with its tab as one space.
    command = "echo 'alpha123\tbravo456-tail' other-secret"

    text = _masked(command, ["alpha123\tbravo456", "bravo456-tail", "other-secret"])

    assert "alpha123" not in text, text
    assert "bravo456" not in text, text


def test_each_occurrence_of_a_value_is_masked():
    command = "echo alpha123 bravo456 alpha123 bravo456$"

    text = _masked(command, ["alpha123 bravo456"])

    assert "alpha123" not in text, text
    assert "bravo456" not in text, text


def test_a_quoted_value_and_a_value_across_arguments_are_both_masked():
    # A fall-back to the mask of the raw command would show the first value:
    # the raw command holds it only as shlex.quote wrote it ('"'"').
    quoted = "ab'cd-0123456789"
    path = shlex.quote(f"/srv/{quoted}/x")
    command = f"echo {path} word-one word$two"

    text = _masked(command, [quoted, "word-one word$two"])

    assert text == "echo '/srv/[REDACTED]/x' '[REDACTED]' '[REDACTED]'"


@pytest.mark.parametrize("quote", ["'", '"'])
def test_a_value_with_a_quote_fails_closed(quote):
    # shlex drops the quotes, so the argument holds xabc-0123456789y and the
    # value is not in the arguments: only the raw text holds it.
    value = f"x{quote}abc-0123456789{quote}y"
    command = f"echo {value} other-secret"

    text = _masked(command, [value, "other-secret"])

    assert "0123456789" not in text, text
    assert text == "[REDACTED]"


@pytest.mark.parametrize("separator", ["\n", "\r"])
def test_a_value_whose_space_is_a_line_break_is_masked(separator):
    # shlex also splits at CR and LF. Each line has 7 characters, so it is not
    # a value of its own (secret_values_to_mask): only the whole value masks it.
    value = f"abcdefg{separator}hijklmn"
    command = f"echo {value} other-secret"

    text = _masked(command, [value, "other-secret"])

    assert "abcdefg" not in text, text
    assert "hijklmn" not in text, text


@pytest.mark.parametrize(
    "command, redact",
    [
        pytest.param(
            "true 'abcdefg'\nhijklmn other-secret",
            ["abcdefg\nhijklmn", "other-secret"],
            id="quoted-first-part-line-break",
        ),
        pytest.param(
            "true 'abcdefg'\nhijklmn",
            ["abcdefg\nhijklmn"],
            id="quoted-first-part-no-other-value",
        ),
        pytest.param(
            'true abcdefg\t"hijklmn" other-secret',
            ["abcdefg\thijklmn", "other-secret"],
            id="quoted-second-part-tab",
        ),
        pytest.param(
            "true abc'defg'  hijklmn other-secret",
            ["abcdefg  hijklmn", "other-secret"],
            id="quote-inside-a-part-two-spaces",
        ),
    ],
)
def test_a_value_with_a_quoted_part_across_arguments_is_masked(command, redact):
    # A quote of the command, not of the value, stands between the parts, so
    # the raw command does not hold the value. Once shlex removes the quotes
    # it does, and the arguments hold the parts. Each part has 7 characters,
    # so it is not a value of its own (Codex adversarial review of PR #914).
    text = _masked(command, redact)

    assert "abcdefg" not in text, text
    assert "hijklmn" not in text, text


@pytest.mark.parametrize(
    "command, redact",
    [
        pytest.param(
            "true 'abcdefg\nhijklmn'\nopqrstu",
            ["abcdefg\nhijklmn\nopqrstu"],
            id="one-line-break-quoted-one-not",
        ),
        pytest.param(
            "true abcdefg\t''\thijklmn",
            ["abcdefg\t\thijklmn"],
            id="an-empty-argument-between-the-parts",
        ),
        pytest.param(
            "true abcdefg\t''\thijklmn abcdefg hijklmn",
            ["abcdefg\t\thijklmn"],
            id="an-empty-argument-and-a-second-occurrence",
        ),
    ],
)
def test_a_value_with_quoted_and_unquoted_whitespace_is_masked(command, redact):
    # A run of whitespace of the value can stay in an argument (in quotes),
    # become the joining space, or both, and an empty argument adds one more
    # joining space. So each run matches any run of whitespace (Codex
    # adversarial review of PR #914, round 2).
    text = _masked(command, redact)

    for part in ("abcdefg", "hijklmn", "opqrstu"):
        assert part not in text, text


def test_the_time_limit_error_masks_a_value_with_quoted_and_unquoted_whitespace():
    with pytest.raises(subprocess.TimeoutExpired) as error:
        CommandRunner.run_streaming(
            "sh -c 'sleep 5' 'abcdefg\nhijklmn'\nopqrstu",
            redact=["abcdefg\nhijklmn\nopqrstu"],
            timeout=0.3,
        )

    text = str(error.value)
    for part in ("abcdefg", "hijklmn", "opqrstu"):
        assert part not in text, text


def test_the_logged_command_masks_a_value_with_a_quoted_part(caplog):
    caplog.set_level(logging.DEBUG, logger=LOGGER)

    CommandRunner.run_streaming(
        "true 'abcdefg'\nhijklmn other-secret",
        redact=["abcdefg\nhijklmn", "other-secret"],
    )

    line = _logged_command(caplog)
    assert "abcdefg" not in line, line
    assert "hijklmn" not in line, line


def test_overlapping_occurrences_of_a_value_are_all_masked():
    # abababab occurs at 3 places in ababababab, each one over the last.
    command = "echo ababababab other-secret"

    text = _masked(command, ["abababab", "other-secret"])

    assert text == "echo '[REDACTED]' '[REDACTED]'"


def test_a_value_that_shell_syntax_changes_fails_closed():
    # shlex drops the backslash, so the argument holds abcd-0123456789 and
    # the value is not in the arguments: only the raw text holds it.
    command = r"echo ab\cd-0123456789 other-secret"

    text = _masked(command, [r"ab\cd-0123456789", "other-secret"])

    assert "0123456789" not in text, text
    assert text == "[REDACTED]"


def test_with_no_value_in_the_arguments_the_raw_command_is_masked():
    # As before #905: the raw text, masked, also for a value that only the
    # raw text holds.
    command = r"echo ab\cd-0123456789 --flag"

    assert _masked(command, [r"ab\cd-0123456789"]) == "echo [REDACTED] --flag"


def test_off_posix_the_raw_command_is_masked(monkeypatch):
    # shlex.join quotes for a POSIX shell, so off POSIX the logged command is
    # the raw text, masked. Only the module's own os is replaced.
    monkeypatch.setattr(command_runner, "os", SimpleNamespace(name="nt"))
    command = "echo alpha123 bravo456 other-secret"

    text = _masked(command, ["alpha123 bravo456", "other-secret"])

    assert text == "echo [REDACTED] [REDACTED]"


@pytest.mark.parametrize(
    "command, redact",
    [
        pytest.param(
            'docker compose -f /srv/x/compose.yaml   -p "archi alpha" up -d',
            ["unrelated-secret"],
            id="not-in-shlex-join-form",
        ),
        pytest.param(
            "echo alpha123 bravo456",
            ["alpha123  bravo456"],
            id="only-the-one-space-form-of-a-value-not-in-the-command",
        ),
    ],
)
def test_a_command_with_no_value_is_logged_as_written(command, redact):
    assert _masked(command, redact) == command
