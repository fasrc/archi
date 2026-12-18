"""Tests for the secret-value mask in DeploymentManager (issue #862).

`CommandRunner.run_streaming` is patched to return compose output that quotes
a fake secret, so no test starts a container.
"""

import logging
import subprocess
import traceback

import pytest

from src.cli.managers import deployment_manager as dm_module
from src.cli.managers.deployment_manager import DeploymentError, DeploymentManager
from src.cli.utils.command_runner import CommandRunner

FAKE_KEY = "sk-test-FAKE-0123456789"
COMPOSE_STDERR = (
    "service chatbot: env OPENAI_API_KEY=" + FAKE_KEY + "\nError: exit status 1\n"
)


@pytest.fixture
def deployment_dir(tmp_path):
    directory = tmp_path / "archi-smoke"
    directory.mkdir()
    (directory / "compose.yaml").write_text("services:\n  chatbot: {}\n")
    return directory


@pytest.fixture
def compose_fails(monkeypatch):
    """Patch run_streaming to fail with stderr that quotes the fake secret."""
    calls = []

    def _run_streaming(command, cwd=None, **kwargs):
        calls.append({"command": command, "cwd": cwd, **kwargs})
        return "", COMPOSE_STDERR, 1

    monkeypatch.setattr(CommandRunner, "run_streaming", staticmethod(_run_streaming))
    return calls


def _assert_masked(error):
    assert FAKE_KEY not in str(error)
    assert FAKE_KEY not in error.stderr
    assert "[REDACTED]" in str(error)
    assert "[REDACTED]" in error.stderr


def test_start_deployment_masks_the_error_message_and_stderr(
    deployment_dir, compose_fails
):
    manager = DeploymentManager(secret_values=[FAKE_KEY])

    with pytest.raises(DeploymentError) as excinfo:
        manager.start_deployment(deployment_dir)

    _assert_masked(excinfo.value)
    assert excinfo.value.exit_code == 1


def test_restart_service_masks_the_error_message_and_stderr(
    deployment_dir, compose_fails
):
    manager = DeploymentManager(secret_values=[FAKE_KEY])

    with pytest.raises(DeploymentError) as excinfo:
        manager.restart_service(deployment_dir, "chatbot")

    _assert_masked(excinfo.value)
    assert excinfo.value.exit_code == 1


def test_every_compose_call_passes_the_values_to_command_runner(
    deployment_dir, compose_fails
):
    manager = DeploymentManager(secret_values=[FAKE_KEY, "short"])

    with pytest.raises(DeploymentError):
        manager.start_deployment(deployment_dir)
    with pytest.raises(DeploymentError):
        manager.restart_service(deployment_dir, "chatbot")
    manager.stop_deployment(deployment_dir)

    assert len(compose_fails) == 3
    for call in compose_fails:
        assert call["redact"] == (FAKE_KEY,), call


def test_stop_deployment_logs_masked_stderr(deployment_dir, compose_fails, caplog):
    caplog.set_level(logging.WARNING, logger=dm_module.__name__)
    manager = DeploymentManager(secret_values=[FAKE_KEY])

    manager.stop_deployment(deployment_dir)

    messages = [record.getMessage() for record in caplog.records]
    assert any("[REDACTED]" in m for m in messages), messages
    assert not any(FAKE_KEY in m for m in messages), messages


def test_without_secret_values_the_error_is_unchanged(deployment_dir, compose_fails):
    manager = DeploymentManager()

    with pytest.raises(DeploymentError) as excinfo:
        manager.start_deployment(deployment_dir)

    assert str(excinfo.value) == (
        "Deployment failed with exit code 1\nError output:\n" + COMPOSE_STDERR
    )
    assert excinfo.value.stderr == COMPOSE_STDERR
    assert compose_fails[0]["redact"] == ()


@pytest.mark.parametrize(
    "call",
    [
        pytest.param(lambda m, d: m.start_deployment(d), id="start_deployment"),
        pytest.param(lambda m, d: m.stop_deployment(d), id="stop_deployment"),
        pytest.param(
            lambda m, d: m.restart_service(d, "chatbot"), id="restart_service"
        ),
    ],
)
def test_a_subprocess_error_is_masked(deployment_dir, monkeypatch, call):
    def _run_streaming(command, cwd=None, **kwargs):
        raise subprocess.TimeoutExpired(cmd=f"compose up {FAKE_KEY}", timeout=1)

    monkeypatch.setattr(CommandRunner, "run_streaming", staticmethod(_run_streaming))
    manager = DeploymentManager(secret_values=[FAKE_KEY])

    with pytest.raises(DeploymentError) as excinfo:
        call(manager, deployment_dir)

    assert FAKE_KEY not in str(excinfo.value)
    assert "[REDACTED]" in str(excinfo.value)
    # An uncaught error (archi restart) prints its whole chain.
    assert FAKE_KEY not in "".join(traceback.format_exception(excinfo.value))


def test_without_secret_values_a_raised_error_keeps_its_chain(
    deployment_dir, monkeypatch
):
    def _run_streaming(command, cwd=None, **kwargs):
        raise subprocess.TimeoutExpired(cmd="compose up", timeout=1)

    monkeypatch.setattr(CommandRunner, "run_streaming", staticmethod(_run_streaming))

    with pytest.raises(DeploymentError) as excinfo:
        DeploymentManager().start_deployment(deployment_dir)

    assert isinstance(excinfo.value.__context__, subprocess.TimeoutExpired)
    assert excinfo.value.__suppress_context__ is False


@pytest.mark.parametrize(
    "call",
    [
        pytest.param(lambda m, d: m.start_deployment(d), id="start_deployment"),
        pytest.param(
            lambda m, d: m.restart_service(d, "chatbot"), id="restart_service"
        ),
    ],
)
def test_an_invalid_compose_file_error_is_masked(tmp_path, compose_fails, call):
    # PyYAML names the file in its error, so a value in the path reaches the
    # message. This stands in for any secret text in the YAML error.
    directory = tmp_path / f"archi-{FAKE_KEY}"
    directory.mkdir()
    (directory / "compose.yaml").write_text("services: [chatbot\n")
    manager = DeploymentManager(secret_values=[FAKE_KEY])

    with pytest.raises(DeploymentError) as excinfo:
        call(manager, directory)

    assert str(excinfo.value).startswith("Invalid compose file:")
    assert FAKE_KEY not in str(excinfo.value)
    assert FAKE_KEY not in "".join(traceback.format_exception(excinfo.value))
    assert compose_fails == []


def test_remove_images_passes_the_values_and_reads_the_image_ids(
    deployment_dir, monkeypatch
):
    calls = []

    def _run_streaming(command, cwd=None, **kwargs):
        calls.append((command, kwargs.get("redact")))
        if command.endswith("images -q"):
            return "img-one\nimg-two\n", "", 0
        return "", "", 0

    monkeypatch.setattr(CommandRunner, "run_streaming", staticmethod(_run_streaming))
    manager = DeploymentManager(secret_values=[FAKE_KEY])

    manager._remove_images(deployment_dir)

    assert [command for command, _ in calls[1:]] == [
        "docker rmi img-one",
        "docker rmi img-two",
    ]
    assert all(redact == (FAKE_KEY,) for _, redact in calls), calls


def test_run_streaming_masks_both_streams_from_any_runner(deployment_dir, monkeypatch):
    # The manager masks again on its own, so a runner that returns raw text
    # (a patched one, as here) still gives masked stdout and stderr.
    def _run_streaming(command, cwd=None, **kwargs):
        return f"out {FAKE_KEY}\n", f"err {FAKE_KEY}\n", 0

    monkeypatch.setattr(CommandRunner, "run_streaming", staticmethod(_run_streaming))
    manager = DeploymentManager(secret_values=[FAKE_KEY])

    result = manager._run_streaming("docker compose ps", cwd=deployment_dir)

    assert result == ("out [REDACTED]\n", "err [REDACTED]\n", 0)
