"""Every --name option refuses a name with surrounding whitespace (#880).

Before #880, `archi delete` stripped `--name` and the other commands did not.
So `archi create --name "alpha "` made `archi-alpha ` (trailing space), and
`archi delete --name "alpha "` stopped and removed `archi-alpha`, a different
deployment. Now each `--name` option refuses a name that is empty or that
starts or ends with whitespace, before the command does any work. `archi
delete --list` shows a directory with such a name (made by an older `create`)
with `repr()`, so that its whitespace is visible.

`setup_cli_logging` calls `logging.basicConfig(force=True)`, so `caplog` gets
no records. These tests read `result.output`.
"""

import shutil
from pathlib import Path

import click
import pytest
from click.testing import CliRunner

from src.cli import cli_main
from src.cli.managers.deployment_manager import DeploymentManager
from src.cli.utils.deployment_name import (
    NAME_RULE,
    display_deployment_name,
    validate_deployment_name,
)
from tests.unit.test_cli_create_dev_smoke import archi_home

BAD_NAMES = ["alpha ", " alpha", "\talpha", "alpha\n", " alpha ", "", "   "]


class _BodyRan(RuntimeError):
    """Raised by a spy at the first call of a command body."""


def _lines(result):
    """The output lines, with the `[archi] ` prefix of a log line removed."""
    return [line.removeprefix("[archi] ") for line in result.output.splitlines()]


def _add_deployments(home, names):
    """Make one `archi-<name>` directory, with a `compose.yaml`, for each name."""
    for name in names:
        deployment_dir = home / f"archi-{name}"
        deployment_dir.mkdir(parents=True)
        (deployment_dir / "compose.yaml").write_text("services: {}\n")


# Each command, the arguments that let its body start, and the first call of
# its body that the spy replaces. On `origin/dev` every one of these calls
# runs for a whitespace name.
_COMMANDS = {
    "create": (cli_main.create, ["-c", "x.yaml"], "setup_cli_logging"),
    "delete": (cli_main.delete, [], "setup_cli_logging"),
    "restart": (cli_main.restart, [], "setup_cli_logging"),
    "evaluate": (cli_main.evaluate, ["-c", "x.yaml"], "setup_cli_logging"),
    "sources-build": (cli_main.sources_build, ["m.yaml"], "sources_build_entry"),
}


def _spy_on_body(monkeypatch, target):
    """Replace the first call of a command body with a spy that raises."""
    calls = []

    def _spy(*args, **kwargs):
        calls.append((args, kwargs))
        raise _BodyRan(target)

    if target == "sources_build_entry":
        monkeypatch.setattr(cli_main.sources_builder, target, _spy)
    else:
        monkeypatch.setattr(cli_main, target, _spy)
    return calls


@pytest.mark.parametrize("bad_name", ["alpha ", " alpha", "\talpha", ""])
@pytest.mark.parametrize("command_key", sorted(_COMMANDS))
def test_each_command_refuses_a_bad_name_before_its_body_runs(
    archi_home, monkeypatch, command_key, bad_name
):
    command, args, target = _COMMANDS[command_key]
    calls = _spy_on_body(monkeypatch, target)

    result = CliRunner().invoke(command, ["--name", bad_name, *args])

    assert result.exit_code == 2, result.output
    assert NAME_RULE in result.output, result.output
    assert f"(got {bad_name!r})" in result.output, result.output
    assert calls == [], f"the body of {command_key} ran: {calls}"


@pytest.mark.parametrize("command_key", sorted(_COMMANDS))
def test_each_command_runs_its_body_for_a_valid_name(
    archi_home, monkeypatch, command_key
):
    # The control for the test above: the spy is on the path of each command.
    command, args, target = _COMMANDS[command_key]
    calls = _spy_on_body(monkeypatch, target)

    result = CliRunner().invoke(command, ["--name", "alpha", *args])

    assert isinstance(result.exception, _BodyRan), result.output
    assert len(calls) == 1, calls
    assert NAME_RULE not in result.output, result.output


def test_delete_with_a_whitespace_name_never_deletes_the_stripped_deployment(
    archi_home, monkeypatch
):
    # Plan step 3 (a) of #880.
    _add_deployments(archi_home, ["alpha", "alpha "])
    deleted = []

    def _record(self, deployment_name, **kwargs):
        deleted.append(deployment_name)

    monkeypatch.setattr(DeploymentManager, "delete_deployment", _record)

    refused = CliRunner().invoke(cli_main.delete, ["--name", "alpha "])

    assert refused.exit_code == 2, refused.output
    assert NAME_RULE in refused.output, refused.output
    assert deleted == [], deleted
    assert (archi_home / "archi-alpha").is_dir()
    assert (archi_home / "archi-alpha ").is_dir()

    # The control: without the legacy directory, the valid name deletes
    # `alpha`. While `archi-alpha ` exists, `delete --name alpha` refuses: the
    # two directories are one compose project (#887).
    shutil.rmtree(archi_home / "archi-alpha ")
    accepted = CliRunner().invoke(cli_main.delete, ["--name", "alpha"])

    assert accepted.exit_code == 0, accepted.output
    assert deleted == ["alpha"], deleted


def test_create_with_a_whitespace_name_refuses_before_any_work(archi_home, monkeypatch):
    # Plan step 3 (b) of #880.
    calls = _spy_on_body(monkeypatch, "setup_cli_logging")

    result = CliRunner().invoke(
        cli_main.create, ["--name", "alpha ", "-c", "x.yaml", "--dry"]
    )

    assert result.exit_code == 2, result.output
    assert NAME_RULE in result.output, result.output
    assert "Starting ARCHI deployment process" not in result.output, result.output
    assert calls == [], calls
    assert not (archi_home / "archi-alpha ").exists()
    assert not archi_home.exists() or list(archi_home.iterdir()) == []


def test_delete_list_shows_a_bad_name_with_repr(archi_home):
    # Plan step 3 (c) of #880. `archi-` is the directory of an empty name.
    _add_deployments(archi_home, ["alpha", "alpha ", " beta", ""])

    result = CliRunner().invoke(cli_main.delete, ["--list"])

    assert result.exit_code == 0, result.output
    lines = _lines(result)
    assert lines[lines.index("Available deployments:") + 1 :] == [
        "  - ''",
        "  - ' beta'",
        "  - alpha",
        "  - 'alpha '",
    ], lines


def test_delete_without_a_name_shows_a_bad_name_with_repr(archi_home):
    _add_deployments(archi_home, ["alpha", "alpha "])

    result = CliRunner().invoke(cli_main.delete, [])

    assert result.exit_code != 0, result.output
    assert "Available deployments: alpha, 'alpha '" in _lines(result), result.output


@pytest.mark.parametrize("value", [None, "alpha", "a b", "archi-dev"])
def test_validate_passes_none_and_a_valid_name_through(value):
    assert validate_deployment_name(None, None, value) is value


@pytest.mark.parametrize("value", BAD_NAMES)
def test_validate_refuses_each_bad_name(value):
    with pytest.raises(click.BadParameter) as raised:
        validate_deployment_name(None, None, value)

    assert str(raised.value) == f"{NAME_RULE} (got {value!r})."


@pytest.mark.parametrize(
    ("name", "shown"),
    [
        ("alpha", "alpha"),
        ("a b", "a b"),
        ("alpha ", "'alpha '"),
        (" beta", "' beta'"),
        ("\talpha", "'\\talpha'"),
        ("", "''"),
    ],
)
def test_display_deployment_name(name, shown):
    assert display_deployment_name(name) == shown


def _all_commands():
    """Each click command of `cli_main`, also the commands inside a group."""
    found = {}
    stack = [obj for obj in vars(cli_main).values() if isinstance(obj, click.Command)]
    while stack:
        command = stack.pop()
        if id(command) in found:
            continue
        found[id(command)] = command
        if isinstance(command, click.Group):
            stack.extend(command.commands.values())
    return list(found.values())


def test_every_name_option_of_the_cli_obeys_the_rule():
    named = {}
    for command in _all_commands():
        for param in command.params:
            if isinstance(param, click.Option) and "--name" in param.opts:
                named[command.name] = param.callback

    assert sorted(named) == ["build", "create", "delete", "evaluate", "restart"], named
    for command_name, callback in named.items():
        assert callback is validate_deployment_name, command_name


CLI_REFERENCE = (
    Path(__file__).resolve().parents[2] / "docs" / "docs" / "cli_reference.md"
)


def test_the_docs_remove_a_legacy_deployment_by_its_directory_label():
    # Compose names the project after the directory with the whitespace
    # removed: Docker Compose 5.6.1 and podman-compose 1.4.0 give `archi-alpha`
    # for both `archi-alpha ` and `archi-alpha` (PR #884 review). So a compose
    # command in the legacy directory acts on the deployment `alpha`. The
    # working_dir label of a container keeps the whitespace, but `docker ps`
    # strips a filter value, so the docs print the label quoted (`%q`) for each
    # container of the project. Docker 29 and Podman 6.1 both ran that format.
    (note,) = [
        line
        for line in CLI_REFERENCE.read_text(encoding="utf-8").splitlines()
        if line.startswith("**Deployment names:**")
    ]

    assert "compose down" not in note, note
    assert "--filter label=com.docker.compose.project=archi-alpha" in note, note
    assert '{{printf "%q" (.Label "com.docker.compose.project.working_dir")}}' in note
