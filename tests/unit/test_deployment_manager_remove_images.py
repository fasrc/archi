"""Tests for the image IDs that DeploymentManager._remove_images uses (issue #872).

`archi delete --rmi` gives the deployment's secret values to the manager
(issue #864). The `rmi` argument must be the raw image ID from
`compose images -q`, not an ID from masked output, and every log line must
stay masked.
"""

import logging
import shlex
import sys

import pytest

from src.cli.managers import deployment_manager as dm_module
from src.cli.managers.deployment_manager import DeploymentManager
from src.cli.utils.command_runner import CommandRunner
from src.cli.utils.redaction import mask_secret_values
from tests.unit.test_deployment_manager_foreign_project import lookup_commands

# A short hex value (12 characters) that occurs inside an image ID.
SECRET = "0123456789ab"
IMAGE_ID = "sha256:0123456789abcdef"
MASKED_ID = "sha256:[REDACTED]cdef"
OTHER_ID = "sha256:fedcba9876543210"
RMI_STDERR = f"Error: No such image: {IMAGE_ID}\n"
RUNNER_LOGGER = "src.cli.utils.command_runner"


@pytest.fixture
def deployment_dir(tmp_path):
    directory = tmp_path / "archi-smoke"
    directory.mkdir()
    (directory / "compose.yaml").write_text("services:\n  chatbot: {}\n")
    return directory


def _patch_runner(
    monkeypatch, *, images_stdout=f"{IMAGE_ID}\n", rmi_exit_code=0, rmi_error=None
):
    """Patch run_streaming with a fake that masks as the real runner does.

    ``images -q`` prints ``images_stdout``. The fake masks the returned
    stdout unless the caller passes ``raw_stdout=True``, and always masks the
    returned stderr. A failed ``rmi`` prints RMI_STDERR. It records each call.
    """
    calls = []

    def _run_streaming(
        command,
        cwd=None,
        *,
        redact=(),
        raw_stdout=False,
        encoding=None,
        log_stdout=True,
        timeout=None,
    ):
        calls.append({"command": command, "redact": redact, "raw_stdout": raw_stdout})
        if command.endswith(" images -q"):
            stdout, stderr, exit_code = images_stdout, "", 0
        elif rmi_error is not None:
            raise rmi_error
        elif rmi_exit_code:
            stdout, stderr, exit_code = "", RMI_STDERR, rmi_exit_code
        else:
            stdout, stderr, exit_code = f"Deleted: {IMAGE_ID}\n", "", 0
        if not raw_stdout:
            stdout = mask_secret_values(stdout, redact)
        return stdout, mask_secret_values(stderr, redact), exit_code

    monkeypatch.setattr(CommandRunner, "run_streaming", staticmethod(_run_streaming))
    return calls


def _messages(caplog, level=None):
    return [
        record.getMessage()
        for record in caplog.records
        if level is None or record.levelno == level
    ]


@pytest.mark.parametrize(
    ("use_podman", "tool"),
    [(False, "docker"), (True, "podman")],
    ids=["docker", "podman"],
)
def test_rmi_gets_the_raw_image_id(deployment_dir, monkeypatch, use_podman, tool):
    # A blank line between the IDs is skipped.
    images_stdout = f"{IMAGE_ID}\n\n  {OTHER_ID}  \n"
    calls = _patch_runner(monkeypatch, images_stdout=images_stdout)
    manager = DeploymentManager(use_podman=use_podman, secret_values=[SECRET])

    manager._remove_images(deployment_dir)

    assert [call["command"] for call in calls[1:]] == [
        f"{tool} rmi {IMAGE_ID}",
        f"{tool} rmi {OTHER_ID}",
    ]
    # Only `images -q` asks for raw stdout; every call still passes the values.
    assert [call["raw_stdout"] for call in calls] == [True, False, False]
    assert all(call["redact"] == (SECRET,) for call in calls), calls


def test_a_removed_image_logs_only_masked_lines(deployment_dir, monkeypatch, caplog):
    _patch_runner(monkeypatch)
    caplog.set_level(logging.DEBUG, logger=dm_module.__name__)

    DeploymentManager(secret_values=[SECRET])._remove_images(deployment_dir)

    messages = _messages(caplog)
    assert f"Removing image with id: {MASKED_ID}" in messages, messages
    assert _messages(caplog, logging.WARNING) == []
    assert not any(SECRET in m for m in messages), messages


def test_a_failed_rmi_logs_a_masked_warning(deployment_dir, monkeypatch, caplog):
    _patch_runner(monkeypatch, rmi_exit_code=1)
    caplog.set_level(logging.DEBUG, logger=dm_module.__name__)

    DeploymentManager(secret_values=[SECRET])._remove_images(deployment_dir)

    assert _messages(caplog, logging.WARNING) == [
        f"Could not remove image {MASKED_ID} (exit code 1): "
        f"Error: No such image: {MASKED_ID}"
    ]
    messages = _messages(caplog)
    assert not any("Removing image with id" in m for m in messages), messages
    assert not any(SECRET in m for m in messages), messages


def test_an_exception_text_is_masked(deployment_dir, monkeypatch, caplog):
    _patch_runner(monkeypatch, rmi_error=RuntimeError(f"rmi failed for {IMAGE_ID}"))
    caplog.set_level(logging.DEBUG, logger=dm_module.__name__)

    DeploymentManager(secret_values=[SECRET])._remove_images(deployment_dir)

    assert _messages(caplog, logging.WARNING) == [
        f"Could not remove images: rmi failed for {MASKED_ID}"
    ]
    assert not any(SECRET in m for m in _messages(caplog))


def test_manager_raw_stdout_keeps_stderr_masked(deployment_dir, monkeypatch):
    seen = []

    def _run_streaming(
        command,
        cwd=None,
        *,
        redact=(),
        raw_stdout=False,
        encoding=None,
        log_stdout=True,
        timeout=None,
    ):
        seen.append(raw_stdout)
        return f"out {SECRET}\n", f"err {SECRET}\n", 0

    monkeypatch.setattr(CommandRunner, "run_streaming", staticmethod(_run_streaming))
    manager = DeploymentManager(secret_values=[SECRET])

    raw = manager._run_streaming("docker compose ps", deployment_dir, raw_stdout=True)
    masked = manager._run_streaming("docker compose ps", deployment_dir)

    assert raw == (f"out {SECRET}\n", "err [REDACTED]\n", 0)
    assert masked == ("out [REDACTED]\n", "err [REDACTED]\n", 0)
    assert seen == [True, False]


def test_command_runner_raw_stdout_masks_the_log_and_stderr(caplog):
    # A real child process. The value is also in the command text.
    code = f"import sys; print('id {SECRET}'); print('err {SECRET}', file=sys.stderr)"
    command = f"{shlex.quote(sys.executable)} -c {shlex.quote(code)}"
    caplog.set_level(logging.DEBUG, logger=RUNNER_LOGGER)

    result = CommandRunner.run_streaming(command, redact=[SECRET], raw_stdout=True)

    assert result == (f"id {SECRET}\n", "err [REDACTED]\n", 0)
    messages = _messages(caplog)
    assert any(m.startswith("Executing command:") for m in messages), messages
    assert "id [REDACTED]" in messages, messages
    assert "err [REDACTED]" in messages, messages
    assert not any(SECRET in m for m in messages), messages


def _patch_compose(monkeypatch, *, images_exit_code=0, images_error=None):
    """Patch run_streaming with a fake compose that has a container until `down`.

    As Docker Compose does, ``images -q`` lists only the images of containers
    that exist, so after ``down`` it prints nothing (PR #879 review). The fake
    returns the commands in the order of the calls.
    """
    calls = []
    containers = [IMAGE_ID]

    def _run_streaming(
        command,
        cwd=None,
        *,
        redact=(),
        raw_stdout=False,
        encoding=None,
        log_stdout=True,
        timeout=None,
    ):
        calls.append(command)
        stdout, stderr, exit_code = "", "", 0
        if command.endswith(" images -q"):
            if images_error is not None:
                raise images_error
            stdout = "".join(f"{image_id}\n" for image_id in containers)
            exit_code = images_exit_code
            if exit_code:
                stderr = f"Error: lookup failed for {IMAGE_ID}\n"
        elif command.endswith(" down"):
            containers.clear()
        elif " ps -a " in command:
            stdout = ""  # the #902 lookup: no container of another project
        else:
            stdout = f"Deleted: {IMAGE_ID}\n"
        if not raw_stdout:
            stdout = mask_secret_values(stdout, redact)
        return stdout, mask_secret_values(stderr, redact), exit_code

    monkeypatch.setattr(CommandRunner, "run_streaming", staticmethod(_run_streaming))
    return calls


def test_delete_reads_the_image_ids_before_compose_down(deployment_dir, monkeypatch):
    calls = _patch_compose(monkeypatch)
    monkeypatch.setenv("ARCHI_DIR", str(deployment_dir.parent))
    manager = DeploymentManager(secret_values=[SECRET])
    compose = (
        f"{manager.compose_tool} -f {deployment_dir / 'compose.yaml'} -p archi-smoke"
    )

    manager.delete_deployment("smoke", remove_images=True, remove_files=False)

    assert calls == [
        *lookup_commands("docker", deployment_dir),
        f"{compose} images -q",
        f"{compose} down",
        f"docker rmi {IMAGE_ID}",
    ]


@pytest.mark.parametrize(
    ("images_exit_code", "images_error", "warnings"),
    [
        (
            1,
            None,
            [
                "Could not list images (exit code 1): "
                f"Error: lookup failed for {MASKED_ID}"
            ],
        ),
        (
            0,
            RuntimeError(f"images failed for {IMAGE_ID}"),
            [f"Could not remove images: images failed for {MASKED_ID}"],
        ),
    ],
    ids=["exit-code", "exception"],
)
def test_a_failed_image_lookup_still_stops_the_deployment(
    deployment_dir, monkeypatch, caplog, images_exit_code, images_error, warnings
):
    calls = _patch_compose(
        monkeypatch, images_exit_code=images_exit_code, images_error=images_error
    )
    monkeypatch.setenv("ARCHI_DIR", str(deployment_dir.parent))
    caplog.set_level(logging.DEBUG, logger=dm_module.__name__)
    manager = DeploymentManager(secret_values=[SECRET])
    compose = (
        f"{manager.compose_tool} -f {deployment_dir / 'compose.yaml'} -p archi-smoke"
    )

    manager.delete_deployment("smoke", remove_images=True, remove_files=False)

    assert calls == [
        *lookup_commands("docker", deployment_dir),
        f"{compose} images -q",
        f"{compose} down",
    ]
    assert _messages(caplog, logging.WARNING) == warnings
    assert not any(SECRET in m for m in _messages(caplog))


def test_no_compose_file_gives_no_image_ids(tmp_path, monkeypatch):
    calls = _patch_compose(monkeypatch)

    assert DeploymentManager(secret_values=[SECRET])._image_ids(tmp_path) == []
    assert calls == []
