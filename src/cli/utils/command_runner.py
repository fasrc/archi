import os
import shlex
import subprocess
import threading
from pathlib import Path
from typing import Iterable, Optional, Tuple

from src.cli.utils.redaction import mask_secret_values, secret_values_to_mask
from src.utils.logging import get_logger

logger = get_logger(__name__)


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
        """
        redact = secret_values_to_mask(redact)
        posix = os.name == "posix"
        decoding = {"encoding": encoding, "errors": "replace"} if encoding else {}
        command_list = shlex.split(command_str, posix=posix)

        logger.debug(f"Executing command: {mask_secret_values(command_str, redact)}")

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

        # Start threads for non-blocking reads
        stdout_thread = threading.Thread(
            target=_read_stream, args=(process.stdout, stdout_lines, "", log_stdout)
        )
        stderr_thread = threading.Thread(
            target=_read_stream, args=(process.stderr, stderr_lines, "")
        )

        stdout_thread.start()
        stderr_thread.start()

        # Wait for command to finish
        try:
            exit_code = process.wait()
            stdout_thread.join(timeout=5.0)  # Add timeout to prevent hanging
            stderr_thread.join(timeout=5.0)

        except KeyboardInterrupt:
            logger.info("Command interrupted by user")
            process.terminate()
            try:
                process.wait(timeout=5.0)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait()

            stdout_thread.join(timeout=1.0)
            stderr_thread.join(timeout=1.0)
            raise

        stdout_text = "".join(stdout_lines)
        if not raw_stdout:
            stdout_text = mask_secret_values(stdout_text, redact)
        stderr_text = mask_secret_values("".join(stderr_lines), redact)

        logger.debug(f"Command completed with exit code: {exit_code}")

        return stdout_text, stderr_text, exit_code
