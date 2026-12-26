## Why

Issue #907 is finding 2 of round 2 of the synchronous Codex adversarial review of PR #904 (#902), on 2026-12-24. The PR #904 design recorded it as accepted gap F1 ("Another spelling of the directory"). PR #904 merged on 2026-12-24 (`909f19ae`), so the lookup is on `dev` and the branch base is `origin/dev`. Line numbers are on `origin/dev` `909f19ae` unless a line says "patched".

- `DeploymentManager.foreign_project_containers` (`src/cli/managers/deployment_manager.py:139-181`) runs one `ps` for each directory of `lookup_directories(deployment_dir)` (`:41-52`): the absolute path, then the real path if it differs. Each `ps` filters on the exact label value `com.docker.compose.project.working_dir=<directory>` (`container_lookup_command`, `:55-59`).
- Docker Compose writes the `working_dir` label as the path was given, with no symlink resolution. podman-compose 1.4.0 writes the real path.
- So a container that an older archi made (no `-p`, an override such as `COMPOSE_PROJECT_NAME` in effect) through another spelling of the directory, for example `<alias>/archi-alpha` with `<alias>` a symlink to `ARCHI_DIR`, has neither the absolute path nor the real path in its label. The lookup does not find it. Then `archi delete` runs `compose down -p archi-alpha` (which finds nothing) and removes the directory while the container runs.
- Measured on 2026-12-25 on the host, `origin/dev` `909f19ae`, Docker 29.9.2 and Docker Compose 5.6.1: `COMPOSE_PROJECT_NAME=nr907-override docker compose -f <tmp>/alias/archi-alpha/compose.yaml create` made `nr907-override-probe-1` with the label `<tmp>/alias/archi-alpha`. `foreign_project_containers(Path("<tmp>/real/archi-alpha"))` returned `[]`; the same call through the alias returned the container. With podman 6.1.4 and a container that has the same labels, `DeploymentManager(use_podman=True)` also returned `[]` through the real path.

## What Changes

- One lookup replaces the lookup per directory (design D1): `<docker|podman> ps -a --filter label=com.docker.compose.project.working_dir --format '{{.Names}} {{json (.Label "com.docker.compose.project")}} {{json (.Label "com.docker.compose.project.working_dir")}}'`. The filter names the label with no value, so it lists each container that has the label. Docker 29.9.2 and Podman 6.1.4 accept this filter and exit 0 (measured on the host).
- A new module function `parse_container_line(line)` (`deployment_manager.py:60`): the name ends at the first space; the project and the directory follow as JSON strings, read with `json.JSONDecoder().raw_decode`, with one space between them and nothing after the directory (post-PR F2: JSON keeps a CR or LF inside the field). The project can be empty or hold a space (podman-compose 1.4.0 keeps a `-p` value as given). A directory with spaces, or one that ends with whitespace (a legacy `archi-alpha ` directory), stays whole inside its quotes. A line with no name, or with no absolute directory, gives `None`, so a relative or empty label never matches (design D1).
- A new module function `label_text(path)` (patched `:76`) gives a path as the engine stores it in a label: each byte that is not UTF-8 becomes U+FFFD (Docker 29.9.2).
- A new module function `is_same_directory(label_directory, deployment_dir, real_path)` (patched `:85`) is true when the label is the absolute path or the real path in `label_text` form (the values that the #902 filters matched), or when `os.path.realpath` of the label, taken from its UTF-8 bytes in the file system encoding (issue #910), is `os.path.realpath(deployment_dir)`. A label on which `os.path.realpath` raises (for example one with a NUL) does not match, so one odd container can not stop the lookup (design D2).
- `foreign_project_containers` decodes the output as UTF-8 whatever the locale (issue #910: under a locale that is not UTF-8, the first byte that is not ASCII stopped the read and hid each container after it), and splits it at `"\n"` only, not with `str.splitlines()` (which also splits at U+0085, which the engines print raw inside a JSON string), and keeps each container whose project differs from `normalize_project_name(deployment_dir.name)` and whose label is the same directory. It returns `(name, project)` pairs as before, each pair once. A failed lookup still logs one masked WARNING `Could not list the containers of <deployment_dir>...` and gives no container (design D4).
- `container_lookup_command(tool)` loses its `directory` argument and returns the one lookup. `lookup_directories` and `CONTAINER_PROJECT_FORMAT` are removed (no other caller; `CONTAINER_LOOKUP_FORMAT` replaces the format).
- The refusal message gives the one lookup command as the listing command, and one more sentence: each line shows a container, its project and the directory that compose made it from, and a symlink can give the same directory another path (design D3).
- Docs: the "Compose project names" note of `docs/docs/cli_reference.md:119` gives the one lookup command and says that a container is of the deployment if its directory has the same real path, that a container made through a symlink to the deployment directory (or to a directory above it) is found, that one made through a bind mount, another case on a case-insensitive file system, or a symlink that was since removed or changed is not found, and that the listing prints each compose container of the host. The sentence about `<directory>` (the absolute path and the real path) goes.
- Tests: `tests/unit/test_deployment_manager_foreign_project.py` gets an engine fake that obeys the `--filter` value and the `--format` fields (design D5), 11 new tests (30 test cases) and 2 changed tests. 3 tests go: they tested the directory filter and the second lookup, which are gone. `tests/unit/test_force_teardown_foreign_refusal.py` follows the one lookup. The other 4 files of the issue's Plan step 3 need no edit (design D5).

Out of scope (design Non-Goals): a change of the project name of any deployment; a time limit on the lookup (issue #905, open PR #908); a comparison by inode (`os.path.samefile`); a fail-closed policy.

## Capabilities

### New Capabilities

None.

### Modified Capabilities

None in `openspec/specs/`. This change ADDs one requirement to the capability `cli-deployment-names`, which the unarchived changes `fix-issue-880-deployment-name-whitespace`, `fix-issue-887-compose-project-collision`, `fix-issue-897-explicit-compose-project` and `fix-issue-902-refuse-foreign-compose-project` introduce. So the delta uses `ADDED` (design D7).

## Impact

- Code: `src/cli/managers/deployment_manager.py` only (1 format constant, 4 module functions, the lookup body, 1 message sentence).
- Tests: `tests/unit/test_deployment_manager_foreign_project.py` and `tests/unit/test_force_teardown_foreign_refusal.py`.
- Docs: `docs/docs/cli_reference.md` (2 sentences of the "Compose project names" note).
- Behavior: `archi delete`, `archi create --force` (also with `--dry`) and `archi evaluate --force` now run one `ps` (before: one or two) and refuse a container that compose made through any path with the same real path as the deployment directory. Every other command is unchanged.
- Overlap: open PR #908 (#905) edits the same function, the same test file and the same docs paragraph, and its tests and spec assume two lookups. Whichever PR merges second must resolve the conflict as design D6 says.
- Verification: the issue carries `ultracode`, so three independent refuters checked this plan before the hand-off; design "Refuter pass" lists their findings and what changed.
