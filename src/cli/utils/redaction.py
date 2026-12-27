"""Mask known secret values in text that the archi CLI prints or logs (issue #862).

Compose output is free text, not a dict, so a filter on key names (for example
``src.evaluation.qa.redaction.redact_agent_config``) cannot find a secret in it.
This module replaces each known secret value wherever it occurs, which is the
model of ``src.evaluation.qa.oracle.bounded_diagnostic``. It also replaces each
escaped spelling of a value (a backslash doubled, a quote escaped), which JSON,
Go ``%q`` and ``repr()`` print (issue #913).
"""

import io
import re
from pathlib import Path
from typing import Iterable, Optional, Tuple

from dotenv import dotenv_values
from dotenv.main import DotEnv
from dotenv.parser import parse_stream

from src.utils.logging import get_logger

logger = get_logger(__name__)

REDACTED = "[REDACTED]"

# A value shorter than this is not masked. A short value is often also a common
# word or number in normal output (a port, "chatbot", "true"), and masking it
# would erase that output.
MIN_SECRET_LENGTH = 8

# Compose interpolates `$NAME` and `${NAME}` inside a `.env` value, and its
# warning for an unset name quotes that name, which is a part of the value.
_COMPOSE_VARIABLE_NAME = re.compile(r"\$\{?([A-Za-z_][A-Za-z0-9_]*)")

# Compose also reads a `KEY: value` line of a `.env` file as `KEY=value`, and
# python-dotenv does not. The key is a run of the characters that python-dotenv
# reads in a key, up to the first colon. This is wider than the key rule of
# compose on purpose: compose prints a line with a bad key in its error. The
# pattern matches at the start of a statement only (group 1 is the colon), so
# a line inside a quoted multi-line value keeps its colon.
_COLON_ASSIGNMENT = re.compile(r"\s*(?:export[ \t]+)?[^=#:\s]+([ \t]*:)")

# A statement that python-dotenv cannot parse and that starts as an assignment
# whose value opens with a quote. Compose refuses a quoted value with no closing
# quote and prints the rest of its first line in the error, so group 1 is that
# rest. The key is a run of the characters that python-dotenv reads in a key, as
# for `_COLON_ASSIGNMENT`, because compose prints a line with a bad key whole.
_UNTERMINATED_QUOTE = re.compile(
    r"\s*(?:export[ \t]+)?[^=#\s]+[ \t]*=[ \t]*['\"]([^\r\n]*)"
)


def secret_values_to_mask(values: Optional[Iterable[str]]) -> Tuple[str, ...]:
    """Return the distinct values that ``mask_secret_values`` replaces, longest first.

    Surrounding whitespace is removed from each value. A value that is not a
    string, or that is shorter than 8 characters after the strip, is dropped.
    Each line of a multi-line value is also kept when it has 8 or more
    characters, because output can show such a value one line at a time.
    """
    candidates = set()
    for value in values or ():
        if not isinstance(value, str):
            continue
        for candidate in (value, *value.splitlines()):
            candidate = candidate.strip()
            if len(candidate) >= MIN_SECRET_LENGTH:
                candidates.add(candidate)
    return tuple(sorted(candidates, key=lambda value: (-len(value), value)))


def escaped_spellings(value: str) -> Tuple[str, ...]:
    """Return ``value`` and each spelling of it that a quoting tool can print.

    JSON and Go ``%q`` (Docker prints its errors so) write each backslash as
    two and put a backslash before each double quote. Python ``repr()``
    writes each backslash as two, and puts a backslash before each
    apostrophe of a value that also holds a double quote. bash ``printf %q``
    does both, for a value with no space and no other character that the
    shell treats as special. So each other spelling has each backslash
    doubled, and each kind of quote with or without a backslash before it
    (issue #913). A value with no backslash and no quote has no other
    spelling.
    """
    doubled = value.replace("\\", "\\\\")
    quoted = doubled.replace('"', '\\"')
    spellings = (
        value,
        doubled,
        quoted,
        doubled.replace("'", "\\'"),
        quoted.replace("'", "\\'"),
    )
    return tuple(dict.fromkeys(spellings))


def mask_secret_values(text: str, values: Optional[Iterable[str]]) -> str:
    """Replace each secret value in ``text`` with ``[REDACTED]``.

    Every occurrence of every value, and of each escaped spelling of it
    (``escaped_spellings``: a backslash doubled, a quote escaped), is found in
    the original ``text`` first. Occurrences that overlap, or that lie inside
    each other, become one ``[REDACTED]``, so no part of any value stays in
    the text. Two occurrences side by side keep one marker each. Empty values,
    values that are not strings, and values shorter than 8 characters (after
    surrounding whitespace is removed) are not masked, in any spelling. With
    no value to mask, or with an empty ``text``, the text comes back
    unchanged.
    """
    if not text:
        return text
    spans = []
    for value in secret_values_to_mask(values):
        for spelling in escaped_spellings(value):
            start = text.find(spelling)
            while start != -1:
                spans.append((start, start + len(spelling)))
                start = text.find(spelling, start + 1)
    if not spans:
        return text
    spans.sort()
    merged = [list(spans[0])]
    for start, end in spans[1:]:
        if start < merged[-1][1]:
            merged[-1][1] = max(merged[-1][1], end)
        else:
            merged.append([start, end])
    pieces = []
    position = 0
    for start, end in merged:
        pieces.append(text[position:start])
        pieces.append(REDACTED)
        position = end
    pieces.append(text[position:])
    return "".join(pieces)


def _compose_variable_names(values: Iterable[Optional[str]]) -> list[str]:
    """Return each name that compose interpolates after a `$` in ``values``.

    A value that is not a string (a `.env` key with no `=`) gives no names.
    """
    names = []
    for value in values:
        if isinstance(value, str):
            names.extend(_COMPOSE_VARIABLE_NAME.findall(value))
    return names


def _rewrite_colon_assignments(text: str) -> Tuple[str, int]:
    """Return ``text`` with each `KEY: value` statement as `KEY=value`, and the count.

    The python-dotenv parser finds where each statement starts. After a
    change, the parse starts again at the same statement, because a quoted
    value that now parses can take the next lines into the statement.
    """
    count = 0
    offset = 0
    while True:
        for binding in parse_stream(io.StringIO(text[offset:])):
            match = _COLON_ASSIGNMENT.match(binding.original.string)
            if match:
                start, end = offset + match.start(1), offset + match.end(1)
                text = f"{text[:start]}={text[end:]}"
                count += 1
                break
            offset += len(binding.original.string)
        else:
            return text, count


def _colon_assignment_values(text: str) -> list[Optional[str]]:
    """Return the values that compose reads from the `KEY: value` lines of ``text``.

    Each such statement is written as `KEY=value`, and python-dotenv reads the
    changed text in the interpolated and in the literal form, so the quotes,
    comments and escapes of a colon line follow the rules of a `=` line. A
    line inside a quoted multi-line value is not changed. A text with no
    colon statement gives no values.
    """
    rewritten, count = _rewrite_colon_assignments(text)
    if not count:
        return []
    literal = DotEnv(None, stream=io.StringIO(rewritten), interpolate=False)
    return [
        *dotenv_values(stream=io.StringIO(rewritten)).values(),
        *(value for _, value in literal.parse()),
    ]


def _unterminated_quote_values(text: str) -> list[str]:
    """Return the first line of each quoted value that python-dotenv cannot parse.

    python-dotenv gives no key and no value for a statement whose quoted value
    has no closing quote, but compose prints the first line of that value in
    its error. The statements are read with each `KEY: value` statement
    written as `KEY=value`, as compose reads them. The text after the opening
    quote, up to the end of that line, is the value.
    """
    rewritten, _ = _rewrite_colon_assignments(text)
    values = []
    for binding in parse_stream(io.StringIO(rewritten)):
        match = _UNTERMINATED_QUOTE.match(binding.original.string)
        if binding.error and match:
            values.append(match.group(1))
    return values


def deployment_secret_values(deployment_dir: Path) -> Tuple[str, ...]:
    """Return the secret values that the containers of a deployment receive.

    Reads ``<deployment_dir>/.env`` (the file that compose loads into every
    service) and each ``<deployment_dir>/secrets/*.txt`` file (the compose
    secrets). A file that does not exist gives no values. A file that cannot be
    read gives no values and a warning that names the file, never its content.
    """
    deployment_dir = Path(deployment_dir)
    values = []
    # On Python 3.11 the is_file() and is_dir() checks can raise
    # PermissionError too, so each check stays inside its guarded block.
    env_file = deployment_dir / ".env"
    try:
        if env_file.is_file():
            # Compose reads every assignment, also one that a later line for
            # the same key replaces, so keep the literal value of each line.
            # The encoding is the dotenv_values default.
            literal = DotEnv(env_file, interpolate=False, encoding="utf-8")
            env_values = [
                *dotenv_values(env_file).values(),
                *(value for _, value in literal.parse()),
                *_colon_assignment_values(env_file.read_text(encoding="utf-8")),
                *_unterminated_quote_values(env_file.read_text(encoding="utf-8")),
            ]
            values.extend(env_values)
            values.extend(_compose_variable_names(env_values))
    except (OSError, UnicodeDecodeError) as exc:
        logger.warning(
            f"Could not read {env_file} to mask its values: {type(exc).__name__}"
        )
    secrets_dir = deployment_dir / "secrets"
    try:
        secret_files = sorted(secrets_dir.glob("*.txt")) if secrets_dir.is_dir() else []
    except OSError as exc:
        logger.warning(
            f"Could not list {secrets_dir} to mask its values: {type(exc).__name__}"
        )
        secret_files = []
    for secret_file in secret_files:
        try:
            # A read of a named pipe or a device can block, so read regular files only.
            if not secret_file.is_file():
                logger.warning(
                    f"Could not read {secret_file} to mask its value: "
                    "not a regular file"
                )
                continue
            values.append(secret_file.read_text(encoding="utf-8"))
        except (OSError, UnicodeDecodeError) as exc:
            logger.warning(
                f"Could not read {secret_file} to mask its value: "
                f"{type(exc).__name__}"
            )
    return secret_values_to_mask(values)
