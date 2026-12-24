import os
import subprocess
import traceback
from pathlib import Path
from typing import Any, Dict, List, Optional

import click
import yaml
from jinja2 import ChainableUndefined, Environment, PackageLoader, select_autoescape

from src.cli.managers.base_image_preflight import (
    enforce_base_images,
    unverified_notes,
)
from src.cli.managers.config_manager import ConfigurationManager
from src.cli.managers.deployment_manager import DeploymentManager
from src.cli.managers.secrets_manager import SecretsManager
from src.cli.managers.templates_manager import (
    TemplateManager,
    extract_port_config,
    validate_port_config,
)
from src.cli.managers.volume_manager import VolumeManager
from src.cli.qa_eval import eval_cli, qa_cli
from src.cli.service_registry import service_registry
from src.cli.source_registry import (
    refuse_input_lists_inside_deployment,
    refuse_missing_input_lists,
    source_registry,
)
from src.cli.tools import sources_builder
from src.cli.tools.config_seed import arm_divergence_refusal, seed_entry
from src.cli.utils.deployment_name import (
    display_deployment_name,
    refuse_project_collision,
    validate_deployment_name,
)
from src.cli.utils.helpers import *
from src.cli.utils.helpers import (
    _infer_gpu_ids_from_compose,
    _infer_host_mode_from_compose,
    _infer_tag_from_compose,
    _load_rendered_configs,
    _validate_non_chatbot_sections,
)
from src.cli.utils.redaction import deployment_secret_values, mask_secret_values
from src.cli.utils.service_builder import ServiceBuilder
from src.utils.benchmark_schema import preflight_benchmark_configs
from src.utils.evaluations_config import refuse_agent_config_inside_deployment
from src.utils.logging import get_logger, setup_cli_logging

# DEFINITIONS
env = Environment(
    loader=PackageLoader("src.cli"),
    autoescape=select_autoescape(),
    undefined=ChainableUndefined,
)
ARCHI_DIR = os.environ.get("ARCHI_DIR", os.path.join(os.path.expanduser("~"), ".archi"))

# Both places that can fail for want of secrets point at the flag, rather than at
# archi's packaged placeholder file, which is not something an operator chose.
_ENV_FILE_HINT = (
    "No --env-file was given, so archi fell back to its packaged placeholder "
    "secrets. Re-run with --env-file <path> supplying the secrets it needs."
)


@click.group()
def cli():
    pass


@click.command()
@click.option(
    "--name",
    "-n",
    type=str,
    required=True,
    callback=validate_deployment_name,
    help="Name of the archi deployment",
)
@click.option(
    "--config",
    "-c",
    "config_files",
    type=str,
    multiple=True,
    help="Path to .yaml archi configuration",
)
@click.option(
    "--config-dir", "-cd", "config_dir", type=str, help="Path to configs directory"
)
@click.option(
    "--env-file", "-e", type=str, required=False, help="Path to .env file with secrets"
)
@click.option(
    "--services",
    "-s",
    callback=parse_services_option,
    help="Comma-separated list of services",
)
@click.option("--podman", "-p", is_flag=True, help="Use Podman instead of Docker")
@click.option(
    "--gpu-ids",
    callback=parse_gpu_ids_option,
    help='GPU configuration: "all" or comma-separated IDs',
)
@click.option(
    "--tag", "-t", type=str, default="2000", help="Image tag for built containers"
)
@click.option("--hostmode", "host_mode", is_flag=True, help="Use host network mode")
@click.option(
    "--verbosity", "-v", type=int, default=3, help="Logging verbosity level (0-4)"
)
@click.option(
    "--force",
    "-f",
    is_flag=True,
    help="Force deployment creation, overwriting existing deployment",
)
@click.option(
    "--dry",
    "--dry-run",
    is_flag=True,
    help="Validate configuration and show what would be created without actually deploying",
)
@click.option(
    "--dev",
    is_flag=True,
    help="Enable dev mode: mount repo source code and agents into containers for restart-only development",
)
def create(
    name: str,
    config_files: list,
    config_dir: str,
    env_file: str,
    services: list,
    force: bool,
    dry: bool,
    verbosity: int,
    **other_flags,
):
    """Create an ARCHI deployment with selected services and data sources."""

    if not (bool(config_files) ^ bool(config_dir)):
        raise click.ClickException(
            f"Must specify only one of config files or config dir"
        )
    if config_dir:
        config_path = Path(config_dir)
        config_files = [item for item in config_path.iterdir() if item.is_file()]
    if len(config_files) != 1:
        raise click.ClickException(
            "Exactly one config file is supported; please provide a single -c file."
        )

    click.echo("Starting ARCHI deployment process...")
    setup_cli_logging(verbosity=verbosity)
    logger = get_logger(__name__)

    if other_flags.get("dev", False):
        click.echo(
            click.style(
                "DEV MODE: repo src/ and config/agents/ will be bind-mounted into containers. "
                "Code changes land on `docker restart`. Do NOT use on a production deployment.",
                fg="yellow",
            )
        )

    warn_if_template_mismatch()

    # Check if Docker is available when --podman is not specified. Kept here,
    # ahead of everything else, because a deployment that cannot be brought back
    # up should be refused before any work is done. The two hazards this once
    # dodged are now fixed at their source rather than routed around: the --force
    # teardown moved below every step that can refuse the deployment
    # (remove_existing_deployment, further down), and the try below no longer
    # swallows exceptions at verbosity>=4. --dry inspects only, so it needs no
    # runtime.
    if (
        not dry
        and not other_flags.get("podman", False)
        and not check_docker_available()
    ):
        raise click.ClickException(
            "Docker is not available on this system. "
            "Please install Docker or use the '--podman' option to use Podman instead.\n"
            "Example: archi create --name mybot --podman ..."
        )

    # Known secret values, masked in a failure message (issue #862). Empty until
    # the SecretsManager below loads them.
    secret_values = ()
    try:
        # Validate inputs
        validate_services_selection(services)

        # Combine services and data sources for processing
        enabled_services = services.copy()
        # Refuse an existing deployment when --force was not given. This is the
        # non-destructive half and belongs here: "already exists" should outrank
        # an unrelated config error for an operator who never asked to replace
        # anything. The destructive --force teardown runs much later, once
        # nothing is left that could still refuse the replacement.
        base_dir = Path(ARCHI_DIR) / f"archi-{name}"
        # Compose would run this deployment in another directory's project (#887).
        refuse_project_collision(Path(ARCHI_DIR), name)
        handle_existing_deployment(
            base_dir, name, force, other_flags.get("podman", False)
        )

        # Initialize managers
        config_manager = ConfigurationManager(config_files, env)
        refuse_missing_input_lists(config_manager.get_configs())
        if force:
            # The --force teardown removes base_dir before the lists are staged (#819).
            refuse_input_lists_inside_deployment(config_manager.get_configs(), base_dir)
        try:
            secrets_manager = SecretsManager(env_file, config_manager)
        except FileNotFoundError as env_error:
            if not env_file:
                # The fallback is the relative path
                # src/cli/managers/secrets_dummy.env, which is not shipped as
                # package data, so an installed archi run from anywhere but the
                # repo root cannot find it and fails here — before the
                # validate_secrets() handler below ever sees it.
                raise click.ClickException(f"{env_error}\n{_ENV_FILE_HINT}")
            raise
        secret_values = tuple(secrets_manager.secrets.values())

        # Resolve enabled sources from config (no CLI source overrides).
        # Keep links enabled by default.
        config_defined_sources = config_manager.get_enabled_sources()
        config_disabled_sources = config_manager.get_disabled_sources()
        enabled_sources = list(dict.fromkeys(["links"] + config_defined_sources))
        enabled_sources = [
            src for src in enabled_sources if src not in config_disabled_sources
        ]
        enabled_sources = source_registry.resolve_dependencies(enabled_sources)

        disabled_conflicts = sorted(set(enabled_sources) & set(config_disabled_sources))
        if disabled_conflicts:
            raise click.ClickException(
                f"Cannot enable sources due to disabled dependencies in config: {', '.join(disabled_conflicts)}"
            )

        # Log deployment info and dependency resolution
        log_deployment_start(name, services, enabled_sources, dry)
        log_dependency_resolution(services, enabled_services)

        # Validate configuration and secrets, including the services a selected
        # service runs (`--services slack` also runs the chatbot)
        validated_services = service_registry.selected_with_dependencies(
            enabled_services
        )
        config_manager.validate_configs(validated_services, enabled_sources)
        logger.info("Configurations validated successfully")

        required_secrets, all_secrets = secrets_manager.get_secrets(
            set(validated_services), set(enabled_sources)
        )
        try:
            secrets_manager.validate_secrets(required_secrets)
        except ValueError as secrets_error:
            if not env_file:
                # Without --env-file the manager fell back to the packaged
                # placeholder file, so its "add these to your .env file" advice
                # points inside archi's own package. Name the flag instead.
                raise click.ClickException(f"{secrets_error}\n{_ENV_FILE_HINT}")
            raise
        logger.info(
            f"Required secrets validated: {', '.join(sorted(required_secrets))}"
        )
        extra = all_secrets - required_secrets
        if extra:
            logger.info(
                f"Also passing additional secrets found: {', '.join(sorted(extra))}"
            )

        config_manager.set_sources_enabled(enabled_sources)

        # Build compose configuration
        compose_config = ServiceBuilder.build_compose_config(
            name=name,
            verbosity=verbosity,
            base_dir=base_dir,
            enabled_services=enabled_services,
            enabled_sources=enabled_sources,
            secrets=all_secrets,
            **other_flags,
        )

        # Pure port checks run here — before any destructive action — so a
        # refusable config never costs the operator a running deployment.  The
        # availability probe (socket bind) cannot move here: the existing
        # deployment still holds its ports, so an early probe would report a
        # false conflict for every port it uses (see design.md D3).
        _, port_errors = validate_port_config(
            compose_config,
            config_manager,
            extract_port_config(compose_config, config_manager),
        )
        if port_errors:
            raise ValueError("Port check failed:\n" + "\n".join(port_errors))

        # Base images must be in hand before anything is destroyed. This is the
        # same rule as the port checks above, applied to the one dependency the
        # build cannot proceed without: a create that cannot obtain its base
        # image was always going to fail, so it must not cost the operator a
        # running deployment first (fasrc/archi#266).
        #
        # It cannot move down next to start_deployment, which is where #266
        # originally specified it — that is below the teardown.
        base_image_outcomes = enforce_base_images(
            compose_config, use_podman=other_flags.get("podman", False), dry=dry
        )

        # Full render into a temporary directory before any destructive step (#294):
        # any deterministic render failure refuses here and leaves the existing
        # deployment intact.  --dry performs the same check so a dry run reports
        # the same failure a real run would hit.
        template_manager = TemplateManager(env, verbosity)
        template_manager.preflight_render(
            compose_config, config_manager, secrets_manager, **other_flags
        )

        # Everything above this line can still refuse the deployment — service
        # selection, config validation, secret validation, the compose plan,
        # the pure port checks, the base images, and the full render (#294).
        # So the --force teardown goes here and nowhere earlier: a create that
        # was always going to fail must not cost the operator a running
        # deployment first (fasrc/archi#287).
        #
        # It cannot move below the --dry return either, or a dry run would stop
        # reporting the removal it would have performed.
        refuse_agent_config_inside_deployment(
            config_manager.get_configs(), base_dir, validated_services
        )

        # Volumes only, no config: staging local_files copies into the data-manager
        # volume the running deployment still mounts, so it waits for the teardown.
        if not dry:
            volume_manager = VolumeManager(compose_config.use_podman)
            volume_manager.create_required_volumes(compose_config)

        remove_existing_deployment(
            base_dir, name, force, dry, other_flags.get("podman", False)
        )

        # Handle dry run
        if dry:
            service_only_resolved = [
                s
                for s in service_registry.resolve_dependencies(enabled_services)
                if s in service_registry.get_all_services()
            ]
            print_dry_run_summary(
                name,
                services,
                service_only_resolved,
                enabled_sources,
                required_secrets,
                compose_config,
                other_flags,
                base_dir,
                base_image_notes=unverified_notes(
                    base_image_outcomes,
                    "podman" if other_flags.get("podman", False) else "docker",
                ),
            )
            return

        # Actual deployment
        volume_manager.stage_local_files(compose_config, config_manager.config)
        base_dir.mkdir(parents=True, exist_ok=True)

        secrets_manager.write_secrets_to_files(base_dir, all_secrets)

        template_manager.prepare_deployment_files(
            compose_config,
            config_manager,
            secrets_manager,
            **other_flags,
        )

        # Host-side seeding removed; container config-seed handles schema + ingestion before services start.

        deployment_manager = DeploymentManager(
            compose_config.use_podman, secret_values=secret_values
        )
        deployment_manager.start_deployment(base_dir)

        # Log success
        service_only_resolved = [
            s
            for s in service_registry.resolve_dependencies(enabled_services)
            if s in service_registry.get_all_services()
        ]
        log_deployment_success(
            name,
            service_only_resolved,
            services,
            config_manager,
            host_mode=other_flags.get("host_mode", False),
        )

    except Exception as e:
        # Verbosity selects diagnostics, never exit status. This branch used to
        # print the traceback and fall through at >= 4, so a create that failed
        # validation exited 0 and reported success — which is why the Docker
        # preflight above deliberately sits outside this try. Now that refusing
        # before teardown is the contract, a refusal that exits 0 would tell a
        # calling script the replacement succeeded (fasrc/archi#287).
        if verbosity >= 4:
            click.echo(
                mask_secret_values(traceback.format_exc(), secret_values),
                err=True,
                nl=False,
            )
        if isinstance(e, click.ClickException):
            raise
        raise click.ClickException(mask_secret_values(str(e), secret_values))


@click.command()
@click.option(
    "--name",
    "-n",
    type=str,
    callback=validate_deployment_name,
    help="Name of the archi deployment to delete",
)
@click.option("--rmi", is_flag=True, help="Remove images (--rmi all)")
@click.option("--rmv", is_flag=True, help="Remove volumes (--volumes)")
@click.option(
    "--keep-files", is_flag=True, help="Keep deployment files (don't remove directory)"
)
@click.option(
    "--list", "list_deployments", is_flag=True, help="List all available deployments"
)
@click.option(
    "--verbosity", "-v", type=int, default=3, help="Logging verbosity level (0-4)"
)
@click.option(
    "--podman",
    "-p",
    is_flag=True,
    default=False,
    help="specify if podman is being used",
)
def delete(
    name: str,
    rmi: bool,
    rmv: bool,
    keep_files: bool,
    list_deployments: bool,
    verbosity: int,
    podman: bool,
):
    """
    Delete an ARCHI deployment with the specified name.

    This command stops containers and optionally removes images, volumes, and files.

    Examples:

    # List available deployments
    archi delete --list

    # Delete deployment (keep images and volumes)
    archi delete --name mybot

    # Delete deployment and remove images
    archi delete --name mybot --rmi

    # Complete cleanup (remove everything)
    archi delete --name mybot --rmi --rmv

    # Stop deployment but keep files for debugging
    archi delete --name mybot --keep-files
    """

    setup_cli_logging(verbosity=verbosity)
    # Set before the try, so that the except block also works for a failure
    # that occurs before the deployment name is known (issue #864).
    secret_values = ()

    try:
        # We don't know which tool was used to create it, so try to detect from files
        deployment_manager = DeploymentManager(use_podman=podman)  # Will try both tools

        # Handle list option. The list is the result of the command, so it goes
        # to stdout at every verbosity, as in `archi list-deployments`.
        if list_deployments:
            deployments = _deployment_names()
            if deployments:
                click.echo("Available deployments:")
                for deployment in deployments:
                    click.echo(f"  - {display_deployment_name(deployment)}")
            else:
                click.echo("No deployments found")
            return

        # Validate name is provided
        if not name:
            available = _deployment_names()
            if available:
                available_str = ", ".join(
                    display_deployment_name(name) for name in available
                )
                raise click.ClickException(
                    f"Please provide a deployment name using --name.\n"
                    f"Available deployments: {available_str}\n"
                    f"Use 'archi delete --list' to see all deployments."
                )
            else:
                raise click.ClickException(
                    "Please provide a deployment name using --name.\n"
                    "No deployments found. Use 'archi create' to create one."
                )

        # No strip here: the --name callback refuses a name with surrounding
        # whitespace, so this name is the one that `archi create` used (#880).
        archi_dir = os.environ.get(
            "ARCHI_DIR", os.path.join(os.path.expanduser("~"), ".archi")
        )
        # compose down would also remove another directory's containers (#887).
        refuse_project_collision(Path(archi_dir), name)

        # Confirm deletion if removing volumes
        if rmv:
            click.confirm(
                f"This will permanently delete volumes for deployment '{name}'. Continue?",
                abort=True,
            )

        # compose down reads the deployment's own .env and secrets/ files, so
        # those are the values to mask (issue #864). Read them after the
        # confirmation, just before compose down, so that a file that changes
        # while the prompt waits is masked too. The directory is the one that
        # delete_deployment stops and removes.
        secret_values = deployment_secret_values(Path(archi_dir) / f"archi-{name}")
        deployment_manager = DeploymentManager(
            use_podman=podman, secret_values=secret_values
        )

        # Perform deletion using DeploymentManager
        deployment_manager.delete_deployment(
            deployment_name=name,
            remove_images=rmi,
            remove_volumes=rmv,
            remove_files=not keep_files,
        )

    except Exception as e:
        click.echo(
            mask_secret_values(traceback.format_exc(), secret_values),
            err=True,
            nl=False,
        )
        raise click.ClickException(mask_secret_values(str(e), secret_values))


@click.command()
@click.option(
    "--name",
    "-n",
    type=str,
    required=True,
    callback=validate_deployment_name,
    help="Name of the archi deployment",
)
@click.option(
    "--service",
    "-s",
    type=str,
    default="chatbot",
    help="Service to restart (default: chatbot)",
)
@click.option(
    "--config",
    "-c",
    "config_files",
    type=str,
    multiple=True,
    help="Path to .yaml archi configuration",
)
@click.option(
    "--config-dir", "-cd", "config_dir", type=str, help="Path to configs directory"
)
@click.option(
    "--env-file", "-e", type=str, required=False, help="Path to .env file with secrets"
)
@click.option("--no-build", is_flag=True, help="Restart without rebuilding the image")
@click.option("--with-deps", is_flag=True, help="Also restart dependent services")
@click.option(
    "--podman",
    "-p",
    is_flag=True,
    default=False,
    help="specify if podman is being used",
)
@click.option(
    "--verbosity", "-v", type=int, default=3, help="Logging verbosity level (0-4)"
)
def restart(
    name: str,
    service: str,
    config_files: tuple,
    config_dir: Optional[str],
    env_file: Optional[str],
    no_build: bool,
    with_deps: bool,
    podman: bool,
    verbosity: int,
):
    """Restart a specific service in an existing deployment while reusing its configured ports."""
    setup_cli_logging(verbosity=verbosity)
    logger = get_logger(__name__)

    if not podman and not check_docker_available():
        raise click.ClickException(
            "Docker is not available on this system. "
            "Please install Docker or use the '--podman' option to use Podman instead.\n"
            "Example: archi restart --name mybot --podman ..."
        )

    deployment_dir = Path(ARCHI_DIR) / f"archi-{name}"
    # compose up would recreate another directory's container (#887).
    refuse_project_collision(Path(ARCHI_DIR), name)
    compose_file = deployment_dir / "compose.yaml"
    if not compose_file.exists():
        raise click.ClickException(
            f"Deployment '{name}' not found at {deployment_dir}. "
            "Use 'archi list-deployments' to see available deployments."
        )

    try:
        with open(compose_file, "r") as f:
            compose_data = yaml.safe_load(f) or {}
        services = compose_data.get("services", {})
    except Exception as e:
        raise click.ClickException(f"Failed to read compose file: {e}")

    if service not in services:
        available = ", ".join(sorted(services.keys()))
        raise click.ClickException(
            f"Service '{service}' not found in deployment '{name}'. "
            f"Available services: {available}"
        )

    if config_files or config_dir:
        if not (bool(config_files) ^ bool(config_dir)):
            raise click.ClickException(
                "Must specify only one of config files or config dir"
            )

        if config_dir:
            config_path = Path(config_dir)
            config_files = tuple(
                item for item in config_path.iterdir() if item.is_file()
            )

        configs_dir = deployment_dir / "configs"
        current_configs = _load_rendered_configs(configs_dir)
        if not current_configs:
            raise click.ClickException(f"No rendered configs found at {configs_dir}")

        enabled_services = [
            name
            for name in services.keys()
            if name in service_registry.get_all_services()
        ]
        host_mode = _infer_host_mode_from_compose(compose_data)
        gpu_ids = _infer_gpu_ids_from_compose(compose_data)
        tag = _infer_tag_from_compose(compose_data)
        existing_secrets = set((compose_data.get("secrets") or {}).keys())

        config_manager = ConfigurationManager(list(config_files), env)
        try:
            refuse_missing_input_lists(config_manager.get_configs())
        except ValueError as exc:
            raise click.ClickException(str(exc))

        enabled_sources = config_manager.get_enabled_sources()
        config_disabled_sources = config_manager.get_disabled_sources()
        enabled_sources = [
            src for src in enabled_sources if src not in config_disabled_sources
        ]
        enabled_sources = source_registry.resolve_dependencies(enabled_sources)

        config_manager.set_sources_enabled(enabled_sources)

        config_manager.validate_configs(enabled_services, enabled_sources)

        _validate_non_chatbot_sections(
            current_configs,
            config_manager.get_configs(),
            host_mode=host_mode,
            verbosity=verbosity,
            env=env,
        )

        secrets_manager = None
        all_secrets = existing_secrets
        if env_file:
            secrets_manager = SecretsManager(env_file, config_manager)
            required_secrets, all_secrets = secrets_manager.get_secrets(
                set(enabled_services), set(enabled_sources)
            )
            secrets_manager.validate_secrets(required_secrets)
            secrets_manager.write_secrets_to_files(deployment_dir, all_secrets)
        elif "grafana" in enabled_services:
            raise click.ClickException(
                "Grafana is enabled for this deployment. Please provide --env-file so "
                "Grafana assets can be rendered."
            )
        else:
            secrets_manager = SecretsManager(None, config_manager)

        compose_config = ServiceBuilder.build_compose_config(
            name=name,
            verbosity=verbosity,
            base_dir=deployment_dir,
            enabled_services=enabled_services,
            enabled_sources=enabled_sources,
            secrets=all_secrets,
            podman=podman,
            gpu_ids=gpu_ids,
            host_mode=host_mode,
            tag=tag,
        )

        template_manager = TemplateManager(env, verbosity)
        template_manager.prepare_deployment_files(
            compose_config,
            config_manager,
            secrets_manager,
            host_mode=host_mode,
            allow_port_reuse=True,
            build=not no_build,
        )

    if not no_build and not (config_files or config_dir):
        template_manager = TemplateManager(env, verbosity)
        try:
            template_manager.copy_source_code(deployment_dir)
        except Exception as e:
            logger.warning(
                f"Warning: could not update source code before rebuild: {e}", err=True
            )

    # Compose reads the deployment's own .env and secrets/ files, so those are
    # the values to mask (issue #862). A restart without --env-file builds no
    # SecretsManager that holds them.
    deployment_manager = DeploymentManager(
        use_podman=podman,
        secret_values=deployment_secret_values(deployment_dir),
    )
    deployment_manager.restart_service(
        deployment_dir=deployment_dir,
        service_name=service,
        build=not no_build,
        no_deps=not with_deps,
        force_recreate=True,
    )


@click.command()
def list_services():
    """List all available services"""

    click.echo("Available ARCHI services:\n")

    # Application services
    app_services = service_registry.get_application_services()
    if app_services:
        click.echo("Application Services:")
        for name, service_def in app_services.items():
            click.echo(f"  {name:20} {service_def.description}")
        click.echo()

    # Integration services
    integration_services = service_registry.get_integration_services()
    if integration_services:
        click.echo("Integration Services:")
        for name, service_def in integration_services.items():
            click.echo(f"  {name:20} {service_def.description}")
        click.echo()

    # Data sources
    click.echo("Data Sources:")
    for name in source_registry.names():
        if name == "links":
            continue
        definition = source_registry.get(name)
        click.echo(f"  {name:20}{definition.description}")


def _deployment_dirs(archi_dir: Path) -> List[Path]:
    """Return the deployment directories (``archi-*``) under ``archi_dir``.

    The order is the order of the directory scan. A missing ``archi_dir``
    holds no deployments.
    """
    if not archi_dir.exists():
        return []
    return [
        d for d in archi_dir.iterdir() if d.is_dir() and d.name.startswith("archi-")
    ]


def _deployment_names() -> List[str]:
    """Return the sorted deployment names under ``ARCHI_DIR`` (issue #869).

    Reads ``ARCHI_DIR`` from the environment, as
    ``DeploymentManager.delete_deployment`` does, so that each listed name
    finds its directory. Only the leading ``archi-`` is removed: the
    deployment ``archi-dev`` is the directory ``archi-archi-dev``. A name
    that breaks the deployment-name rule (#880) is returned too, so that a
    listing can show it with ``display_deployment_name``; ``archi delete
    --name`` refuses it.
    """
    archi_dir = os.environ.get(
        "ARCHI_DIR", os.path.join(os.path.expanduser("~"), ".archi")
    )
    return sorted(
        d.name.removeprefix("archi-") for d in _deployment_dirs(Path(archi_dir))
    )


@click.command()
def list_deployments():
    """List all existing deployments"""

    deployments = _deployment_dirs(Path(ARCHI_DIR))

    if not deployments:
        click.echo("No deployments found")
        return

    click.echo("Existing deployments:")
    for deployment in deployments:
        name = deployment.name.replace("archi-", "")

        # Try to get running status
        try:
            compose_file = deployment / "compose.yaml"
            if compose_file.exists():
                click.echo(f"  {name}")
            else:
                click.echo(f"  {name} (incomplete)")
        except Exception:
            click.echo(f"  {name} (status unknown)")


@click.command()
@click.option(
    "--name",
    "-n",
    type=str,
    required=True,
    callback=validate_deployment_name,
    help="Name of the archi deployment",
)
@click.option(
    "--config", "-c", "config_file", type=str, help="Path to .yaml archi configuration"
)
@click.option(
    "--config-dir", "-cd", "config_dir", type=str, help="Path to configs directory"
)
@click.option(
    "--env-file", "-e", type=str, required=False, help="Path to .env file with 'secrets"
)
@click.option("--hostmode", "host_mode", is_flag=True, help="Use host network mode")
@click.option("--podman", "-p", is_flag=True, help="Use Podman instead of Docker")
@click.option(
    "--gpu-ids",
    callback=parse_gpu_ids_option,
    help='GPU configuration: "all" or comma-separated IDs',
)
@click.option(
    "--force",
    "-f",
    is_flag=True,
    help="Force deployment creation, overwriting existing deployment",
)
@click.option(
    "--tag", "-t", type=str, default="2000", help="Image tag for built containers"
)
@click.option(
    "--verbosity", "-v", type=int, default=3, help="Logging verbosity level (0-4)"
)
@click.option(
    "--argilla",
    "argilla_enabled",
    is_flag=True,
    default=False,
    help="Push benchmark results to Argilla for human grading.",
)
@click.option(
    "--argilla-server",
    "argilla_server",
    type=str,
    default=None,
    help="Argilla server URL. Optional when --argilla is set; "
    "defaults to http://localhost:6900.",
)
def evaluate(
    name: str,
    config_file: str,
    config_dir: str,
    env_file: str,
    force: bool,
    verbosity: int,
    **other_flags,
):
    """Create an ARCHI deployment with selected services and data sources."""
    if not (bool(config_file) ^ bool(config_dir)):
        raise click.ClickException(
            f"Must specify only one of config files or config dir"
        )
    if config_dir:
        config_path = Path(config_dir)
        config_files = [str(item) for item in config_path.iterdir() if item.is_file()]
    else:
        config_files = [item for item in config_file.split(",")]

    click.echo("Starting ARCHI benchmarking process...")
    setup_cli_logging(verbosity=verbosity)
    logger = get_logger(__name__)

    argilla_enabled = bool(other_flags.get("argilla_enabled", False))
    argilla_server = other_flags.get("argilla_server") or None
    if argilla_enabled and not argilla_server:
        argilla_server = "http://localhost:6900"
    if argilla_server and not argilla_enabled:
        raise click.ClickException("--argilla-server requires --argilla")

    # Check if Docker is available when --podman is not specified
    if not other_flags.get("podman", False) and not check_docker_available():
        raise click.ClickException(
            "Docker is not available on this system. "
            "Please install Docker or use the '--podman' option to use Podman instead.\n"
            "Example: archi evaluate --name mybot --podman ..."
        )

    gpu = other_flags.get("gpu-ids") != None

    # Known secret values, masked in a failure message (issue #862). Empty until
    # the SecretsManager below loads them.
    secret_values = ()
    try:
        base_dir = Path(ARCHI_DIR) / f"archi-{name}"
        # Compose would run this deployment in another directory's project (#887).
        refuse_project_collision(Path(ARCHI_DIR), name)

        # Load configs (no side effects) and fail fast on a bad question bank
        # BEFORE handle_existing_deployment — which under --force deletes the
        # existing archi-<name> directory — and before any deploy/ingest work.
        # Validate EVERY config's effective (template-defaulted) question set,
        # including enabled anchors, so a bank/mode mismatch never survives to
        # grading and wastes the ~50-min re-ingest.
        arm_refusal = arm_divergence_refusal(config_files)
        if arm_refusal:
            raise click.ClickException(arm_refusal)
        config_manager = ConfigurationManager(config_files, env)
        refuse_missing_input_lists(config_manager.get_configs())
        if force:
            # The --force teardown removes base_dir before the lists are staged (#819).
            refuse_input_lists_inside_deployment(config_manager.get_configs(), base_dir)
        bank_errors, bank_warnings = preflight_benchmark_configs(config_manager.configs)
        for bank_warning in bank_warnings:
            logger.warning("Benchmark bank: %s", bank_warning)
        if bank_errors:
            raise click.ClickException(
                "Benchmark question bank failed preflight:\n" + "\n".join(bank_errors)
            )

        # handle_existing_deployment stays here for error precedence: without
        # --force it must refuse before any validation or teardown logic runs.
        # The destructive half (remove_existing_deployment) now travels further
        # below, after a full preflight render confirms the replacement is
        # constructible (fasrc/archi#294). The early checks above it (config
        # validation, secret construction and validation, compose plan) remain
        # and give better messages; the preflight closes the class for
        # deterministic render failures. Only non-deterministic failures (a port
        # held by another process, a full disk, compose up) remain below the
        # teardown.
        handle_existing_deployment(
            base_dir, name, force, other_flags.get("podman", False)
        )

        secrets_manager = SecretsManager(env_file, config_manager)
        secret_values = tuple(secrets_manager.secrets.values())

        # Services for benchmarking: PostgreSQL is required
        enabled_services = ["postgres", "benchmarking"]

        # Resolve enabled sources from config (no CLI source overrides).
        # Keep links enabled by default.
        config_defined_sources = config_manager.get_enabled_sources()
        config_disabled_sources = config_manager.get_disabled_sources()
        enabled_sources = list(dict.fromkeys(["links"] + config_defined_sources))
        enabled_sources = [
            src for src in enabled_sources if src not in config_disabled_sources
        ]
        enabled_sources = source_registry.resolve_dependencies(enabled_sources)

        disabled_conflicts = sorted(set(enabled_sources) & set(config_disabled_sources))
        if disabled_conflicts:
            raise click.ClickException(
                f"Cannot enable sources due to disabled dependencies in config: {', '.join(disabled_conflicts)}"
            )

        config_manager.validate_configs(enabled_services, enabled_sources)

        required_secrets, all_secrets = secrets_manager.get_secrets(
            set(enabled_services), set(enabled_sources)
        )
        secrets_manager.validate_secrets(required_secrets)
        config_manager.set_sources_enabled(enabled_sources)

        benchmarking_configs = config_manager.get_interface_config("benchmarking")

        other_flags["benchmarking"] = True
        other_flags["query_file"] = benchmarking_configs.get("queries_path", ".")
        other_flags["benchmarking_dest"] = os.path.abspath(
            benchmarking_configs.get("out_dir", ".")
        )
        other_flags["host_mode"] = other_flags.get("host_mode", False)

        compose_config = ServiceBuilder.build_compose_config(
            name=name,
            verbosity=verbosity,
            base_dir=base_dir,
            enabled_services=enabled_services,
            enabled_sources=enabled_sources,
            secrets=all_secrets,
            **other_flags,
        )

        enforce_base_images(
            compose_config,
            use_podman=other_flags.get("podman", False),
            dry=False,
        )

        template_manager = TemplateManager(env, verbosity)
        template_manager.preflight_render(
            compose_config,
            config_manager,
            secrets_manager,
            **other_flags,
        )

        # Volumes only, as in create: a volume that cannot be created refuses here,
        # before the teardown.  Staging local_files waits for the teardown.
        volume_manager = VolumeManager(compose_config.use_podman)
        volume_manager.create_required_volumes(compose_config)

        refuse_agent_config_inside_deployment(
            config_manager.get_configs(), base_dir, enabled_services
        )
        remove_existing_deployment(
            base_dir, name, force, False, other_flags.get("podman", False)
        )

        if base_dir.exists():
            raise click.ClickException(
                f"Benchmarking runtime '{name}' already exists at {base_dir}"
            )

        base_dir.mkdir(parents=True, exist_ok=True)

        secrets_manager.write_secrets_to_files(base_dir, all_secrets)

        volume_manager.stage_local_files(compose_config, config_manager.config)

        template_manager.prepare_deployment_files(
            compose_config,
            config_manager,
            secrets_manager,
            **other_flags,
        )

        deployment_manager = DeploymentManager(
            compose_config.use_podman, secret_values=secret_values
        )
        deployment_manager.start_deployment(base_dir)
    except Exception as e:
        # Always surface a failing exit status. Previously verbosity >= 4 printed
        # the traceback but did NOT re-raise, so evaluate exited 0 on failure —
        # silently swallowing the fail-fast bank preflight at -v 4. Print the
        # traceback for debugging, then still fail.
        if verbosity >= 4:
            click.echo(
                mask_secret_values(traceback.format_exc(), secret_values),
                err=True,
                nl=False,
            )
        raise click.ClickException(
            mask_secret_values(
                f"Failed due to the following exception: {e}", secret_values
            )
        )


@click.command()
@click.option(
    "--dataset",
    "-d",
    type=str,
    required=False,
    default=None,
    help="Argilla dataset name (defaults to last benchmark run)",
)
@click.option(
    "--export",
    "-e",
    "do_export",
    is_flag=True,
    help="Pull grades from Argilla and save to JSON",
)
@click.option(
    "--output",
    "-o",
    type=str,
    default=None,
    help="Output path for grades JSON (default: grades.json)",
)
@click.option(
    "--serve", "do_serve", is_flag=True, help="Open the Argilla UI in your browser"
)
def grade(
    dataset: Optional[str], do_export: bool, output: Optional[str], do_serve: bool
):
    """Grade benchmark results using Argilla.

    Use --serve to open the Argilla annotation UI, and --export to pull
    submitted annotations to a local JSON file.
    """
    from src.utils.benchmark_argilla import pull_grades_from_argilla, read_state_file

    if not do_export and not do_serve:
        raise click.ClickException(
            "Specify --serve to open Argilla UI, or --export to pull annotations.\n"
            "Example: archi grade --serve"
        )

    if not dataset:
        dataset = read_state_file()
        if not dataset:
            raise click.ClickException(
                "No --dataset specified and no previous benchmark found. "
                "Run 'archi evaluate --argilla' first or specify --dataset explicitly."
            )
        click.echo(f"Using last benchmark dataset: {dataset}")

    if do_serve:
        import webbrowser

        api_url = os.environ.get("ARGILLA_API_URL", "http://localhost:6900")
        url = f"{api_url.rstrip('/')}/datasets"
        click.echo(f"Opening Argilla UI: {url}")
        webbrowser.open(url)

    if do_export:
        out_path = output or "grades.json"
        try:
            grades = pull_grades_from_argilla(dataset, output_path=out_path)
            annotated = sum(1 for g in grades.values() if g.get("responses"))
            click.echo(
                f"Exported {annotated}/{len(grades)} annotated questions to {out_path}"
            )
        except (ValueError, RuntimeError) as e:
            raise click.ClickException(str(e))


@click.group()
def sources():
    """Manage archi web source lists (build, import)."""
    pass


@sources.command("build")
@click.argument("manifest", type=str)
@click.option(
    "--config",
    "-c",
    "config",
    type=str,
    default=None,
    help="Path to .yaml archi config (resolves the default --output and feeds --import)",
)
@click.option(
    "--output",
    "-o",
    type=str,
    default=None,
    help="Target sources.list path (overrides config-derived default)",
)
@click.option(
    "--name",
    "-n",
    type=str,
    default=None,
    callback=validate_deployment_name,
    help="Deployment name for the --import redeploy hint (required with --import)",
)
@click.option(
    "--env-file",
    "-e",
    type=str,
    default=None,
    help="Path to .env file included in the --import redeploy hint",
)
@click.option(
    "--import",
    "do_import",
    is_flag=True,
    help="After writing, PRINT a redeploy command to ingest the list (advisory; runs nothing). Requires --name; not with --dry-run",
)
@click.option(
    "--dry-run",
    "dry_run",
    is_flag=True,
    help="Print a unified diff against the existing list and write nothing",
)
def sources_build(manifest, config, output, name, env_file, do_import, dry_run):
    """Build a sources.list from a typed YAML MANIFEST of seeds.

    The MANIFEST is a YAML list of seed entries, each with a ``type`` of
    ``sitemap`` (fetch XML, emit ``<loc>`` URLs, follow one level of
    ``<sitemapindex>``), ``crawl`` (fetch an index page and extract same-host
    links), or ``literal`` (emit a URL verbatim, never fetched). ``sitemap`` and
    ``crawl`` seeds accept optional ``include``/``exclude`` URL globs; ``crawl``
    accepts an optional ``depth`` (default 1).
    """
    sources_builder.sources_build_entry(
        manifest=manifest,
        config=config,
        output=output,
        name=name,
        env_file=env_file,
        do_import=do_import,
        dry_run=dry_run,
    )


def main():
    """
    Entrypoint for archi cli tool implemented using Click.
    """
    # cli.add_command(help)
    cli.add_command(create)
    cli.add_command(delete)
    cli.add_command(restart)
    cli.add_command(list_services)
    cli.add_command(list_deployments)
    cli.add_command(evaluate)
    cli.add_command(grade)
    cli.add_command(qa_cli)
    cli.add_command(eval_cli)
    cli.add_command(sources)
    cli()
