"""Tests for the escaped spellings of a secret value in the CLI mask (issue #913).

Many tools print a string in a quoted form that writes each backslash as two and
puts a backslash before a quote: JSON and Go ``%q`` (Docker prints its errors
so), Python ``repr()`` and bash ``printf %q``. The mask looked for the literal
value only, so a WARNING or a DEBUG line showed a value with a backslash or a
quote in a form that a reader can turn back into the value.
"""

import json
import logging
import os
import shlex

import pytest

from src.cli.managers import deployment_manager as dm_module
from src.cli.managers.deployment_manager import DeploymentManager
from src.cli.utils.command_runner import CommandRunner
from src.cli.utils.redaction import (
    REDACTED,
    deployment_secret_values,
    mask_secret_values,
)

# pa\ss"0123456789'x: a backslash, a double quote and an apostrophe.
VALUE = "pa\\ss\"0123456789'x"
TELL = "0123456789"

# Measured on the host on 2026-12-27. Docker 29.9.2 (Go %q):
#   DOCKER_HOST='tcp://user:pa\ss"0123456789'"'"'x@[bad' docker ps
GO_Q = r"""pa\\ss\"0123456789'x"""
# bash 5 with printf '%q' of the value.
BASH_Q = r"""pa\\ss\"0123456789\'x"""

SPELLINGS = [
    pytest.param(VALUE, id="literal"),
    pytest.param(json.dumps(VALUE)[1:-1], id="json"),
    pytest.param(repr(VALUE)[1:-1], id="repr"),
    pytest.param(GO_Q, id="go-q"),
    pytest.param(VALUE.replace("\\", "\\\\"), id="backslash-doubled"),
    pytest.param(BASH_Q, id="bash-printf-q"),
]


@pytest.mark.parametrize("spelling", SPELLINGS)
def test_each_spelling_of_the_value_is_masked(spelling):
    text = f"parse \"tcp://user:{spelling}@[bad\": missing ']' in host"

    masked = mask_secret_values(text, [VALUE])

    assert masked == f"parse \"tcp://user:{REDACTED}@[bad\": missing ']' in host"
    assert TELL not in masked


def test_the_spellings_of_the_issue_are_distinct():
    # The five spellings of the issue's Plan step 1 give four distinct texts
    # (Go %q is the JSON form for printable ASCII), and bash printf %q gives
    # a fifth.
    texts = {s.values[0] for s in SPELLINGS}

    assert len(texts) == 5
    assert GO_Q == json.dumps(VALUE)[1:-1]


@pytest.mark.parametrize(
    ("value", "spelling"),
    [
        pytest.param('ab"cd-0123456789', 'ab\\"cd-0123456789', id="json-double-quote"),
        pytest.param("ab'cd-0123456789", "ab\\'cd-0123456789", id="bash-apostrophe"),
        pytest.param("ab\"c'd-0123456789", "ab\"c\\'d-0123456789", id="repr-both"),
    ],
)
def test_a_value_with_a_quote_and_no_backslash_is_masked_escaped(value, spelling):
    text = f"error: {spelling} is not valid"

    assert mask_secret_values(text, [value]) == f"error: {REDACTED} is not valid"


# Values that repeat one escaped character: each spelling escapes each one,
# not only the first one or one for each run.
TWO_DOUBLE_QUOTES = 'ab"cd"ef-0123456789'
TWO_APOSTROPHES = "a\"b'c'd-0123456789"
TWO_BACKSLASHES = "ab\\\\cd-0123456789"


@pytest.mark.parametrize(
    ("value", "spelling"),
    [
        pytest.param(
            TWO_DOUBLE_QUOTES,
            json.dumps(TWO_DOUBLE_QUOTES)[1:-1],
            id="json-two-double-quotes",
        ),
        pytest.param(
            TWO_APOSTROPHES, repr(TWO_APOSTROPHES)[1:-1], id="repr-two-apostrophes"
        ),
        # bash 5 with printf '%q' of the value, measured on the host.
        pytest.param(
            TWO_APOSTROPHES, r"""a\"b\'c\'d-0123456789""", id="bash-two-apostrophes"
        ),
        pytest.param(
            TWO_BACKSLASHES,
            json.dumps(TWO_BACKSLASHES)[1:-1],
            id="json-two-backslashes",
        ),
    ],
)
def test_each_repeated_escaped_character_is_escaped(value, spelling):
    text = f"error: {spelling} is not valid"

    assert mask_secret_values(text, [value]) == f"error: {REDACTED} is not valid"


def test_a_short_value_is_not_masked_in_any_spelling():
    # 7 characters: the doubled spelling ab\\cd12 has 8, but the floor of 8
    # characters is on the value.
    value = "ab\\cd12"
    text = f"a={value} b={value.replace(chr(92), chr(92) * 2)} c={json.dumps(value)}"

    assert mask_secret_values(text, [value]) == text


def test_a_value_with_no_backslash_and_no_quote_masks_only_its_literal_text():
    value = "plain-0123456789"
    text = f'x \\"{value}\\" y {json.dumps(value)} z'

    assert mask_secret_values(text, [value]) == f'x \\"{REDACTED}\\" y "{REDACTED}" z'


def test_each_line_of_a_multi_line_value_is_masked_in_its_escaped_spelling():
    value = 'line-one\\0123456789\nline-two"abcdefghij'
    text = json.dumps(value)

    assert mask_secret_values(text, [value]) == f'"{REDACTED}\\n{REDACTED}"'


def test_an_escaped_spelling_that_overlaps_another_value_is_one_marker():
    value = "ab\\cd-0123456789"
    other = "0123456789-tail"
    text = "x ab\\\\cd-0123456789-tail y"

    assert mask_secret_values(text, [value, other]) == f"x {REDACTED} y"


def test_each_occurrence_of_each_spelling_is_masked_next_to_the_literal_value():
    # The lookup WARNING can hold the directory with the literal value and the
    # engine error with its Go %q spelling, so each spelling is searched in
    # each text, also when the literal value is in it, and at each position.
    text = f"dir=/x/{VALUE} err={GO_Q} again={GO_Q}"

    assert mask_secret_values(text, [VALUE]) == (
        f"dir=/x/{REDACTED} err={REDACTED} again={REDACTED}"
    )


def test_an_escaped_spelling_that_overlaps_itself_is_masked_whole():
    # x\x\x\x\ doubled is x\\x\\x\\x\\; the text holds it twice, the second
    # copy three characters after the first, so only a search at each
    # position finds the second copy.
    value = "x\\x\\x\\x\\"
    text = "q=" + value.replace("\\", "\\\\") + "x\\\\"

    assert mask_secret_values(text, [value]) == f"q={REDACTED}"


@pytest.mark.parametrize(
    ("env", "error"),
    [
        pytest.param(
            b"B/C='canary123456\"\nC=ok\n",
            'unexpected character "/" in variable name "B/C=\'canary123456\\""',
            id="896-row-8",
        ),
        pytest.param(
            b'B/C="canary\\123456\nC=ok\n',
            'unexpected character "/" in variable name "B/C=\\"canary\\\\123456"',
            id="896-row-9",
        ),
    ],
)
def test_a_line_with_a_refused_key_is_masked_in_the_compose_error(tmp_path, env, error):
    # Rows 8 and 9 of issue #896: compose prints a line with a key that it
    # refuses in Go %q form. Docker Compose 5.6.1 printed these errors on the
    # host on 2026-12-27 (`docker compose config`).
    (tmp_path / ".env").write_bytes(env)

    masked = mask_secret_values(error, deployment_secret_values(tmp_path))

    assert REDACTED in masked
    assert "canary" not in masked


def test_a_failed_lookup_masks_a_go_quoted_value_in_each_log_record(
    tmp_path, monkeypatch, caplog
):
    # Row 3 of the issue: the real runner, a `docker` that prints the parse
    # error of Docker 29.9.2 (Go %q) to stderr and exits 1. The WARNING of
    # the lookup and the DEBUG stderr line of the runner showed
    # pa\\ss-0123456789. The loop image has no Docker, so the stub is
    # required.
    secret = "pa\\ss-0123456789"
    error = (
        "Failed to initialize: unable to resolve docker endpoint: "
        "parse \"tcp://user:pa\\\\ss-0123456789@[bad\": missing ']' in host"
    )
    stderr_file = tmp_path / "stderr.txt"
    stderr_file.write_text(f"{error}\n")
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    docker = bin_dir / "docker"
    docker.write_text(f"#!/bin/sh\ncat {shlex.quote(str(stderr_file))} >&2\nexit 1\n")
    docker.chmod(0o755)
    monkeypatch.setenv("PATH", f"{bin_dir}{os.pathsep}{os.environ['PATH']}")
    directory = tmp_path.resolve() / "archi" / "archi-alpha"
    directory.mkdir(parents=True)
    caplog.set_level(logging.DEBUG, logger=dm_module.__name__)
    caplog.set_level(logging.DEBUG, logger="src.cli.utils.command_runner")

    found = DeploymentManager(secret_values=[secret]).foreign_project_containers(
        directory
    )

    assert found == []
    masked_error = error.replace("pa\\\\ss-0123456789", REDACTED)
    warnings = [r.getMessage() for r in caplog.records if r.levelno == logging.WARNING]
    assert warnings == [
        f"Could not list the containers of {directory} (exit code 1): {masked_error}"
    ]
    runner_debug = [
        r.getMessage()
        for r in caplog.records
        if r.levelno == logging.DEBUG and r.name == "src.cli.utils.command_runner"
    ]
    assert masked_error in runner_debug, runner_debug
    assert not any(TELL in r.getMessage() for r in caplog.records)


def test_a_value_across_two_arguments_stays_masked_next_to_an_escaped_spelling(
    caplog,
):
    # Codex review of PR #916 (P1): an escaped spelling in one argument makes
    # `_masked_command` take its `shlex.join` path. Before the fix of #912 (PR
    # #914) that path showed a value that spans two arguments, with one space
    # in place of two: `echo abc def12345 '[REDACTED]'`.
    caplog.set_level(logging.DEBUG, logger="src.cli.utils.command_runner")

    CommandRunner.run_streaming(
        "echo abc  def12345 'ab\\\\cd-0123456789'",
        redact=["ab\\cd-0123456789", "abc  def12345"],
    )

    commands = [
        r.getMessage()
        for r in caplog.records
        if r.getMessage().startswith("Executing command:")
    ]
    assert commands == [
        f"Executing command: echo '{REDACTED}' '{REDACTED}' '{REDACTED}'"
    ]
