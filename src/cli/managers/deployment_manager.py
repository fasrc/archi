import json
import os
import re
import shlex
import subprocess
import sys
import threading
from pathlib import Path
from typing import Iterable, Tuple

from src.cli.utils.command_runner import CommandRunner
from src.cli.utils.deployment_name import normalize_project_name
from src.cli.utils.redaction import mask_secret_values, secret_values_to_mask
from src.utils.logging import get_logger

logger = get_logger(__name__)

# The labels that compose sets on each container that it makes (issue #902).
# Docker Compose writes the directory as given; podman-compose 1.4.0 writes
# its real path.
PROJECT_LABEL = "com.docker.compose.project"
WORKING_DIR_LABEL = "com.docker.compose.project.working_dir"
# Each line of the lookup: the name, then the project and directory as JSON
# strings (issue #907, post-PR F2: JSON encoding keeps CR/LF inside the field).
CONTAINER_LOOKUP_FORMAT = '{{.Names}} {{json (.Label "%s")}} {{json (.Label "%s")}}' % (
    PROJECT_LABEL,
    WORKING_DIR_LABEL,
)
# The time limit of each container lookup, in seconds (issue #905). An engine
# that accepts the connection but does not answer then gives a WARNING, as a
# failed lookup does, and the command continues.
LOOKUP_TIMEOUT_SECONDS = 15


class DeploymentError(Exception):
    """Custom exception for deployment failures"""

    def __init__(self, message: str, exit_code: int, stderr: str = None):
        self.exit_code = exit_code
        self.stderr = stderr
        super().__init__(message)


class ForeignProjectError(DeploymentError):
    """A refusal: compose made containers of the deployment in another project.

    Nothing was stopped or removed (issue #902). The ``--force`` teardown lets
    this error through, so that ``create`` does not write over the deployment.
    """


def container_lookup_command(tool: str) -> str:
    """Return the ``ps`` command that lists each container that compose made.

    The filter names the working-directory label with no value, so it matches
    each container that has the label, whatever the directory (issue #907).
    Each line of the output is the name, the project and the directory.
    """
    label = shlex.quote(f"label={WORKING_DIR_LABEL}")
    format_ = shlex.quote(CONTAINER_LOOKUP_FORMAT)
    return f"{tool} ps -a --filter {label} --format {format_}"


def parse_container_line(line: str) -> tuple[str, str, str] | None:
    """Return ``(name, project, directory)`` of one lookup line, or ``None``.

    The name ends at the first space: a container name has no space. The
    project and directory follow as JSON strings (issue #907, post-PR F2:
    ``{{json (...)}}`` keeps CR/LF inside the quoted field). The directory
    must start with ``/``. A line that does not parse, or whose directory is
    not absolute, gives ``None``.
    """
    name, _, rest = line.partition(" ")
    if not name:
        return None
    decoder = json.JSONDecoder()
    try:
        project, end = decoder.raw_decode(rest)
        if not isinstance(project, str):
            return None
        if end >= len(rest) or rest[end] != " ":
            return None
        directory, end2 = decoder.raw_decode(rest, end + 1)
        if not isinstance(directory, str):
            return None
        if end2 != len(rest):
            return None
    except json.JSONDecodeError:
        return None
    if not directory.startswith("/"):
        return None
    return name, project, directory


def label_text(path: str) -> str:
    """Return ``path`` as a container engine stores it in a label.

    Docker 29.9.2 writes one U+FFFD for EACH byte of a path that is not
    UTF-8 (post-PR F1: ``decode("utf-8", "replace")`` gives one U+FFFD for
    a truncated multi-byte sequence, not one per byte).
    """
    return re.sub(
        "[\udc80-\udcff]",
        "�",
        os.fsencode(path).decode("utf-8", "surrogateescape"),
    )


def is_same_directory(
    label_directory: str, deployment_dir: Path, real_path: str
) -> bool:
    """Return True if ``label_directory`` names the deployment directory.

    ``real_path`` is ``os.path.realpath(deployment_dir)``. The label matches
    if it is the absolute path or the real path as an engine stores it (the
    values that the #902 filters matched, also for a path that is not
    UTF-8), or if its own real path is ``real_path``: a symlink gives the
    same directory another spelling (issue #907). The label is UTF-8 text,
    so its real path is taken from its UTF-8 bytes in the file system
    encoding, whatever the locale (issue #910). A label that
    ``os.path.realpath`` refuses (for example one that holds a NUL) does not
    match, so that one odd container does not stop the lookup.
    """
    exact = (label_text(str(deployment_dir.absolute())), label_text(real_path))
    if label_directory in exact:
        return True
    try:
        path = os.fsdecode(label_directory.encode("utf-8", "surrogateescape"))
        return os.path.realpath(path) == real_path
    except (OSError, ValueError, RecursionError):
        return False


def error_text(error: Exception) -> str:
    """Return the text of ``error`` for a WARNING, with its file name as it is.

    ``str()`` of an ``OSError`` that names a file shows the name with
    ``repr()``, which doubles each backslash, so the mask of a secret value
    in the name did not find it (Codex review of PR #909). Each other error
    gives ``str(error)``.
    """
    name = getattr(error, "filename", None)
    if not isinstance(error, OSError) or name is None:
        return str(error)
    if isinstance(name, (str, bytes, os.PathLike)):
        name = os.fsdecode(name)
    return f"[Errno {error.errno}] {error.strerror}: {name}"


def foreign_containers_message(
    action: str,
    deployment_dir: Path,
    containers: list[tuple[str, str]],
    use_podman: bool = False,
) -> str:
    """Return the refusal for containers in another compose project (issue #902).

    ``action`` completes "Refusing to ...", for example "delete deployment
    'alpha'". The message names each container and its project, and gives the
    command that lists them. The caller masks the secret values in it.
    """
    project = normalize_project_name(deployment_dir.name)
    tool = "podman" if use_podman else "docker"
    command = container_lookup_command(tool)
    lines = [
        f"Refusing to {action}: compose made these containers from "
        f"{deployment_dir} in another compose project than '{project}':"
    ]
    lines += [f"  {name} (project '{other}')" for name, other in containers]
    lines.append(
        f"archi runs compose with -p {project}, so compose down can leave these "
        "containers running. Nothing was stopped or removed. List the containers "
        f"with: {command} . Each line shows a container, its project and the "
        "directory that compose made it from; a symlink can give the same "
        "directory another path. Make sure that each container belongs to this "
        f"deployment, remove it with '{tool} rm -f <name>', then run the command "
        "again. See 'Compose project names' in the CLI reference."
    )
    return "\n".join(lines)


class DeploymentManager:
    """Manages container deployment using Compose"""

    def __init__(self, use_podman: bool = False, secret_values: Iterable[str] = ()):
        self.use_podman = use_podman
        self.compose_tool = "podman compose" if use_podman else "docker compose"
        # Compose output can quote a secret value (issue #862). Each command
        # masks these values in its log lines, in its returned text, and in
        # every DeploymentError message and .stderr.
        self.secret_values = secret_values_to_mask(secret_values)

    def _run_streaming(
        self,
        command: str,
        cwd: Path,
        *,
        raw_stdout: bool = False,
        encoding: str | None = None,
        log_stdout: bool = True,
        timeout: float | None = None,
    ) -> Tuple[str, str, int]:
        """Run a compose command and return its output with secret values masked.

        With ``raw_stdout=True`` the returned stdout is not masked, for use as a
        command argument only (issue #872); never log it. The log lines and the
        returned stderr are still masked. ``encoding`` and ``log_stdout`` go to
        ``CommandRunner.run_streaming`` (issue #910). With ``timeout``
        (seconds), a command that has not ended in time is stopped and
        ``subprocess.TimeoutExpired`` is raised (issue #905); with ``None``
        there is no time limit.
        """
        stdout, stderr, exit_code = CommandRunner.run_streaming(
            command,
            cwd=cwd,
            redact=self.secret_values,
            raw_stdout=raw_stdout,
            encoding=encoding,
            log_stdout=log_stdout,
            timeout=timeout,
        )
        return (
            stdout if raw_stdout else self._mask(stdout),
            self._mask(stderr),
            exit_code,
        )

    def _compose(self, deployment_dir: Path) -> str:
        """Return the compose command up to the subcommand, with ``-f`` and ``-p``.

        The project is ``normalize_project_name(deployment_dir.name)``: for the
        directory ``archi-<name>`` that is ``compose_project_name(name)``, the
        name that compose derives from the directory (issue #897). With
        ``-p``, ``COMPOSE_PROJECT_NAME`` (also from the deployment's ``.env``),
        a ``name:`` key and a symlinked directory (podman-compose reads the
        real path) cannot select another deployment's project. ``-p`` must
        come before the subcommand; both tools refuse it after.
        """
        compose_file = deployment_dir / "compose.yaml"
        project = normalize_project_name(deployment_dir.name)
        return f"{self.compose_tool} -f {compose_file} -p {project}"

    def foreign_project_containers(self, deployment_dir: Path) -> list[tuple[str, str]]:
        """Return ``(name, project)`` of each container of another compose project.

        An older archi did not pass ``-p``, so an override (for example
        ``COMPOSE_PROJECT_NAME``) could put the containers of the deployment in
        another project, which ``compose down -p <project>`` does not find
        (issue #902). One ``ps`` lists each container that has a
        working-directory label (issue #907). A container is of the deployment
        if the real path of its label is the real path of ``deployment_dir``:
        Docker Compose writes the directory as it was given, so a container
        made through a symlink has another spelling of the same directory.
        This returns each such container whose project label is not
        ``normalize_project_name(deployment_dir.name)``. A lookup that fails,
        or that has not ended after
        ``LOOKUP_TIMEOUT_SECONDS`` (issue #905), gives a masked WARNING and no
        containers.

        The ``ps`` output is read raw (as in ``_image_ids``, issue #872): a
        masked label would differ from the project and refuse the
        deployment's own containers. The returned names and projects are raw;
        mask each message that holds them, and never log them.
        """
        project = normalize_project_name(deployment_dir.name)
        tool = "podman" if self.use_podman else "docker"
        command = container_lookup_command(tool)
        try:
            # UTF-8 whatever the locale: a byte that is not ASCII must not stop
            # the read and hide the containers after it (issue #910). The
            # output is not logged: it lists each compose container of the
            # host, and JSON escapes can hide a secret value from the mask.
            stdout, stderr, exit_code = self._run_streaming(
                command,
                cwd=deployment_dir,
                raw_stdout=True,
                encoding="utf-8",
                log_stdout=False,
                timeout=LOOKUP_TIMEOUT_SECONDS,
            )
        except Exception as e:
            # Mask the whole message: the directory can hold a secret value
            # too (Codex review of PR #908).
            logger.warning(
                self._mask(
                    f"Could not list the containers of {deployment_dir}: "
                    f"{error_text(e)}"
                )
            )
            return []
        if exit_code != 0:
            logger.warning(
                self._mask(
                    f"Could not list the containers of {deployment_dir} "
                    f"(exit code {exit_code}): {stderr.strip()}"
                )
            )
            return []
        real_path = os.path.realpath(deployment_dir)
        found = []
        # Only a newline ends a line: str.splitlines() also splits at U+2028
        # and other characters that a directory label can hold.
        for line in stdout.split("\n"):
            fields = parse_container_line(line)
            if fields is None:
                continue
            name, other, directory = fields
            if (
                other != project
                and is_same_directory(directory, deployment_dir, real_path)
                and (name, other) not in found
            ):
                found.append((name, other))
        return found

    def _mask(self, text: str) -> str:
        return mask_secret_values(text, self.secret_values)

    def _error(self, message: str, exit_code: int) -> DeploymentError:
        """Build a DeploymentError, raised from an except block, with masked text.

        With secret values set, the error also hides the exception that it is
        raised from: an uncaught traceback (``archi restart``) prints that
        exception's raw text first. With no values, nothing changes.
        """
        error = DeploymentError(self._mask(message), exit_code)
        error.__suppress_context__ = bool(self.secret_values)
        return error

    def start_deployment(self, deployment_dir: Path) -> None:
        """Start the deployment using compose"""
        compose_file = deployment_dir / "compose.yaml"

        if not compose_file.exists():
            raise FileNotFoundError(f"Compose file not found: {compose_file}")

        logger.info(f"Starting compose deployment from {deployment_dir}")
        logger.info(f"Using compose file: {compose_file}")
        logger.info(f"(This might take a minute...)")

        # Validate compose file syntax first
        try:
            self._validate_compose_file(compose_file)
        except Exception as e:
            raise self._error(f"Invalid compose file: {e}", 1)

        flags = os.environ.get(
            "ARCHI_COMPOSE_UP_FLAGS", "--build --force-recreate --always-recreate-deps"
        )
        compose_cmd = f"{self._compose(deployment_dir)} up -d {flags}"

        try:
            stdout, stderr, exit_code = self._run_streaming(
                compose_cmd, cwd=deployment_dir
            )

            if exit_code != 0:
                error_msg = f"Deployment failed with exit code {exit_code}"
                if stderr.strip():
                    error_msg += f"\nError output:\n{stderr}"
                raise DeploymentError(error_msg, exit_code, stderr)

            logger.info("Deployment started successfully")

        except KeyboardInterrupt:
            logger.warning("Deployment interrupted by user")
            raise
        except subprocess.SubprocessError as e:
            raise self._error(
                f"Failed to execute compose command: {e}", getattr(e, "returncode", 1)
            )

    def stop_deployment(self, deployment_dir: Path) -> None:
        """Stop the deployment"""
        compose_file = deployment_dir / "compose.yaml"

        if not compose_file.exists():
            raise FileNotFoundError(f"Compose file not found: {compose_file}")

        logger.info("Stopping deployment")

        compose_cmd = f"{self._compose(deployment_dir)} down"

        try:
            stdout, stderr, exit_code = self._run_streaming(
                compose_cmd, cwd=deployment_dir
            )

            if exit_code != 0:
                logger.warning(f"Stop command completed with exit code {exit_code}")
                if stderr.strip():
                    logger.warning(f"Warning output:\n{stderr}")
            else:
                logger.info("Deployment stopped successfully")

        except subprocess.SubprocessError as e:
            raise self._error(
                f"Failed to stop deployment: {e}", getattr(e, "returncode", 1)
            )

    def restart_service(
        self,
        deployment_dir: Path,
        service_name: str,
        build: bool = True,
        no_deps: bool = True,
        force_recreate: bool = True,
    ) -> None:
        """Restart a specific service using compose"""
        compose_file = deployment_dir / "compose.yaml"

        if not compose_file.exists():
            raise FileNotFoundError(f"Compose file not found: {compose_file}")

        logger.info(f"Restarting service '{service_name}'")

        try:
            self._validate_compose_file(compose_file)
        except Exception as e:
            raise self._error(f"Invalid compose file: {e}", 1)

        flags = []
        if no_deps:
            flags.append("--no-deps")
        if build:
            flags.append("--build")
        if force_recreate:
            flags.append("--force-recreate")

        flags_str = " ".join(flags)
        compose_cmd = (
            f"{self._compose(deployment_dir)} up -d {flags_str} {service_name}".strip()
        )

        try:
            stdout, stderr, exit_code = self._run_streaming(
                compose_cmd, cwd=deployment_dir
            )

            if exit_code != 0:
                error_msg = f"Restart failed with exit code {exit_code}"
                if stderr.strip():
                    error_msg += f"\nError output:\n{stderr}"
                raise DeploymentError(error_msg, exit_code, stderr)

            logger.info(f"Service '{service_name}' restarted successfully")
        except KeyboardInterrupt:
            logger.warning("Restart interrupted by user")
            raise
        except subprocess.SubprocessError as e:
            raise self._error(
                f"Failed to restart service: {e}", getattr(e, "returncode", 1)
            )

    def delete_deployment(
        self,
        deployment_name: str,
        remove_images: bool = False,
        remove_volumes: bool = False,
        remove_files: bool = True,
    ) -> None:
        """Delete a deployment and optionally clean up resources"""
        # Determine deployment directory
        import os

        from src.cli.managers.volume_manager import VolumeManager

        ARCHI_DIR = os.environ.get(
            "ARCHI_DIR", os.path.join(os.path.expanduser("~"), ".archi")
        )
        deployment_dir = Path(ARCHI_DIR) / f"archi-{deployment_name}"

        if deployment_dir.exists():
            # compose down -p <project> would not find these containers, and
            # the directory would go while they run (issue #902). Refuse first.
            foreign = self.foreign_project_containers(deployment_dir)
            if foreign:
                raise ForeignProjectError(
                    self._mask(
                        foreign_containers_message(
                            f"delete deployment '{deployment_name}'",
                            deployment_dir,
                            foreign,
                            self.use_podman,
                        )
                    ),
                    1,
                )

            # Compose lists only the images of containers that exist, so read
            # the image IDs before compose down removes the containers.
            image_ids = self._image_ids(deployment_dir) if remove_images else []

            # Stop deployment first
            try:
                self.stop_deployment(deployment_dir)
            except Exception as e:
                logger.warning(f"Could not stop deployment: {e}")

            # Remove images if requested
            if remove_images:
                try:
                    self._remove_images(deployment_dir, image_ids)
                except Exception as e:
                    logger.warning(f"Could not remove images: {e}")

            # Remove volumes if requested
            if remove_volumes:
                try:
                    volume_manager = VolumeManager(self.use_podman)
                    volume_manager.remove_deployment_volumes(
                        deployment_name, force=True
                    )
                except Exception as e:
                    logger.warning(f"Could not remove volumes: {e}")

            # Remove files if requested
            if remove_files:
                try:
                    import shutil

                    shutil.rmtree(deployment_dir)
                    logger.info(f"Removed deployment directory: {deployment_dir}")
                except Exception as e:
                    logger.warning(f"Could not remove deployment directory: {e}")
        else:
            logger.info(
                f"Deployment directory does not exist: {deployment_dir}. Cannot take down deployment."
            )

    def _validate_compose_file(self, compose_file: Path) -> None:
        """Validate compose file syntax"""
        try:
            import yaml

            with open(compose_file, "r") as f:
                yaml.safe_load(f)
        except yaml.YAMLError as e:
            raise ValueError(f"YAML syntax error in compose file: {e}")
        except Exception as e:
            raise ValueError(f"Could not read compose file: {e}")

    def _image_ids(self, deployment_dir: Path) -> list[str]:
        """Return the raw image IDs that ``images -q`` prints for the deployment.

        Compose lists only the images of containers that exist, so call this
        before ``compose down``. The IDs are raw (issue #872): use them only as
        ``rmi`` arguments, and mask them in each log line. A failed lookup
        gives no IDs and a masked WARNING.
        """
        compose_file = deployment_dir / "compose.yaml"
        if not compose_file.exists():
            return []
        images_cmd = f"{self._compose(deployment_dir)} images -q"
        try:
            stdout, stderr, exit_code = self._run_streaming(
                images_cmd, cwd=deployment_dir, raw_stdout=True
            )
        except Exception as e:
            logger.warning(f"Could not remove images: {self._mask(str(e))}")
            return []
        if exit_code != 0:
            # stderr is masked; only stdout is raw.
            logger.warning(
                f"Could not list images (exit code {exit_code}): {stderr.strip()}"
            )
            return []
        return [line.strip() for line in stdout.splitlines() if line.strip()]

    def _remove_images(
        self, deployment_dir: Path, image_ids: list[str] | None = None
    ) -> None:
        """Remove images associated with the deployment

        ``rmi`` gets the raw image IDs of ``images -q``, because a secret value
        inside an ID would otherwise turn the argument into ``[REDACTED]``
        (issue #872). Each log line shows the ID masked. With no
        ``image_ids``, the IDs come from ``_image_ids`` now, which finds none
        after ``compose down``.
        """
        if image_ids is None:
            image_ids = self._image_ids(deployment_dir)
        try:
            # Remove images
            tool = "podman" if self.use_podman else "docker"
            for image_id in image_ids:
                remove_cmd = f"{tool} rmi {image_id}"
                _, rmi_stderr, rmi_exit_code = self._run_streaming(
                    remove_cmd, cwd=deployment_dir
                )
                masked_id = self._mask(image_id)
                if rmi_exit_code != 0:
                    logger.warning(
                        f"Could not remove image {masked_id} "
                        f"(exit code {rmi_exit_code}): {rmi_stderr.strip()}"
                    )
                else:
                    logger.info(f"Removing image with id: {masked_id}")
        except Exception as e:
            logger.warning(f"Could not remove images: {self._mask(str(e))}")
