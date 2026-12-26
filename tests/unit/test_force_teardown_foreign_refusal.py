"""The --force teardown does not swallow a foreign-project refusal (#902, PR #904).

`create --force` and `evaluate --force` check for containers in another compose
project twice: early, in `handle_existing_deployment`, and again in the
teardown, where `delete_deployment` runs the same lookup. A lookup that fails
only warns, so if the early lookup fails and the teardown lookup finds a
foreign container, the teardown refuses. `remove_existing_deployment` catches
every teardown error as a warning, so before this fix it swallowed that
refusal, and `create` then wrote its files over the old directory while the
foreign containers ran. The refusal now propagates; other teardown errors are
still only a warning.

`setup_cli_logging` calls `logging.basicConfig(force=True)`, so `caplog` gets
no records in a CLI test. The CLI test reads `result.output`.
"""

from typing import List

import pytest
from click.testing import CliRunner

from src.cli import cli_main
from src.cli.managers.deployment_manager import (
    DeploymentError,
    DeploymentManager,
    ForeignProjectError,
)
from src.cli.managers.secrets_manager import SecretsManager
from src.cli.managers.templates_manager import TemplateManager
from src.cli.managers.volume_manager import VolumeManager
from src.cli.utils.command_runner import CommandRunner
from src.cli.utils.helpers import remove_existing_deployment
from tests.unit.test_cli_create_dev_smoke import (
    EXAMPLE_CONFIG,
    archi_home,
    env_file,
)
from tests.unit.test_deployment_manager_foreign_project import (
    FOREIGN,
    _assert_refusal,
    _deployment,
    archi_dir,
    lookup_commands,
    ps_output,
    runner,
)
from tests.unit.test_render_preflight import _satisfied_base_images


def test_the_teardown_refusal_propagates_and_removes_nothing(archi_dir, runner):
    directory = _deployment(archi_dir / "archi-alpha")
    runner["ps"][str(directory)] = FOREIGN

    with pytest.raises(ForeignProjectError) as error:
        remove_existing_deployment(
            directory, "alpha", force=True, dry=False, use_podman=False
        )

    _assert_refusal(str(error.value), directory, "docker")
    assert isinstance(error.value, DeploymentError)
    assert runner["calls"] == lookup_commands("docker", directory)
    assert (directory / "marker.txt").read_text() == "pre-existing deployment\n"


def test_another_teardown_error_is_still_only_a_warning(archi_dir, monkeypatch):
    # The control: only the foreign-project refusal propagates.
    directory = _deployment(archi_dir / "archi-alpha")

    def _fail(self, **kwargs):
        raise DeploymentError("compose down failed", 1)

    monkeypatch.setattr(DeploymentManager, "delete_deployment", _fail)

    remove_existing_deployment(
        directory, "alpha", force=True, dry=False, use_podman=False
    )


def _flaky_engine(monkeypatch, failures, directory):
    """Fail the first `failures` ps lookups, then answer FOREIGN for `directory`.

    Each call is recorded.
    """
    calls: List[str] = []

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
        if " ps -a " in command:
            if sum(" ps -a " in c for c in calls) <= failures:
                return "", "Cannot connect to the Docker daemon", 1
            return ps_output(command, {str(directory): FOREIGN}), "", 0
        return "", "", 0

    monkeypatch.setattr(CommandRunner, "run_streaming", staticmethod(_run_streaming))
    return calls


def test_create_force_stops_when_only_the_teardown_lookup_finds_a_container(
    env_file, archi_home, monkeypatch
):
    if not EXAMPLE_CONFIG.exists():
        pytest.skip(f"missing {EXAMPLE_CONFIG}")
    directory = _deployment(archi_home / "archi-smoke")
    # Each lookup of the early check fails (it runs one, issue #907).
    early = lookup_commands("docker", directory)
    calls = _flaky_engine(monkeypatch, len(early), directory)

    _satisfied_base_images(monkeypatch)
    monkeypatch.setattr(cli_main, "check_docker_available", lambda: True)
    monkeypatch.setattr(TemplateManager, "_probe_port", lambda self, port: None)
    monkeypatch.setattr(
        TemplateManager, "preflight_render", lambda self, *a, **kw: None
    )
    monkeypatch.setattr(
        VolumeManager, "create_required_volumes", lambda self, *a, **kw: None
    )
    later: List[str] = []
    for owner, name in [
        (VolumeManager, "stage_local_files"),
        (SecretsManager, "write_secrets_to_files"),
        (TemplateManager, "prepare_deployment_files"),
        (DeploymentManager, "start_deployment"),
    ]:
        monkeypatch.setattr(
            owner, name, lambda self, *a, _name=name, **kw: later.append(_name)
        )

    result = CliRunner().invoke(
        cli_main.create,
        ["--force", "-n", "smoke", "-c", str(EXAMPLE_CONFIG)]
        + ["-e", str(env_file), "--services", "chatbot", "--hostmode"],
    )

    assert result.exit_code == 1, result.output
    assert "Refusing to delete deployment 'smoke': " in result.output, result.output
    _assert_refusal(result.output, directory, "docker")
    assert later == [], f"{later}\noutput:\n{result.output}"
    assert calls == 2 * lookup_commands("docker", directory), calls
    assert (directory / "marker.txt").read_text() == "pre-existing deployment\n"
