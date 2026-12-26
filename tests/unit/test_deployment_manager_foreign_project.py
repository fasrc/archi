"""archi refuses a deployment whose containers are in another compose project (#902).

An older archi did not pass ``-p``, so ``COMPOSE_PROJECT_NAME`` (shell or the
deployment's ``.env``), a ``name:`` key or a symlinked directory could put the
containers of a deployment in another project. Since #897, ``compose down -p
<project>`` does not find them, so ``archi delete`` removed the directory and
the containers continued to run. Now ``delete_deployment`` and the ``--force``
path of ``create`` and ``evaluate`` list the containers that compose made from
the deployment directory (by its working-directory label) and refuse, before
they stop or remove anything, if one of them is in another project.

Docker Compose writes the directory as it was given, so a container made
through a symlink has another spelling of the same directory (issue #907). One
``ps`` now lists each container that has the label, and a container is of the
deployment if its directory has the same real path. The fake engine below
obeys the ``--filter`` value and the ``--format`` fields of each ``ps``, as
Docker 29.9.2 and Podman 6.1.4 do, so a test of a container made through
another spelling fails on the #902 per-directory lookup.

`setup_cli_logging` calls `logging.basicConfig(force=True)`, so `caplog` gets
no records in a CLI test. The CLI tests read `result.output`.
"""

import itertools
import json
import logging
import os
import re
import shlex
import subprocess
from pathlib import PosixPath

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

PROJECT_LABEL = "com.docker.compose.project"
WORKING_DIR_LABEL = "com.docker.compose.project.working_dir"
FORMAT = (
    '{{.Names}} {{json (.Label "com.docker.compose.project")}} '
    '{{json (.Label "com.docker.compose.project.working_dir")}}'
)
SECRET = "s3cr3t-value-0123"
FOREIGN = "old-chatbot nr-override\n"

TOOLS = pytest.mark.parametrize(
    ("use_podman", "tool"),
    [(False, "docker"), (True, "podman")],
    ids=["docker", "podman"],
)


def lookup_command(tool):
    """The exact lookup command: each container that has a working-directory label."""
    return (
        f"{tool} ps -a --filter label=com.docker.compose.project.working_dir "
        f"--format '{FORMAT}'"
    )


def lookup_commands(tool, directory):
    """The lookups for a deployment directory: one ``ps``, whatever the directory."""
    return [lookup_command(tool)]


def engine_text(path):
    """``path`` as Docker 29.9.2 stores it: one U+FFFD for each byte that is not UTF-8."""
    return re.sub(
        "[\udc80-\udcff]",
        "�",
        os.fsencode(path).decode("utf-8", "surrogateescape"),
    )


def engine_json(text):
    """``text`` as a ``{{json}}`` field of Docker 29.9.2 and Podman 6.1.4.

    Go escapes U+2028 and U+2029 and keeps U+0085 and other characters raw
    (measured, issue #910).
    """
    quoted = json.dumps(text, ensure_ascii=False)
    return quoted.replace("\u2028", "\\u2028").replace("\u2029", "\\u2029")


def ps_output(command, containers):
    """Return the stdout of a ``ps`` lookup, as the engine prints it.

    ``containers`` maps a working directory, as the engine stores it, to its
    ``name project`` lines. A ``--filter label=<key>=<value>`` keeps only the
    directory ``<value>`` (in engine text, as Docker compares it); a filter
    with no value keeps each directory. Each line follows ``--format``, and
    ends with a newline. A blank line stays blank.
    """
    args = shlex.split(command)
    label = args[args.index("--filter") + 1].removeprefix("label=")
    key, has_value, value = label.partition("=")
    assert key == WORKING_DIR_LABEL, command
    format_ = args[args.index("--format") + 1]
    lines = []
    for directory, text in containers.items():
        if has_value and directory != engine_text(value):
            continue
        for line in text.splitlines():
            if not line:
                lines.append("")
                continue
            name, _, project = line.partition(" ")
            lines.append(
                format_.replace("{{.Names}}", name)
                .replace('{{json (.Label "%s")}}' % PROJECT_LABEL, engine_json(project))
                .replace(
                    '{{json (.Label "%s")}}' % WORKING_DIR_LABEL,
                    engine_json(directory),
                )
                .replace('{{.Label "%s"}}' % WORKING_DIR_LABEL, directory)
                .replace('{{.Label "%s"}}' % PROJECT_LABEL, project)
            )
    output = "".join(f"{line}\n" for line in lines)
    return output.replace("\r\n", "\n").replace("\r", "\n")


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

    ``ps`` maps a working directory to the ``name project`` lines of its
    containers (default: no container), which ``ps_output`` prints as the
    engine does; ``ps_result`` or ``ps_error`` makes each lookup fail. Each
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
        state["calls"].append(command)
        state["timeouts"].append(timeout)
        if " ps -a " in command:
            if state["ps_error"] is not None:
                raise state["ps_error"]
            if state["ps_result"] is not None:
                return state["ps_result"]
            return ps_output(command, state["ps"]), "", 0
        return "", "", 0

    monkeypatch.setattr(CommandRunner, "run_streaming", staticmethod(_run_streaming))
    return state


def _assert_refusal(
    text, directory, tool, *, container="old-chatbot (project 'nr-override')"
):
    assert container in text, text
    assert f"compose made these containers from {directory}" in text, text
    assert "Nothing was stopped or removed." in text, text
    assert f"List the containers with: {lookup_command(tool)} ." in text, text
    assert (
        "Each line shows a container, its project and the directory that "
        "compose made it from" in text
    ), text
    assert f"remove it with '{tool} rm -f <name>'" in text, text


@TOOLS
def test_the_lookup_is_one_ps_command_for_each_compose_container(
    archi_dir, runner, use_podman, tool
):
    # The filter names the label with no value: Docker 29.9.2 and Podman
    # 6.1.4 then list each container that has the label (issue #907).
    directory = _deployment(archi_dir / "archi-alpha")

    assert DeploymentManager(use_podman).foreign_project_containers(directory) == []

    assert runner["calls"] == [lookup_command(tool)]
    assert shlex.split(runner["calls"][0]) == [
        tool,
        "ps",
        "-a",
        "--filter",
        "label=com.docker.compose.project.working_dir",
        "--format",
        FORMAT,
    ]


@pytest.mark.parametrize(
    ("line", "fields"),
    [
        (
            'old-chatbot "nr-override" "/srv/archi-alpha"',
            ("old-chatbot", "nr-override", "/srv/archi-alpha"),
        ),
        (
            'old-chatbot "nr-override" "/srv/my archi/archi-alpha"',
            ("old-chatbot", "nr-override", "/srv/my archi/archi-alpha"),
        ),
        (
            'old-chatbot "nr-override" "/srv/archi-alpha "',
            ("old-chatbot", "nr-override", "/srv/archi-alpha "),
        ),
        ('unlabeled "" "/srv/archi-alpha"', ("unlabeled", "", "/srv/archi-alpha")),
        ('old-chatbot "nr-override" ""', None),
        ('old-chatbot "nr-override" "archi-alpha"', None),
        ('x "a b" "/srv/archi-alpha"', ("x", "a b", "/srv/archi-alpha")),
        ('old-chatbot "nr-override"', None),
        ("", None),
        (' "nr-override" "/srv/archi-alpha"', None),
        ("old-chatbot nr-override /srv/archi-alpha", None),
        ('old-chatbot 1 "/srv/archi-alpha"', None),
        ('old-chatbot "nr-override" 1', None),
        ('old-chatbot "nr-override" "/srv/archi-alpha" x', None),
        ('old-chatbot "nr-override"  "/srv/archi-alpha"', None),
    ],
    ids=[
        "plain",
        "space",
        "trailing-space",
        "no-project",
        "no-directory",
        "relative-directory",
        "spaced-project",
        "two-fields",
        "blank",
        "no-name",
        "not-json",
        "project-not-a-string",
        "directory-not-a-string",
        "text-after-the-directory",
        "two-spaces",
    ],
)
def test_a_lookup_line_splits_into_name_project_and_directory(line, fields):
    assert dm_module.parse_container_line(line) == fields


def test_a_working_directory_with_a_space_is_found(tmp_path, runner):
    directory = _deployment(tmp_path.resolve() / "my archi" / "archi-alpha")
    runner["ps"][str(directory)] = FOREIGN

    found = DeploymentManager().foreign_project_containers(directory)

    assert found == [("old-chatbot", "nr-override")]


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
def test_a_symlinked_directory_is_found_by_its_path_and_its_real_path(
    tmp_path, archi_dir, runner, use_podman, tool
):
    # podman-compose writes the real path in the working-directory label;
    # Docker Compose writes the path as given. One lookup finds both, and a
    # container that shows under both is returned once.
    target = _deployment(tmp_path.resolve() / "elsewhere" / "archi-real")
    link = archi_dir / "archi-alpha"
    link.symlink_to(target, target_is_directory=True)
    runner["ps"][str(link)] = "old-chatbot nr-override\n"
    runner["ps"][str(target)] = "old-chatbot nr-override\nold-grader archi-real\n"

    found = DeploymentManager(use_podman).foreign_project_containers(link)

    assert runner["calls"] == [lookup_command(tool)]
    assert found == [("old-chatbot", "nr-override"), ("old-grader", "archi-real")]


@TOOLS
def test_delete_refuses_a_container_made_through_another_spelling(
    tmp_path, archi_dir, runner, use_podman, tool
):
    # Issue #907: an older archi made the container through <alias>, a
    # symlink to ARCHI_DIR, and Docker Compose wrote <alias>/archi-alpha in
    # the label. The #902 lookup filtered on ARCHI_DIR/archi-alpha only, so it
    # found nothing, and delete ran compose down and removed the directory.
    directory = _deployment(archi_dir / "archi-alpha")
    alias = tmp_path / "alias"
    alias.symlink_to(archi_dir, target_is_directory=True)
    runner["ps"][str(alias / "archi-alpha")] = FOREIGN

    with pytest.raises(dm_module.ForeignProjectError) as error:
        DeploymentManager(use_podman).delete_deployment(
            "alpha", remove_images=True, remove_volumes=False, remove_files=True
        )

    _assert_refusal(str(error.value), directory, tool)
    assert runner["calls"] == [lookup_command(tool)]
    assert not any(call.endswith(" down") for call in runner["calls"])
    assert (directory / "marker.txt").exists()


@TOOLS
def test_a_container_of_another_deployment_directory_is_not_returned(
    archi_dir, runner, use_podman, tool
):
    directory = _deployment(archi_dir / "archi-alpha")
    other = _deployment(archi_dir / "archi-beta")
    runner["ps"][str(other)] = "old-beta nr-override\narchi-beta-chatbot-1 archi-beta\n"

    assert DeploymentManager(use_podman).foreign_project_containers(directory) == []
    assert DeploymentManager(use_podman).foreign_project_containers(other) == [
        ("old-beta", "nr-override")
    ]


def test_a_legacy_directory_with_trailing_whitespace_is_another_directory(
    archi_dir, runner
):
    # The label of a container made from the legacy directory `archi-alpha `
    # keeps the whitespace (Docker 29.9.2 and Podman 6.1.4 print it), and the
    # real path of that directory is not the real path of `archi-alpha`.
    directory = _deployment(archi_dir / "archi-alpha")
    _deployment(archi_dir / "archi-alpha ")
    runner["ps"][str(archi_dir / "archi-alpha ")] = FOREIGN

    assert DeploymentManager().foreign_project_containers(directory) == []


@pytest.mark.parametrize("label", ["", "archi-alpha", "."])
def test_a_relative_or_empty_directory_label_never_matches(
    archi_dir, runner, monkeypatch, label
):
    # A relative path would resolve against the current directory of archi,
    # not against the directory that compose ran in. The parser needs an
    # absolute directory, so such a label never matches, even from here.
    directory = _deployment(archi_dir / "archi-alpha")
    monkeypatch.chdir(directory if label != "archi-alpha" else archi_dir)
    runner["ps"][label] = FOREIGN

    assert DeploymentManager().foreign_project_containers(directory) == []


@TOOLS
def test_a_project_with_a_space_is_found(archi_dir, runner, use_podman, tool):
    # podman-compose 1.4.0 keeps a -p value such as 'a b' as given, so the
    # project label can hold a space; the #902 lookup refused its container.
    directory = _deployment(archi_dir / "archi-alpha")
    runner["ps"][str(directory)] = "old-chatbot a b\n"

    found = DeploymentManager(use_podman).foreign_project_containers(directory)

    assert found == [("old-chatbot", "a b")]


@pytest.mark.parametrize(
    "separator", ["\u2028", "\u2029", "\x85", "\x0b", "\x0c", "\x1c"]
)
def test_a_line_separator_in_a_label_adds_no_container(archi_dir, runner, separator):
    # str.splitlines() splits at these characters too. A label of another
    # directory must not add a container that does not exist to the refusal.
    directory = _deployment(archi_dir / "archi-alpha")
    label = f"/tmp/elsewhere{separator}ghost nr-phantom {directory}"
    runner["ps"][label] = "other-chatbot nr-other\n"

    assert DeploymentManager().foreign_project_containers(directory) == []


@pytest.mark.parametrize("separator", ["\x85", "\u2028"], ids=["nel", "u2028"])
def test_a_deployment_directory_with_a_line_separator_is_found(
    tmp_path, runner, separator
):
    # The engines print U+0085 raw inside a {{json}} string. Only a newline
    # ends a line: str.splitlines() also splits at U+0085 and cut the line of
    # the deployment's own container (issue #910, N2).
    try:
        directory = _deployment(tmp_path.resolve() / f"a{separator}b" / "archi-alpha")
    except (OSError, UnicodeEncodeError):
        pytest.skip("the file system refuses the name")
    runner["ps"][str(directory)] = FOREIGN

    found = DeploymentManager().foreign_project_containers(directory)

    assert found == [("old-chatbot", "nr-override")]


def test_an_odd_label_of_another_directory_does_not_stop_the_lookup(archi_dir, runner):
    # A label of a directory that is gone, and a label that holds a NUL (on
    # which os.path.realpath raises ValueError), never match; the lookup goes
    # on and still finds the container of the deployment.
    directory = _deployment(archi_dir / "archi-alpha")
    runner["ps"]["/nonexistent/old-project"] = "old-a nr-a\n"
    runner["ps"]["/tmp/a\x00b/archi-alpha"] = "old-b nr-b\n"
    runner["ps"][str(directory)] = FOREIGN

    found = DeploymentManager().foreign_project_containers(directory)

    assert found == [("old-chatbot", "nr-override")]


def test_a_path_that_is_not_utf8_is_found_as_the_engine_stores_it(tmp_path, runner):
    # Docker 29.9.2 stores each byte that is not UTF-8 as U+FFFD, so the label
    # has no real path to compare. The #902 filter matched that exact value;
    # the lookup keeps it.
    try:
        directory = _deployment(tmp_path.resolve() / "x\udcff" / "archi-alpha")
    except (OSError, UnicodeEncodeError):
        pytest.skip("the file system refuses a name that is not UTF-8")
    runner["ps"][engine_text(str(directory))] = FOREIGN

    found = DeploymentManager().foreign_project_containers(directory)

    assert found == [("old-chatbot", "nr-override")]


def test_a_failed_lookup_warns_once_and_finds_no_container(
    tmp_path, archi_dir, runner, caplog
):
    # One lookup: if it fails, no container is found and one WARNING names
    # the deployment directory (the fail-open policy of #902).
    target = _deployment(tmp_path.resolve() / "elsewhere" / "archi-real")
    link = archi_dir / "archi-alpha"
    link.symlink_to(target, target_is_directory=True)
    runner["ps"][str(target)] = FOREIGN
    runner["ps_result"] = ("", "Error: engine busy\n", 125)
    caplog.set_level(logging.DEBUG, logger=dm_module.__name__)

    found = DeploymentManager(True).foreign_project_containers(link)

    assert found == []
    assert runner["calls"] == [lookup_command("podman")]
    warnings = [r.getMessage() for r in caplog.records if r.levelno == logging.WARNING]
    assert warnings == [
        f"Could not list the containers of {link} (exit code 125): "
        "Error: engine busy"
    ]


def test_a_timed_out_lookup_warns_once_and_finds_no_container(
    tmp_path, archi_dir, runner, caplog
):
    # As the failed lookup above, with the error of the time limit (#905).
    # There is one lookup (issue #907), so no second lookup can find the
    # container: the fail-open policy of #902 gives no container.
    target = _deployment(tmp_path.resolve() / "elsewhere" / "archi-real")
    link = archi_dir / "archi-alpha"
    link.symlink_to(target, target_is_directory=True)
    runner["ps"][str(target)] = FOREIGN
    runner["ps_error"] = subprocess.TimeoutExpired(f"podman ps {SECRET}", 15)
    caplog.set_level(logging.DEBUG, logger=dm_module.__name__)

    manager = DeploymentManager(True, secret_values=[SECRET])
    found = manager.foreign_project_containers(link)

    assert found == []
    assert runner["calls"] == [lookup_command("podman")]
    warnings = [r.getMessage() for r in caplog.records if r.levelno == logging.WARNING]
    assert warnings == [
        f"Could not list the containers of {link}: "
        "Command 'podman ps [REDACTED]' timed out after 15 seconds"
    ]


def test_the_lookup_has_a_time_limit_of_15_seconds(tmp_path, archi_dir, runner):
    # An engine that accepts the connection but never answers made the lookup
    # wait forever (issue #905). The one lookup (issue #907), also of a
    # symlinked directory, has the time limit.
    target = _deployment(tmp_path.resolve() / "elsewhere" / "archi-real")
    link = archi_dir / "archi-alpha"
    link.symlink_to(target, target_is_directory=True)

    DeploymentManager().foreign_project_containers(link)

    assert dm_module.LOOKUP_TIMEOUT_SECONDS == 15
    assert runner["calls"] == [lookup_command("docker")]
    assert runner["timeouts"] == [dm_module.LOOKUP_TIMEOUT_SECONDS]


def test_delete_gives_the_time_limit_to_the_lookup_only(archi_dir, runner):
    # The compose commands after the lookup keep no time limit (issue #905,
    # out of scope): a slow but working `compose down` must not be stopped.
    directory = _deployment(archi_dir / "archi-alpha")

    DeploymentManager().delete_deployment(
        "alpha", remove_images=True, remove_files=True
    )

    compose = f"docker compose -f {directory / 'compose.yaml'} -p archi-alpha"
    assert list(zip(runner["calls"], runner["timeouts"])) == [
        (lookup_command("docker"), dm_module.LOOKUP_TIMEOUT_SECONDS),
        (f"{compose} images -q", None),
        (f"{compose} down", None),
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
    assert runner["calls"] == [lookup_command(tool)]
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
    assert runner["calls"] == [lookup_command(tool)]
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
        lookup_command(tool),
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
    assert runner["calls"] == [lookup_command("docker")]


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
        lookup_command(tool),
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
    assert runner["calls"] == [lookup_command("docker"), f"{compose} down"]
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


def test_a_lookup_that_can_not_start_masks_a_secret_value_with_a_backslash(
    tmp_path, caplog
):
    # Codex review of PR #909: the deployment directory is gone when the
    # lookup starts, so Popen raises FileNotFoundError. Its text shows the
    # directory with repr(), which doubles each backslash, so the mask of
    # the value did not find it and the WARNING showed ab\\cd-0123456789.
    secret = "ab\\cd-0123456789"
    directory = tmp_path.resolve() / secret / "archi-alpha"
    caplog.set_level(logging.DEBUG, logger=dm_module.__name__)

    found = DeploymentManager(secret_values=[secret]).foreign_project_containers(
        directory
    )

    assert found == []
    masked = str(directory).replace(secret, "[REDACTED]")
    warnings = [r.getMessage() for r in caplog.records if r.levelno == logging.WARNING]
    assert warnings == [
        f"Could not list the containers of {masked}: "
        f"[Errno 2] No such file or directory: {masked}"
    ]
    assert not any("cd-0123456789" in r.getMessage() for r in caplog.records)


@pytest.mark.parametrize(
    ("error", "text"),
    [
        (FileNotFoundError(2, "No such file", PosixPath("/a\\b")), "/a\\b"),
        (FileNotFoundError(2, "No such file", b"/a\\b"), "/a\\b"),
        (FileNotFoundError(2, "No such file", "/a\\b"), "/a\\b"),
        (OSError(9, "Bad file descriptor", 3), "3"),
    ],
    ids=["path", "bytes", "str", "int"],
)
def test_the_error_text_gives_the_file_name_as_it_is(error, text):
    assert (
        dm_module.error_text(error) == f"[Errno {error.errno}] {error.strerror}: {text}"
    )


@pytest.mark.parametrize(
    "error",
    [
        FileNotFoundError("No such file: docker"),
        subprocess.TimeoutExpired("docker ps", 15),
        ValueError("No closing quotation"),
    ],
    ids=["no-file-name", "time-limit", "other"],
)
def test_the_error_text_of_other_errors_is_their_text(error):
    assert dm_module.error_text(error) == str(error)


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
    assert runner["calls"] == [lookup_command(tool)]


def test_force_goes_on_with_no_container_of_another_project(archi_dir, runner):
    directory = _deployment(archi_dir / "archi-alpha")
    runner["ps"][str(directory)] = "archi-alpha-chatbot-1 archi-alpha\n"

    handle_existing_deployment(directory, "alpha", True)

    assert runner["calls"] == [lookup_command("docker")]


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


def test_f1_truncated_utf8_sequence_gives_one_replacement_per_byte(tmp_path, runner):
    # Docker 29.9.2 writes one U+FFFD for EACH byte that is not UTF-8: the
    # bytes x\xe2\x82 give two U+FFFD, not one for the truncated sequence.
    # `decode("utf-8", "replace")` gives one U+FFFD for the truncated sequence;
    # the surrogateescape approach gives one per byte (post-PR finding F1).
    try:
        directory = _deployment(tmp_path.resolve() / "x\udce2\udc82" / "archi-alpha")
    except (OSError, UnicodeEncodeError):
        pytest.skip("the file system refuses a name that is not UTF-8")
    runner["ps"][engine_text(str(directory))] = FOREIGN

    found = DeploymentManager().foreign_project_containers(directory)

    assert found == [("old-chatbot", "nr-override")]
    assert dm_module.label_text(str(directory)).count("�") == 2


@pytest.mark.parametrize(
    ("sep_char", "sep_id"),
    [("\r", "cr"), ("\n", "lf")],
    ids=["cr", "lf"],
)
def test_f2a_a_deployment_directory_with_cr_or_lf_is_found(
    tmp_path, runner, sep_char, sep_id
):
    # JSON-encoding the directory field means a CR or LF in the path stays
    # inside the quoted field (post-PR finding F2a).
    try:
        directory = _deployment(
            tmp_path.resolve() / f"archi{sep_char}dir" / "archi-alpha"
        )
    except (OSError, UnicodeEncodeError):
        pytest.skip("the file system refuses a name with a control character")
    runner["ps"][str(directory)] = FOREIGN

    found = DeploymentManager().foreign_project_containers(directory)

    assert found == [("old-chatbot", "nr-override")]


@pytest.mark.parametrize(
    ("project", "pid"),
    [("nr\nx", "lf-middle"), ("nr\rx", "cr-middle"), ("nr\n", "lf-end")],
    ids=["lf-middle", "cr-middle", "lf-end"],
)
@TOOLS
def test_f2a_a_project_with_cr_or_lf_is_found(
    archi_dir, runner, project, pid, use_podman, tool
):
    # A CR or LF inside a project label stays inside the JSON-quoted field
    # and does not split the line (post-PR finding F2a).
    directory = _deployment(archi_dir / "archi-alpha")
    runner["ps_result"] = (
        f"old-chatbot {json.dumps(project)} {json.dumps(str(directory))}\n",
        "",
        0,
    )

    found = DeploymentManager(use_podman).foreign_project_containers(directory)

    assert found == [("old-chatbot", project)]


@pytest.mark.parametrize("sep", ["\n", "\r", "\r\n"], ids=["lf", "cr", "crlf"])
def test_f2b_a_newline_or_cr_in_a_label_directory_adds_no_container(
    archi_dir, runner, sep
):
    # JSON-encoding the directory field keeps a CR/LF inside the quoted value;
    # a label of another directory cannot inject a ghost container (post-PR F2b).
    directory = _deployment(archi_dir / "archi-alpha")
    runner["ps"][f"/tmp/x{sep}ghost nr-ghost {directory}"] = "other-chatbot nr-other\n"

    assert DeploymentManager().foreign_project_containers(directory) == []


def test_f3_recursion_error_in_realpath_does_not_stop_the_lookup(
    archi_dir, runner, monkeypatch
):
    # ~1100 symlinks cause os.path.realpath to raise RecursionError on Python
    # 3.11; a label on which it raises must not stop the lookup (post-PR F3).
    directory = _deployment(archi_dir / "archi-alpha")
    runner["ps"]["/some/other/dir"] = "old-other nr-other\n"
    runner["ps"][str(directory)] = FOREIGN
    real_realpath = os.path.realpath

    def _patched(path, **kwargs):
        if path == "/some/other/dir":
            raise RecursionError("maximum recursion depth exceeded")
        return real_realpath(path, **kwargs)

    monkeypatch.setattr(dm_module.os.path, "realpath", _patched)

    found = DeploymentManager().foreign_project_containers(directory)

    assert found == [("old-chatbot", "nr-override")]
