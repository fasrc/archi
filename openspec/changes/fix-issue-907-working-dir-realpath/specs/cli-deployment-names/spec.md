## ADDED Requirements

### Requirement: The foreign-container lookup SHALL find a container of the deployment directory by the real path of its working-directory label
This requirement replaces the lookup procedure of the requirement "archi SHALL refuse to delete or replace a deployment whose containers are in another compose project" (change `fix-issue-902-refuse-foreign-compose-project`): its two exact `working_dir` filters, its clause "the other lookup MUST still run" and its scenario "a symlinked deployment directory is also looked up by its real path". Once the change `fix-issue-905-lookup-time-limit` is merged, it also replaces that change's clauses "the other lookup MUST still run" and "both lookups run with `timeout=15`" and its scenario "a timed-out lookup of one path does not hide the other": there is one lookup. Every other rule of those requirements stays. To list the containers of a deployment directory `<dir>`, archi MUST run one `docker ps -a` (or `podman ps -a` with `--podman`) with `--filter label=com.docker.compose.project.working_dir` (the label with no value) and `--format '{{.Names}} {{json (.Label "com.docker.compose.project")}} {{json (.Label "com.docker.compose.project.working_dir")}}'`. It MUST read the output raw, decode it as UTF-8 whatever the locale (each byte that does not decode becomes U+FFFD), not log its lines, and split it at newlines only. In each line, without a strip, the name MUST end at the first space; the project and the directory MUST follow as JSON strings; the directory must start with `/`; a line that does not parse or whose directory is not absolute MUST be skipped. A container MUST be of `<dir>` if its working directory equals the absolute path or the real path of `<dir>` with each byte that is not UTF-8 replaced by U+FFFD, or if `os.path.realpath` of its working directory, taken from the UTF-8 bytes of the label in the file system encoding, equals `os.path.realpath(<dir>)`; a working directory on which `os.path.realpath` raises `OSError`, `ValueError` or `RecursionError` MUST NOT match and MUST NOT stop the lookup. archi MUST return each such container whose project differs from `normalize_project_name(<dir>.name)`, each `(name, project)` pair once. A lookup that fails (a non-zero exit or an exception) MUST log one masked WARNING `Could not list the containers of <dir>...` and give no container. The refusal message MUST give this lookup as the listing command and MUST say that each line shows a container, its project and the directory that compose made it from.

#### Scenario: delete refuses a container made through another spelling of the directory
- **WHEN** `ARCHI_DIR/archi-alpha` exists, `<alias>` is a symlink to `ARCHI_DIR`, the lookup prints `old-chatbot "nr-override" "<alias>/archi-alpha"`, and `delete_deployment("alpha", remove_images=True, remove_files=True)` runs, with `docker` or with `podman`
- **THEN** it raises `ForeignProjectError`, and the message names `old-chatbot` and `nr-override` and gives the one lookup command
- **AND** the lookup is the only command that ran, no `down` ran, and the directory and its files are still in place

#### Scenario: the lookup is one ps command with the label and no value
- **WHEN** `foreign_project_containers` runs for `ARCHI_DIR/archi-alpha`, with `docker` or with `podman`
- **THEN** exactly one command ran, and its arguments are `<tool> ps -a --filter label=com.docker.compose.project.working_dir --format '{{.Names}} {{json (.Label "com.docker.compose.project")}} {{json (.Label "com.docker.compose.project.working_dir")}}'`

#### Scenario: a symlinked deployment directory is found by its path and by its real path
- **WHEN** `ARCHI_DIR/archi-alpha` is a symlink to `elsewhere/archi-real`, and the lookup prints `old-chatbot nr-override` with the directory `ARCHI_DIR/archi-alpha` and `old-chatbot nr-override` and `old-grader archi-real` with the directory `elsewhere/archi-real`
- **THEN** one lookup ran, and it returns `(old-chatbot, nr-override)` once and `(old-grader, archi-real)`

#### Scenario: a container of another deployment directory is not returned
- **WHEN** `ARCHI_DIR/archi-alpha` and `ARCHI_DIR/archi-beta` exist, and the lookup prints `old-beta nr-override` with the directory `ARCHI_DIR/archi-beta`
- **THEN** the lookup for `archi-alpha` returns no container, and the lookup for `archi-beta` returns `(old-beta, nr-override)`

#### Scenario: a working directory with spaces or with a trailing space stays whole
- **WHEN** a lookup line is `old-chatbot "nr-override" "/srv/my archi/archi-alpha"`, or `old-chatbot "nr-override" "/srv/archi-alpha "` with a trailing space inside the quotes
- **THEN** the line parses into `old-chatbot`, `nr-override` and the whole directory, with its spaces and its trailing space
- **AND** a container of the legacy directory `ARCHI_DIR/archi-alpha ` is not returned for `ARCHI_DIR/archi-alpha`

#### Scenario: a project with a space is found
- **WHEN** the lookup prints the name `old-chatbot` and the project `"a b"` with the directory `ARCHI_DIR/archi-alpha` (podman-compose 1.4.0 keeps `-p 'a b'` as given), with `docker` or with `podman`
- **THEN** the lookup returns `(old-chatbot, a b)`

#### Scenario: a relative or empty working directory never matches
- **WHEN** the working directory of a container is empty, `archi-alpha` or `.`, and archi runs from a directory where that path resolves to the deployment directory
- **THEN** the container is not returned

#### Scenario: a line separator in a label of another directory adds no container
- **WHEN** a container of another project has the working directory `/tmp/elsewhere<sep>ghost nr-phantom ARCHI_DIR/archi-alpha`, with `<sep>` one of U+2028, U+2029, `\x85`, `\x0b`, `\x0c` or `\x1c`
- **THEN** the lookup for `ARCHI_DIR/archi-alpha` returns no container

#### Scenario: an odd label of another directory does not stop the lookup
- **WHEN** the lookup prints a container whose directory does not exist, a container whose directory holds a NUL, and `old-chatbot nr-override` with the directory `ARCHI_DIR/archi-alpha`
- **THEN** no exception is raised, and the lookup returns `(old-chatbot, nr-override)`

#### Scenario: a deployment path that is not UTF-8 is found as the engine stores it
- **WHEN** the deployment directory holds the byte `\xff`, and the lookup prints `old-chatbot nr-override` with that directory, each byte that is not UTF-8 replaced by U+FFFD
- **THEN** the lookup returns `(old-chatbot, nr-override)`

#### Scenario: a deployment directory with U+0085 is found
- **WHEN** the deployment directory holds U+0085, which Docker 29.9.2 and Podman 6.1.4 print raw inside a JSON string, and the lookup prints `old-chatbot nr-override` with that directory
- **THEN** the lookup returns `(old-chatbot, nr-override)`

#### Scenario: a locale that is not UTF-8 does not hide a container
- **WHEN** archi runs under `LC_ALL=C` with locale coercion and UTF-8 mode off, and the lookup prints a container of another directory whose project and directory are not ASCII, then `old-chatbot nr-override` with the deployment directory
- **THEN** the lookup returns `(old-chatbot, nr-override)`
- **AND** a label through a symlink whose name is not ASCII is also found by its real path

#### Scenario: the lookup output is not logged
- **WHEN** the lookup prints a project label that holds a secret value of the deployment with a quote and a backslash, and DEBUG logging is on
- **THEN** no log record holds the value or its JSON-escaped form, and the command line is still logged

#### Scenario: a failed lookup warns once and finds no container
- **WHEN** the lookup exits with a non-zero code, or raises an exception
- **THEN** one masked WARNING `Could not list the containers of <dir>...` is logged, no container is returned, and `delete_deployment` runs `down` as before
