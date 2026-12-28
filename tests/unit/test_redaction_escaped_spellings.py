"""Tests for the escaped spellings of a secret value in the CLI mask (issue #913).

Many tools print a string in a quoted form that writes each backslash as two and
puts a backslash before a quote: JSON and Go ``%q`` (Docker prints its errors
so), Python ``repr()`` and bash ``printf %q``. The mask looked for the literal
value only, so a WARNING or a DEBUG line showed a value with a backslash or a
quote in a form that a reader can turn back into the value.

The same tools write an ASCII control character of a value as an escape (Docker
prints a tab as a backslash and a ``t``), so the mask also looks for the full
Go ``%q``, JSON and ``repr()`` form of a value that holds one (issue #918).
"""

import json
import logging
import os
import shlex
from pathlib import Path

import pytest

from src.cli.managers import deployment_manager as dm_module
from src.cli.managers.deployment_manager import DeploymentManager
from src.cli.utils.command_runner import CommandRunner
from src.cli.utils.redaction import (
    REDACTED,
    deployment_secret_values,
    escaped_spellings,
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
    lines = " ".join(json.dumps(line) for line in value.splitlines())

    assert mask_secret_values(lines, [value]) == f'"{REDACTED}" "{REDACTED}"'
    # The newline is a control character, so the JSON form of the full value
    # is a spelling too, and its escape between the lines is masked with it
    # (issue #918).
    assert mask_secret_values(json.dumps(value), [value]) == f'"{REDACTED}"'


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


# Issue #918: a value that holds an ASCII control character. Docker 29.9.2
# printed these first lines of stderr on the host on 2026-12-28, for
#   DOCKER_HOST="tcp://user:<value>@[bad" docker ps
CONTROL_TELL = "12345678"
DOCKER_CONTROL_LINES = [
    pytest.param(
        'ca\tna"ry-12345678',
        r"""Failed to initialize: unable to resolve docker endpoint: parse "tcp://user:ca\tna\"ry-12345678@[bad": net/url: invalid control character in URL""",
        id="tab-and-double-quote",
    ),
    pytest.param(
        "ca\tnary-12345678",
        r"""Failed to initialize: unable to resolve docker endpoint: parse "tcp://user:ca\tnary-12345678@[bad": net/url: invalid control character in URL""",
        id="tab",
    ),
    pytest.param(
        "ca\anary-12345678",
        r"""Failed to initialize: unable to resolve docker endpoint: parse "tcp://user:ca\anary-12345678@[bad": net/url: invalid control character in URL""",
        id="bell",
    ),
    # A control character at the end and at the start of the value.
    pytest.param(
        "canary-12345678\a",
        r"""Failed to initialize: unable to resolve docker endpoint: parse "tcp://user:canary-12345678\a@[bad": net/url: invalid control character in URL""",
        id="bell-last",
    ),
    pytest.param(
        "\x1bcanary-12345678",
        r"""Failed to initialize: unable to resolve docker endpoint: parse "tcp://user:\x1bcanary-12345678@[bad": net/url: invalid control character in URL""",
        id="escape-first",
    ),
    # Each of the 32 codes 0x01-0x1f and 0x7f in one value.
    pytest.param(
        "ca" + "".join(chr(c) for c in (*range(1, 0x20), 0x7F)) + "na\"r\\y'-12345678",
        r"""Failed to initialize: unable to resolve docker endpoint: parse "tcp://user:ca\x01\x02\x03\x04\x05\x06\a\b\t\n\v\f\r\x0e\x0f\x10\x11\x12\x13\x14\x15\x16\x17\x18\x19\x1a\x1b\x1c\x1d\x1e\x1f\x7fna\"r\\y'-12345678@[bad": net/url: invalid control character in URL""",
        id="every-code",
    ),
]
MASKED_DOCKER_CONTROL_LINE = (
    "Failed to initialize: unable to resolve docker endpoint: "
    f'parse "tcp://user:{REDACTED}@[bad": net/url: invalid control character in URL'
)


@pytest.mark.parametrize(("value", "line"), DOCKER_CONTROL_LINES)
def test_a_docker_error_masks_a_value_with_a_control_character(value, line):
    masked = mask_secret_values(line, [value])

    assert masked == MASKED_DOCKER_CONTROL_LINE
    assert CONTROL_TELL not in masked


# Go %q (strconv.Quote) writes these 7 control characters with a letter and
# each other one as \x and two lowercase hex digits. Docker 29.9.2 printed
# each of the 32 codes 0x01-0x1f and 0x7f so on the host on 2026-12-28 (an
# environment variable cannot hold 0x00).
GO_NAMED_ESCAPES = {
    "\a": r"\a",
    "\b": r"\b",
    "\f": r"\f",
    "\n": r"\n",
    "\r": r"\r",
    "\t": r"\t",
    "\v": r"\v",
}
CONTROL_CHARACTERS = [chr(code) for code in (*range(0x20), 0x7F)]


def _go_quoted(value):
    return "".join(
        (
            GO_NAMED_ESCAPES.get(c, f"\\x{ord(c):02x}")
            if c in CONTROL_CHARACTERS
            else {"\\": "\\\\", '"': '\\"'}.get(c, c)
        )
        for c in value
    )


@pytest.mark.parametrize(
    "control", CONTROL_CHARACTERS, ids=[f"0x{ord(c):02x}" for c in CONTROL_CHARACTERS]
)
@pytest.mark.parametrize("form", ["go-q", "json", "repr"])
def test_each_form_of_each_control_character_is_masked(control, form):
    # A backslash, a double quote and an apostrophe too, so each form also
    # doubles the backslash and escapes the quote as its tool does.
    value = f"ca{control}na\"r\\y'-12345678"
    spelling = {
        "go-q": _go_quoted(value),
        "json": json.dumps(value)[1:-1],
        "repr": repr(value)[1:-1],
    }[form]
    text = f"error: {spelling} is not valid"

    assert mask_secret_values(text, [value]) == f"error: {REDACTED} is not valid"


# Every control code in one value. Go %q and JSON write \b, \f, \n, \r and \t
# the same way, so for a value with only those the two forms are one text, and
# a wrong entry in one table can hide behind the other. Here the two forms differ.
EVERY_CONTROL_VALUE = "ca" + "".join(CONTROL_CHARACTERS) + "na\"r\\y'-12345678"


@pytest.mark.parametrize("form", ["go-q", "json", "repr"])
def test_a_value_with_every_control_character_is_masked_whole_in_each_form(form):
    spelling = {
        "go-q": _go_quoted(EVERY_CONTROL_VALUE),
        "json": json.dumps(EVERY_CONTROL_VALUE)[1:-1],
        "repr": repr(EVERY_CONTROL_VALUE)[1:-1],
    }[form]

    assert mask_secret_values(spelling, [EVERY_CONTROL_VALUE]) == REDACTED


@pytest.mark.parametrize(
    "control", ["\t", "\n", "\a", "\x7f"], ids=["tab", "newline", "bell", "delete"]
)
@pytest.mark.parametrize("form", ["json", "repr"])
def test_the_json_and_repr_forms_of_a_plain_value_with_a_control_character(
    control, form
):
    # No backslash and no quote: before issue #918 such a value had no other
    # spelling, so the escape of the control character showed it.
    value = f"ca{control}nary-12345678"
    spelling = json.dumps(value)[1:-1] if form == "json" else repr(value)[1:-1]
    text = f"x {spelling} y"

    assert mask_secret_values(text, [value]) == f"x {REDACTED} y"


def test_a_repr_inside_a_larger_repr_is_masked_with_its_apostrophe_escaped():
    # repr() escapes an apostrophe only when it puts the text in apostrophes.
    # For this value alone it uses double quotes, but inside a text that also
    # holds a double quote it escapes the apostrophe: it\'s\x07-12345678.
    value = "it's\a-12345678"
    alone = repr(value)
    inside = repr(f'say "{value}"')

    assert mask_secret_values(alone, [value]) == f'"{REDACTED}"'
    assert mask_secret_values(inside, [value]) == f"'say \"{REDACTED}\"'"


def test_the_spellings_of_a_value_with_a_control_character_keep_their_order():
    # The 5 spellings of issue #913 come first (the value first), then the
    # Go %q, JSON and repr() forms and the repr() form with each apostrophe
    # escaped, with no duplicate.
    value = "pa\\ss\"\a0123'x-5678"

    assert escaped_spellings(value) == (
        "pa\\ss\"\a0123'x-5678",
        "pa\\\\ss\"\a0123'x-5678",
        "pa\\\\ss\\\"\a0123'x-5678",
        "pa\\\\ss\"\a0123\\'x-5678",
        "pa\\\\ss\\\"\a0123\\'x-5678",
        r"""pa\\ss\"\a0123'x-5678""",
        r"""pa\\ss\"\u00070123'x-5678""",
        r"""pa\\ss"\x070123'x-5678""",
        r"""pa\\ss"\x070123\'x-5678""",
    )


def test_a_character_that_is_not_ascii_stays_as_it_is_in_each_form():
    # json.dumps writes \u00e9 for it, but each table changes only the ASCII
    # control characters, the backslash and the double quote (design D1).
    assert escaped_spellings('caf\u00e9\tna"ry-12345678') == (
        'caf\u00e9\tna"ry-12345678',
        'caf\u00e9\tna\\"ry-12345678',
        'caf\u00e9\\tna\\"ry-12345678',
        'caf\u00e9\\tna"ry-12345678',
    )


@pytest.mark.parametrize(
    ("value", "spellings"),
    [
        pytest.param(
            "pa\\ss\"0123456789'x",
            (
                "pa\\ss\"0123456789'x",
                "pa\\\\ss\"0123456789'x",
                "pa\\\\ss\\\"0123456789'x",
                "pa\\\\ss\"0123456789\\'x",
                "pa\\\\ss\\\"0123456789\\'x",
            ),
            id="backslash-and-quotes",
        ),
        pytest.param("plainvalue123", ("plainvalue123",), id="plain"),
        pytest.param(
            "it's-0123456789",
            ("it's-0123456789", "it\\'s-0123456789"),
            id="apostrophe",
        ),
        pytest.param("caf\u00e9-0123456789", ("caf\u00e9-0123456789",), id="not-ascii"),
    ],
)
def test_a_value_with_no_control_character_keeps_its_spellings(value, spellings):
    # The tuples of issue #913 on origin/dev 2a67c329, pinned as literals.
    assert escaped_spellings(value) == spellings


def test_a_dotenv_value_with_an_escaped_tab_is_masked_in_the_docker_error(tmp_path):
    # python-dotenv reads \t in a double-quoted value as a tab, so the value
    # that the mask gets holds a real tab, and Docker prints it as \t.
    (tmp_path / ".env").write_bytes(b'PW="ca\\tna\\"ry-12345678"\n')
    line = DOCKER_CONTROL_LINES[0].values[1]

    masked = mask_secret_values(line, deployment_secret_values(tmp_path))

    assert masked == MASKED_DOCKER_CONTROL_LINE


def test_a_failed_lookup_masks_a_value_with_a_tab_in_each_log_record(
    tmp_path, monkeypatch, caplog
):
    # The first measured line of issue #918, through the real runner and a
    # stub `docker` on PATH (the loop image has no Docker).
    secret, error = DOCKER_CONTROL_LINES[0].values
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
    warnings = [r.getMessage() for r in caplog.records if r.levelno == logging.WARNING]
    assert warnings == [
        f"Could not list the containers of {directory} (exit code 1): "
        f"{MASKED_DOCKER_CONTROL_LINE}"
    ]
    runner_debug = [
        r.getMessage()
        for r in caplog.records
        if r.levelno == logging.DEBUG and r.name == "src.cli.utils.command_runner"
    ]
    assert MASKED_DOCKER_CONTROL_LINE in runner_debug, runner_debug
    assert not any(CONTROL_TELL in r.getMessage() for r in caplog.records)


@pytest.mark.parametrize(
    ("env", "error"),
    [
        pytest.param(
            b'B/C="canary\t123456\nC=ok\n',
            'unexpected character "/" in variable name "B/C=\\"canary\\t123456"',
            id="tab-double-quote",
        ),
        pytest.param(
            b"B/C='canary\t123456'\nC=ok\n",
            'unexpected character "/" in variable name "B/C=\'canary\\t123456\'"',
            id="tab-apostrophes",
        ),
    ],
)
def test_a_line_with_a_refused_key_and_a_tab_is_masked_in_the_compose_error(
    tmp_path, env, error
):
    # A real tab in the value of a line with a key that compose refuses.
    # Compose prints the line in Go %q form, so the tab shows as \t. Docker
    # Compose 5.6.1 printed these errors on the host on 2026-12-28 (`docker
    # compose config`).
    (tmp_path / ".env").write_bytes(env)

    masked = mask_secret_values(error, deployment_secret_values(tmp_path))

    assert masked == error.replace("canary\\t123456", REDACTED)
    assert "canary" not in masked


CLI_REFERENCE = (
    Path(__file__).resolve().parents[2] / "docs" / "docs" / "cli_reference.md"
)


def test_the_docs_show_a_control_character_at_an_end_of_a_value():
    # secret_values_to_mask strips each value first, and str.strip also removes
    # a tab, a newline, a carriage return and the codes 0x1c-0x1f, at both
    # ends. So the escape of such a character at an end of a value is in no
    # form of it and can show next to the marker, and the 8-character rule
    # counts the rest only (Codex review of PR #921). The docs sentence must
    # give each documented input with its real output.
    lead = mask_secret_values(json.dumps("\t12345678"), ["\t12345678"])
    trail = mask_secret_values(json.dumps("12345678\r"), ["12345678\r"])

    assert lead == '"\\t[REDACTED]"'
    assert trail == '"[REDACTED]\\r"'
    for short in ("\t1234567", "1234567\t"):
        assert mask_secret_values(json.dumps(short), [short]) == json.dumps(short)
    assert (
        f"for the value `<tab>12345678`, a JSON text shows `{lead}`, for "
        f"`12345678<CR>` it shows `{trail}`, and the values `<tab>1234567` and "
        "`1234567<tab>` are not masked"
    ) in CLI_REFERENCE.read_text(encoding="utf-8")
