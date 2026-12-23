"""The rule for an archi deployment name (issue #880).

``archi create --name <n>`` makes the directory ``archi-<n>``, and the other
commands find a deployment by the same name. Before #880, ``archi delete``
stripped the name and the other commands did not. So ``archi create --name
"alpha "`` made ``archi-alpha `` (trailing space), and ``archi delete --name
"alpha "`` stopped and removed ``archi-alpha``, a different deployment.

Each ``--name`` option of the CLI now refuses a name that is empty or that
starts or ends with whitespace, before the command does any work. Such a name
can then never be created, and never select another deployment.

Compose names a project after the directory of its compose file (issue #887):
it lowercases the directory name and removes each character outside
``[-_a-z0-9]``; Docker Compose also removes a leading ``-`` or ``_``. archi
passes that name with ``-p`` (issue #897), so ``archi-Alpha``, ``archi-alpha.``
and ``archi-alpha`` are one project, and a compose command for ``Alpha`` acts on
the containers of ``alpha``. ``archi create``, ``delete``, ``restart`` and ``evaluate`` call
``refuse_project_collision``, which refuses a name when another directory
under ``ARCHI_DIR`` gives the same project name. Each ``--name`` option also
refuses ``/`` and NUL, so that a name can not be a path alias of another
directory: pathlib removes a trailing ``/.``, so ``alpha``, a no-break space
and ``/.`` is the directory ``archi-alpha`` with the no-break space.
"""

import re
from pathlib import Path
from typing import List, Optional

import click

NAME_RULE = (
    "a deployment name must not be empty and must not start or end with whitespace"
)

PATH_RULE = "a deployment name must not hold '/' or a NUL character"

_PATH_CHARACTERS = ("/", "\x00")

# Each character that compose removes from a project name, after the lowercase.
_NOT_PROJECT_CHARACTER = re.compile(r"[^-_a-z0-9]")


def is_valid_deployment_name(name: str) -> bool:
    """Return True when ``name`` is not empty and equals ``name.strip()``."""
    return bool(name) and name == name.strip()


def validate_deployment_name(
    ctx: Optional[click.Context],
    param: Optional[click.Parameter],
    value: Optional[str],
) -> Optional[str]:
    """Click callback of a ``--name`` option: refuse a name that breaks the rule.

    ``None`` (the option was not given) passes through, so that an optional
    ``--name`` keeps its own message for a missing name. A name that holds
    ``/`` or a NUL is refused with ``PATH_RULE`` (#887). A valid name is
    returned unchanged; it is never stripped.
    """
    if value is None:
        return value
    if not is_valid_deployment_name(value):
        raise click.BadParameter(f"{NAME_RULE} (got {value!r}).", ctx=ctx, param=param)
    if any(character in value for character in _PATH_CHARACTERS):
        raise click.BadParameter(f"{PATH_RULE} (got {value!r}).", ctx=ctx, param=param)
    return value


def display_deployment_name(name: str) -> str:
    """Return ``name`` as a deployment list shows it.

    A name that breaks the rule (a directory that an older ``archi create``
    made) is shown with ``repr()``, for example ``'alpha '``, so that its
    whitespace is visible. Any other name is shown as it is.
    """
    return name if is_valid_deployment_name(name) else repr(name)


def normalize_project_name(directory_name: str) -> str:
    """Return the compose project name of a compose file in ``directory_name``.

    The rule of Docker Compose 5.6.1: lowercase, remove each character outside
    ``[-_a-z0-9]``, then remove the leading ``-`` and ``_``. podman-compose
    1.4.0 does not remove the leading characters, which never occur in
    ``archi-<name>``.
    """
    return _NOT_PROJECT_CHARACTER.sub("", directory_name.lower()).lstrip("-_")


def compose_project_name(name: str) -> str:
    """Return the compose project name of the deployment ``name``.

    The deployment directory is ``archi-<name>``, so ``Alpha``, ``alpha.`` and
    ``alpha`` all give ``archi-alpha``.
    """
    return normalize_project_name(f"archi-{name}")


def colliding_deployment_dirs(archi_dir: Path, name: str) -> List[Path]:
    """Return the other directories under ``archi_dir`` with the project of ``name``.

    The directory ``archi-<name>`` itself is not in the list, also under a
    second name (a case-insensitive file system, or a symlink). Each other
    directory whose compose project name is ``compose_project_name(name)`` is,
    sorted. The name is compared first, so that an entry of another project
    is never inspected. An entry of the same project that cannot be inspected
    is in the list. A missing ``archi_dir`` gives an empty list.
    """
    if not archi_dir.is_dir():
        return []
    project = compose_project_name(name)
    own = archi_dir / f"archi-{name}"
    return sorted(
        entry
        for entry in archi_dir.iterdir()
        if entry.name != own.name
        and normalize_project_name(entry.name) == project
        and _is_other_directory(entry, own)
    )


def _is_other_directory(entry: Path, own: Path) -> bool:
    """Return True when ``entry`` is a directory other than ``own``.

    An ``OSError`` gives True, so that the caller refuses an entry of the same
    project that it cannot inspect (on Python 3.11, ``is_dir`` can raise
    ``PermissionError``).
    """
    try:
        if not entry.is_dir():
            return False
        return not (own.exists() and entry.samefile(own))
    except OSError:
        return True


def refuse_project_collision(archi_dir: Path, name: str) -> None:
    """Refuse ``name`` when another directory gives its compose project name.

    Raises ``click.ClickException`` that names the directory of ``name`` and
    each other directory, with ``repr()`` so that whitespace is visible. With
    no other directory, it returns ``None``.
    """
    others = colliding_deployment_dirs(archi_dir, name)
    if not others:
        return
    own = str(archi_dir / f"archi-{name}")
    listed = ", ".join(repr(str(other)) for other in others)
    raise click.ClickException(
        f"the deployment {name!r} ({own!r}) has the compose project name "
        f"{compose_project_name(name)!r}, and so does {listed}. A compose command "
        f"for {name!r} would act on the containers of that directory too. See "
        '"Deployment names" in the archi CLI reference.'
    )
