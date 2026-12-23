"""deploy/scripts/redeploy.sh: the follow-up compose call names archi's project.

redeploy.sh runs ``archi create --force`` (``archi_deploy``), then one more
``docker compose ... up -d --force-recreate config-seed chatbot`` on the same
deployment. archi passes ``-p <project>`` to compose (issue #897). Without the
same ``-p`` here, ``COMPOSE_PROJECT_NAME`` in the shell, or in the secrets file
that ``--env-file`` reads, sends this second call to another project: one run
of the script then acts on two projects (PR #901 review).

The test runs a copy of redeploy.sh next to a stub lib.sh (no deploy happens)
with a stub ``docker`` that records its arguments.
"""

import shutil
import subprocess
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
REDEPLOY = REPO / "deploy" / "scripts" / "redeploy.sh"

STUB_LIB = """\
DEPLOYMENT="${DEPLOYMENT:-dev}"
ENV_FILE_ABS="$STUB_ENV_FILE"
log() { :; }
archi_deploy() { :; }
"""

STUB_DOCKER = """\
#!/bin/sh
printf '%s\\n' "$*" >> "$STUB_CALLS"
"""


def _redeploy(tmp_path: Path, deployment: str, **env) -> list[str]:
    """Run redeploy.sh with stubs; return the argument line of each docker call."""
    scripts = tmp_path / "scripts"
    scripts.mkdir()
    shutil.copy(REDEPLOY, scripts / "redeploy.sh")
    (scripts / "lib.sh").write_text(STUB_LIB)
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    docker = bin_dir / "docker"
    docker.write_text(STUB_DOCKER)
    docker.chmod(0o755)
    calls = tmp_path / "docker.calls"
    run_env = {
        "PATH": f"{bin_dir}:/usr/bin:/bin",
        "HOME": str(tmp_path / "home"),
        "ARCHI_DIR": str(tmp_path / "archi"),
        "DEPLOYMENT": deployment,
        "STUB_ENV_FILE": str(tmp_path / "secrets.env"),
        "STUB_CALLS": str(calls),
    }
    run_env.update(env)
    result = subprocess.run(
        ["bash", str(scripts / "redeploy.sh")],
        capture_output=True,
        text=True,
        env=run_env,
        check=False,
    )
    assert result.returncode == 0, result.stderr
    return calls.read_text().splitlines()


@pytest.mark.parametrize(
    ("deployment", "project"),
    [("dev", "archi-dev"), ("Claw", "archi-claw"), ("a_B-9", "archi-a_b-9")],
)
def test_the_follow_up_call_names_the_project_of_archi(tmp_path, deployment, project):
    calls = _redeploy(tmp_path, deployment)

    compose_file = tmp_path / "archi" / f"archi-{deployment}" / "compose.yaml"
    assert calls == [
        f"compose -f {compose_file} -p {project} "
        f"--env-file {tmp_path / 'secrets.env'} "
        "up -d --force-recreate config-seed chatbot"
    ]


def test_compose_project_name_in_the_shell_changes_nothing(tmp_path):
    calls = _redeploy(tmp_path, "dev", COMPOSE_PROJECT_NAME="archi-other")

    assert len(calls) == 1, calls
    assert " -p archi-dev " in calls[0]
    assert "archi-other" not in calls[0]
