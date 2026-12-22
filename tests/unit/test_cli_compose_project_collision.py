"""archi refuses a name whose compose project is another directory's (#887).

Compose names a project after the directory of its compose file: it lowercases
the name and removes each character outside `[-_a-z0-9]` (Docker Compose 5.6.1
and podman-compose 1.4.0, measured 2026-12-21 and 2026-12-22; Docker also
removes a leading `-` or `_`). archi sets no project name, so `archi-Alpha`,
`archi-alpha.` and `archi-alpha` are one project, and `archi delete --name
Alpha` ran `compose down` on the containers of `alpha`. Now `create`,
`delete`, `restart` and `evaluate` refuse a name when another directory under
`ARCHI_DIR` gives the same project name, and each `--name` option refuses `/`
and NUL.

`setup_cli_logging` calls `logging.basicConfig(force=True)`, so `caplog` gets
no records. These tests read `result.output`.
"""

from pathlib import Path

import click
import pytest
from click.testing import CliRunner

from src.cli import cli_main
from src.cli.managers.deployment_manager import DeploymentManager
from src.cli.utils.deployment_name import (
    PATH_RULE,
    colliding_deployment_dirs,
    compose_project_name,
    normalize_project_name,
    refuse_project_collision,
    validate_deployment_name,
)
from tests.unit.test_cli_create_dev_smoke import archi_home

NBSP = "\u00a0"


class _BodyRan(RuntimeError):
    """Raised by a spy at the call that comes after the collision check."""


def _add_deployments(home, names, services="{}"):
    """Make one `archi-<name>` directory, with a `compose.yaml`, for each name."""
    for name in names:
        deployment_dir = home / f"archi-{name}"
        deployment_dir.mkdir(parents=True)
        (deployment_dir / "compose.yaml").write_text(f"services: {services}\n")


@pytest.fixture
def recorders(monkeypatch):
    """Record each call of `delete_deployment`, `restart_service` and compose."""
    calls = {"delete": [], "restart": [], "compose": []}

    def _delete(self, deployment_name, **kwargs):
        calls["delete"].append(deployment_name)

    def _restart(self, deployment_dir, service_name, **kwargs):
        calls["restart"].append((deployment_dir.name, service_name))

    def _compose(self, command, cwd, **kwargs):
        calls["compose"].append(command)
        return "", "", 0

    monkeypatch.setattr(DeploymentManager, "delete_deployment", _delete)
    monkeypatch.setattr(DeploymentManager, "restart_service", _restart)
    monkeypatch.setattr(DeploymentManager, "_run_streaming", _compose)
    return calls


def _spy(monkeypatch, target):
    """Replace `cli_main.<target>` with a spy that records its call and raises."""
    calls = []

    def _record(*args, **kwargs):
        calls.append(args)
        raise _BodyRan(target)

    monkeypatch.setattr(cli_main, target, _record)
    return calls


def _refusal_names(result, home, name, others):
    """Assert that the output refuses `name` and names each directory."""
    assert "has the compose project name 'archi-alpha'" in result.output, result.output
    assert repr(str(home / f"archi-{name}")) in result.output, result.output
    for other in others:
        assert repr(str(home / f"archi-{other}")) in result.output, result.output


@pytest.mark.parametrize(
    ("name", "project"),
    [
        ("alpha", "archi-alpha"),
        ("Alpha", "archi-alpha"),
        ("ALPHA", "archi-alpha"),
        ("alpha.", "archi-alpha"),
        (f"alpha{NBSP}", "archi-alpha"),
        ("alpha ", "archi-alpha"),
        ("a b", "archi-ab"),
        ("ALPHA_1-x", "archi-alpha_1-x"),
        ("archi-dev", "archi-archi-dev"),
    ],
)
def test_compose_project_name(name, project):
    assert compose_project_name(name) == project


@pytest.mark.parametrize(
    ("directory_name", "project"),
    [
        ("archi-Alpha", "archi-alpha"),
        ("ARCHI-alpha", "archi-alpha"),
        ("-archi-alpha", "archi-alpha"),
        ("_archi-alpha", "archi-alpha"),
        ("bench-205", "bench-205"),
    ],
)
def test_normalize_project_name_obeys_docker_compose(directory_name, project):
    assert normalize_project_name(directory_name) == project


def test_colliding_deployment_dirs_lists_only_the_other_directories(archi_home):
    _add_deployments(archi_home, ["alpha", "Alpha", "alpha.", "beta"])
    (archi_home / "_archi-alpha").mkdir()
    (archi_home / "archi-ALPHA").write_text("a file, not a directory\n")

    assert colliding_deployment_dirs(archi_home, "Alpha") == [
        archi_home / "_archi-alpha",
        archi_home / "archi-alpha",
        archi_home / "archi-alpha.",
    ]
    assert colliding_deployment_dirs(archi_home, "beta") == []


def test_colliding_deployment_dirs_without_the_archi_dir(archi_home):
    assert not archi_home.exists()
    assert colliding_deployment_dirs(archi_home, "alpha") == []


def test_refuse_project_collision_names_both_directories(archi_home):
    _add_deployments(archi_home, ["alpha", "Alpha"])

    with pytest.raises(click.ClickException) as raised:
        refuse_project_collision(archi_home, "Alpha")

    message = raised.value.message
    assert message.startswith(
        f"the deployment 'Alpha' ({str(archi_home / 'archi-Alpha')!r}) has the "
        "compose project name 'archi-alpha', and so does "
        f"{str(archi_home / 'archi-alpha')!r}."
    ), message
    assert '"Deployment names"' in message, message


def test_refuse_project_collision_returns_without_a_collision(archi_home):
    _add_deployments(archi_home, ["alpha", "beta"])

    assert refuse_project_collision(archi_home, "alpha") is None


@pytest.mark.parametrize(
    "value", ["a/b", "/alpha", "alpha/", f"alpha{NBSP}/.", "alpha/..", "a\x00b"]
)
def test_validate_refuses_a_path_character(value):
    with pytest.raises(click.BadParameter) as raised:
        validate_deployment_name(None, None, value)

    assert str(raised.value) == f"{PATH_RULE} (got {value!r})."


@pytest.mark.parametrize("value", ["Alpha", "alpha.", "a.b", "a\\b"])
def test_validate_passes_a_name_without_a_path_character(value):
    # A name such as `Alpha` is valid: only a collision refuses it.
    assert validate_deployment_name(None, None, value) is value


def test_delete_refuses_a_path_alias_of_another_deployment(archi_home, recorders):
    _add_deployments(archi_home, ["alpha", f"alpha{NBSP}"])

    result = CliRunner().invoke(cli_main.delete, ["--name", f"alpha{NBSP}/."])

    assert result.exit_code == 2, result.output
    assert PATH_RULE in result.output, result.output
    assert f"(got {f'alpha{NBSP}/.'!r})" in result.output, result.output
    assert recorders["delete"] == [], recorders
    assert recorders["compose"] == [], recorders


def test_delete_refuses_a_name_whose_project_is_another_deployments(
    archi_home, recorders
):
    _add_deployments(archi_home, ["alpha", "Alpha"])

    result = CliRunner().invoke(cli_main.delete, ["--name", "Alpha"])

    assert result.exit_code == 1, result.output
    _refusal_names(result, archi_home, "Alpha", ["alpha"])
    assert recorders["delete"] == [], recorders
    assert recorders["compose"] == [], recorders
    assert (archi_home / "archi-alpha").is_dir()
    assert (archi_home / "archi-Alpha").is_dir()


def test_delete_refuses_a_valid_name_while_a_legacy_directory_shares_its_project(
    archi_home, recorders
):
    # An older `archi create` made `archi-alpha ` (#880). Its project is
    # `archi-alpha`, so `compose down` for `alpha` removes its containers too.
    _add_deployments(archi_home, ["alpha", "alpha "])

    result = CliRunner().invoke(cli_main.delete, ["--name", "alpha"])

    assert result.exit_code == 1, result.output
    _refusal_names(result, archi_home, "alpha", ["alpha "])
    assert recorders["delete"] == [], recorders


def test_delete_still_deletes_a_deployment_with_no_collision(archi_home, recorders):
    # The control: `archi-beta` gives another project, so it does not refuse.
    _add_deployments(archi_home, ["alpha", "beta"])

    result = CliRunner().invoke(cli_main.delete, ["--name", "alpha"])

    assert result.exit_code == 0, result.output
    assert "compose project name" not in result.output, result.output
    assert recorders["delete"] == ["alpha"], recorders


@pytest.mark.parametrize("extra", [["--dry"], ["--force", "--podman"]])
def test_create_refuses_a_name_whose_project_is_another_deployments(
    archi_home, monkeypatch, recorders, extra
):
    _add_deployments(archi_home, ["alpha"])
    calls = _spy(monkeypatch, "ConfigurationManager")

    result = CliRunner().invoke(
        cli_main.create,
        ["--name", "Alpha", "-c", "x.yaml", "--services", "chatbot", *extra],
    )

    assert result.exit_code == 1, result.output
    _refusal_names(result, archi_home, "Alpha", ["alpha"])
    assert calls == [], calls
    assert recorders["compose"] == [], recorders
    assert not (archi_home / "archi-Alpha").exists()


def test_create_runs_past_the_check_with_no_collision(
    archi_home, monkeypatch, recorders
):
    # The control: the spy is on the path of `create`.
    _add_deployments(archi_home, ["beta"])
    calls = _spy(monkeypatch, "ConfigurationManager")

    result = CliRunner().invoke(
        cli_main.create,
        ["--name", "alpha", "-c", "x.yaml", "--services", "chatbot", "--dry"],
    )

    assert result.exit_code == 1, result.output
    assert len(calls) == 1, calls
    assert "compose project name" not in result.output, result.output


def test_restart_refuses_a_name_whose_project_is_another_deployments(
    archi_home, recorders
):
    _add_deployments(archi_home, ["alpha", "Alpha"], services="{chatbot: {}}")

    result = CliRunner().invoke(
        cli_main.restart, ["--name", "Alpha", "--no-build", "--podman"]
    )

    assert result.exit_code == 1, result.output
    _refusal_names(result, archi_home, "Alpha", ["alpha"])
    assert recorders["restart"] == [], recorders
    assert recorders["compose"] == [], recorders


def test_restart_still_restarts_a_deployment_with_no_collision(archi_home, recorders):
    # The control: `restart_service` is on the path of `restart`.
    _add_deployments(archi_home, ["Alpha", "beta"], services="{chatbot: {}}")

    result = CliRunner().invoke(
        cli_main.restart, ["--name", "Alpha", "--no-build", "--podman"]
    )

    assert result.exit_code == 0, result.output
    assert recorders["restart"] == [("archi-Alpha", "chatbot")], recorders


def test_evaluate_refuses_a_name_whose_project_is_another_deployments(
    archi_home, monkeypatch, recorders
):
    _add_deployments(archi_home, ["alpha"])
    calls = _spy(monkeypatch, "arm_divergence_refusal")

    result = CliRunner().invoke(
        cli_main.evaluate, ["--name", "Alpha", "-c", "x.yaml", "--podman"]
    )

    assert result.exit_code == 1, result.output
    _refusal_names(result, archi_home, "Alpha", ["alpha"])
    assert calls == [], calls
    assert recorders["compose"] == [], recorders


def test_evaluate_runs_past_the_check_with_no_collision(
    archi_home, monkeypatch, recorders
):
    # The control: the spy is on the path of `evaluate`.
    _add_deployments(archi_home, ["beta"])
    calls = _spy(monkeypatch, "arm_divergence_refusal")

    result = CliRunner().invoke(
        cli_main.evaluate, ["--name", "alpha", "-c", "x.yaml", "--podman"]
    )

    assert result.exit_code == 1, result.output
    assert len(calls) == 1, calls
    assert "compose project name" not in result.output, result.output


def test_an_unrelated_entry_that_cannot_be_inspected_does_not_stop_the_scan(
    archi_home, monkeypatch
):
    # On Python 3.11, is_dir() raises PermissionError for a link into a tree
    # that the user can not search. Such an entry can never share the project
    # of "alpha", so the scan must not look at it (round 2 of the #895 review).
    _add_deployments(archi_home, ["alpha"])
    (archi_home / "archive").mkdir()
    real_is_dir = Path.is_dir

    def _is_dir(path):
        if path.name == "archive":
            raise PermissionError(13, "Permission denied", str(path))
        return real_is_dir(path)

    monkeypatch.setattr(Path, "is_dir", _is_dir)

    assert colliding_deployment_dirs(archi_home, "alpha") == []


def test_a_matching_entry_that_cannot_be_inspected_is_refused(archi_home, monkeypatch):
    _add_deployments(archi_home, ["alpha"])
    (archi_home / "archi-Alpha").mkdir()
    real_is_dir = Path.is_dir

    def _is_dir(path):
        if path.name == "archi-Alpha":
            raise PermissionError(13, "Permission denied", str(path))
        return real_is_dir(path)

    monkeypatch.setattr(Path, "is_dir", _is_dir)

    assert colliding_deployment_dirs(archi_home, "alpha") == [
        archi_home / "archi-Alpha"
    ]


def test_a_second_name_of_the_same_directory_is_not_a_collision(archi_home):
    # On a case-insensitive file system, archi-alpha and archi-Alpha are one
    # directory. A symlink gives the same two names on Linux. Compose runs one
    # deployment there, so a refusal would tell the operator to remove the
    # only directory (round 2 of the #895 review).
    _add_deployments(archi_home, ["Alpha"])
    (archi_home / "archi-alpha").symlink_to(archi_home / "archi-Alpha")

    assert colliding_deployment_dirs(archi_home, "alpha") == []
    assert colliding_deployment_dirs(archi_home, "Alpha") == []
