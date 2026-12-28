import os
import re
import shlex
import subprocess
import threading
from pathlib import Path
from typing import Iterable, Optional, Tuple

from src.cli.utils.redaction import (
    REDACTED,
    escaped_spellings,
    mask_secret_values,
    secret_values_to_mask,
)
from src.utils.logging import get_logger

logger = get_logger(__name__)


def _stop(process: subprocess.Popen, grace: float = 5.0) -> None:
    """Terminate ``process``; kill it if it has not ended after ``grace`` seconds."""
    process.terminate()
    try:
        process.wait(timeout=grace)
    except subprocess.TimeoutExpired:
        process.kill()
        process.wait()


# shlex splits a command at each run of these characters (``shlex.whitespace``).
_SPLIT_WHITESPACE = re.compile(r"[ \t\r\n]+")
# A value that holds one of these can be written in the raw command in a form
# that shlex changes, so the arguments can hold it in another form.
_SHELL_SYNTAX = ("'", '"', "\\")


def _unquoted(command_str: str) -> str:
    """Return ``command_str`` as shlex reads it, with its whitespace kept.

    The quotes and escapes are removed as ``shlex.split`` removes them, but
    the text is not split, so each run of whitespace between two arguments
    stays as it is written.
    """
    lexer = shlex.shlex(command_str, posix=True)
    lexer.whitespace = ""
    lexer.whitespace_split = True
    lexer.commenters = ""
    return "".join(lexer)


def _kept_characters(command_str: str) -> list[bool]:
    """Return, for each character of ``command_str``, whether shlex keeps it.

    ``shlex.split`` drops each quote that opens or closes a quoted part, and
    the backslash of an escape: outside quotes each backslash escapes the next
    character, in double quotes only a backslash before ``"`` or ``\\``. It
    keeps each other character, in order, as ``_unquoted`` returns them.
    """
    kept = [True] * len(command_str)
    quote = ""
    index = 0
    while index < len(command_str):
        character = command_str[index]
        if quote == "'":
            if character == quote:
                kept[index] = False
                quote = ""
        elif character == "\\" and (
            not quote or command_str[index + 1 : index + 2] in ('"', "\\")
        ):
            kept[index] = False
            index += 1
        elif character == quote or (not quote and character in "'\""):
            kept[index] = False
            quote = "" if quote else character
        index += 1
    return kept


def _a_spelling_changes(command_str: str, redact) -> bool:
    """Return True if shlex gives a spelling of a value in ``command_str`` another form.

    Each occurrence in ``command_str`` of each escaped spelling of each value,
    other than the value itself, is checked: if the characters that shlex
    keeps of it are not a spelling of that value, the arguments hold it in a
    form that ``_masked_arguments`` does not look for (issue #917). Each
    escaped spelling holds a backslash; ``_masked_command`` checks the value.
    """
    kept = _kept_characters(command_str)
    for value in redact:
        spellings = escaped_spellings(value)
        for spelling in spellings[1:]:
            start = command_str.find(spelling)
            while start != -1:
                end = start + len(spelling)
                shown = "".join(
                    character
                    for character, keep in zip(command_str[start:end], kept[start:end])
                    if keep
                )
                if shown not in spellings:
                    return True
                start = command_str.find(spelling, start + 1)
    return False


def _masked_arguments(
    command_list: list[str], redact, command_str: str, every_spelling: bool = True
) -> list[str]:
    """Return ``command_list`` with each ``redact`` value masked, also across arguments.

    The arguments are joined with one space and each value is looked for in
    that text, so a value that spans two arguments is found (issue #912). For
    a value that ``command_str`` holds, as written or once shlex removes its
    quotes and escapes (a quote of the command can stand between two parts
    of a value), each run of whitespace of the value matches any run of
    whitespace: shlex ends an argument at a run outside quotes, a run in
    quotes stays in the argument, and an empty argument adds a joining
    space. Each escaped spelling of a value (``escaped_spellings``: a
    backslash doubled, a quote escaped, as JSON, Go ``%q`` and ``repr()``
    print it) is looked for in the same way, and the whitespace rule applies
    to each spelling when the command holds any spelling of the value (issue
    #917). Each run of the characters of a found value in an argument
    becomes ``[REDACTED]``. With ``every_spelling=False`` only the value
    itself is looked for, as before issue #917.
    """
    joined = " ".join(command_list)
    hidden = [False] * len(joined)
    unquoted = _unquoted(command_str)
    for value in redact:
        spellings = escaped_spellings(value) if every_spelling else (value,)
        held = any(text in command_str or text in unquoted for text in spellings)
        for spelling in spellings:
            if held:
                parts = _SPLIT_WHITESPACE.split(spelling)
                pattern = _SPLIT_WHITESPACE.pattern.join(map(re.escape, parts))
            else:
                pattern = re.escape(spelling)
            search = re.compile(pattern).search
            found = search(joined)
            while found:
                start, end = found.span()
                hidden[start:end] = [True] * (end - start)
                found = search(joined, start + 1)
    masked = []
    offset = 0
    for argument in command_list:
        pieces = []
        previous = False
        for index, character in enumerate(argument):
            secret = hidden[offset + index]
            if not secret:
                pieces.append(character)
            elif not previous:
                pieces.append(REDACTED)
            previous = secret
        masked.append("".join(pieces))
        offset += len(argument) + 1
    return masked


def _overlaps_a_marker(text: str, markers: list, spelling: str) -> bool:
    """Return True if an occurrence of ``spelling`` in ``text`` overlaps a marker.

    ``markers`` holds the span of each ``[REDACTED]`` in ``text``. Each
    occurrence is checked, also one that overlaps an earlier one.
    """
    start = text.find(spelling)
    while start != -1:
        end = start + len(spelling)
        if any(left < end and start < right for left, right in markers):
            return True
        start = text.find(spelling, start + 1)
    return False


def _masked_command(command_str: str, command_list: list[str], redact) -> str:
    """Return ``command_str`` for a log or an error, each ``redact`` value masked.

    The arguments are masked, then the command is quoted again: shell quoting
    can change a value in ``command_str`` (``shlex.quote`` writes an apostrophe
    as ``'"'"'``), so a mask of that string can miss it (Codex review of PR
    #908). A value that spans two arguments is masked in each of them (issue
    #912). If this masks no argument, the masked string is returned as is.
    Else, if a value in ``command_str`` holds a quote or a backslash, shlex can
    give the arguments another form of it, so only ``[REDACTED]`` is returned.
    The same is true if shlex gives an escaped spelling of a value in
    ``command_str`` a form that is not a spelling of it, and if the arguments
    quoted again hold a spelling with an apostrophe, as they are or with only
    each value itself masked (as before issue #917): such a spelling holds a
    quote that ``shlex.join`` wrote, so a mask of the masked arguments quoted
    again can miss it (issue #917). ``shlex.join`` writes each masked argument
    in quotes, also one that it writes with no quotes when it is not masked.
    The arguments with only each value itself masked also hold the brackets
    of each ``[REDACTED]`` marker, so a spelling with ``[`` or ``]`` across a
    marker there also returns only ``[REDACTED]`` (issue #920). A spelling
    with a bracket that no marker touches is in an argument as written, and
    is masked in place.
    """
    plain = mask_secret_values(command_str, redact)
    if os.name != "posix":
        return plain
    masked = _masked_arguments(command_list, redact, command_str)
    if masked == command_list:
        return plain
    if any(
        value in command_str and any(mark in value for mark in _SHELL_SYNTAX)
        for value in redact
    ):
        return REDACTED
    if _a_spelling_changes(command_str, redact):
        return REDACTED
    requoted = (
        shlex.join(command_list),
        shlex.join(
            _masked_arguments(command_list, redact, command_str, every_spelling=False)
        ),
    )
    marked = requoted[1]
    markers = [found.span() for found in re.finditer(re.escape(REDACTED), marked)]
    if any(
        ("'" in spelling and any(spelling in text for text in requoted))
        or (
            ("[" in spelling or "]" in spelling)
            and _overlaps_a_marker(marked, markers, spelling)
        )
        for value in redact
        for spelling in escaped_spellings(value)
    ):
        return REDACTED
    return mask_secret_values(shlex.join(masked), redact)


class CommandRunner:
    """Centralized command execution utility"""

    @staticmethod
    def run_simple(
        command_str: str, cwd: Path = None, *, redact: Iterable[str] = ()
    ) -> Tuple[str, str, int]:
        """Simple command execution - no streaming

        Each value in ``redact`` is masked in the logged command and in the
        returned stdout and stderr (see ``mask_secret_values``).
        """
        redact = secret_values_to_mask(redact)
        posix = os.name == "posix"
        command_list = shlex.split(command_str, posix=posix)
        logger.debug(f"Executing command: {mask_secret_values(command_str, redact)}")

        process = subprocess.Popen(
            command_list,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            cwd=cwd,
        )

        stdout, stderr = process.communicate()
        exit_code = process.returncode

        logger.debug(f"Command completed with exit code: {exit_code}")
        return (
            mask_secret_values(stdout, redact),
            mask_secret_values(stderr, redact),
            exit_code,
        )

    @staticmethod
    def run_streaming(
        command_str: str,
        cwd: Path = None,
        *,
        redact: Iterable[str] = (),
        raw_stdout: bool = False,
        encoding: str | None = None,
        log_stdout: bool = True,
        timeout: float | None = None,
    ) -> Tuple[str, str, int]:
        """Run command with real-time output streaming and proper exit code handling

        Each value in ``redact`` is masked in the logged command, in each logged
        output line, and in the returned stdout and stderr (see
        ``mask_secret_values``). With ``raw_stdout=True`` the returned stdout is
        not masked, for a caller that uses it only as a command argument (issue
        #872); the log lines and the returned stderr are still masked. Never log
        or print that raw stdout.

        With ``encoding`` set, the output is decoded with it and each byte that
        does not decode becomes U+FFFD, whatever the locale (issue #910). With
        ``None`` the locale codec decodes it, as before.

        With ``log_stdout=False`` the stdout lines are not logged, for output
        that a mask of each line can not cover (issue #910); stderr is still
        logged, masked.

        With ``timeout`` (seconds), a command that has not ended in time is
        stopped (terminate, then kill after 5 s) and ``subprocess.TimeoutExpired``
        is raised, with each value of ``redact`` masked in its command (issue
        #905). A child of the command that holds its output open does not keep
        Python open after that. With ``None`` the call waits until the command
        ends.
        """
        redact = secret_values_to_mask(redact)
        posix = os.name == "posix"
        decoding = {"encoding": encoding, "errors": "replace"} if encoding else {}
        command_list = shlex.split(command_str, posix=posix)

        masked_command = _masked_command(command_str, command_list, redact)
        logger.debug(f"Executing command: {masked_command}")

        process = subprocess.Popen(
            command_list,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            bufsize=1,  # line-buffered
            cwd=cwd,
            **decoding,
        )

        stdout_lines = []
        stderr_lines = []

        def _read_stream(stream, collector, prefix="", log=True):
            """Read from stream and collect lines while printing in real-time"""
            try:
                for line in iter(stream.readline, ""):
                    if line:
                        collector.append(line)
                        if not log:
                            continue
                        # Print with prefix for clarity
                        masked = mask_secret_values(line.rstrip(), redact)
                        logger.debug(f"{prefix}{masked}")
                        for handler in logger.handlers:
                            handler.flush()
            except Exception as e:
                logger.debug(f"Error reading stream: {e}")
            finally:
                stream.close()

        # Start threads for non-blocking reads. With a time limit they are
        # daemon threads: a child of the stopped process can hold the pipes
        # open, and a blocked reader must not keep Python open after the
        # TimeoutExpired (Codex review of PR #908).
        daemon = timeout is not None
        stdout_thread = threading.Thread(
            target=_read_stream,
            args=(process.stdout, stdout_lines, "", log_stdout),
            daemon=daemon,
        )
        stderr_thread = threading.Thread(
            target=_read_stream, args=(process.stderr, stderr_lines, ""), daemon=daemon
        )

        stdout_thread.start()
        stderr_thread.start()

        # Wait for command to finish
        try:
            exit_code = process.wait(timeout=timeout)
            stdout_thread.join(timeout=5.0)  # Add timeout to prevent hanging
            stderr_thread.join(timeout=5.0)

        except subprocess.TimeoutExpired:
            logger.debug(f"Command did not end in {timeout} s; stopping it")
            _stop(process)
            stdout_thread.join(timeout=1.0)
            stderr_thread.join(timeout=1.0)
            # The error of wait() holds the raw command: raise a masked one.
            raise subprocess.TimeoutExpired(masked_command, timeout) from None

        except KeyboardInterrupt:
            logger.info("Command interrupted by user")
            _stop(process)
            stdout_thread.join(timeout=1.0)
            stderr_thread.join(timeout=1.0)
            raise

        stdout_text = "".join(stdout_lines)
        if not raw_stdout:
            stdout_text = mask_secret_values(stdout_text, redact)
        stderr_text = mask_secret_values("".join(stderr_lines), redact)

        logger.debug(f"Command completed with exit code: {exit_code}")

        return stdout_text, stderr_text, exit_code
