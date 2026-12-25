"""The foreign-container lookup reads the engine's output as UTF-8 (issue #910, N1).

``Popen(text=True)`` decodes with the locale codec and ``errors="strict"``.
Under a locale that is not UTF-8, the first byte that is not ASCII stopped the
reader thread of ``CommandRunner.run_streaming``: it logged the error at DEBUG
and dropped the rest of the output, and the engine still exited 0. One
container on the host with a project or directory that is not ASCII then hid
every container after it, so ``archi delete`` did not refuse.

Each test runs the real lookup in a child Python under ``LC_ALL=C`` with locale
coercion and UTF-8 mode off, against a stub ``docker`` that prints UTF-8 bytes
as Docker 29.9.2 does.
"""

import json
import logging
import os
import subprocess
import sys
from pathlib import Path

import pytest

from src.cli.managers.deployment_manager import DeploymentManager
from src.cli.utils.command_runner import CommandRunner
from tests.unit.test_deployment_manager_foreign_project import engine_text

REPO_ROOT = Path(__file__).resolve().parents[2]

LOOKUP_CHILD = """
import json, locale, os, sys
from pathlib import Path
from src.cli.managers.deployment_manager import DeploymentManager
directory = Path(os.fsdecode(bytes.fromhex(sys.argv[1])))
found = DeploymentManager().foreign_project_containers(directory)
print(json.dumps({"encoding": locale.getpreferredencoding(False), "found": found}))
"""

RUNNER_CHILD = """
import json, locale, sys
from src.cli.utils.command_runner import CommandRunner
stdout, stderr, code = CommandRunner.run_streaming(sys.argv[1], encoding="utf-8")
print(json.dumps({"encoding": locale.getpreferredencoding(False), "stdout": stdout}))
"""


def _ascii_env(tmp_path, output):
    """An environment whose locale is ASCII and whose ``docker`` prints ``output``."""
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir(exist_ok=True)
    stub = bin_dir / "docker"
    stub.write_text('#!/bin/sh\nexec cat "$ARCHI_TEST_PS_OUTPUT"\n')
    stub.chmod(0o755)
    output_file = tmp_path / "ps-output"
    output_file.write_bytes(output)
    env = dict(os.environ)
    env.pop("PYTHONIOENCODING", None)
    env.update(
        PATH=f"{bin_dir}{os.pathsep}{env.get('PATH', '')}",
        LC_ALL="C",
        LANG="C",
        PYTHONCOERCECLOCALE="0",
        PYTHONUTF8="0",
        ARCHI_TEST_PS_OUTPUT=str(output_file),
    )
    return env


def _run_child(code, arg, env):
    result = subprocess.run(
        [sys.executable, "-c", code, arg],
        cwd=REPO_ROOT,
        env=env,
        capture_output=True,
        timeout=120,
    )
    assert result.returncode == 0, result.stderr.decode("utf-8", "replace")
    report = json.loads(result.stdout.decode("ascii").splitlines()[-1])
    # The test means nothing under a UTF-8 locale: make sure it is ASCII.
    assert report["encoding"].lower().replace("-", "") not in {"utf8"}, report
    return report


def _lookup(tmp_path, directory, lines):
    output = "".join(f"{line}\n" for line in lines).encode("utf-8")
    env = _ascii_env(tmp_path, output)
    report = _run_child(LOOKUP_CHILD, os.fsencode(directory).hex(), env)
    return [tuple(item) for item in report["found"]]


def _deployment(directory):
    directory.mkdir(parents=True)
    (directory / "compose.yaml").write_text("services:\n  chatbot: {}\n")
    return directory


def _line(name, project, directory):
    return " ".join(
        [
            name,
            json.dumps(project, ensure_ascii=False),
            json.dumps(directory, ensure_ascii=False),
        ]
    )


def test_a_non_ascii_container_before_it_does_not_hide_the_foreign_one(tmp_path):
    directory = _deployment(tmp_path.resolve() / "archi-alpha")
    lines = [
        _line("other", "josé", "/tmp/elsewhere-é"),
        _line("old-chatbot", "nr-override", engine_text(str(directory))),
    ]

    assert _lookup(tmp_path, directory, lines) == [("old-chatbot", "nr-override")]


def test_a_deployment_directory_that_is_not_utf8_is_found(tmp_path):
    try:
        directory = _deployment(tmp_path.resolve() / os.fsdecode(b"archi-\xffalpha"))
    except (OSError, UnicodeError) as error:
        pytest.skip(f"the file system refuses the name: {error}")
    lines = [_line("old-chatbot", "nr-override", engine_text(str(directory)))]

    assert _lookup(tmp_path, directory, lines) == [("old-chatbot", "nr-override")]


def test_a_non_ascii_symlink_spelling_of_the_directory_is_found(tmp_path):
    # The label is the directory through a symlink whose name is not ASCII.
    # The real path of the label must be taken in the file system encoding.
    root = tmp_path.resolve()
    directory = _deployment(root / "real" / "archi-alpha")
    link = root / "josé-link"
    os.symlink(os.fsencode(root / "real"), os.fsencode(link))
    lines = [_line("old-chatbot", "nr-override", f"{link}/archi-alpha")]

    assert _lookup(tmp_path, directory, lines) == [("old-chatbot", "nr-override")]


def test_the_runner_decodes_utf8_with_replacement_when_asked(tmp_path):
    data = tmp_path / "data"
    data.write_bytes(b"jos\xc3\xa9 \xff end\n")
    env = _ascii_env(tmp_path, b"")

    report = _run_child(RUNNER_CHILD, f"cat {data}", env)

    assert report["stdout"] == "josé \ufffd end\n"


def test_the_lookup_output_is_not_logged(tmp_path, monkeypatch, caplog):
    # Codex review of PR #909, round 2: the lookup prints each label as a JSON
    # string, and JSON writes a quote or a backslash with an escape, so the
    # mask of each DEBUG line missed such a secret value. The lookup output
    # (each compose container of the host) is now not logged.
    secret = 'pa"ss\\word-0123456789'
    directory = _deployment(tmp_path.resolve() / "archi-alpha")
    output = _line("old-chatbot", f"nr-{secret}", engine_text(str(directory)))
    env = _ascii_env(tmp_path, f"{output}\n".encode("utf-8"))
    monkeypatch.setenv("PATH", env["PATH"])
    monkeypatch.setenv("ARCHI_TEST_PS_OUTPUT", env["ARCHI_TEST_PS_OUTPUT"])
    caplog.set_level(logging.DEBUG)

    found = DeploymentManager(secret_values=[secret]).foreign_project_containers(
        directory
    )

    assert found == [("old-chatbot", f"nr-{secret}")]
    escaped = json.dumps(secret)[1:-1]
    messages = [record.getMessage() for record in caplog.records]
    assert any(m.startswith("Executing command:") for m in messages), messages
    assert not any(secret in m or escaped in m for m in messages), messages


def test_the_runner_can_keep_stdout_out_of_the_log(tmp_path, caplog):
    data = tmp_path / "data"
    data.write_text("a line of stdout\n")
    caplog.set_level(logging.DEBUG)

    result = CommandRunner.run_streaming(f"cat {data}", log_stdout=False)

    assert result == ("a line of stdout\n", "", 0)
    messages = [record.getMessage() for record in caplog.records]
    assert not any("a line of stdout" in m for m in messages), messages
