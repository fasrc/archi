"""archi refuses a deployment whose containers are in another compose project (#902).

An older archi did not pass ``-p``, so ``COMPOSE_PROJECT_NAME`` (shell or the
deployment's ``.env``), a ``name:`` key or a symlinked directory could put the
containers of a deployment in another project. Since #897, ``compose down -p
<project>`` does not find them, so ``archi delete`` removed the directory and
the containers continued to run. Now ``delete_deployment`` and the ``--force``
path of ``create`` and ``evaluate`` list the containers that compose made from
the deployment directory (by its working-directory label) and refuse, before
they stop or remove anything, if one of them is in another project.

`setup_cli_logging` calls `logging.basicConfig(force=True)`, so `caplog` gets
no records in a CLI test. The CLI tests read `result.output`.
"""

import itertools
import logging
import os
import shlex
import subprocess

import click
import pytest
from click.testing import CliRunner

from src.cli import cli_main
from src.cli.managers import deployment_manager as dm_module
from src.cli.managers.deployment_manager import DeploymentError, DeploymentManager
from src.cli.managers.volume_manager import VolumeManager
from src.cli.utils.command_runner import CommandRunner
from src.cli.utils.helpers import handle_existing_deployment
from tests.unit.test_cli_create_dev_smoke import (
    archi_home,
    benchmark_config,
    env_file,
)

FORMAT = '{{.Names}} {{.Label "com.docker.compose.project"}}'
SECRET = "s3cr3t-value-0123"
FOREIGN = "old-chatbot nr-override\n"

TOOLS = pytest.mark.parametrize(
    ("use_podman", "tool"),
    [(False, "docker"), (True, "podman")],
    ids=["docker", "podman"],
)


def lookup_command(tool, directory):
    """The exact lookup command for a directory with no shell-special character."""
    return (
        f"{tool} ps -a --filter "
        f"label=com.docker.compose.project.working_dir={directory} "
        f"--format '{FORMAT}'"
    )


def lookup_commands(tool, directory):
    """The lookups for a directory: its path as given, then its real path if it differs."""
    directories = [str(directory)]
    real_path = os.path.realpath(directory)
    if real_path != directories[0]:
        directories.append(real_path)
    return [lookup_command(tool, d) for d in directories]


def _deployment(directory):
    directory.mkdir(parents=True)
    (directory / "compose.yaml").write_text("services:\n  chatbot: {}\n")
    (directory / "marker.txt").write_text("pre-existing deployment\n")
    return directory


@pytest.fixture
def archi_dir(tmp_path, monkeypatch):
    # resolve(): the real path of each directory is then its path as given,
    # so a test that has no symlink sees one lookup.
    directory = tmp_path.resolve() / "archi"
    directory.mkdir()
    monkeypatch.setenv("ARCHI_DIR", str(directory))
    return directory


@pytest.fixture
def runner(monkeypatch):
    """Patch run_streaming with a fake engine and record each command.

    ``ps`` maps a working directory to the stdout of its lookup (default: no
    container); ``ps_result`` or ``ps_error`` makes each lookup fail. Each
    compose command succeeds with no output. ``timeouts`` records the
    ``timeout`` of each command, in the order of ``calls`` (issue #905).
    """
    state = {
        "calls": [],
        "timeouts": [],
        "ps": {},
        "ps_result": None,
        "ps_error": None,
    }

    def _run_streaming(command, cwd=None, *, redact=(), raw_stdout=False, timeout=None):
        state["calls"].append(command)
        state["timeouts"].append(timeout)
        if " ps -a " in command:
            if state["ps_error"] is not None:
                raise state["ps_error"]
            if state["ps_result"] is not None:
                return state["ps_result"]
            label = shlex.split(command)[4]
            directory = label.split("=", 2)[2]
            return state["ps"].get(directory, ""), "", 0
        return "", "", 0

    monkeypatch.setattr(CommandRunner, "run_streaming", staticmethod(_run_streaming))
    return state


def _assert_refusal(
    text, directory, tool, *, container="old-chatbot (project 'nr-override')"
):
    assert container in text, text
    assert f"compose made these containers from {directory}" in text, text
    assert "Nothing was stopped or removed." in text, text
    commands = " and ".join(lookup_commands(tool, directory))
    assert f"List the containers with: {commands} ." in text, text
    assert f"remove it with '{tool} rm -f <name>'" in text, text


@TOOLS
def test_the_lookup_is_one_ps_command_per_directory(
    archi_dir, runner, use_podman, tool
):
    directory = _deployment(archi_dir / "archi-alpha")

    assert DeploymentManager(use_podman).foreign_project_containers(directory) == []

    assert runner["calls"] == [lookup_command(tool, directory)]
    assert shlex.split(runner["calls"][0]) == [
        tool,
        "ps",
        "-a",
        "--filter",
        f"label=com.docker.compose.project.working_dir={directory}",
        "--format",
        FORMAT,
    ]


def test_a_directory_with_a_space_is_one_filter_argument(tmp_path, runner):
    directory = _deployment(tmp_path.resolve() / "my archi" / "archi-alpha")

    DeploymentManager().foreign_project_containers(directory)

    assert shlex.split(runner["calls"][0])[4] == (
        f"label=com.docker.compose.project.working_dir={directory}"
    )


@TOOLS
def test_only_the_containers_of_another_project_are_returned(
    archi_dir, runner, use_podman, tool
):
    directory = _deployment(archi_dir / "archi-alpha")
    runner["ps"][str(directory)] = (
        "archi-alpha-grader-1 archi-alpha\n"
        "\n"
        "old-chatbot nr-override\n"
        "old-grader nr-override\n"
        "unlabeled \n"
    )

    found = DeploymentManager(use_podman).foreign_project_containers(directory)

    assert found == [
        ("old-chatbot", "nr-override"),
        ("old-grader", "nr-override"),
        ("unlabeled", ""),
    ]


@TOOLS
def test_a_symlinked_directory_is_also_looked_up_by_its_real_path(
    tmp_path, archi_dir, runner, use_podman, tool
):
    # podman-compose writes the real path in the working-directory label.
    target = _deployment(tmp_path.resolve() / "elsewhere" / "archi-real")
    link = archi_dir / "archi-alpha"
    link.symlink_to(target, target_is_directory=True)
    runner["ps"][str(link)] = "old-chatbot nr-override\n"
    runner["ps"][str(target)] = "old-chatbot nr-override\nold-grader archi-real\n"

    found = DeploymentManager(use_podman).foreign_project_containers(link)

    assert runner["calls"] == [
        lookup_command(tool, link),
        lookup_command(tool, target),
    ]
    assert found == [("old-chatbot", "nr-override"), ("old-grader", "archi-real")]


def test_a_failed_lookup_of_one_path_does_not_hide_the_other(
    tmp_path, archi_dir, runner, monkeypatch, caplog
):
    target = _deployment(tmp_path.resolve() / "elsewhere" / "archi-real")
    link = archi_dir / "archi-alpha"
    link.symlink_to(target, target_is_directory=True)
    runner["ps"][str(target)] = FOREIGN
    results = {str(link): ("", "Error: engine busy\n", 125)}

    def _run_streaming(command, cwd=None, *, redact=(), raw_stdout=False, timeout=None):
        runner["calls"].append(command)
        directory = shlex.split(command)[4].split("=", 2)[2]
        return results.get(directory, (runner["ps"].get(directory, ""), "", 0))

    monkeypatch.setattr(CommandRunner, "run_streaming", staticmethod(_run_streaming))
    caplog.set_level(logging.DEBUG, logger=dm_module.__name__)

    found = DeploymentManager(True).foreign_project_containers(link)

    assert found == [("old-chatbot", "nr-override")]
    assert len(runner["calls"]) == 2, runner["calls"]
    warnings = [r.getMessage() for r in caplog.records if r.levelno == logging.WARNING]
    assert warnings == [
        f"Could not list the containers of {link} (exit code 125): "
        "Error: engine busy"
    ]


def test_a_raised_lookup_of_one_path_does_not_hide_the_other(
    tmp_path, archi_dir, runner, monkeypatch, caplog
):
    # The test above makes the first lookup exit non-zero; here it raises.
    target = _deployment(tmp_path.resolve() / "elsewhere" / "archi-real")
    link = archi_dir / "archi-alpha"
    link.symlink_to(target, target_is_directory=True)
    runner["ps"][str(target)] = FOREIGN

    def _run_streaming(command, cwd=None, *, redact=(), raw_stdout=False, timeout=None):
        runner["calls"].append(command)
        directory = shlex.split(command)[4].split("=", 2)[2]
        if directory == str(link):
            raise OSError("engine socket closed")
        return runner["ps"].get(directory, ""), "", 0

    monkeypatch.setattr(CommandRunner, "run_streaming", staticmethod(_run_streaming))
    caplog.set_level(logging.DEBUG, logger=dm_module.__name__)

    found = DeploymentManager(True).foreign_project_containers(link)

    assert found == [("old-chatbot", "nr-override")]
    assert len(runner["calls"]) == 2, runner["calls"]
    warnings = [r.getMessage() for r in caplog.records if r.levelno == logging.WARNING]
    assert warnings == [
        f"Could not list the containers of {link}: engine socket closed"
    ]


def test_each_lookup_has_a_time_limit_of_15_seconds(tmp_path, archi_dir, runner):
    # An engine that accepts the connection but never answers made the lookup
    # wait forever (issue #905). Each lookup, of the path as given and of the
    # real path, now has the time limit.
    target = _deployment(tmp_path.resolve() / "elsewhere" / "archi-real")
    link = archi_dir / "archi-alpha"
    link.symlink_to(target, target_is_directory=True)

    DeploymentManager().foreign_project_containers(link)

    assert dm_module.LOOKUP_TIMEOUT_SECONDS == 15
    assert len(runner["calls"]) == 2, runner["calls"]
    assert runner["timeouts"] == [dm_module.LOOKUP_TIMEOUT_SECONDS] * 2


def test_delete_gives_the_time_limit_to_the_lookup_only(archi_dir, runner):
    # The compose commands after the lookup keep no time limit (issue #905,
    # out of scope): a slow but working `compose down` must not be stopped.
    directory = _deployment(archi_dir / "archi-alpha")

    DeploymentManager().delete_deployment(
        "alpha", remove_images=True, remove_files=True
    )

    compose = f"docker compose -f {directory / 'compose.yaml'} -p archi-alpha"
    assert list(zip(runner["calls"], runner["timeouts"])) == [
        (lookup_command("docker", directory), dm_module.LOOKUP_TIMEOUT_SECONDS),
        (f"{compose} images -q", None),
        (f"{compose} down", None),
    ]


def test_a_timed_out_lookup_of_one_path_does_not_hide_the_other(
    tmp_path, archi_dir, runner, monkeypatch, caplog
):
    # As the raised lookup above, with the error of the time limit (#905).
    target = _deployment(tmp_path.resolve() / "elsewhere" / "archi-real")
    link = archi_dir / "archi-alpha"
    link.symlink_to(target, target_is_directory=True)
    runner["ps"][str(target)] = FOREIGN

    def _run_streaming(command, cwd=None, *, redact=(), raw_stdout=False, timeout=None):
        runner["calls"].append(command)
        directory = shlex.split(command)[4].split("=", 2)[2]
        if directory == str(link):
            raise subprocess.TimeoutExpired(f"podman ps {SECRET}", 15)
        return runner["ps"].get(directory, ""), "", 0

    monkeypatch.setattr(CommandRunner, "run_streaming", staticmethod(_run_streaming))
    caplog.set_level(logging.DEBUG, logger=dm_module.__name__)

    manager = DeploymentManager(True, secret_values=[SECRET])
    found = manager.foreign_project_containers(link)

    assert found == [("old-chatbot", "nr-override")]
    assert len(runner["calls"]) == 2, runner["calls"]
    warnings = [r.getMessage() for r in caplog.records if r.levelno == logging.WARNING]
    assert warnings == [
        f"Could not list the containers of {link}: "
        "Command 'podman ps [REDACTED]' timed out after 15 seconds"
    ]


def test_the_project_is_the_normalized_directory_name(archi_dir, runner):
    # Compose normalizes the directory name archi-Alpha to the project
    # archi-alpha, so these containers belong to the deployment.
    directory = _deployment(archi_dir / "archi-Alpha")
    runner["ps"][str(directory)] = "archi-alpha-chatbot-1 archi-alpha\n"

    assert DeploymentManager().foreign_project_containers(directory) == []


@TOOLS
def test_delete_refuses_a_container_of_another_project(
    archi_dir, runner, use_podman, tool
):
    directory = _deployment(archi_dir / "archi-alpha")
    runner["ps"][str(directory)] = FOREIGN

    with pytest.raises(DeploymentError) as error:
        DeploymentManager(use_podman).delete_deployment(
            "alpha", remove_images=True, remove_volumes=False, remove_files=True
        )

    assert error.value.exit_code == 1
    message = str(error.value)
    assert message.startswith("Refusing to delete deployment 'alpha': "), message
    _assert_refusal(message, directory, tool)
    assert runner["calls"] == [lookup_command(tool, directory)]
    assert (directory / "marker.txt").exists()
    assert (directory / "compose.yaml").exists()


@TOOLS
@pytest.mark.parametrize(
    ("remove_images", "remove_volumes", "remove_files"),
    list(itertools.product([False, True], repeat=3)),
)
def test_delete_refuses_with_each_combination_of_flags(
    archi_dir,
    runner,
    monkeypatch,
    use_podman,
    tool,
    remove_images,
    remove_volumes,
    remove_files,
):
    # --keep-files and --rmv refuse too: nothing is stopped or removed.
    directory = _deployment(archi_dir / "archi-alpha")
    runner["ps"][str(directory)] = FOREIGN
    volumes = []
    monkeypatch.setattr(
        VolumeManager,
        "remove_deployment_volumes",
        lambda self, *args, **kwargs: volumes.append(args),
    )

    with pytest.raises(DeploymentError) as error:
        DeploymentManager(use_podman).delete_deployment(
            "alpha",
            remove_images=remove_images,
            remove_volumes=remove_volumes,
            remove_files=remove_files,
        )

    assert error.value.exit_code == 1
    _assert_refusal(str(error.value), directory, tool)
    assert runner["calls"] == [lookup_command(tool, directory)]
    assert volumes == []
    assert (directory / "marker.txt").exists()


@TOOLS
def test_a_secret_value_in_the_project_does_not_refuse_the_deployment(
    archi_dir, runner, use_podman, tool
):
    # The lookup reads raw output: a masked label (archi-[REDACTED]) would
    # differ from the project and refuse the deployment's own containers.
    directory = _deployment(archi_dir / "archi-alphalong")
    runner["ps"][str(directory)] = "archi-alphalong-chatbot-1 archi-alphalong\n"
    manager = DeploymentManager(use_podman, secret_values=["alphalong"])

    manager.delete_deployment("alphalong", remove_images=True, remove_files=True)

    compose = f"{tool} compose -f {directory / 'compose.yaml'} -p archi-alphalong"
    assert runner["calls"] == [
        lookup_command(tool, directory),
        f"{compose} images -q",
        f"{compose} down",
    ]
    assert not directory.exists()


def test_the_refusal_masks_the_secret_values(archi_dir, runner):
    # COMPOSE_PROJECT_NAME in the deployment's .env is one cause (issue #902),
    # and each .env value is masked (#864). The message still gives the
    # command that lists the names.
    directory = _deployment(archi_dir / "archi-alpha")
    runner["ps"][
        str(directory)
    ] = "nr-override-long-grader-1 nr-override-long\nold-chatbot nr-override-long\n"
    manager = DeploymentManager(secret_values=["nr-override-long"])

    with pytest.raises(DeploymentError) as error:
        manager.delete_deployment("alpha")

    message = str(error.value)
    assert "nr-override-long" not in message, message
    _assert_refusal(
        message,
        directory,
        "docker",
        container="  [REDACTED]-grader-1 (project '[REDACTED]')",
    )
    assert "  old-chatbot (project '[REDACTED]')" in message, message
    assert runner["calls"] == [lookup_command("docker", directory)]


@TOOLS
@pytest.mark.parametrize(
    "stdout",
    ["", "archi-alpha-chatbot-1 archi-alpha\nchatbot archi-alpha\n"],
    ids=["no-container", "own-project"],
)
def test_delete_goes_on_when_no_container_is_in_another_project(
    archi_dir, runner, use_podman, tool, stdout
):
    directory = _deployment(archi_dir / "archi-alpha")
    runner["ps"][str(directory)] = stdout

    DeploymentManager(use_podman).delete_deployment(
        "alpha", remove_images=True, remove_files=True
    )

    compose = f"{tool} compose -f {directory / 'compose.yaml'} -p archi-alpha"
    assert runner["calls"] == [
        lookup_command(tool, directory),
        f"{compose} images -q",
        f"{compose} down",
    ]
    assert not directory.exists()


@pytest.mark.parametrize(
    ("ps_result", "ps_error", "warning"),
    [
        (
            ("", f"Cannot connect to the engine {SECRET}\n", 1),
            None,
            " (exit code 1): Cannot connect to the engine [REDACTED]",
        ),
        (
            None,
            FileNotFoundError(f"No such file: docker {SECRET}"),
            ": No such file: docker [REDACTED]",
        ),
        (
            None,
            subprocess.TimeoutExpired(f"docker ps {SECRET}", 15),
            ": Command 'docker ps [REDACTED]' timed out after 15 seconds",
        ),
    ],
    ids=["exit-code", "exception", "time-limit"],
)
def test_a_failed_lookup_warns_and_delete_goes_on(
    archi_dir, runner, caplog, ps_result, ps_error, warning
):
    directory = _deployment(archi_dir / "archi-alpha")
    runner["ps_result"] = ps_result
    runner["ps_error"] = ps_error
    caplog.set_level(logging.DEBUG, logger=dm_module.__name__)

    DeploymentManager(secret_values=[SECRET]).delete_deployment(
        "alpha", remove_images=False, remove_files=False
    )

    compose = f"docker compose -f {directory / 'compose.yaml'} -p archi-alpha"
    assert runner["calls"] == [lookup_command("docker", directory), f"{compose} down"]
    warnings = [r.getMessage() for r in caplog.records if r.levelno == logging.WARNING]
    assert warnings == [f"Could not list the containers of {directory}{warning}"]
    assert not any(SECRET in r.getMessage() for r in caplog.records)


@pytest.mark.parametrize(
    ("ps_result", "ps_error", "warning"),
    [
        (("", "Cannot connect\n", 1), None, " (exit code 1): Cannot connect"),
        (
            None,
            subprocess.TimeoutExpired("docker ps", 15),
            ": Command 'docker ps' timed out after 15 seconds",
        ),
    ],
    ids=["exit-code", "time-limit"],
)
def test_a_failed_lookup_masks_a_secret_value_in_the_directory(
    tmp_path, runner, caplog, ps_result, ps_error, warning
):
    # Codex review of PR #908: the WARNING masked the error text but not the
    # directory, so a secret value in the path showed (issue #905 masks each
    # WARNING with the deployment's secret values).
    directory = _deployment(tmp_path.resolve() / SECRET / "archi-alpha")
    runner["ps_result"] = ps_result
    runner["ps_error"] = ps_error
    caplog.set_level(logging.DEBUG, logger=dm_module.__name__)

    found = DeploymentManager(secret_values=[SECRET]).foreign_project_containers(
        directory
    )

    assert found == []
    masked = str(directory).replace(SECRET, "[REDACTED]")
    warnings = [r.getMessage() for r in caplog.records if r.levelno == logging.WARNING]
    assert warnings == [f"Could not list the containers of {masked}{warning}"] * len(
        runner["calls"]
    )
    assert not any(SECRET in r.getMessage() for r in caplog.records)


def test_a_timed_out_lookup_masks_a_secret_value_with_an_apostrophe(
    tmp_path, monkeypatch, caplog
):
    # Codex review of PR #908, round 2: the real runner, a `docker` that does
    # not answer, and a secret value with an apostrophe in the directory. The
    # command quotes the directory, so the value was in the WARNING as
    # ab'"'"'cd, which a reader can turn back into the value.
    secret = "ab'cd-0123456789"
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    (bin_dir / "docker").write_text("#!/bin/sh\nexec sleep 30\n")
    (bin_dir / "docker").chmod(0o755)
    monkeypatch.setenv("PATH", f"{bin_dir}{os.pathsep}{os.environ['PATH']}")
    monkeypatch.setattr(dm_module, "LOOKUP_TIMEOUT_SECONDS", 0.3)
    directory = _deployment(tmp_path.resolve() / secret / "archi-alpha")
    caplog.set_level(logging.DEBUG, logger=dm_module.__name__)

    found = DeploymentManager(secret_values=[secret]).foreign_project_containers(
        directory
    )

    assert found == []
    warnings = [r.getMessage() for r in caplog.records if r.levelno == logging.WARNING]
    assert len(warnings) == 1, warnings
    assert "timed out after 0.3 seconds" in warnings[0], warnings
    assert secret not in warnings[0]
    assert "cd-0123456789" not in warnings[0], warnings


def test_delete_of_a_missing_directory_runs_no_lookup(archi_dir, runner):
    DeploymentManager().delete_deployment("alpha")

    assert runner["calls"] == []


@TOOLS
def test_force_refuses_a_container_of_another_project(
    archi_dir, runner, use_podman, tool
):
    directory = _deployment(archi_dir / "archi-alpha")
    runner["ps"][str(directory)] = FOREIGN

    with pytest.raises(click.ClickException) as error:
        handle_existing_deployment(directory, "alpha", True, use_podman)

    message = error.value.message
    assert message.startswith("Refusing to replace deployment 'alpha': "), message
    _assert_refusal(message, directory, tool)
    assert runner["calls"] == [lookup_command(tool, directory)]


def test_force_goes_on_with_no_container_of_another_project(archi_dir, runner):
    directory = _deployment(archi_dir / "archi-alpha")
    runner["ps"][str(directory)] = "archi-alpha-chatbot-1 archi-alpha\n"

    handle_existing_deployment(directory, "alpha", True)

    assert runner["calls"] == [lookup_command("docker", directory)]


def test_no_lookup_without_force_or_without_the_directory(archi_dir, runner):
    directory = _deployment(archi_dir / "archi-alpha")

    with pytest.raises(click.ClickException, match="already exists"):
        handle_existing_deployment(directory, "alpha", False)
    handle_existing_deployment(archi_dir / "archi-beta", "beta", True)

    assert runner["calls"] == []


class _BodyRan(RuntimeError):
    """Raised by a spy at the first call after the existing-deployment check."""


def _stop_after_the_check(monkeypatch, target):
    """Replace `cli_main.<target>` with a spy that records its call and raises.

    `target` is the first call after `handle_existing_deployment`, so a run
    with no refusal stops there, before any volume, file or engine call.
    """
    calls = []

    def _spy(*args, **kwargs):
        calls.append(target)
        raise _BodyRan(target)

    monkeypatch.setattr(cli_main, target, _spy)
    return calls


@pytest.mark.parametrize(
    ("extra", "tool"),
    [
        (["--force"], "docker"),
        (["--force", "--dry"], "docker"),
        (["--force", "--podman"], "podman"),
    ],
    ids=["force", "dry", "podman"],
)
def test_create_force_refuses_before_the_teardown(
    archi_home, monkeypatch, runner, extra, tool
):
    directory = _deployment(archi_home / "archi-alpha")
    runner["ps"][str(directory)] = FOREIGN
    monkeypatch.setattr(cli_main, "check_docker_available", lambda: True)
    later = _stop_after_the_check(monkeypatch, "ConfigurationManager")

    result = CliRunner().invoke(
        cli_main.create,
        ["--name", "alpha", "-c", "x.yaml", "--services", "chatbot", *extra],
    )

    assert result.exit_code == 1, result.output
    assert "Refusing to replace deployment 'alpha': " in result.output
    _assert_refusal(result.output, directory, tool)
    assert later == [], later
    assert runner["calls"] == lookup_commands(tool, directory)
    assert (directory / "marker.txt").read_text() == "pre-existing deployment\n"


def test_create_force_masks_the_deployment_secrets_in_the_refusal(
    archi_home, monkeypatch, runner
):
    directory = _deployment(archi_home / "archi-alpha")
    (directory / ".env").write_text("COMPOSE_PROJECT_NAME=nr-override-long\n")
    runner["ps"][str(directory)] = "nr-override-long-grader-1 nr-override-long\n"
    later = _stop_after_the_check(monkeypatch, "ConfigurationManager")

    result = CliRunner().invoke(
        cli_main.create,
        ["--name", "alpha", "-c", "x.yaml", "--services", "chatbot", "--force"]
        + ["--podman"],
    )

    assert result.exit_code == 1, result.output
    assert "nr-override-long" not in result.output, result.output
    _assert_refusal(
        result.output,
        directory,
        "podman",
        container="  [REDACTED]-grader-1 (project '[REDACTED]')",
    )
    assert later == [], later


def test_create_force_goes_past_the_check_with_no_foreign_container(
    archi_home, monkeypatch, runner
):
    # The control: the spy is on the path of `create`, after the check.
    directory = _deployment(archi_home / "archi-alpha")
    later = _stop_after_the_check(monkeypatch, "ConfigurationManager")

    result = CliRunner().invoke(
        cli_main.create,
        ["--name", "alpha", "-c", "x.yaml", "--services", "chatbot", "--force"]
        + ["--podman"],
    )

    assert result.exit_code == 1, result.output
    assert later == ["ConfigurationManager"], result.output
    assert "Refusing to replace" not in result.output, result.output
    assert runner["calls"] == lookup_commands("podman", directory)


def _evaluate(benchmark_config, env_file):
    return CliRunner().invoke(
        cli_main.evaluate,
        ["--force", "-n", "smoke", "-c", str(benchmark_config)]
        + ["-e", str(env_file), "--podman"],
    )


def test_evaluate_force_refuses_before_the_teardown(
    archi_home, benchmark_config, env_file, monkeypatch, runner
):
    directory = _deployment(archi_home / "archi-smoke")
    runner["ps"][str(directory)] = FOREIGN
    monkeypatch.setattr(
        cli_main, "preflight_benchmark_configs", lambda configs: ([], [])
    )
    later = _stop_after_the_check(monkeypatch, "SecretsManager")

    result = _evaluate(benchmark_config, env_file)

    assert result.exit_code == 1, result.output
    assert "Refusing to replace deployment 'smoke': " in result.output
    _assert_refusal(result.output, directory, "podman")
    assert later == [], later
    assert runner["calls"] == lookup_commands("podman", directory)
    assert (directory / "marker.txt").exists()


def test_evaluate_force_goes_past_the_check_with_no_foreign_container(
    archi_home, benchmark_config, env_file, monkeypatch, runner
):
    # The control: the config passes every earlier check, and the spy is on
    # the path of `evaluate`, after the check.
    directory = _deployment(archi_home / "archi-smoke")
    monkeypatch.setattr(
        cli_main, "preflight_benchmark_configs", lambda configs: ([], [])
    )
    later = _stop_after_the_check(monkeypatch, "SecretsManager")

    result = _evaluate(benchmark_config, env_file)

    assert result.exit_code == 1, result.output
    assert later == ["SecretsManager"], result.output
    assert runner["calls"] == lookup_commands("podman", directory)


def test_delete_command_prints_the_refusal(archi_home, runner):
    directory = _deployment(archi_home / "archi-alpha")
    runner["ps"][str(directory)] = FOREIGN

    result = CliRunner().invoke(cli_main.delete, ["--name", "alpha"])

    assert result.exit_code == 1, result.output
    assert "Refusing to delete deployment 'alpha': " in result.output
    _assert_refusal(result.output, directory, "docker")
    assert runner["calls"] == lookup_commands("docker", directory)
    assert (directory / "marker.txt").exists()
