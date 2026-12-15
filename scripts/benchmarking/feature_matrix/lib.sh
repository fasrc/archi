#!/usr/bin/env bash
# Shared helpers for the #396 feature-matrix runbook wrappers. Source, do not run.
#
# Every wrapper is one step of docs/docs/proposals/feature-matrix-campaign-2026.md §5 and
# refuses (exit 2) before it touches anything when a precondition fails. The knobs below
# are environment variables so the self-test can point them at stubs and a sandbox:
#   FM_OUT      where `archi evaluate` writes artifacts — the arm YAML's out_dir resolved
#               from the cwd (default: $PWD/bench_out/feature_matrix)
#   ARCHI_DIR   the archi deployments root (default: ~/.archi), same as the archi CLI
#   FM_DOCKER   the docker binary (default: docker)
#   FM_ARCHI    the archi CLI (default: archi)
#   FM_PYTHON   the python used for the YAML/JSON edits (default: python3)
#   FM_PAGE_MAIL_TO  operator mail recipient for paged refusals after long work (default:
#               empty = paging off)
#   FM_MAIL     the mail binary fm_page invokes (default: mail)
#   FM_MAIL_TIMEOUT  seconds fm_page waits for FM_MAIL before it gives up (default: 60;
#               zero or a value that is not a positive number also gives 60)
#   FM_CHILD_GRACE  seconds fm_run_interruptible waits for its command after it forwards a
#               HUP, INT or TERM to it, before it sends KILL (default: 10; a value that is
#               not a positive whole number also gives 10)
set -euo pipefail

FM_OUT="${FM_OUT:-$PWD/bench_out/feature_matrix}"
ARCHI_DIR="${ARCHI_DIR:-$HOME/.archi}"
FM_DOCKER="${FM_DOCKER:-docker}"
FM_ARCHI="${FM_ARCHI:-archi}"
FM_PYTHON="${FM_PYTHON:-python3}"
FM_GIT="${FM_GIT:-git}"
FM_PAGE_MAIL_TO="${FM_PAGE_MAIL_TO:-}"
FM_MAIL="${FM_MAIL:-mail}"
FM_MAIL_TIMEOUT="${FM_MAIL_TIMEOUT:-60}"
FM_CHILD_GRACE="${FM_CHILD_GRACE:-10}"
FM_PAGED=0
FM_DIE_MSG=""
FM_CHILD_PID=""
FM_CHILD_CMD=""
FM_CHILD_FAILED=""
fm__deferred_signal=""

fm_require_run_number() { [[ "${1:-}" =~ ^[1-9][0-9]*$ ]] || fm_die "run number must be a positive integer, got '${1:-}'"; }

fm_die() { FM_DIE_MSG="$*"; printf 'feature_matrix: %s\n' "$*" >&2; exit 2; }
fm_log() { printf '==> %s\n' "$*"; }

# Pages the operator by mail when a run stops after long work at a point that needs a
# human (plan: issue #504). A no-op when FM_PAGE_MAIL_TO is empty (paging off). A failing
# or missing FM_MAIL never fails the caller: it logs `page failed` to stderr and returns 0,
# so it cannot trip `set -e`/`pipefail` in the wrapper that called it. A FM_MAIL that does
# not return in FM_MAIL_TIMEOUT seconds gets SIGTERM, then SIGKILL 5 seconds later if it
# ignores SIGTERM, and counts as a failure, so a hung MTA cannot keep an unattended wrapper
# from its refusal exit. On a host without `timeout` but with `sleep`, a watchdog process
# provides the same deadline. When neither `timeout` nor `sleep` is available, the page is
# sent unbounded (a missing bound must not drop the page).
fm_page() { # $1 = subject (the "feature_matrix: " prefix is added here), $2 = body
  FM_PAGED=1
  [ -n "$FM_PAGE_MAIL_TO" ] || return 0
  local secs="$FM_MAIL_TIMEOUT"
  # `timeout 0` disables the bound and a non-duration makes `timeout` fail, so anything but
  # a positive number of seconds falls back to the default.
  [[ "$secs" =~ ^([0-9]+\.?[0-9]*|\.[0-9]+)$ && "$secs" =~ [1-9] ]] || secs=60
  if command -v timeout >/dev/null 2>&1; then
    printf '%s\n' "$2" | timeout -k 5 "$secs" "$FM_MAIL" -s "feature_matrix: $1" "$FM_PAGE_MAIL_TO" \
      || printf 'feature_matrix: page failed\n' >&2
  elif command -v sleep >/dev/null 2>&1; then
    # POSIX `sleep` takes whole seconds only, so a fractional deadline is rounded up. More
    # than 9 digits (over 31 years) is capped, so bash arithmetic cannot wrap it negative.
    local isecs="${secs%%.*}" mpid wpid rc=0 wrc=0
    if [[ "$isecs" =~ ^0*([0-9]{0,9})$ ]]; then isecs=$((10#${BASH_REMATCH[1]:-0})); else isecs=999999999; fi
    [[ "$secs" != *.*[1-9]* ]] || isecs=$((isecs + 1))
    printf '%s\n' "$2" | "$FM_MAIL" -s "feature_matrix: $1" "$FM_PAGE_MAIL_TO" &
    mpid=$!
    # The watchdog exits 3 once it has signalled the mail command, so a mail command that
    # handles SIGTERM and exits 0 still counts as a failure. Its TERM trap kills every
    # child it has started (`jobs -p`), so a TERM that lands between `sleep &` and
    # `wait` still leaves no `sleep` behind.
    ( fired=0; trap 'kill $(jobs -p) 2>/dev/null || true; exit "$fired"' TERM
      sleep "$isecs" & wait $! || true
      fired=3; kill -TERM "$mpid" 2>/dev/null || true
      sleep 5 & wait $! || true
      kill -KILL "$mpid" 2>/dev/null || true; exit 3 ) &
    wpid=$!
    wait "$mpid" || rc=$?
    kill -TERM "$wpid" 2>/dev/null || true; wait "$wpid" 2>/dev/null || wrc=$?
    [ "$rc" = 0 ] && [ "$wrc" != 3 ] || printf 'feature_matrix: page failed\n' >&2
  else
    printf '%s\n' "$2" | "$FM_MAIL" -s "feature_matrix: $1" "$FM_PAGE_MAIL_TO" \
      || printf 'feature_matrix: page failed\n' >&2
  fi
  return 0
}

# Pages, then dies exactly like fm_die (same stderr line, same exit 2) — for the handful of
# refusals that follow long unattended work, where the operator needs the page because
# nobody is watching the terminal.
fm_die_paged() { # $1 = subject context (e.g. "stack fm-01 arm 01"), $2 = message, [$3 = body, default $2]
  fm_page "$1: $2" "${3:-$2}"
  fm_die "$2"
}

# Arm a page-on-failure trap for a wrapper that has just started long work. Call this
# directly before the long-running command. The EXIT trap pages once on any non-zero exit
# that did not already page (FM_PAGED=1); the page body carries the fm_die message, the
# fate of the command fm_run_interruptible ran, or the failed command with its file:line.
# A HUP, INT or TERM signal first stops the command fm_run_interruptible is running
# (#817), then pages and ends the wrapper by the same signal, so a chain that runs it stops
# too. set -E makes the ERR trap fire inside functions so the failed command and line are
# recorded for the page body.
fm_arm_page_on_failure() { # $1 = subject context, e.g. "stack fm-00 arm 00"
  FM_PAGE_CONTEXT="$1"
  set -E
  trap 'fm__failed_cmd="$BASH_COMMAND"; fm__failed_line="${BASH_SOURCE[0]##*/}:$LINENO"' ERR
  trap 'fm__page_on_exit $?' EXIT
  fm__arm_signal_traps
}
# The HUP, INT and TERM traps of fm_arm_page_on_failure, in one place: fm_run_interruptible
# re-arms them after its launch, once the PID of its command is known (#824).
fm__arm_signal_traps() {
  trap 'fm__page_on_signal 129 HUP' HUP
  trap 'fm__page_on_signal 130 INT' INT
  trap 'fm__page_on_signal 143 TERM' TERM
}
fm__page_on_signal() { # $1 = 128 + the signal number, $2 = the signal name
  # Ignore the three signals from here on: the KILL watchdog fm__stop_child forks inherits
  # the ignore at its fork, so a repeated group signal has no window in which to kill it
  # before its own trap runs. The wrapper cancels the watchdog with USR1, not TERM.
  trap '' HUP INT TERM
  fm__stop_child "$2"
  fm__page_on_exit "$1"
  trap - EXIT HUP INT TERM
  kill -s "$2" "$$"
  exit "$1"
}
fm__page_on_exit() { # $1 = the exit status
  [ "$1" != 0 ] && [ "$FM_PAGED" != 1 ] || return 0
  local body
  if [ -n "$FM_DIE_MSG" ]; then
    body="$(basename "$0") exited $1: feature_matrix: $FM_DIE_MSG"
  elif [ -n "$FM_CHILD_FAILED" ]; then
    body="$(basename "$0") exited $1: $FM_CHILD_FAILED"
  else
    body="$(basename "$0") exited $1 at ${fm__failed_line:-?}: ${fm__failed_cmd:-unknown}"
  fi
  fm_page "$FM_PAGE_CONTEXT: failed after long work (exit $1)" "$body"
}

# Runs the long command of a wrapper (the QA run) so that a HUP, INT or TERM signal sent
# only to the wrapper's own PID takes effect at once (#817). Bash runs a trap only when
# the foreground command returns, so a foreground `archi qa` delayed the page and the
# stop to the end of the run. The command runs in the background and the wrapper waits
# for it with the interruptible `wait` builtin; the signal trap (fm__page_on_signal) then
# stops the command (fm__stop_child), pages once and ends the wrapper by that signal.
# Returns the command's exit status, so `set -e` stops the wrapper on a failure as before;
# FM_CHILD_FAILED carries the command and its status for the page body. The command
# starts through FM_PYTHON, which resets SIGINT to its default and execs it: a background
# command of a script starts with SIGINT ignored, and the command cannot reset an ignored
# signal itself, so a forwarded INT would not reach it.
# The launch is a window of its own (#824): bash runs a pending trap between two simple
# commands, so a signal that arrived during the fork ran fm__page_on_signal before
# FM_CHILD_PID was set, fm__stop_child found no PID, the wrapper paged and died, and the
# command ran on with no wrapper. Across the launch the three signal traps only record the
# signal (fm__deferred_signal); once the PID is known, the traps of fm_arm_page_on_failure
# are re-armed (fm__arm_signal_traps) and a recorded signal goes through the same handler,
# with the PID known. The caller must have armed paging first, as every wrapper does.
fm_run_interruptible() { # $@ = the command and its arguments
  FM_CHILD_CMD="$*"; FM_CHILD_FAILED=""; fm__deferred_signal=""
  trap 'fm__deferred_signal=HUP' HUP
  trap 'fm__deferred_signal=INT' INT
  trap 'fm__deferred_signal=TERM' TERM
  "$FM_PYTHON" -c 'import os, signal, sys; signal.signal(signal.SIGINT, signal.SIG_DFL); os.execvp(sys.argv[1], sys.argv[1:])' "$@" &
  FM_CHILD_PID=$!
  fm__arm_signal_traps
  case "$fm__deferred_signal" in
    HUP) fm__page_on_signal 129 HUP ;;
    INT) fm__page_on_signal 130 INT ;;
    TERM) fm__page_on_signal 143 TERM ;;
  esac
  local rc=0
  # A trapped signal makes `wait` return 128+N. The wrapper's signal traps never return,
  # but a wait that did return while the command still runs is repeated, so rc is the
  # command's own status. A reaped PID fails `kill -0`, and a status of 128 or less is a
  # real exit, so this cannot spin on a reused PID.
  while :; do
    wait "$FM_CHILD_PID" && rc=0 || rc=$?
    [ "$rc" -gt 128 ] && kill -0 "$FM_CHILD_PID" 2>/dev/null || break
  done
  FM_CHILD_PID=""
  [ "$rc" = 0 ] || FM_CHILD_FAILED="$FM_CHILD_CMD exited $rc"
  return "$rc"
}
# Stops the command fm_run_interruptible is running, for a signal to the wrapper: forwards
# the same signal, waits FM_CHILD_GRACE seconds for the command to end, then sends KILL.
# A no-op when no command runs. Records the command's fate in FM_CHILD_FAILED for the
# page body.
fm__stop_child() { # $1 = the signal name
  [ -n "$FM_CHILD_PID" ] || return 0
  local pid="$FM_CHILD_PID" grace="$FM_CHILD_GRACE" fate="stopped by SIG$1" wd wrc=0 rc=0
  [[ "$grace" =~ ^[1-9][0-9]*$ ]] || grace=10
  kill -s "$1" "$pid" 2>/dev/null || true
  # The watchdog ignores HUP, INT and TERM: it inherits the ignore from fm__page_on_signal
  # at its fork (the trap below restates it for a caller that did not ignore them) and its
  # sleep inherits it too, so a second signal to the whole process group cannot cancel it;
  # the wrapper cancels it with USR1 once the command is gone. It exits 3 once it has sent
  # KILL. The cancel handler removes its own sleep, so a command that ended in time leaves
  # no process behind.
  # The cancel is only the fast path. A USR1 that arrives between the fork and the trap
  # below is lost, and a command that dies at once makes the wrapper send it that early;
  # the wrapper then waited out the whole grace period and reported a KILL that never
  # happened. So the watchdog also looks once a second whether the command is still
  # there, and exits 0 when it is gone. The wrapper reaps the command before it cancels,
  # so a PID that still answers `kill -0` here is the command (or, for an instant, its
  # zombie), and exit 3 is kept for a KILL that was really delivered.
  ( trap '' HUP INT TERM
    trap 'kill -KILL $(jobs -p) 2>/dev/null || true; exit 0' USR1
    n=0
    while [ "$n" -lt "$grace" ]; do
      kill -0 "$pid" 2>/dev/null || exit 0
      sleep 1 & wait $! || true
      n=$((n + 1))
    done
    kill -KILL "$pid" 2>/dev/null || exit 0
    exit 3 ) &
  wd=$!
  # The signals are ignored now, so a second one does not interrupt this wait; the loop
  # stays for a caller that only trapped them (a wait that returns 128+N while the command
  # runs is repeated, as in fm_run_interruptible).
  while :; do
    wait "$pid" 2>/dev/null && rc=0 || rc=$?
    [ "$rc" -gt 128 ] && kill -0 "$pid" 2>/dev/null || break
  done
  kill -USR1 "$wd" 2>/dev/null || true; wait "$wd" 2>/dev/null || wrc=$?
  [ "$wrc" != 3 ] || fate="killed after ${grace}s (SIG$1 ignored)"
  FM_CHILD_PID=""
  FM_CHILD_FAILED="$FM_CHILD_CMD $fate"
}

# Arm labels are two digits with an optional letter: 00, 05a. Anything else is refused
# before it becomes a deployment name (the name reaches `archi delete --force` paths).
fm_require_arm() { [[ "${1:-}" =~ ^[0-9]{2}[a-z]?$ ]] || fm_die "bad arm label '${1:-}' (want 00, 03, 05a ...)"; }

# The factor keys every arm YAML must state (plan §3). The checks below fail CLOSED: a key
# missing from the arm YAML or from the configuration it is compared with is a mismatch,
# never "don't care" — a sparse YAML would otherwise certify the wrong stack or artifact.
FM_FACTOR_KEYS='chunking.strategy processing.html_to_markdown.enabled processing.categorization.enabled stemming.enabled retrievers.hierarchical_rerank.enabled retrievers.hierarchical_rerank.candidate_pool_size retrievers.hierarchical_rerank.num_documents_to_retrieve'

# An arm YAML self-identifies through its `name: fm-<arm>`; the label the operator typed
# must agree with it, or a run, a re-seed, or an archive row is filed under the wrong arm.
# It must also state every factor key, so the arm proofs below have something to compare.
fm_require_arm_yaml() { # $1 = arm label, $2 = arm YAML
  [ -n "${2:-}" ] && [ -f "$2" ] || fm_die "arm config not found: '${2:-}' (run from ~/Projects/archi so config/... resolves)"
  FM_Y="$2" FM_ARM="$1" FM_KEYS="$FM_FACTOR_KEYS" "$FM_PYTHON" - <<'EOF' || fm_die "arm YAML $2 is not a complete arm $1 config (see above)"
import os, sys, yaml
cfg = yaml.safe_load(open(os.environ["FM_Y"])) or {}
name, arm = cfg.get("name", ""), os.environ["FM_ARM"]
if name != f"fm-{arm}":
    sys.exit(f"arm label {arm} does not match the YAML (its name is '{name}', expected 'fm-{arm}')")
dm = cfg.get("data_manager") or {}
def get(m, path):
    for k in path.split("."):
        if not isinstance(m, dict) or k not in m:
            return None
        m = m[k]
    return m
missing = [k for k in os.environ["FM_KEYS"].split() if get(dm, k) is None]
if missing:
    sys.exit("arm YAML lacks factor key(s): " + ", ".join(missing))
EOF
}

fm_stack_dir() { printf '%s/archi-%s\n' "$ARCHI_DIR" "$1"; }
fm_pin_file()  { printf '%s/corpus-pin-%s\n' "$FM_OUT" "$1"; }
fm_ledger()    { printf '%s/ledger.json\n' "$FM_OUT"; }

fm_container_state() { # $1 = container name → running | exited | absent | ...
  "$FM_DOCKER" inspect "$1" --format '{{.State.Status}}' 2>/dev/null || printf 'absent\n'
}

fm_require_stack_up() { # $1 = stack name; Postgres and the data-manager must stay up (a restart re-ingests)
  local c st
  for c in "postgres-$1" "data-manager-$1"; do
    st="$(fm_container_state "$c")"
    [ "$st" = "running" ] || fm_die "$c is $st — it must stay up; restarting it re-ingests and voids the arm"
  done
}

# The corpus fingerprint, computed EXACTLY as the benchmark artifact records it: fingerprint
# v2 of the collection the stack's config searches, through the one routine the harness, the
# QA workflow and the census also call (src.utils.benchmark_provenance, #570). The pin
# archive_run.sh writes comes from the artifact, so the live check must speak the same digest
# or every re-run would refuse — or, worse, certify a stack whose chunks drifted. The snippet
# runs inside the stack's data-manager container, which carries the stack's source tree and
# its Postgres connection env; the routine installs the factory it builds before it reads the
# config. An image that predates the routine cannot import it, and says so.
FM_FINGERPRINT_PY='
import sys
try:
    from src.utils.benchmark_provenance import container_corpus_fingerprint
except ImportError:
    sys.exit("this image carries no container_corpus_fingerprint (it predates corpus "
             "fingerprint v2); rebuild the stack from the campaign SHA")
print(container_corpus_fingerprint())
'
fm_fingerprint() { # $1 = stack name
  "$FM_DOCKER" exec -w /root/archi "data-manager-$1" python -c "$FM_FINGERPRINT_PY" | tr -d '[:space:]'
}

fm_require_pinned_corpus() { # $1 = stack name → refuses unless the fingerprint equals the recorded pin
  local pin_file pin now
  pin_file="$(fm_pin_file "$1")"
  [ -f "$pin_file" ] || fm_die "no corpus pin for $1 at $pin_file — archive run 1 first (archive_run.sh writes it)"
  pin="$(tr -d '[:space:]' < "$pin_file")"
  now="$(fm_fingerprint "$1")"
  [ "$now" = "$pin" ] || fm_die "corpus fingerprint $now != pin $pin for $1 — the arm would be void"
  fm_log "corpus fingerprint matches pin $pin"
}

# A stack "is on" an arm when its rendered config agrees with the arm YAML on EVERY
# factor key; a key absent on either side is a mismatch (fail closed).
fm_verify_stack_matches_arm() { # $1 = stack name, $2 = arm YAML → refuses on any differing or missing key
  local rendered; rendered="$(fm_stack_dir "$1")/configs/config.yaml"
  [ -f "$rendered" ] || fm_die "no rendered config at $rendered"
  FM_ARM_YAML="$2" FM_RENDERED="$rendered" FM_KEYS="$FM_FACTOR_KEYS" "$FM_PYTHON" - <<'EOF' || fm_die "stack $1 is not on the arm described by $2 (see above); re-seed or pick the right --stack"
import os, sys, yaml
arm = (yaml.safe_load(open(os.environ["FM_ARM_YAML"])) or {}).get("data_manager") or {}
dm = (yaml.safe_load(open(os.environ["FM_RENDERED"])) or {}).get("data_manager") or {}
def get(m, path):
    for k in path.split("."):
        if not isinstance(m, dict) or k not in m:
            return None
        m = m[k]
    return m
bad = [(k, get(arm, k), get(dm, k)) for k in os.environ["FM_KEYS"].split()
       if get(arm, k) is None or get(dm, k) is None or get(arm, k) != get(dm, k)]
for key, a, r in bad:
    print(f"factor {key}: arm={a!r} stack={r!r}", file=sys.stderr)
sys.exit(1 if bad else 0)
EOF
}

fm_sha256() { sha256sum "$1" | cut -d' ' -f1; }

# --- the campaign lock -------------------------------------------------------------------
# The pre-registration fixes every input that is NOT an arm factor: the bank, the anchors,
# the prompt, the sources list, the SUT and the judge settings (plan §2). lock_campaign.sh
# hashes them once from the baseline arm YAML into $FM_OUT/campaign.lock (plan §6 step 3).
# Every wrapper then refuses an arm YAML, dataset, profile or spec whose content differs
# from the lock, so acceptance depends on content, never on which file an operator named.
fm_lock_file() { printf '%s/campaign.lock\n' "$FM_OUT"; }

# Prints the fixed factors an arm YAML pins, as JSON: the sha256 of each file it names and
# the SUT/judge/metric settings. Paths resolve from the cwd, like `archi evaluate` does.
fm_fixed_factors_json() { # $1 = arm YAML
  FM_Y="$1" FM_KEYS="$FM_FACTOR_KEYS" "$FM_PYTHON" - <<'EOF'
import hashlib, json, math, os, sys, yaml
cfg = yaml.safe_load(open(os.environ["FM_Y"])) or {}
b = (cfg.get("services") or {}).get("benchmarking") or {}
rs = (b.get("mode_settings") or {}).get("ragas_settings") or {}
dm = cfg.get("data_manager") or {}
provider = b.get("provider")
prov_cfg = (((cfg.get("services") or {}).get("chat_app") or {}).get("providers") or {}).get(provider) or {}
files = {"bank": b.get("queries_path"), "anchors": (b.get("anchors") or {}).get("path"), "prompt": b.get("agent_md_file")}
for i, p in enumerate(((dm.get("sources") or {}).get("links") or {}).get("input_lists") or []):
    files[f"sources[{i}]"] = p
def sha(path):
    if not path or not os.path.isfile(path):
        sys.exit(f"pinned input not found: {path!r} (run from ~/Projects/archi so config/... resolves)")
    return hashlib.sha256(open(path, "rb").read()).hexdigest()
# Every data_manager setting that is NOT an arm factor is a fixed factor too (chunk sizes,
# reranker model, hybrid weights, categorization provider/model/categories, scrape limits):
# the whole block minus the factor keys is locked, so a nominal one-factor arm cannot
# carry a second, undeclared change.
rest = json.loads(json.dumps(dm))
for key in os.environ["FM_KEYS"].split():
    parts = key.split("."); cur = rest
    for k in parts[:-1]:
        cur = cur.get(k) if isinstance(cur, dict) else None
        if cur is None:
            break
    if isinstance(cur, dict):
        cur.pop(parts[-1], None)
# The judge-pressure knobs are locked by EFFECTIVE value, not as written. An arm
# that omits the key and an arm that sets the default explicitly run identically,
# and recording null against 16 would make fm_require_lock reject the second for a
# difference that does not exist. A value the benchmark would reject normalizes to
# the same default it will actually run at, for the same reason. Mirrors
# ragas_effective_settings in src/utils/benchmark_schema.py, including the split
# contract: timeout is a duration and takes any positive number, max_workers is a
# count and must be a whole one.
def _judge(value, default, whole=False):
    ok = (int,) if whole else (int, float)
    if isinstance(value, bool) or not isinstance(value, ok):
        return default
    # math.isfinite mirrors _positive_number: YAML `.nan` passes `<= 0` (NaN
    # compares false against everything), and a NaN in the lock makes even two
    # identical arms compare unequal, since nan != nan. An int too large for a
    # float raises OverflowError there, which also counts as not finite. A whole
    # count is an int and always finite, so it skips the check, as
    # _positive_int does.
    if not whole:
        try:
            finite = math.isfinite(value)
        except OverflowError:
            finite = False
        if not finite:
            return default
    if value <= 0:
        return default
    # An integral float (600.0) locks as the int (600), as _positive_number returns it.
    if isinstance(value, float) and value.is_integer():
        return int(value)
    return value


out = {"files": {k: {"path": v, "sha256": sha(v)} for k, v in files.items()},
       "data_manager_rest": rest,
       "values": {"sut.agent_class": b.get("agent_class"), "sut.provider": provider, "sut.model": b.get("model"), "modes": b.get("modes"),
                  "judge.provider": rs.get("evaluator_provider"), "judge.model": rs.get("evaluator_model"),
                  "judge.timeout": _judge(rs.get("timeout"), 180), "judge.max_workers": _judge(rs.get("max_workers"), 16, whole=True),
                  "ragas.batch_size": rs.get("batch_size"),
                  "metrics": rs.get("enabled_metrics"), "ragas.embedding_model": rs.get("embedding_model"),
                  "embedding_name": dm.get("embedding_name"),
                  "sut.base_url": prov_cfg.get("base_url"), "sut.extra_kwargs": prov_cfg.get("extra_kwargs"),
                  "sut.context_editing": ((cfg.get("services") or {}).get("chat_app") or {}).get("context_editing"),
                  "sut.client_timeout_seconds": ((cfg.get("services") or {}).get("chat_app") or {}).get("client_timeout_seconds")}}
print(json.dumps(out, sort_keys=True))
EOF
}

fm_require_lock() { # $1 = arm YAML → refuses unless its fixed factors equal the campaign lock's
  local lock; lock="$(fm_lock_file)"
  [ -f "$lock" ] || fm_die "no campaign lock at $lock — run lock_campaign.sh <00-baseline.yaml> first (plan §6 step 3)"
  FM_LOCK="$lock" FM_NOW="$(fm_fixed_factors_json "$1")" "$FM_PYTHON" - <<'EOF' || fm_die "$1 does not match the campaign lock (see above); the pre-registration pins these inputs"
import json, os, sys
lock, now = json.load(open(os.environ["FM_LOCK"])), json.loads(os.environ["FM_NOW"])
bad = []
for key, want in lock["files"].items():
    got = now["files"].get(key)
    if got is None or got["sha256"] != want["sha256"]:
        bad.append(f"{key}: locked sha256 {want['sha256'][:12]} ({want['path']}), arm names {got and got['path']!r} sha256 {got and got['sha256'][:12]}")
for key in set(now["files"]) - set(lock["files"]):
    bad.append(f"{key}: not in the lock (extra source list?)")
for key, want in lock["values"].items():
    if now["values"].get(key) != want:
        bad.append(f"{key}: locked {want!r}, arm has {now['values'].get(key)!r}")
if lock.get("data_manager_rest") != now.get("data_manager_rest"):
    def flat(d, prefix=""):
        out = {}
        for k, v in (d or {}).items():
            out.update(flat(v, f"{prefix}{k}.") if isinstance(v, dict) else {f"{prefix}{k}": v})
        return out
    a, b = flat(lock.get("data_manager_rest")), flat(now.get("data_manager_rest"))
    for k in sorted(set(a) | set(b)):
        if a.get(k) != b.get(k):
            bad.append(f"data_manager.{k}: locked {a.get(k)!r}, arm has {b.get(k)!r} (not an arm factor)")
for line in bad:
    print("fixed factor " + line, file=sys.stderr)
sys.exit(1 if bad else 0)
EOF
}

# Each arm's treatment is pinned too: the lock carries the sha256 of every arm YAML in the
# campaign directory, keyed by label, so `fm-05a` with k=4 or `fm-01` with the rerank still
# on cannot pass as the pre-registered treatment.
fm_require_locked_arm() { # $1 = arm label, $2 = arm YAML
  local want have
  want="$(fm_lock_field "arms.$1.sha256")"
  [ -n "$want" ] || fm_die "arm $1 is not in the campaign lock's arm manifest (lock_campaign.sh --arms-dir pins every arm YAML)"
  have="$(fm_sha256 "$2")"
  [ "$have" = "$want" ] || fm_die "$2 is not the locked arm $1 config (sha256 ${have:0:12} != locked ${want:0:12}); the treatment differs from the pre-registered one"
}

# A stack is deployed under one lock and stays tied to it: run_arm.sh stamps the active
# lock's sha256 into the deployment directory, and every later step on that stack (re-run,
# re-seed, QA, archive) requires the stamp to equal the active lock. A --relock therefore
# invalidates every existing stack instead of letting its pre-relock bank, prompt or judge
# settings be recorded under the new lock.
fm_stack_lock_file() { printf '%s/fm-lock.sha256\n' "$(fm_stack_dir "$1")"; }
fm_stamp_stack_lock() { fm_lock_sha > "$(fm_stack_lock_file "$1")"; }
fm_require_stack_lock() { # $1 = stack name
  local f have want; f="$(fm_stack_lock_file "$1")"; want="$(fm_lock_sha)"
  [ -f "$f" ] || fm_die "stack $1 carries no lock stamp ($f) — it was not deployed by run_arm.sh under a campaign lock; redeploy it"
  have="$(tr -d '[:space:]' < "$f")"
  [ "$have" = "$want" ] || fm_die "stack $1 was deployed under lock ${have:0:12}, the active lock is ${want:0:12} — a --relock happened since; redeploy the stack (archi delete + run_arm.sh) before using it"
}

fm_next_run() { # $1 = arm, $2 = stack → the next unused RAGAS run number in the ledger
  FM_LEDGER="$(fm_ledger)" FM_ARM="$1" FM_STACK="$2" "$FM_PYTHON" -c '
import json, os
p = os.environ["FM_LEDGER"]
rows = json.load(open(p)) if os.path.exists(p) else []
runs = [int(r["run"]) for r in rows if r.get("kind") == "ragas" and r.get("arm") == os.environ["FM_ARM"] and r.get("stack") == os.environ["FM_STACK"] and str(r.get("run", "")).isdigit()]
print(max(runs, default=0) + 1)'
}

fm_lock_sha() { fm_sha256 "$(fm_lock_file)"; }

# The code the campaign runs is locked too: `archi evaluate` builds the stack images from
# the cwd's tree and `archi qa` runs it in-process, so a checkout that advanced or
# carries uncommitted source changes after the lock would run different code while every
# wrapper still succeeded. What is pinned is the RUNTIME tree — the git tree ids of src/,
# scripts/ and deploy/ — not HEAD itself: the pre-registration is committed AFTER the lock
# (plan §6 step 3) and that docs-only commit must not invalidate the campaign. src/,
# scripts/ and deploy/ must also carry no tracked modification. pyproject.toml and
# requirements/ are build inputs too: a deployment stages pyproject.toml and the image runs
# `pip install .` from it, so a dependency change is a runtime change.
fm_code_tree() { # the tree/blob ids the campaign runs; "-" for a path HEAD does not carry
  local p ids=""
  for p in src scripts deploy pyproject.toml requirements; do
    ids="$ids ${p}=$("$FM_GIT" rev-parse "HEAD:$p" 2>/dev/null || echo -)"
  done
  printf '%s\n' "${ids# }"
}
fm_require_code_lock() {
  local want have dirty
  want="$(fm_lock_field code_tree)"
  have="$(fm_code_tree)"
  [ -n "$want" ] && [ "$have" = "$want" ] || fm_die "the checkout's src/scripts/deploy trees ($have) are not the locked campaign code ($want); check out the locked commit ($(fm_lock_field code_sha)), or re-lock deliberately with lock_campaign.sh --relock"
  dirty="$("$FM_GIT" status --porcelain --untracked-files=no -- src scripts deploy pyproject.toml requirements 2>/dev/null || true)"
  [ -z "$dirty" ] || fm_die "uncommitted source changes would run unlocked code:
$dirty"
}
fm_code_sha() { "$FM_GIT" rev-parse HEAD 2>/dev/null || echo unknown; }

fm_lock_field() { # $1 = dotted key inside the lock, e.g. qa.dataset_sha256
  FM_LOCK="$(fm_lock_file)" FM_KEY="$1" "$FM_PYTHON" -c '
import json, os
v = json.load(open(os.environ["FM_LOCK"]))
for k in os.environ["FM_KEY"].split("."):
    v = v.get(k) if isinstance(v, dict) else None
print("" if v is None else v)'
}

fm_ledger_append() { # $1 = JSON object (one line); appends to the ledger array, creating it
  local ledger; ledger="$(fm_ledger)"
  mkdir -p "$(dirname "$ledger")"
  FM_LEDGER="$ledger" FM_ENTRY="$1" "$FM_PYTHON" - <<'EOF'
import json, os
path, entry = os.environ["FM_LEDGER"], json.loads(os.environ["FM_ENTRY"])
rows = json.load(open(path)) if os.path.exists(path) else []
rows.append(entry)
with open(path, "w") as f:
    json.dump(rows, f, indent=1)
EOF
}

fm_require_scored() { # $1 = QA output dir → refuses unless summary.json records at least one scored attempt
  local path result
  path="$1/summary.json"
  result="$(FM_SUMMARY_PATH="$path" "$FM_PYTHON" - 2>/dev/null <<'EOF'
import json, os, sys
path = os.environ["FM_SUMMARY_PATH"]
if not os.path.exists(path):
    print("missing"); sys.exit(0)
try:
    data = json.load(open(path))
except Exception:
    print("notjson"); sys.exit(0)
if not isinstance(data, dict):
    print("notjson"); sys.exit(0)
alc = data.get("attempt_lifecycle_counts")
if not isinstance(alc, dict):
    print(f"unscored:{alc!r}"); sys.exit(0)
scored = alc.get("scored")
if scored is None or isinstance(scored, bool) or not isinstance(scored, int) or scored <= 0:
    print(f"unscored:{scored!r}"); sys.exit(0)
print("ok")
EOF
  )" || result="notjson"
  [ -n "$result" ] || result="notjson"
  case "$result" in
    ok) return 0 ;;
    missing) fm_die "no $path; output kept at $1 but NOT recorded — the run is void" ;;
    notjson) fm_die "$path is not readable JSON; output kept at $1 but NOT recorded — the run is void" ;;
    unscored:*) fm_die "QA run scored nothing ($path attempt_lifecycle_counts.scored = ${result#unscored:}); output kept at $1 but NOT recorded — the run is void" ;;
    *) fm_die "$path is not readable JSON; output kept at $1 but NOT recorded — the run is void" ;;
  esac
}

fm_now() { date -u +%Y-%m-%dT%H:%M:%SZ; }

# --- sweep mode (change sweep-mode-feature-matrix-wrappers) ------------------------------
# A rung-0 prompt sweep is one stack running every arm of a `generate_prompt_sweep.py`
# directory in one `archi evaluate --config-dir` invocation. Its lock (sweep-<stack>.lock)
# pins every arm's config and prompt instead of the campaign's single prompt; the
# decisions live in sweep_tools.py, which these wrappers call.

# The stack name reaches deployment paths, so it is validated like an arm label.
fm_require_stack_name() { [[ "${1:-}" =~ ^[a-z0-9][a-z0-9-]{0,40}$ ]] || fm_die "bad stack name '${1:-}' (lowercase letters, digits and '-', at most 41 characters)"; }

fm_sweep_lock_file() { printf '%s/sweep-%s.lock\n' "$FM_OUT" "$1"; }
fm_map_pin_file()    { printf '%s/category-map-pin-%s\n' "$FM_OUT" "$1"; }
fm_sweep_tools()     { "$FM_PYTHON" "$(dirname "${BASH_SOURCE[0]}")/sweep_tools.py" "$@"; }

# The judge gates G11 and G12 (judge offload design D9) are one shared check in
# src/utils/judge_gates.py, which compare_runs.py also calls. It is standard library only,
# and it is loaded by path, never run as a script: a script's folder goes first on sys.path,
# and src/utils holds a logging.py that would hide the standard library's logging.
fm_judge_gates() { printf '%s/../../../src/utils/judge_gates.py\n' "$(dirname "${BASH_SOURCE[0]}")"; }
FM_LOAD_JUDGE_GATES='
import importlib.util, os
_spec = importlib.util.spec_from_file_location("judge_gates", os.environ["FM_JUDGE_GATES"])
gates = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(gates)
'
# The result to archive for a stack: the newest benchmarking-<stack>-*.json, or its judged
# file <basename>.judged.json once a deferred judge scored it (Lynx files are not results).
# Prints the artifact, then the file whose time dates the run: a judged file is copied
# back after its run, so its pending file dates it. A result whose judge is pending, with
# no judged file yet, is refused (G11), and the judged file to wait for is named.
fm_select_result() { # $1 = stack name
  FM_JUDGE_GATES="$(fm_judge_gates)" "$FM_PYTHON" -c "$FM_LOAD_JUDGE_GATES
import sys
sys.exit(gates.main(sys.argv[1:]))" select --dir "$FM_OUT" --prefix "benchmarking-$1-"
}

# The live category-map digest, computed exactly as the harness records it: the searched
# collection's URL -> category map through the shared routine, inside the stack's
# data-manager. Never fails the caller: a failed reading prints `<unavailable: ...>` and the
# consumer (compare_runs' QA join rule) decides what it costs (#538 rule 2).
FM_CATEGORY_MAP_PY='
try:
    from src.utils.benchmark_provenance import container_category_map_digest
    print(container_category_map_digest())
except Exception as exc:
    print(f"<unavailable: {exc}>")
'
fm_category_map_digest() { # $1 = stack name
  local out
  out="$("$FM_DOCKER" exec -w /root/archi "data-manager-$1" python -c "$FM_CATEGORY_MAP_PY" 2>/dev/null | tr -d '\n' || true)"
  [ -n "$out" ] || out="<unavailable: could not read the category map from data-manager-$1>"
  printf '%s\n' "$out"
}

# Every sweep step runs this first: the locked code tree with no tracked change, every
# locked file unchanged, and — after the first run (pass --stamped) — the stack stamped
# with this lock.
fm_require_sweep_lock() { # $1 = stack name, [$2 = --stamped]
  local lock have want dirty
  lock="$(fm_sweep_lock_file "$1")"
  [ -f "$lock" ] || fm_die "no sweep lock at $lock — run qa_prepare.sh --sweep and lock_campaign.sh --sweep first"
  want="$(fm_sweep_tools verify --lock "$lock" --field code_tree)"
  have="$(fm_code_tree)"
  [ "$have" = "$want" ] || fm_die "the checkout's runtime trees ($have) are not the locked sweep code ($want)"
  dirty="$("$FM_GIT" status --porcelain --untracked-files=no -- src scripts deploy pyproject.toml requirements 2>/dev/null || true)"
  [ -z "$dirty" ] || fm_die "uncommitted source changes would run unlocked code:
$dirty"
  fm_sweep_tools verify --lock "$lock" || fm_die "the sweep's locked inputs changed (see above)"
  if [ "${2:-}" = --stamped ]; then
    local f; f="$(fm_stack_lock_file "$1")"
    [ -f "$f" ] || fm_die "stack $1 carries no sweep lock stamp ($f) — it was not deployed by run_arm.sh --sweep"
    [ "$(tr -d '[:space:]' < "$f")" = "$(fm_sha256 "$lock")" ] || fm_die "stack $1 was deployed under a different lock than $lock"
  fi
}

# A secret-free agent config for `archi qa` from a stack's rendered config, with
# services.chat_app.{agent_class,default_provider,default_model} overwritten from
# services.benchmarking (an evaluate stack renders the template defaults into chat_app, and
# the QA CLI reads chat_app) and the evaluations block dropped.
fm_write_agent_config() { # $1 = rendered config.yaml, $2 = output path
  FM_RENDERED="$1" FM_AGENT_CFG="$2" "$FM_PYTHON" - <<'EOF'
import os, yaml
c = yaml.safe_load(open(os.environ["FM_RENDERED"]))
b = c["services"]["benchmarking"]; ca = c["services"].setdefault("chat_app", {})
ca["agent_class"] = b["agent_class"]
ca["default_provider"] = b["provider"]
ca["default_model"] = b["model"]
# the console refuses a config that carries its own evaluations block; the CLI does not
# need it either
ca.pop("evaluations", None)
with open(os.environ["FM_AGENT_CFG"], "w") as f:
    yaml.safe_dump(c, f, sort_keys=False)
print(f"agent config: {ca['agent_class']} / {ca['default_provider']} / {ca['default_model']}")
EOF
}

# QA readings file for compare_runs' join rule (#538 rule 1), written for every QA run.
fm_write_map_readings() { # $1 = QA output dir, $2 = start digest, $3 = end digest
  FM_DIR="$1" FM_START="$2" FM_END="$3" "$FM_PYTHON" -c '
import json, os
with open(os.path.join(os.environ["FM_DIR"], "category_map_readings.json"), "w") as f:
    json.dump({"start": os.environ["FM_START"], "end": os.environ["FM_END"]}, f, indent=1)'
}
