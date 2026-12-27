import os
import re
import shlex
import subprocess
import threading
from pathlib import Path
from typing import Iterable, Optional, Tuple

from src.cli.utils.redaction import (
    REDACTED,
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


def _masked_arguments(command_list: list[str], redact, command_str: str) -> list[str]:
    """Return ``command_list`` with each ``redact`` value masked, also across arguments.

    The arguments are joined with one space and each value is looked for in
    that text, so a value that spans two arguments is found (issue #912). For
    a value that ``command_str`` holds, as written or once shlex removes its
    quotes and escapes (a quote of the command can stand between two parts
    of a value), each run of whitespace of the value matches any run of
    whitespace: shlex ends an argument at a run outside quotes, a run in
    quotes stays in the argument, and an empty argument adds a joining
    space. Each run of the characters of a found value in an argument
    becomes ``[REDACTED]``.
    """
    joined = " ".join(command_list)
    hidden = [False] * len(joined)
    unquoted = _unquoted(command_str)
    for value in redact:
        if value in command_str or value in unquoted:
            parts = _SPLIT_WHITESPACE.split(value)
            pattern = _SPLIT_WHITESPACE.pattern.join(map(re.escape, parts))
        else:
            pattern = re.escape(value)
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


def _masked_command(command_str: str, command_list: list[str], redact) -> str:
    """Return ``command_str`` for a log or an error, each ``redact`` value masked.

    The arguments are masked, then the command is quoted again: shell quoting
    can change a value in ``command_str`` (``shlex.quote`` writes an apostrophe
    as ``'"'"'``), so a mask of that string can miss it (Codex review of PR
    #908). A value that spans two arguments is masked in each of them (issue
    #912). If this masks no argument, the masked string is returned as is.
    Else, if a value in ``command_str`` holds a quote or a backslash, shlex can
    give the arguments another form of it, so only ``[REDACTED]`` is returned.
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
