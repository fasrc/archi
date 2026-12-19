"""archi delete never prints a secret value of the deployment that it deletes (#864).

`archi delete` runs `compose down` on the deployment. `stop_deployment` logs
compose stderr at WARNING, which the default verbosity shows, and `delete`
prints the traceback and the text of any exception. Compose reads the
deployment's own `.env` and `secrets/*.txt` files, so those are the values to
mask. `CommandRunner.run_streaming` is patched, so no test starts a container.

`setup_cli_logging` calls `logging.basicConfig(force=True)`, which removes the
pytest capture handler. Its new handler writes to the stderr of `CliRunner`, so
these tests read the log lines from `result.output`.
"""

import pytest
from click.testing import CliRunner

from src.cli import cli_main
from src.cli.managers.deployment_manager import DeploymentManager
from src.cli.utils.command_runner import CommandRunner
from tests.unit.test_cli_create_dev_smoke import archi_home
from tests.unit.test_cli_secret_masking import (
    COMPOSE_STDERR,
    FAKE_KEY,
    FAKE_TOKEN,
    _write_deployment,
)

DOWN_STDERR = f"{COMPOSE_STDERR}git token {FAKE_TOKEN}\n"


@pytest.mark.parametrize("name", ["smoke", " smoke "])
def test_delete_masks_the_deployment_secrets_in_compose_down_output(
    archi_home, monkeypatch, name
):
    deployment_dir = _write_deployment(archi_home)
    commands = []

    def _run_streaming(command, cwd=None, **kwargs):
        commands.append(command)
        return "", DOWN_STDERR, 1

    monkeypatch.setattr(CommandRunner, "run_streaming", staticmethod(_run_streaming))

    result = CliRunner().invoke(cli_main.delete, ["--name", name])

    assert result.exit_code == 0, result.output
    assert len(commands) == 1 and commands[0].endswith(" down"), commands
    for value in (FAKE_KEY, FAKE_TOKEN):
        assert value not in result.output, result.output
    assert "Warning output:" in result.output, result.output
    assert result.output.count("[REDACTED]") == 2, result.output
    assert not deployment_dir.exists(), "delete must still remove the directory"


def test_delete_masks_an_exception_text_and_its_traceback(archi_home, monkeypatch):
    _write_deployment(archi_home)

    def _raise(self, deployment_name, **kwargs):
        raise RuntimeError(f"unexpected failure near {FAKE_KEY}")

    monkeypatch.setattr(DeploymentManager, "delete_deployment", _raise)

    result = CliRunner().invoke(cli_main.delete, ["--name", "smoke"])

    assert result.exit_code != 0, result.output
    assert FAKE_KEY not in result.output, result.output
    assert "Traceback (most recent call last)" in result.output, result.output
    assert "unexpected failure near [REDACTED]" in result.output, result.output


@pytest.mark.parametrize("args", [["--list"], []])
def test_delete_without_a_name_reads_no_secret_file(archi_home, monkeypatch, args):
    """--list and a missing --name end before the name is known.

    They read no secret file and build the manager with no values, as before
    this change, and the except block works when no value was read.
    """
    _write_deployment(archi_home)
    reads = []
    built = []
    original_init = DeploymentManager.__init__

    def _recording_init(self, use_podman=False, secret_values=()):
        built.append(tuple(secret_values))
        original_init(self, use_podman=use_podman, secret_values=secret_values)

    monkeypatch.setattr(
        cli_main, "deployment_secret_values", lambda path: reads.append(path) or ()
    )
    monkeypatch.setattr(DeploymentManager, "__init__", _recording_init)

    result = CliRunner().invoke(cli_main.delete, args)

    assert reads == [], reads
    assert built == [()], built
    assert result.exception is None or isinstance(result.exception, SystemExit), repr(
        result.exception
    )
