"""archi delete --list, and archi delete with no --name, list the deployments (#869).

`DeploymentManager` has no `list_deployments` method, so before #869 both paths
failed with an `AttributeError`. `delete` now scans the `archi-*` directories
under `ARCHI_DIR`, as `archi list-deployments` does. It reads `ARCHI_DIR` from
the environment, as `DeploymentManager.delete_deployment` does, so that each
name it lists is a name that `archi delete --name` finds.

`setup_cli_logging` calls `logging.basicConfig(force=True)`, which removes the
pytest capture handler. Its new handler writes `[archi] <message>` to the
stderr of `CliRunner`, so these tests read the log lines from `result.output`.
"""

import pytest
from click.testing import CliRunner

from src.cli import cli_main
from src.cli.utils.command_runner import CommandRunner
from tests.unit.test_cli_create_dev_smoke import archi_home


def _add_deployments(home, names, compose=True):
    """Make one `archi-<name>` directory for each name, in the given order."""
    for name in names:
        deployment_dir = home / f"archi-{name}"
        deployment_dir.mkdir(parents=True)
        if compose:
            (deployment_dir / "compose.yaml").write_text("services: {}\n")


def _lines(result):
    """The output lines, with the `[archi] ` prefix of a log line removed."""
    return [line.removeprefix("[archi] ") for line in result.output.splitlines()]


def test_delete_list_names_each_deployment_in_sorted_order(archi_home):
    # Neither the creation order nor its reverse is sorted, so the order of
    # the output comes from the sort and not from the directory scan.
    _add_deployments(archi_home, ["gamma", "alpha", "beta"])
    (archi_home / "archi-notadir").write_text("a file, not a deployment\n")
    (archi_home / "other").mkdir()

    result = CliRunner().invoke(cli_main.delete, ["--list"])

    assert result.exit_code == 0, result.output
    lines = _lines(result)
    start = lines.index("Available deployments:")
    assert lines[start + 1 :] == ["  - alpha", "  - beta", "  - gamma"], lines
    assert "AttributeError" not in result.output, result.output
    assert "Traceback" not in result.output, result.output


@pytest.mark.parametrize("make_home", [False, True], ids=["no-dir", "empty-dir"])
def test_delete_list_with_no_deployments(archi_home, make_home):
    if make_home:
        archi_home.mkdir()

    result = CliRunner().invoke(cli_main.delete, ["--list"])

    assert result.exit_code == 0, result.output
    assert "No deployments found" in _lines(result), result.output
    assert "Traceback" not in result.output, result.output


def test_delete_without_a_name_names_the_deployments(archi_home):
    _add_deployments(archi_home, ["beta", "alpha"])

    result = CliRunner().invoke(cli_main.delete, [])

    assert result.exit_code != 0, result.output
    lines = _lines(result)
    assert "Error: Please provide a deployment name using --name." in lines, lines
    assert "Available deployments: alpha, beta" in lines, lines
    assert "AttributeError" not in result.output, result.output


def test_delete_without_a_name_and_no_deployments(archi_home):
    result = CliRunner().invoke(cli_main.delete, [])

    assert result.exit_code != 0, result.output
    lines = _lines(result)
    assert "Error: Please provide a deployment name using --name." in lines, lines
    assert "No deployments found. Use 'archi create' to create one." in lines, lines
    assert "AttributeError" not in result.output, result.output


def test_delete_list_reads_archi_dir_from_the_environment(tmp_path, monkeypatch):
    """The list and the delete read the same directory.

    `delete_deployment` reads the `ARCHI_DIR` environment variable when it
    runs. The module constant `cli_main.ARCHI_DIR` is read once, at import, so
    the test gives the two different values.
    """
    env_home = tmp_path / "env-home"
    constant_home = tmp_path / "constant-home"
    _add_deployments(env_home, ["fromenv"])
    _add_deployments(constant_home, ["fromconstant"])
    monkeypatch.setenv("ARCHI_DIR", str(env_home))
    monkeypatch.setattr(cli_main, "ARCHI_DIR", str(constant_home))

    result = CliRunner().invoke(cli_main.delete, ["--list"])

    assert result.exit_code == 0, result.output
    assert "  - fromenv" in _lines(result), result.output
    assert "fromconstant" not in result.output, result.output


def test_a_listed_name_is_a_name_that_delete_finds(archi_home, monkeypatch):
    """A name can hold `archi-`: `archi create --name archi-dev` makes `archi-archi-dev`.

    Only the leading `archi-` of the directory name is removed, so the listed
    name finds the directory again.
    """
    _add_deployments(archi_home, ["archi-dev"])
    monkeypatch.setattr(
        CommandRunner, "run_streaming", staticmethod(lambda *a, **k: ("", "", 0))
    )

    listed = CliRunner().invoke(cli_main.delete, ["--list"])

    assert listed.exit_code == 0, listed.output
    lines = _lines(listed)
    assert lines[lines.index("Available deployments:") + 1 :] == [
        "  - archi-dev"
    ], lines

    deleted = CliRunner().invoke(cli_main.delete, ["--name", "archi-dev"])

    assert deleted.exit_code == 0, deleted.output
    assert not (archi_home / "archi-archi-dev").exists(), deleted.output


@pytest.mark.parametrize("make_home", [False, True], ids=["no-dir", "empty-dir"])
def test_list_deployments_with_no_deployments(archi_home, make_home):
    if make_home:
        archi_home.mkdir()

    result = CliRunner().invoke(cli_main.list_deployments, [])

    assert result.exit_code == 0, result.output
    assert result.output == "No deployments found\n"


def test_list_deployments_output_is_unchanged(archi_home):
    """`archi list-deployments` prints what it printed before #869.

    The command prints the directories in the order of the directory scan,
    which is not fixed, so the test compares the deployment lines as a set.
    """
    _add_deployments(archi_home, ["alpha"])
    _add_deployments(archi_home, ["beta"], compose=False)
    (archi_home / "archi-notadir").write_text("a file, not a deployment\n")
    (archi_home / "other").mkdir()

    result = CliRunner().invoke(cli_main.list_deployments, [])

    assert result.exit_code == 0, result.output
    lines = result.output.splitlines()
    assert lines[0] == "Existing deployments:", lines
    assert sorted(lines[1:]) == ["  alpha", "  beta (incomplete)"], lines


@pytest.mark.parametrize(
    ("names", "expected"),
    [
        (["beta", "alpha"], "Available deployments:\n  - alpha\n  - beta\n"),
        ([], "No deployments found\n"),
    ],
    ids=["two-deployments", "no-deployment"],
)
@pytest.mark.parametrize(
    "verbosity", [[], ["--verbosity", "2"]], ids=["default", "verbosity-2"]
)
def test_delete_list_prints_to_stdout_at_any_verbosity(
    archi_home, names, expected, verbosity
):
    # The list is the result of the command, as for `archi list-deployments`,
    # so it goes to stdout and not through the logger (PR #876 review). At
    # verbosity 2 the logger drops INFO lines.
    archi_home.mkdir(parents=True, exist_ok=True)
    _add_deployments(archi_home, names)

    result = CliRunner(mix_stderr=False).invoke(cli_main.delete, ["--list", *verbosity])

    assert result.exit_code == 0, result.output
    assert result.stdout == expected
