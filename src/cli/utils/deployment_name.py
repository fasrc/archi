"""The rule for an archi deployment name (issue #880).

``archi create --name <n>`` makes the directory ``archi-<n>``, and the other
commands find a deployment by the same name. Before #880, ``archi delete``
stripped the name and the other commands did not. So ``archi create --name
"alpha "`` made ``archi-alpha `` (trailing space), and ``archi delete --name
"alpha "`` stopped and removed ``archi-alpha``, a different deployment.

Each ``--name`` option of the CLI now refuses a name that is empty or that
starts or ends with whitespace, before the command does any work. Such a name
can then never be created, and never select another deployment.
"""

from typing import Optional

import click

NAME_RULE = (
    "a deployment name must not be empty and must not start or end with whitespace"
)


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
    ``--name`` keeps its own message for a missing name. A valid name is
    returned unchanged; it is never stripped.
    """
    if value is None or is_valid_deployment_name(value):
        return value
    raise click.BadParameter(f"{NAME_RULE} (got {value!r}).", ctx=ctx, param=param)


def display_deployment_name(name: str) -> str:
    """Return ``name`` as a deployment list shows it.

    A name that breaks the rule (a directory that an older ``archi create``
    made) is shown with ``repr()``, for example ``'alpha '``, so that its
    whitespace is visible. Any other name is shown as it is.
    """
    return name if is_valid_deployment_name(name) else repr(name)
