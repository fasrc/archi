"""The logged and timed-out command masks a value across two arguments (issue #912).

``CommandRunner.run_streaming`` logs ``Executing command: ...`` and puts the same
text in the ``subprocess.TimeoutExpired`` that it raises. PR #908 built that text
from the arguments, each one masked, then quoted again with ``shlex.join``. The
new quotes changed the text between two arguments, so a value that spans two
arguments was not found any more, but the mask of the raw command found it.
The arguments are also searched for each escaped spelling of a value (issue
#917).
"""

import json
import logging
import re
import shlex
import subprocess
from types import SimpleNamespace

import pytest

from src.cli.utils import command_runner
from src.cli.utils.command_runner import (
    CommandRunner,
    _masked_command,
    _overlaps_a_marker,
)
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


def test_an_argument_with_the_doubled_spelling_of_a_value_is_masked():
    # JSON, Go %q and repr() write each backslash as two. In double quotes the
    # shell reads four backslashes as two, so the argument holds that
    # spelling, and neither the raw command nor the argument holds the value
    # (issue #917).
    command = 'echo "pa\\\\\\\\ss-0123456789"'

    assert _masked(command, ["pa\\ss-0123456789"]) == "echo '[REDACTED]'"


def test_an_argument_with_the_repr_spelling_of_a_value_is_masked():
    # repr() puts a backslash before the apostrophe of a value that also holds
    # a double quote. shlex.quote writes that apostrophe as '"'"', so the raw
    # command does not hold the spelling either.
    value = "ab'cd\"ef-0123456789"
    command = f"echo {shlex.quote(repr(value)[1:-1])}"

    assert _masked(command, [value]) == "echo '[REDACTED]'"


@pytest.mark.parametrize(
    "value, spelling",
    [
        pytest.param(
            "pa\\ss\"0123456789'x",
            r"""pa\\ss\"0123456789\'x""",
            id="a-backslash-and-both-quotes",
        ),
        pytest.param(
            "ab'cd\"ef-0123456789", r"""ab\'cd\"ef-0123456789""", id="both-quotes"
        ),
    ],
)
def test_an_argument_with_the_printf_spelling_of_a_value_is_masked(value, spelling):
    # bash 5 printf %q puts a backslash before each quote of both kinds (the
    # spellings are its output on the host). shlex.quote writes the apostrophe
    # as '"'"', so the raw command does not hold the spelling: only the search
    # of that spelling in the arguments masks it (Codex review of PR #919).
    command = f"echo {shlex.quote(spelling)}"

    assert spelling not in command
    assert _masked(command, [value]) == "echo '[REDACTED]'"


@pytest.mark.parametrize(
    "value",
    [
        pytest.param('ab\\cd"ef-0123456789', id="a-backslash-and-a-quote"),
        pytest.param("ab\\cd'ef-0123456789", id="a-backslash-and-an-apostrophe"),
    ],
)
def test_a_json_spelling_next_to_a_value_across_arguments_is_masked(value):
    # The value across two arguments makes the command quoted again with
    # shlex.join. It writes an apostrophe as '"'"', so before issue #917 the
    # mask of that text did not find the JSON spelling of the first value (the
    # second case). With no apostrophe (the first case) the mask found it
    # before too: the case pins that no fail-closed rule fires on it.
    spelling = json.dumps(value)[1:-1]
    command = f"echo {shlex.quote(spelling)} alpha123 bravo456"

    text = _masked(command, [value, "alpha123 bravo456"])

    assert text == "echo '[REDACTED]' '[REDACTED]' '[REDACTED]'"


@pytest.mark.parametrize(
    "command",
    [
        pytest.param("echo 'pa\\\\ss'  word-01234", id="a-quoted-part"),
        pytest.param("echo pa\\\\\\\\ss  word-01234", id="escaped-backslashes"),
    ],
)
def test_the_escaped_spelling_of_a_value_across_two_arguments_is_masked(command):
    # Only the doubled spelling of the value is in the command, so its run of
    # two spaces must also match the one space that joins the arguments.
    text = _masked(command, ["pa\\ss  word-01234"])

    assert text == "echo '[REDACTED]' '[REDACTED]'"


def test_a_value_in_the_command_masks_each_spelling_with_any_whitespace():
    # Once shlex removes the escapes, the command holds the value. So each run
    # of whitespace of each spelling matches any run, also for the escaped
    # spelling that the command holds with a tab in place of two spaces.
    command = "echo ab\\\"cd\\ \\ e-0123 'ab\\\"cd'\te-0123"

    text = _masked(command, ['ab"cd  e-0123'])

    assert text == "echo '[REDACTED]' '[REDACTED]' '[REDACTED]'"


def test_a_command_with_only_the_one_space_form_of_a_spelling_is_logged_as_written():
    # The doubled spelling has one space where the value has two, so the
    # command holds no spelling of the value, as for a value with no escape.
    command = "echo 'pa\\\\ss' word-01234"

    assert _masked(command, ["pa\\ss  word-01234"]) == command


def test_a_value_that_shell_syntax_changes_next_to_its_doubled_spelling_fails_closed():
    # The doubled spelling in the second argument is masked, so the command is
    # quoted again. shlex drops the backslash of the first occurrence, so the
    # fail-closed rule alone hides it.
    command = "echo ab\\cd-0123456789 'ab\\\\cd-0123456789'"

    text = _masked(command, ["ab\\cd-0123456789"])

    assert "0123456789" not in text, text
    assert text == "[REDACTED]"


@pytest.mark.parametrize(
    "command",
    [
        pytest.param(
            'echo "a\\\\b\\\'c-0123456789" other-secret', id="in-double-quotes"
        ),
        pytest.param(
            "echo a\\\\b\\'c-0123456789 \"a\\\\b\\'c-0123456789\" other-secret",
            id="the-second-occurrence-in-double-quotes",
        ),
    ],
)
def test_a_spelling_that_shell_syntax_changes_fails_closed(command):
    # The command holds the printf %q spelling a\\b\'c of the value. In double
    # quotes shlex keeps the backslash before the apostrophe, so the argument
    # a\b\'c is no spelling of the value. Outside quotes it gives the value.
    text = _masked(command, ["a\\b'c-0123456789", "other-secret"])

    assert "0123456789" not in text, text
    assert text == "[REDACTED]"


def test_a_spelling_changed_next_to_an_argument_with_another_spelling_fails_closed():
    # The second argument holds the doubled spelling of the second value, so
    # it is masked and the command is quoted again. shlex gives the escaped
    # spelling of the first value as ab"cd, which is no spelling of it, so the
    # command fails closed. Before the fix the raw mask showed the second value.
    command = 'echo ab\\"\'c\'d-0123456789 "pa\\\\\\\\ss-0123456789"'

    text = _masked(command, ["ab\"'c'd-0123456789", "pa\\ss-0123456789"])

    assert "0123456789" not in text, text
    assert text == "[REDACTED]"


def test_a_spelling_that_shlex_gives_as_the_value_is_masked_in_place():
    # In double quotes shlex reads the doubled spelling as the value, which
    # the argument then holds, so the command does not fail closed.
    command = 'echo "ab\\\\cd-0123456789" alpha123 bravo456'

    text = _masked(command, ["ab\\cd-0123456789", "alpha123 bravo456"])

    assert text == "echo '[REDACTED]' '[REDACTED]' '[REDACTED]'"


def test_a_spelling_that_a_single_quote_ends_fails_closed():
    # In single quotes a backslash is kept, so the quote after it ends the
    # quoted part: shlex gives vb\9348339955, which is no spelling of the value.
    command = "echo 'vb\\'9348339955' vb\\'9348339955 alpha123 bravo456"

    text = _masked(command, ["vb'9348339955", "alpha123 bravo456"])

    assert "9348339955" not in text, text
    assert text == "[REDACTED]"


def test_a_changed_spelling_with_no_masked_argument_is_masked_in_the_raw_text():
    # No argument holds a spelling of the value, so the raw command is masked,
    # as before (issue #912): the fail-closed rules apply only after an
    # argument is masked.
    command = 'echo "a\\\\b\\\'c-0123456789"'

    assert _masked(command, ["a\\b'c-0123456789"]) == 'echo "[REDACTED]"'


@pytest.mark.parametrize(
    "value",
    [
        pytest.param("'pa\\\\ss-0123456789'", id="the-value"),
        pytest.param("'pa\\ss-0123456789'", id="its-doubled-spelling"),
    ],
)
def test_a_spelling_that_shell_quoting_writes_part_of_fails_closed(value):
    # shlex.join writes the argument pa\\ss-0123456789 in single quotes, so the
    # quoted text holds the value, or its doubled spelling, with the quotes of
    # the value. The shorter value masks a part of the argument, so the mask
    # of the masked arguments quoted again does not find the longer one.
    command = 'echo "pa\\\\\\\\ss-0123456789" other-secret'

    text = _masked(command, [value, "pa\\ss-01", "other-secret"])

    assert "23456789" not in text, text
    assert text == "[REDACTED]"


@pytest.mark.parametrize(
    "command, redact",
    [
        pytest.param(
            'echo "pa\\\\\\\\ss-0123456789" other-secret',
            ["'pa\\ss-0123456789' '", "pa\\ss-01", "other-secret"],
            id="before-a-masked-argument",
        ),
        pytest.param(
            'echo other-secret "pa\\\\\\\\ss-0123456789"',
            ["' 'pa\\ss-0123456789'", "pa\\ss-01", "other-secret"],
            id="after-a-masked-argument",
        ),
        pytest.param(
            "echo secret01 'zz\\\\yy-0123456789'",
            ["' 'zz\\yy-0123456789", "secret01", "zz\\yy-01"],
            id="after-a-masked-word",
        ),
        pytest.param(
            "echo ab\\ \\ cd-01234 ab cd-01234 'zz\\\\yy-0123456789'",
            ["ab  cd-01234", "' 'zz\\yy-0123456789", "zz\\yy-01"],
            id="after-a-value-across-arguments-with-other-whitespace",
        ),
        pytest.param(
            "echo 'ab\\\"  cd-01234' tail-0123456789 'ab\"' cd-01234 other-secret",
            ['ab"  cd-01234', "6789 'ab\"' cd-01234 '", "other-secret"],
            id="across-a-value-held-only-in-an-escaped-spelling",
        ),
        pytest.param(
            "echo 'secretAAA\\\\ss-ab1234567890'",
            ["secretAAA", "AA\\ss-ab", "]\\\\ss-ab1234567890"],
            id="after-the-bracket-of-a-marker",
        ),
        pytest.param(
            "echo '1234567890ab\\\\ss-secretAAA'",
            ["secretAAA", "ab\\ss-se", "1234567890ab\\\\ss-["],
            id="before-the-bracket-of-a-marker",
        ),
        pytest.param(
            "echo 'secretAAA\\\\ss-ab1234567890'",
            ["secretAAA", "AA\\ss-ab", "D]\\\\ss-ab1234567890"],
            id="from-inside-a-marker-across-its-bracket",
        ),
        pytest.param(
            "echo '1234567890ab\\\\ss-secretAAA'",
            ["secretAAA", "ab\\ss-se", "1234567890ab\\\\ss-[R"],
            id="across-the-bracket-of-a-marker-into-it",
        ),
    ],
)
def test_a_spelling_across_the_quotes_of_a_masked_argument_fails_closed(
    command, redact
):
    # shlex.join writes a masked argument in single quotes ('[REDACTED]'), also
    # an argument that it writes with no quotes when it is not masked
    # (other-secret, secret01). So only the masked arguments quoted again hold
    # the doubled spelling of the longest value, across those quotes. The
    # shorter value masks a part of the argument, so the mask of the masked
    # arguments quoted again does not find the longest one. The masked
    # arguments also hold the brackets of each [REDACTED] marker, so origin/dev
    # also hides a value across the bracket of a marker (issue #920).
    text = _masked(command, redact)

    assert "23456789" not in text, text
    assert text == "[REDACTED]"


def test_the_logged_command_masks_a_spelling_across_the_quotes_of_a_masked_word(
    caplog,
):
    caplog.set_level(logging.DEBUG, logger=LOGGER)

    CommandRunner.run_streaming(
        "echo secret01 'zz\\\\yy-0123456789'",
        redact=["' 'zz\\yy-0123456789", "secret01", "zz\\yy-01"],
    )

    line = _logged_command(caplog)
    assert "23456789" not in line, line


def test_a_spelling_with_an_apostrophe_and_no_masked_argument_is_logged_as_written():
    # The arguments quoted again hold the doubled spelling of the value, but no
    # argument holds a spelling of it (the arguments hold no apostrophe). So
    # the raw command is masked, as before (issue #912): the fail-closed rules
    # apply only after an argument is masked.
    command = 'echo "pa\\\\\\\\ss-0123456789" other'

    assert _masked(command, ["'pa\\ss-0123456789'"]) == command


def test_the_logged_command_masks_the_doubled_spelling_of_a_value(caplog):
    caplog.set_level(logging.DEBUG, logger=LOGGER)

    CommandRunner.run_streaming(
        'echo "pa\\\\\\\\ss-0123456789"', redact=["pa\\ss-0123456789"]
    )

    line = _logged_command(caplog)
    assert "0123456789" not in line, line


def test_the_time_limit_error_masks_the_doubled_spelling_of_a_value():
    with pytest.raises(subprocess.TimeoutExpired) as error:
        CommandRunner.run_streaming(
            "sh -c 'sleep 5' \"pa\\\\\\\\ss-0123456789\"",
            redact=["pa\\ss-0123456789"],
            timeout=0.3,
        )

    text = str(error.value)
    assert "0123456789" not in text, text


def test_a_value_with_a_bracket_in_one_argument_is_masked_in_place():
    # Only the arguments with each value itself masked can hold a marker
    # bracket. A value with its own bracket in an argument is masked in place.
    text = _masked("docker run -e TOKEN='ab]cd-0123456789' img", ["ab]cd-0123456789"])

    assert text == "docker run -e 'TOKEN=[REDACTED]' img"


@pytest.mark.parametrize(
    "command, redact, expected",
    [
        pytest.param(
            "docker run -e 'TOKEN=ab\\\\cd]ef-0123456789' -e OTHER=other-secret img",
            ["ab\\cd]ef-0123456789", "other-secret"],
            "docker run -e 'TOKEN=[REDACTED]' -e 'OTHER=[REDACTED]' img",
            id="a-closing-bracket",
        ),
        pytest.param(
            "docker run -e 'TOKEN=ab\\\\cd[ef-0123456789' -e OTHER=other-secret img",
            ["ab\\cd[ef-0123456789", "other-secret"],
            "docker run -e 'TOKEN=[REDACTED]' -e 'OTHER=[REDACTED]' img",
            id="an-opening-bracket",
        ),
    ],
)
def test_a_spelling_with_a_bracket_that_no_marker_touches_is_masked_in_place(
    command, redact, expected
):
    # The arguments with only each value itself masked hold the doubled
    # spelling of the first value, with its own bracket, as written: no marker
    # touches it, so masking it in place shows nothing. origin/dev gives the
    # same text (Codex review of PR #919, round 2).
    assert _masked(command, redact) == expected


@pytest.mark.parametrize(
    "text, spelling, overlaps",
    [
        pytest.param("x[a[a[REDACTED]", "[a[", True, id="only-a-later-occurrence"),
        pytest.param("ab]c[REDACTED]", "ab]c", False, id="ends-where-a-marker-starts"),
        pytest.param("[REDACTED]ab]c", "ab]c", False, id="starts-where-a-marker-ends"),
        pytest.param("[REDACTE]ab]c", "]ab]c", False, id="no-marker"),
    ],
)
def test_a_marker_overlap_checks_each_occurrence_and_not_a_touch(
    text, spelling, overlaps
):
    # Each occurrence counts, also one that overlaps an earlier one: in the
    # first case only the second occurrence reaches the marker. A spelling
    # next to a marker shares no character with it, so it is masked in place.
    markers = [found.span() for found in re.finditer(re.escape("[REDACTED]"), text)]

    assert _overlaps_a_marker(text, markers, spelling) is overlaps
