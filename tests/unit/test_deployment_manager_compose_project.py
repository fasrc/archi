"""Each compose command of DeploymentManager names its project with -p (issue #897).

Without ``-p``, compose takes the project name from ``COMPOSE_PROJECT_NAME``
(also from the deployment's ``.env`` file), then from a top-level ``name:``
key, then from the directory name; podman-compose reads the directory name
from ``os.path.realpath``. So a value in the environment, a ``name:`` key or
a symlinked deployment directory could select the containers of another
deployment. Each command must hold ``-p <compose_project_name(name)>`` right
after ``-f <file>``: both tools refuse a ``-p`` after the subcommand.
"""

import pytest

from src.cli.managers.deployment_manager import DeploymentManager
from src.cli.utils.command_runner import CommandRunner
from src.cli.utils.deployment_name import compose_project_name
from tests.unit.test_deployment_manager_foreign_project import lookup_commands

TOOLS = pytest.mark.parametrize(
    ("use_podman", "tool"),
    [(False, "docker compose"), (True, "podman compose")],
    ids=["docker", "podman"],
)

NAMES = pytest.mark.parametrize("name", ["alpha", "Alpha", "alpha."])


def _deployment(directory):
    directory.mkdir(parents=True)
    (directory / "compose.yaml").write_text("services:\n  chatbot: {}\n")
    return directory


@pytest.fixture
def commands(monkeypatch):
    """Record each command string that the manager runs; each one succeeds."""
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
        calls.append(command)
        return "", "", 0

    monkeypatch.setattr(CommandRunner, "run_streaming", staticmethod(_run_streaming))
    monkeypatch.setenv("ARCHI_COMPOSE_UP_FLAGS", "--build")
    return calls


def _prefix(tool, directory, name):
    return f"{tool} -f {directory / 'compose.yaml'} -p {compose_project_name(name)}"


@TOOLS
@NAMES
def test_start_names_the_project(tmp_path, commands, use_podman, tool, name):
    directory = _deployment(tmp_path / f"archi-{name}")

    DeploymentManager(use_podman).start_deployment(directory)

    assert commands == [f"{_prefix(tool, directory, name)} up -d --build"]
    assert compose_project_name(name) == "archi-alpha"


@TOOLS
@NAMES
def test_stop_names_the_project(tmp_path, commands, use_podman, tool, name):
    directory = _deployment(tmp_path / f"archi-{name}")

    DeploymentManager(use_podman).stop_deployment(directory)

    assert commands == [f"{_prefix(tool, directory, name)} down"]


@TOOLS
@NAMES
def test_restart_names_the_project(tmp_path, commands, use_podman, tool, name):
    directory = _deployment(tmp_path / f"archi-{name}")

    DeploymentManager(use_podman).restart_service(directory, "chatbot")

    assert commands == [
        f"{_prefix(tool, directory, name)} up -d "
        "--no-deps --build --force-recreate chatbot"
    ]


@TOOLS
@NAMES
def test_image_lookup_names_the_project(tmp_path, commands, use_podman, tool, name):
    directory = _deployment(tmp_path / f"archi-{name}")

    assert DeploymentManager(use_podman)._image_ids(directory) == []

    assert commands == [f"{_prefix(tool, directory, name)} images -q"]


@TOOLS
@NAMES
def test_delete_names_the_project(
    tmp_path, commands, monkeypatch, use_podman, tool, name
):
    directory = _deployment(tmp_path / f"archi-{name}")
    monkeypatch.setenv("ARCHI_DIR", str(tmp_path))

    DeploymentManager(use_podman).delete_deployment(
        name, remove_images=True, remove_files=False
    )

    # The #902 lookup comes first; it finds no container here.
    prefix = _prefix(tool, directory, name)
    assert commands == [
        *lookup_commands(tool.split()[0], directory),
        f"{prefix} images -q",
        f"{prefix} down",
    ]


@TOOLS
def test_compose_project_name_in_the_environment_changes_nothing(
    tmp_path, commands, monkeypatch, use_podman, tool
):
    directory = _deployment(tmp_path / "archi-alpha")
    monkeypatch.setenv("ARCHI_DIR", str(tmp_path))
    monkeypatch.setenv("COMPOSE_PROJECT_NAME", "archi-other")
    manager = DeploymentManager(use_podman)

    manager.start_deployment(directory)
    manager.restart_service(directory, "chatbot")
    manager.delete_deployment("alpha", remove_images=True, remove_files=False)

    prefix = f"{tool} -f {directory / 'compose.yaml'} -p archi-alpha "
    compose = [command for command in commands if " ps -a " not in command]
    lookups = [command for command in commands if " ps -a " in command]
    assert lookups == lookup_commands(tool.split()[0], directory), commands
    assert len(compose) == 4, commands
    assert all(command.startswith(prefix) for command in compose), commands
    assert not any("archi-other" in command for command in commands), commands


@TOOLS
def test_a_symlinked_directory_keeps_the_project_of_its_own_name(
    tmp_path, commands, monkeypatch, use_podman, tool
):
    # podman-compose takes the directory name from os.path.realpath, so
    # without -p, ARCHI_DIR/archi-beta -> elsewhere/archi-alpha would select
    # the project archi-alpha.
    archi_dir = tmp_path / "archi"
    archi_dir.mkdir()
    target = _deployment(tmp_path / "elsewhere" / "archi-alpha")
    (archi_dir / "archi-beta").symlink_to(target, target_is_directory=True)
    monkeypatch.setenv("ARCHI_DIR", str(archi_dir))

    DeploymentManager(use_podman).delete_deployment(
        "beta", remove_images=True, remove_files=False
    )

    prefix = f"{tool} -f {archi_dir / 'archi-beta' / 'compose.yaml'} -p archi-beta"
    assert commands == [
        *lookup_commands(tool.split()[0], archi_dir / "archi-beta"),
        f"{prefix} images -q",
        f"{prefix} down",
    ]
