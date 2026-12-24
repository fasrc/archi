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
from src.cli.managers.volume_manager import VolumeManager
from src.cli.utils.command_runner import CommandRunner
from tests.unit.test_cli_create_dev_smoke import archi_home
from tests.unit.test_cli_secret_masking import (
    COMPOSE_STDERR,
    FAKE_KEY,
    FAKE_TOKEN,
    _write_deployment,
)

DOWN_STDERR = f"{COMPOSE_STDERR}git token {FAKE_TOKEN}\n"


def test_delete_masks_the_deployment_secrets_in_compose_down_output(
    archi_home, monkeypatch
):
    deployment_dir = _write_deployment(archi_home)
    commands = []

    def _run_streaming(command, cwd=None, **kwargs):
        commands.append(command)
        if " ps -a " in command:
            return "", "", 0  # the #902 lookup finds no container
        return "", DOWN_STDERR, 1

    monkeypatch.setattr(CommandRunner, "run_streaming", staticmethod(_run_streaming))

    result = CliRunner().invoke(cli_main.delete, ["--name", "smoke"])

    assert result.exit_code == 0, result.output
    assert len(commands) == 2, commands
    assert " ps -a " in commands[0] and commands[1].endswith(" down"), commands
    for value in (FAKE_KEY, FAKE_TOKEN):
        assert value not in result.output, result.output
    assert "Warning output:" in result.output, result.output
    assert result.output.count("[REDACTED]") == 2, result.output
    assert not deployment_dir.exists(), "delete must still remove the directory"


def test_delete_masks_a_secret_that_changes_while_rmv_waits_for_confirmation(
    archi_home, monkeypatch
):
    """The values are read after the --rmv confirmation, just before compose down.

    A secret file that changes while the prompt waits holds the value that
    compose reads, so that value is the one to mask.
    """
    deployment_dir = _write_deployment(archi_home)
    new_token = "ghp-test-FAKE-rotated-0123456"

    def _confirm(text, abort=False, **kwargs):
        (deployment_dir / "secrets" / "git_token.txt").write_text(new_token)
        return True

    def _run_streaming(command, cwd=None, **kwargs):
        if " ps -a " in command:
            return "", "", 0  # the #902 lookup finds no container
        return "", f"git token {new_token}\n", 1

    monkeypatch.setattr(cli_main.click, "confirm", _confirm)
    monkeypatch.setattr(CommandRunner, "run_streaming", staticmethod(_run_streaming))
    monkeypatch.setattr(
        VolumeManager, "remove_deployment_volumes", lambda self, *a, **k: None
    )

    result = CliRunner().invoke(cli_main.delete, ["--name", "smoke", "--rmv"])

    assert result.exit_code == 0, result.output
    assert new_token not in result.output, result.output
    assert "git token [REDACTED]" in result.output, result.output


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


def _invoke_and_record(monkeypatch, args):
    """Run `delete` and record each secret file read and each manager built."""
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
    return result, reads, built


@pytest.mark.parametrize(
    "args, exit_code, expected_lines",
    [
        (["--list"], 0, ["Available deployments:", "  - smoke"]),
        (
            [],
            1,
            [
                "Error: Please provide a deployment name using --name.",
                "Available deployments: smoke",
                "Use 'archi delete --list' to see all deployments.",
            ],
        ),
    ],
    ids=["list", "no-name"],
)
def test_delete_without_a_name_reads_no_secret_file(
    archi_home, monkeypatch, args, exit_code, expected_lines
):
    """--list and a missing --name end before the name is known.

    They read no secret file and build the manager with no values, as before
    this change, and the except block works when no value was read. Their
    output is the output of the same test on the tree before this change.

    `DeploymentManager` has no `list_deployments` method (issue #869), so the
    test gives it one. The test then holds the output of `delete` itself,
    before and after the fix of #869.
    """
    _write_deployment(archi_home)
    monkeypatch.setattr(
        DeploymentManager, "list_deployments", lambda self: ["smoke"], raising=False
    )

    result, reads, built = _invoke_and_record(monkeypatch, args)

    assert reads == [], reads
    assert built == [()], built
    assert result.exit_code == exit_code, result.output
    for line in expected_lines:
        assert line in result.output, result.output


@pytest.mark.parametrize("args", [["--list"], []], ids=["list", "no-name"])
def test_delete_without_a_name_on_the_real_manager_reads_no_secret_file(
    archi_home, monkeypatch, args
):
    """The same two paths with the real `DeploymentManager`, with no stub.

    Before the fix of #869 both paths raise an `AttributeError` for
    `list_deployments`, so the except block runs with no values to mask. The
    test does not hold that error text, so the fix of #869 does not make it fail.
    """
    _write_deployment(archi_home)

    result, reads, built = _invoke_and_record(monkeypatch, args)

    assert reads == [], reads
    assert built == [()], built
    assert result.exception is None or isinstance(result.exception, SystemExit), repr(
        result.exception
    )
