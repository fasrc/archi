"""archi create, evaluate and restart never print a secret value from compose output (#862).

`CommandRunner.run_streaming` is patched to fail with compose stderr that
quotes a fake secret, so no test starts a container. Each create and evaluate
test also records the `DeploymentError` that `start_deployment` raises, which
proves that the command gave its secret values to the `DeploymentManager`
(the message guard in `cli_main` alone would also hide the value from the
output).
"""

import logging

import pytest
import yaml
from click.testing import CliRunner

from src.cli import cli_main
from src.cli.managers.deployment_manager import DeploymentError, DeploymentManager
from src.cli.managers.templates_manager import TemplateManager
from src.cli.managers.volume_manager import VolumeManager
from src.cli.utils.command_runner import CommandRunner
from src.cli.utils.helpers import remove_existing_deployment
from tests.unit.test_cli_create_dev_smoke import (
    EXAMPLE_CONFIG,
    REPO_ROOT,
    archi_home,
    benchmark_config,
    satisfied_base_images,
)

FAKE_KEY = "sk-test-FAKE-0123456789"
FAKE_TOKEN = "ghp-test-FAKE-token-abcdef"
COMPOSE_STDERR = f"service chatbot: OPENAI_API_KEY={FAKE_KEY}\nError: exit 1\n"
CREATE_ARGS = ["-n", "smoke", "--services", "chatbot", "--hostmode"]


@pytest.fixture
def secret_env_file(tmp_path):
    path = tmp_path / "fake-secrets.env"
    path.write_text(
        f"OPENAI_API_KEY={FAKE_KEY}\n"
        "PG_PASSWORD=test-pg-password\n"
        "HUGGING_FACE_HUB_TOKEN=test-hf\n"
        "GIT_USERNAME=test-git\n"
        "GIT_TOKEN=test-git\n"
    )
    return path


@pytest.fixture
def deploy_reaches_compose(monkeypatch):
    """Stub every host step of create and evaluate up to `compose up`.

    `prepare_deployment_files` writes a minimal compose.yaml, so
    `start_deployment` runs for real until `run_streaming`, which fails with
    stderr that quotes FAKE_KEY. Returns the list of errors that
    `start_deployment` raised.
    """
    monkeypatch.setattr(cli_main, "check_docker_available", lambda: True)
    monkeypatch.setattr(
        cli_main, "preflight_benchmark_configs", lambda configs: ([], [])
    )
    monkeypatch.setattr(TemplateManager, "preflight_render", lambda *a, **kw: None)
    monkeypatch.setattr(VolumeManager, "stage_local_files", lambda *a, **kw: None)

    def _prepare(self, plan, config_manager, secrets_manager, **options):
        (plan.base_dir / "compose.yaml").write_text("services:\n  chatbot: {}\n")

    monkeypatch.setattr(TemplateManager, "prepare_deployment_files", _prepare)

    def _run_streaming(command, cwd=None, **kwargs):
        return "", COMPOSE_STDERR, 1

    monkeypatch.setattr(CommandRunner, "run_streaming", staticmethod(_run_streaming))

    raised = []
    original_start = DeploymentManager.start_deployment

    def _recording_start(self, deployment_dir):
        try:
            return original_start(self, deployment_dir)
        except Exception as exc:
            raised.append(exc)
            raise

    monkeypatch.setattr(DeploymentManager, "start_deployment", _recording_start)
    return raised


def _assert_masked_output(result):
    assert result.exit_code != 0, result.output
    assert FAKE_KEY not in result.output, result.output
    assert "[REDACTED]" in result.output, result.output


def _assert_masked_deployment_error(raised):
    assert len(raised) == 1, raised
    error = raised[0]
    assert isinstance(error, DeploymentError), repr(error)
    assert FAKE_KEY not in str(error)
    assert FAKE_KEY not in error.stderr
    assert "[REDACTED]" in error.stderr


def test_create_failed_deploy_message_hides_the_secret(
    archi_home, secret_env_file, deploy_reaches_compose
):
    result = CliRunner().invoke(
        cli_main.create,
        CREATE_ARGS + ["-c", str(EXAMPLE_CONFIG), "-e", str(secret_env_file)],
    )

    _assert_masked_output(result)
    _assert_masked_deployment_error(deploy_reaches_compose)


def test_evaluate_failed_deploy_message_hides_the_secret(
    archi_home, secret_env_file, benchmark_config, deploy_reaches_compose
):
    result = CliRunner().invoke(
        cli_main.evaluate,
        ["-n", "smoke", "-c", str(benchmark_config), "-e", str(secret_env_file)],
    )

    _assert_masked_output(result)
    assert "Failed due to the following exception:" in result.output
    _assert_masked_deployment_error(deploy_reaches_compose)


@pytest.fixture
def start_raises_with_secret(monkeypatch, deploy_reaches_compose):
    """start_deployment raises an error that is not masked by DeploymentManager."""

    def _raise(self, deployment_dir):
        raise RuntimeError(f"unexpected failure near {FAKE_KEY}")

    monkeypatch.setattr(DeploymentManager, "start_deployment", _raise)


@pytest.mark.parametrize("verbosity", ["3", "4"])
def test_create_masks_any_exception_text_and_its_traceback(
    archi_home, secret_env_file, start_raises_with_secret, verbosity
):
    result = CliRunner().invoke(
        cli_main.create,
        CREATE_ARGS
        + ["-c", str(EXAMPLE_CONFIG), "-e", str(secret_env_file), "-v", verbosity],
    )

    _assert_masked_output(result)
    assert "unexpected failure near [REDACTED]" in result.output
    if verbosity == "4":
        assert "Traceback (most recent call last)" in result.output


@pytest.mark.parametrize("verbosity", ["3", "4"])
def test_evaluate_masks_any_exception_text_and_its_traceback(
    archi_home, secret_env_file, benchmark_config, start_raises_with_secret, verbosity
):
    result = CliRunner().invoke(
        cli_main.evaluate,
        [
            "-n",
            "smoke",
            "-c",
            str(benchmark_config),
            "-e",
            str(secret_env_file),
            "-v",
            verbosity,
        ],
    )

    _assert_masked_output(result)
    assert "unexpected failure near [REDACTED]" in result.output
    if verbosity == "4":
        assert "Traceback (most recent call last)" in result.output


def _write_deployment(archi_home):
    deployment_dir = archi_home / "archi-smoke"
    (deployment_dir / "secrets").mkdir(parents=True)
    (deployment_dir / "compose.yaml").write_text(
        yaml.safe_dump({"services": {"chatbot": {}, "postgres": {}}})
    )
    (deployment_dir / ".env").write_text(f"OPENAI_API_KEY={FAKE_KEY}\n")
    (deployment_dir / "secrets" / "git_token.txt").write_text(FAKE_TOKEN)
    return deployment_dir


def test_restart_without_env_file_masks_the_deployment_secrets(archi_home, monkeypatch):
    """The restart branch with no --config and no --env-file builds no SecretsManager.

    The values come from the deployment's own .env and secrets/ files, which
    are the files that compose reads.
    """
    _write_deployment(archi_home)
    monkeypatch.setattr(cli_main, "check_docker_available", lambda: True)

    def _run_streaming(command, cwd=None, **kwargs):
        return "", f"{COMPOSE_STDERR}git token {FAKE_TOKEN}\n", 1

    monkeypatch.setattr(CommandRunner, "run_streaming", staticmethod(_run_streaming))

    result = CliRunner().invoke(
        cli_main.restart, ["--name", "smoke", "--service", "chatbot", "--no-build"]
    )

    error = result.exception
    assert isinstance(error, DeploymentError), repr(error)
    for value in (FAKE_KEY, FAKE_TOKEN):
        assert value not in str(error)
        assert value not in error.stderr
        assert value not in result.output
    assert error.stderr.count("[REDACTED]") == 2


def test_force_teardown_masks_the_old_deployment_secrets(
    archi_home, monkeypatch, caplog
):
    """create --force and evaluate --force run `compose down` on the old deployment.

    stop_deployment logs compose stderr at WARNING, which the default verbosity
    shows. The values come from the old deployment's own .env and secrets/.
    """
    deployment_dir = _write_deployment(archi_home)

    def _run_streaming(command, cwd=None, **kwargs):
        if " ps -a " in command:
            return "", "", 0  # the #902 lookup finds no container
        return "", f"{COMPOSE_STDERR}git token {FAKE_TOKEN}\n", 1

    monkeypatch.setattr(CommandRunner, "run_streaming", staticmethod(_run_streaming))
    caplog.set_level(logging.INFO)

    remove_existing_deployment(
        deployment_dir, "smoke", force=True, dry=False, use_podman=False
    )

    messages = [record.getMessage() for record in caplog.records]
    for value in (FAKE_KEY, FAKE_TOKEN):
        assert not any(value in m for m in messages), messages
    assert any("[REDACTED]" in m for m in messages), messages
    assert not deployment_dir.exists(), "the teardown must still remove the directory"


OLD_KEY = "sk-test-OLD-9876543210"


@pytest.fixture
def restart_with_config_reaches_compose(archi_home, monkeypatch):
    """Stub the restart steps that need a matching deployed config or a runtime.

    The deployment has a rendered config, and the compose stderr of a failed
    restart quotes FAKE_KEY and FAKE_TOKEN. Returns the deployment directory.
    """
    deployment_dir = _write_deployment(archi_home)
    (deployment_dir / "configs").mkdir()
    (deployment_dir / "configs" / "smoke.yaml").write_text("name: smoke\n")
    monkeypatch.chdir(REPO_ROOT)
    monkeypatch.setattr(cli_main, "check_docker_available", lambda: True)
    monkeypatch.setattr(
        cli_main, "_validate_non_chatbot_sections", lambda *a, **kw: None
    )
    monkeypatch.setattr(
        cli_main.ConfigurationManager, "validate_configs", lambda *a, **kw: None
    )
    monkeypatch.setattr(
        TemplateManager, "prepare_deployment_files", lambda *a, **kw: None
    )

    def _run_streaming(command, cwd=None, **kwargs):
        return "", f"{COMPOSE_STDERR}git token {FAKE_TOKEN}\n", 1

    monkeypatch.setattr(CommandRunner, "run_streaming", staticmethod(_run_streaming))
    return deployment_dir


def _assert_restart_masked(result, values):
    error = result.exception
    assert isinstance(error, DeploymentError), (repr(error), result.output)
    for value in values:
        assert value not in str(error)
        assert value not in error.stderr
        assert value not in result.output
    assert "[REDACTED]" in error.stderr


def test_restart_with_config_and_env_file_masks_the_new_values(
    restart_with_config_reaches_compose, secret_env_file
):
    """--config with --env-file rewrites .env before the restart (design D6).

    The deployment's old .env holds OLD_KEY; the --env-file holds FAKE_KEY, the
    value that compose quotes. The values must be read after the rewrite. The
    rewrite also replaces secrets/git_token.txt with the --env-file's GIT_TOKEN,
    so compose can no longer read FAKE_TOKEN and only FAKE_KEY is checked.
    """
    deployment_dir = restart_with_config_reaches_compose
    (deployment_dir / ".env").write_text(f"OPENAI_API_KEY={OLD_KEY}\n")

    result = CliRunner().invoke(
        cli_main.restart,
        [
            "--name",
            "smoke",
            "--no-build",
            "--config",
            str(EXAMPLE_CONFIG),
            "--env-file",
            str(secret_env_file),
        ],
    )

    _assert_restart_masked(result, [FAKE_KEY])
    assert f"OPENAI_API_KEY={FAKE_KEY}" in (deployment_dir / ".env").read_text()


def test_restart_with_config_without_env_file_masks_the_deployment_values(
    restart_with_config_reaches_compose,
):
    """--config without --env-file loads the dummy env file, not the deployment's."""
    result = CliRunner().invoke(
        cli_main.restart,
        ["--name", "smoke", "--no-build", "--config", str(EXAMPLE_CONFIG)],
    )

    _assert_restart_masked(result, [FAKE_KEY, FAKE_TOKEN])
