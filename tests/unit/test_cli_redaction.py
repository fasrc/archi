"""Tests for the secret-value mask of the archi CLI (issue #862)."""

import logging
from pathlib import Path

from src.cli.utils.redaction import (
    REDACTED,
    deployment_secret_values,
    mask_secret_values,
    secret_values_to_mask,
)

FAKE_KEY = "sk-test-FAKE-0123456789"
FAKE_TOKEN = "ghp-test-FAKE-token-abcdef"


def test_masks_a_value_inside_a_line():
    text = f"Error: invalid api key {FAKE_KEY} for provider openai"

    assert (
        mask_secret_values(text, [FAKE_KEY])
        == "Error: invalid api key [REDACTED] for provider openai"
    )


def test_masks_every_occurrence_of_a_value():
    text = f"{FAKE_KEY}\nagain: {FAKE_KEY}"

    assert mask_secret_values(text, [FAKE_KEY]) == "[REDACTED]\nagain: [REDACTED]"


def test_masks_several_values():
    text = f"key={FAKE_KEY} token={FAKE_TOKEN}"

    assert (
        mask_secret_values(text, [FAKE_KEY, FAKE_TOKEN])
        == "key=[REDACTED] token=[REDACTED]"
    )


def test_an_overlap_is_masked_longest_first():
    inner = "FAKE-0123456789"  # 15 characters, a suffix of FAKE_KEY
    text = f"key={FAKE_KEY} part={inner}"

    # The shorter value comes first in the input. The longer value must still
    # be masked as a whole, not as "sk-test-[REDACTED]".
    assert (
        mask_secret_values(text, [inner, FAKE_KEY]) == "key=[REDACTED] part=[REDACTED]"
    )
    assert secret_values_to_mask([inner, FAKE_KEY]) == (FAKE_KEY, inner)


def test_ignores_empty_and_short_values():
    text = "postgres on port 5432 with user archi"

    assert mask_secret_values(text, ["", "   ", "postgre", "5432"]) == text


def test_a_value_of_exactly_eight_characters_is_masked():
    assert mask_secret_values("pw=abcd1234 ok", ["abcd1234"]) == "pw=[REDACTED] ok"
    assert mask_secret_values("pw=abcd123 ok", ["abcd123"]) == "pw=abcd123 ok"


def test_with_no_values_the_text_is_unchanged():
    text = f"line one\nline two {FAKE_KEY}\n"

    assert mask_secret_values(text, ()) == text
    assert mask_secret_values(text, []) == text
    assert mask_secret_values(text, None) == text


def test_empty_text_is_returned_unchanged():
    assert mask_secret_values("", [FAKE_KEY]) == ""
    assert mask_secret_values(None, [FAKE_KEY]) is None


def test_surrounding_whitespace_of_a_value_is_ignored():
    text = f"key={FAKE_KEY}"

    assert mask_secret_values(text, [f"  {FAKE_KEY}\n"]) == "key=[REDACTED]"


def test_values_that_are_not_strings_are_ignored():
    text = "count=123456789"

    assert mask_secret_values(text, [123456789, None, b"123456789"]) == text


def test_values_can_be_a_one_shot_iterator():
    text = f"key={FAKE_KEY} token={FAKE_TOKEN}"

    masked = mask_secret_values(text, iter([FAKE_KEY, FAKE_TOKEN]))

    assert masked == "key=[REDACTED] token=[REDACTED]"


def test_each_long_line_of_a_multi_line_value_is_masked():
    value = "-----BEGIN FAKE KEY-----\nAAAAFAKELINE0123\nshort\n-----END FAKE KEY-----"

    assert mask_secret_values(f"x {value} y", [value]) == "x [REDACTED] y"
    assert mask_secret_values("got AAAAFAKELINE0123", [value]) == "got [REDACTED]"
    assert mask_secret_values("a short line", [value]) == "a short line"


def test_the_mask_marker_is_redacted_in_brackets():
    assert REDACTED == "[REDACTED]"


def _write_deployment(tmp_path: Path) -> Path:
    deployment_dir = tmp_path / "archi-smoke"
    (deployment_dir / "secrets").mkdir(parents=True)
    (deployment_dir / ".env").write_text(
        f"OPENAI_API_KEY={FAKE_KEY}\nPG_PASSWORD=short\nEMPTY=\n"
    )
    (deployment_dir / "secrets" / "git_token.txt").write_text(FAKE_TOKEN)
    (deployment_dir / "secrets" / "notes.md").write_text("not-a-secret-file-value")
    return deployment_dir


def test_deployment_values_come_from_env_and_secret_files(tmp_path):
    deployment_dir = _write_deployment(tmp_path)

    values = deployment_secret_values(deployment_dir)

    assert set(values) == {FAKE_KEY, FAKE_TOKEN}


def test_deployment_values_accept_a_string_path(tmp_path):
    deployment_dir = _write_deployment(tmp_path)

    assert set(deployment_secret_values(str(deployment_dir))) == {
        FAKE_KEY,
        FAKE_TOKEN,
    }


def test_a_deployment_without_env_or_secrets_has_no_values(tmp_path):
    deployment_dir = tmp_path / "archi-empty"
    deployment_dir.mkdir()

    assert deployment_secret_values(deployment_dir) == ()
    assert deployment_secret_values(tmp_path / "does-not-exist") == ()


def test_an_unreadable_secret_file_is_skipped_with_a_warning(
    tmp_path, monkeypatch, caplog
):
    deployment_dir = _write_deployment(tmp_path)
    secret_file = deployment_dir / "secrets" / "git_token.txt"
    original_read_text = Path.read_text

    def _read_text(self, *args, **kwargs):
        if self == secret_file:
            raise PermissionError(13, "Permission denied", str(self))
        return original_read_text(self, *args, **kwargs)

    monkeypatch.setattr(Path, "read_text", _read_text)
    caplog.set_level(logging.WARNING, logger="src.cli.utils.redaction")

    values = deployment_secret_values(deployment_dir)

    assert values == (FAKE_KEY,)
    warnings = [r.getMessage() for r in caplog.records]
    assert any("git_token.txt" in message for message in warnings), warnings
    assert not any(FAKE_TOKEN in message for message in warnings), warnings


def test_an_unreadable_env_file_is_skipped_with_a_warning(
    tmp_path, monkeypatch, caplog
):
    deployment_dir = _write_deployment(tmp_path)

    def _raise(*args, **kwargs):
        raise UnicodeDecodeError("utf-8", b"\xff", 0, 1, "invalid start byte")

    monkeypatch.setattr("src.cli.utils.redaction.dotenv_values", _raise)
    caplog.set_level(logging.WARNING, logger="src.cli.utils.redaction")

    values = deployment_secret_values(deployment_dir)

    assert values == (FAKE_TOKEN,)
    warnings = [r.getMessage() for r in caplog.records]
    assert any(".env" in message for message in warnings), warnings
