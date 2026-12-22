"""Mask the parts of a .env value that compose quotes after a $ (issue #871).

Docker Compose interpolates `$NAME` and `${NAME}` inside a `.env` value. For a
`.env` file that holds `B=pa$word12345678`, `docker compose config` warns
`The "word12345678" variable is not set.`, and that name is 12 of the 15
characters of the value. python-dotenv interpolates by default, so it returns
`rawtail12345` for `C=raw${UNSET_X}tail12345`, not the literal form. All
values here are fake.
"""

import pytest
import yaml
from click.testing import CliRunner

from src.cli import cli_main
from src.cli.managers.deployment_manager import DeploymentError
from src.cli.utils.command_runner import CommandRunner
from src.cli.utils.redaction import (
    REDACTED,
    deployment_secret_values,
    mask_secret_values,
)
from tests.unit.test_cli_create_dev_smoke import archi_home

ENV_TEXT = "B=pa$word12345678\nC=raw${UNSET_X}tail12345\n"
FORMS = ("word12345678", "raw${UNSET_X}tail12345", "rawtail12345")
COMPOSE_WARNING = (
    'level=warning msg="The \\"word12345678\\" variable is not set. '
    'Defaulting to a blank string."'
)


def _deployment(directory, env_text=ENV_TEXT):
    directory.mkdir(parents=True, exist_ok=True)
    (directory / ".env").write_text(env_text)
    return directory


@pytest.mark.parametrize(
    "text",
    [
        'The "word12345678" variable is not set. Defaulting to a blank string.',
        'Invalid template: "raw${UNSET_X}tail12345"',
        "C=rawtail12345",
    ],
    ids=["compose-warning", "invalid-template", "interpolated"],
)
def test_masked_text_holds_no_form_of_a_dollar_value(tmp_path, text):
    values = deployment_secret_values(_deployment(tmp_path))

    masked = mask_secret_values(text, values)

    for form in FORMS:
        assert form not in masked, masked
    assert REDACTED in masked


def test_each_env_value_is_kept_literal_and_interpolated(tmp_path):
    values = deployment_secret_values(_deployment(tmp_path))

    assert "raw${UNSET_X}tail12345" in values
    assert "rawtail12345" in values


def test_a_braced_name_of_8_or_more_characters_is_kept(tmp_path):
    values = deployment_secret_values(
        _deployment(tmp_path, "G=abc${SECRET_NAME_1}def\n")
    )

    assert "SECRET_NAME_1" in values


def test_a_name_shorter_than_8_characters_is_not_masked(tmp_path):
    text = 'The "UNSET_X" variable is not set. Defaulting to a blank string.'

    values = deployment_secret_values(_deployment(tmp_path))

    assert "UNSET_X" not in values
    assert mask_secret_values(text, values) == text


def test_a_key_with_no_value_gives_no_name(tmp_path):
    values = deployment_secret_values(
        _deployment(tmp_path, "KEY_ONLY\nB=pa$word12345678\n")
    )

    assert "word12345678" in values


def test_a_value_without_a_dollar_is_kept_once(tmp_path):
    values = deployment_secret_values(_deployment(tmp_path, "PLAIN=plainvalue123\n"))

    assert values == ("plainvalue123",)


def test_restart_masks_the_name_that_compose_quotes(archi_home, monkeypatch):
    """archi restart with no --config reads the deployment's own .env file."""
    deployment_dir = _deployment(archi_home / "archi-smoke")
    (deployment_dir / "compose.yaml").write_text(
        yaml.safe_dump({"services": {"chatbot": {}}})
    )
    monkeypatch.setattr(cli_main, "check_docker_available", lambda: True)

    def _run_streaming(command, cwd=None, **kwargs):
        return "", f"{COMPOSE_WARNING}\nError: exit 1\n", 1

    monkeypatch.setattr(CommandRunner, "run_streaming", staticmethod(_run_streaming))

    result = CliRunner().invoke(
        cli_main.restart, ["--name", "smoke", "--service", "chatbot", "--no-build"]
    )

    # restart does not catch the DeploymentError, so the CLI runner keeps it
    # in result.exception, and result.output holds only the progress line.
    error = result.exception
    assert isinstance(error, DeploymentError), repr(error)
    assert "word12345678" not in result.output
    assert "word12345678" not in str(error)
    assert "word12345678" not in error.stderr
    assert f'The \\"{REDACTED}\\" variable is not set' in error.stderr


@pytest.mark.parametrize(
    ("first_line", "text", "forms"),
    [
        (
            "B=pa$word12345678",
            'The "word12345678" variable is not set. Defaulting to a blank string.',
            ("word12345678",),
        ),
        (
            "B=first${bad tail12345",
            'failed to read .env: Invalid template: "first${bad tail12345"',
            ("first${bad tail12345", "tail12345"),
        ),
    ],
    ids=["compose-warning", "invalid-template"],
)
def test_an_overridden_assignment_is_masked_too(tmp_path, first_line, text, forms):
    # Compose reads every assignment, also one that a later line for the same
    # key replaces. For each first line here, Docker Compose 5.6.1 printed the
    # text above (PR #877 review), but python-dotenv returns only the last value.
    values = deployment_secret_values(
        _deployment(tmp_path, f"{first_line}\nB=secondvalue99999\n")
    )

    masked = mask_secret_values(text, values)

    for form in forms:
        assert form not in masked, masked
    assert REDACTED in masked
    assert "secondvalue99999" in values


# Issue #882: Docker Compose also reads a `KEY: value` line of a `.env` file,
# and python-dotenv does not. For each line below, `docker compose config`
# (Docker Compose 5.6.1, 2026-12-21) read the value on the right.
COLON_LINES = [
    ("B: pa$word12345678", "pa$word12345678"),
    ("B: 'quotedvalue123'", "quotedvalue123"),
    ('B: "quotedvalue123"', "quotedvalue123"),
    ("B: value12345678 # comment", "value12345678"),
    ("B: value12345678#nocomment", "value12345678#nocomment"),
    ("B:value12345678", "value12345678"),
    ("B : value12345678", "value12345678"),
    ("export B: value12345678", "value12345678"),
    ("  B: lead12345678", "lead12345678"),
    ("B: abc=def12345678", "abc=def12345678"),
    ('B: "multi\nline12345678"', "multi\nline12345678"),
]


@pytest.mark.parametrize(
    ("line", "value"),
    COLON_LINES,
    ids=[
        "unquoted",
        "single-quoted",
        "double-quoted",
        "inline-comment",
        "hash-without-space",
        "no-space",
        "space-before-colon",
        "export",
        "leading-space",
        "equals-in-value",
        "multi-line",
    ],
)
def test_a_colon_line_gives_the_value_that_compose_reads(tmp_path, line, value):
    values = deployment_secret_values(_deployment(tmp_path, f"{line}\n"))

    assert value in values


def test_a_colon_line_masks_the_name_that_compose_quotes(tmp_path):
    values = deployment_secret_values(_deployment(tmp_path, "B: pa$word12345678\n"))

    masked = mask_secret_values('The "word12345678" variable is not set.', values)

    assert "word12345678" in values
    assert REDACTED in masked
    assert "word12345678" not in masked


def test_a_colon_line_keeps_the_literal_and_interpolated_forms(tmp_path):
    values = deployment_secret_values(
        _deployment(tmp_path, "C: raw${UNSET_X}tail12345\n")
    )

    assert "raw${UNSET_X}tail12345" in values
    assert "rawtail12345" in values


def test_a_colon_line_that_compose_rejects_is_masked_in_its_error(tmp_path):
    # Docker Compose 5.6.1 refused this key and printed the whole line.
    text = (
        "failed to read .env: line 1: unexpected character "
        '"/" in variable name "B/C: slash12345678"'
    )

    values = deployment_secret_values(_deployment(tmp_path, "B/C: slash12345678\n"))

    masked = mask_secret_values(text, values)
    assert "slash12345678" not in masked
    assert REDACTED in masked


@pytest.mark.parametrize(
    ("env_text", "expected"),
    [
        (
            "URL=http://user:pass12345678@host\n",
            ("http://user:pass12345678@host",),
        ),
        ("# NOTE: commentvalue123\n", ()),
        (
            'B="first-line-abc\nlabel: sample12345"\n',
            (
                "first-line-abc\nlabel: sample12345",
                "label: sample12345",
                "first-line-abc",
            ),
        ),
    ],
    ids=[
        "colon-inside-an-equals-line",
        "colon-inside-a-comment",
        "colon-inside-a-multi-line-equals-value",
    ],
)
def test_a_colon_that_starts_no_assignment_adds_no_value(tmp_path, env_text, expected):
    values = deployment_secret_values(_deployment(tmp_path, env_text))

    assert values == expected


def test_a_colon_line_inside_a_multi_line_colon_value_is_masked(tmp_path):
    # Docker Compose 5.6.1 read this value with its second line unchanged and
    # printed it so in `docker compose config` (PR #885 review). Only the first
    # line starts an assignment, so only its colon reads as `=`.
    env_text = 'B: "first-line-abc\nlabel: sample12345\nlast-line-xyz"\n'
    compose_config = (
        "      S: |-\n"
        "        first-line-abc\n"
        "        label: sample12345\n"
        "        last-line-xyz\n"
    )

    values = deployment_secret_values(_deployment(tmp_path, env_text))

    masked = mask_secret_values(compose_config, values)
    assert "first-line-abc\nlabel: sample12345\nlast-line-xyz" in values
    assert "sample12345" not in masked, masked
    assert not [value for value in values if "label=" in value], values


def test_restart_masks_the_name_from_a_colon_line(archi_home, monkeypatch):
    deployment_dir = _deployment(archi_home / "archi-smoke", "B: pa$word12345678\n")
    (deployment_dir / "compose.yaml").write_text(
        yaml.safe_dump({"services": {"chatbot": {}}})
    )
    monkeypatch.setattr(cli_main, "check_docker_available", lambda: True)

    def _run_streaming(command, cwd=None, **kwargs):
        return "", f"{COMPOSE_WARNING}\nError: exit 1\n", 1

    monkeypatch.setattr(CommandRunner, "run_streaming", staticmethod(_run_streaming))

    result = CliRunner().invoke(
        cli_main.restart, ["--name", "smoke", "--service", "chatbot", "--no-build"]
    )

    error = result.exception
    assert isinstance(error, DeploymentError), repr(error)
    assert "word12345678" not in result.output
    assert "word12345678" not in str(error)
    assert "word12345678" not in error.stderr
    assert f'The \\"{REDACTED}\\" variable is not set' in error.stderr


# Issue #886: python-dotenv gives no key and no value for a statement whose
# quoted value has no closing quote, but Docker Compose refuses the file and
# prints the first line of that value. For each line below (followed by the
# line `C=ok`), Docker Compose 5.6.1 (2026-12-22) printed
# `failed to read <dir>/.env: line 3: unterminated quoted value <printed>`.
UNTERMINATED_LINES = [
    ('B="unterm12345678', "unterm12345678", '"unterm12345678'),
    ("B='unterm12345678", "unterm12345678", "'unterm12345678"),
    ('B: "unterm12345678', "unterm12345678", '"unterm12345678'),
    ("B: 'unterm12345678", "unterm12345678", "'unterm12345678"),
    ('B:"unterm12345678', "unterm12345678", '"unterm12345678'),
    ('B = "unterm12345678', "unterm12345678", '"unterm12345678'),
    ('export B="unterm12345678', "unterm12345678", '"unterm12345678'),
    ('  B="lead12345678', "lead12345678", '"lead12345678'),
    ('B="line-one-secret\nline-two-secret', "line-one-secret", '"line-one-secret'),
]


@pytest.mark.parametrize(
    ("line", "value", "printed"),
    UNTERMINATED_LINES,
    ids=[
        "double-quoted",
        "single-quoted",
        "colon-double-quoted",
        "colon-single-quoted",
        "colon-no-space",
        "spaces-around-equals",
        "export",
        "leading-space",
        "multi-line",
    ],
)
def test_an_unterminated_quoted_value_is_masked_in_the_compose_error(
    tmp_path, line, value, printed
):
    text = f"failed to read .env: line 3: unterminated quoted value {printed}"

    values = deployment_secret_values(_deployment(tmp_path, f"{line}\nC=ok\n"))

    masked = mask_secret_values(text, values)
    assert value in values
    assert REDACTED in masked
    assert value not in masked, masked


def test_an_unterminated_value_with_a_key_that_compose_rejects_is_masked(tmp_path):
    # Docker Compose 5.6.1 refused this key and printed the whole line.
    text = (
        "failed to read .env: line 1: unexpected character "
        '"/" in variable name "B/C=\\"slash12345678"'
    )

    values = deployment_secret_values(
        _deployment(tmp_path, 'B/C="slash12345678\nC=ok\n')
    )

    masked = mask_secret_values(text, values)
    assert "slash12345678" not in masked, masked
    assert REDACTED in masked


@pytest.mark.parametrize(
    ("env_text", "expected"),
    [
        ('B="closed12345678"\nC=ok\n', ("closed12345678",)),
        ("B: 'closed12345678'\nC=ok\n", ("closed12345678",)),
        ('B="short\nC=ok\n', ()),
    ],
    ids=["closed-quote", "colon-closed-quote", "shorter-than-8"],
)
def test_a_closed_or_short_quoted_value_gives_the_values_of_today(
    tmp_path, env_text, expected
):
    values = deployment_secret_values(_deployment(tmp_path, env_text))

    assert values == expected


def test_restart_masks_an_unterminated_quoted_value(archi_home, monkeypatch):
    deployment_dir = _deployment(
        archi_home / "archi-smoke", 'A=first12345678\nB="unterm12345678\nC=ok\n'
    )
    (deployment_dir / "compose.yaml").write_text(
        yaml.safe_dump({"services": {"chatbot": {}}})
    )
    monkeypatch.setattr(cli_main, "check_docker_available", lambda: True)
    compose_error = (
        f"failed to read {deployment_dir}/.env: line 4: "
        'unterminated quoted value "unterm12345678'
    )

    def _run_streaming(command, cwd=None, **kwargs):
        return "", f"{compose_error}\n", 1

    monkeypatch.setattr(CommandRunner, "run_streaming", staticmethod(_run_streaming))

    result = CliRunner().invoke(
        cli_main.restart, ["--name", "smoke", "--service", "chatbot", "--no-build"]
    )

    error = result.exception
    assert isinstance(error, DeploymentError), repr(error)
    assert "unterm12345678" not in result.output
    assert "unterm12345678" not in str(error)
    assert "unterm12345678" not in error.stderr
    assert f'unterminated quoted value "{REDACTED}' in error.stderr
