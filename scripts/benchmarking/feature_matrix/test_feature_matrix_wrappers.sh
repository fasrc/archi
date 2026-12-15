#!/usr/bin/env bash
# Self-test for the feature-matrix runbook wrappers: stubbed docker and archi, a fake
# stack under a temp ARCHI_DIR, fixture artifacts — no network, no containers, nothing
# written outside the sandbox. Contract under test:
#    1. an arm label that is not NN or NNa is refused before anything runs
#    2. run_arm.sh <arm> <yaml> calls `archi evaluate --name fm-<arm> ... --hostmode`
#    3. run_arm.sh refuses without the judge env file
#    4. run_arm.sh --rerun refuses when no corpus pin exists yet
#    5. archive_run.sh refuses an artifact whose run diverged from the selected config
#       and writes neither ledger entry nor pin
#    6. archive_run.sh records the run, recomputes scored counts from finite values,
#       tolerates bare NaN, and writes the corpus pin on run 1
#    7. run_arm.sh --rerun on a pinned corpus recreates ONLY the benchmark service
#    8. run_arm.sh --rerun refuses when the live fingerprint differs from the pin
#    9. reseed_arm.sh refuses an arm that changes an ingest-side key (chunking.strategy)
#   10. reseed_arm.sh copies the retrieval key into the rendered config, backs the
#       original up OUTSIDE configs/, and recreates config-seed
#   11. qa_arm.sh overwrites chat_app's SUT fields from services.benchmarking, drops the
#       evaluations block, and calls `archi qa` with one attempt and one run worker
#   12. qa_arm.sh refuses when the converted QA dataset is missing
#   13. archive_run.sh refuses a later run whose fingerprint differs from the pin; --new-corpus
#       is refused after a re-run and re-pins only after a fresh arm-00 deploy, recording the old pin
#   14. qa_arm.sh refuses when the stack's rendered config is not on the requested arm
#   15. qa_arm.sh records the rendered config's sha256 and the corpus fingerprint
#   16. archive_run.sh refuses an artifact that is already in the ledger
#   17. archive_run.sh refuses an artifact older than the stack's latest ragas-start
#   18. an arm label that does not match the YAML's own `name` is refused
#   19. archive_run.sh refuses an artifact whose recorded running configuration is not the arm's
#   20. archive_run.sh records the arm config, the selected file, and the fingerprint source
#   21. qa_arm.sh refuses a corpus that drifted from the stack's pin
#   22. an arm YAML that lacks a factor key is refused (fail closed)
#   23. archive_run.sh refuses an artifact without running_configuration
#   24. nothing runs before lock_campaign.sh has written the campaign lock
#   25. lock_campaign.sh records the pinned inputs once and refuses a silent re-lock
#   26. a same-label arm YAML that names a different bank is refused by the lock
#   27. qa_arm.sh refuses a dataset whose content differs from the lock
#   28. --new-corpus is refused for a non-baseline arm (13 covers the re-run case)
#   29. archive_run.sh refuses an artifact whose corpus changed between its endpoints
#   30. the agent class is a locked fixed factor
#   31-32. a checkout that moved past the locked code, or carries tracked source changes, is refused
#   33. reseed_arm.sh --no-run restores a configuration without starting a run
#   34. archive_run.sh refuses a duplicate (arm, stack, run) identity
#   35. qa_arm.sh refuses a non-numeric run number before anything runs
#   36. archive_run.sh accepts only run 1 while a stack has no pin
#   37. the judge timeout is a locked fixed factor
#   38. qa_arm.sh defaults --run to the next unused number for the stack and arm
#   39. after a --relock, a stack deployed under the previous lock is refused by archive and re-run
#   40. archive_run.sh refuses an artifact with no ragas-start row for its stack
#   41. archive_run.sh refuses when the live document/chunk counts cannot be read
#   42. qa_arm.sh refuses (no ledger row) when the corpus changed during the QA run
#   43. a same-label YAML with a different treatment value is refused by the arm manifest
#   44. a non-factor data_manager change is refused by the lock
#   45. run_arm.sh prints the next unused run number in its archive hint
#   46. among ragas-start rows that share one UTC second, the LAST one is the run that started
#   54. the fingerprint and category-map snippets call the shared v2 routines, never the harness
#       source, and an image that predates the routine names it and says to rebuild
#   55. archive_run.sh records the pin from an artifact whose two readings are equal sha256/v2: digests
#   56. archive_run.sh refuses a sha256: pin against a sha256/v2: artifact with a version reason
#   57. archive_run.sh copies collection and embedding_model from the artifact's retrieval_identity
#       into the ledger row, and writes nulls when the artifact recorded none
#   58. qa_arm.sh copies collection and embedding_model from the QA run manifest into the ledger
#       row, and writes nulls when the manifest recorded none
#   59. the closing baseline with --new-corpus moves a v1 pin to v2 and records the old pin
#   60. a refused arm-mode archive pages once with the refusal reason in the body
#   61. paging off sends no mail on the same refusal
#   62. a failing mail binary still refuses and reports "page failed"
#   63. a corpus drift during qa_arm.sh pages once
#   64. a bad arm label with paging on sends nothing (preconditions never page)
#   65. a refused sweep-mode archive pages once with the refusal reason in the body
#   66. a corpus drift during qa_arm.sh --sweep pages once
#   67. a refusal from archive_run.sh's ENTRY validator pages once with the reason
#   68. an unreadable live document/chunk count pages once
#   69. a hung mail binary is cut off after FM_MAIL_TIMEOUT and reports "page failed"
#   70. without `timeout` on PATH the page is still sent, unbounded
#   71. a hung mail binary that ignores SIGTERM is still killed and reports "page failed"
#   72. an FM_MAIL_TIMEOUT that is zero or not a duration falls back to 60 seconds
#   73. archive_run.sh refuses an artifact whose embedding model tags changed during the run
#       (#573): no ledger row, pin file unchanged
#   74. the same artifact recording unchanged tags is archived as before
#   75. an oversized judge timeout locks as the 180 default instead of aborting the lock
#   76. an integral float judge timeout locks as the int (600.0 -> 600)
#   77. an oversized max_workers is kept, as _positive_int keeps it
#   78. a forced ledger-append failure on a first-pin arm-mode archive writes no pin file
#   79. the same forced ledger-append failure on a closing-baseline --new-corpus re-pin
#       leaves the pin at its previous value
#   80. a pin-file write that fails after the ledger append succeeds fails the archive
#       (no success line, non-zero exit) instead of reporting success with no pin
#   81. a directory already at the pin path is refused by name before the ledger append; ledger is unchanged
#   82. the same directory, created after the ledger append, still fails the archive
#   83. without `timeout`, watchdog cuts off a hung mail binary and reports "page failed"
#   84. without `timeout`, watchdog kills a SIGTERM-immune hung mail binary and reports "page failed"
#   85. without `timeout`, a fast mail command completes quickly with no leaked watchdog sleep
#   86. without `timeout`, a mail binary that exits non-zero reports "page failed"
#   90. qa_arm refuses scored: 0 in summary.json (single-arm)
#   91. qa_arm refuses when summary.json is missing (single-arm)
#   92. qa_arm refuses when summary.json is not valid JSON (single-arm)
#   93. qa_arm accepts scored: 3 with execution_failed: 2 (single-arm)
#   94. qa_arm --sweep refuses scored: 0 with no ledger row, then accepts the next --run
#   95. archive_run.sh refuses an artifact whose judge is pending (G11) and names the judged file
#   96. archive_run.sh takes the judged file beside it and records the arm's judge identity
#   97. archive_run.sh refuses a run whose judge identity differs from the campaign's rows (G12)
#   98. a fingerprint-read failure after qa in qa_arm.sh arm mode pages once and exits non-zero
#   99. a fingerprint-read failure after qa in qa_arm.sh --sweep pages exactly once
#   100. a qa-score failure in qa_arm.sh --sweep exits non-zero and pages exactly once
#   101. with FM_PAGE_MAIL_TO empty the qa-score failure sends no mail and exits with the same status
#   102. a failed ledger append in qa_arm.sh arm mode pages once and names the failed command and its file:line
#   103. a QA run that scored nothing pages once with the refusal in the body
#   104. a SIGTERM to qa_arm.sh's process group during the QA run pages once, and the wrapper dies of SIGTERM
#   105. the same for SIGHUP
#   106. a failed ledger append in archive_run.sh arm mode pages once and leaves no pin
#   107. no artifact with paging on sends nothing (a precondition)
#   108. a missing agent spec in qa_arm.sh arm mode with paging on sends nothing (a precondition)
#   109. an existing output dir in qa_arm.sh arm mode with paging on sends nothing (the last precondition)
#   110. an arm missing from the sweep lock in qa_arm.sh --sweep with paging on sends nothing
#   111. archive_run.sh --sweep with no sweep lock and paging on sends nothing
#   112. a SIGINT to qa_arm.sh's process group during the QA run pages once, and the wrapper dies of SIGINT (in the 104-105 loop)
#   113. a retry of check 80's archive (ledger row durable, pin write failed) writes the pin,
#        logs "repaired the corpus pin", exits 0, and appends no second row (#677)
#   114. a second archive of that complete run is still refused; ledger and pin unchanged
#   115. a row with no artifact_sha256 (written before #677) is not repaired: refused, no pin
#   116. a matching row that is not the stack's newest ragas row is not repaired: refused, no pin
#   117. an artifact whose bytes changed since its row was written is not repaired: refused, no pin
#   118. a pin that holds another value is not overwritten for a first-pin row: refused, pin kept
#   119. a --new-corpus re-pin whose pin write failed, retried without --new-corpus: refused,
#        old pin kept
#   120. the same retry with --new-corpus finishes the re-pin and exits 0
#   121. a SIGTERM sent only to qa_arm.sh's own PID during the QA run stops the run at once:
#        one page within 5 s, the wrapper dies of SIGTERM, no stub process is left (#817)
#   122. the same for SIGHUP
#   123. the same for SIGINT
#   124. a QA command that exits 1 keeps its status: the wrapper exits 1 and pages once, and the
#        body names the command and its status
#   125. with FM_PAGE_MAIL_TO empty the same failure sends no mail and exits 1
#   126. a SIGTERM sent only to the PID of qa_arm.sh --sweep during `qa run` stops it at once
#   127. a QA command that ignores SIGTERM is killed after FM_CHILD_GRACE seconds; the wrapper
#        still pages once and dies of SIGTERM
#   128. a second SIGTERM to the whole process group during that grace period does not cancel
#        the KILL watchdog: the run is still killed, one page, the wrapper dies of SIGTERM
#   129. while the KILL watchdog runs, the wrapper itself ignores HUP, INT and TERM, so the
#        watchdog inherits the ignore at its fork and a repeated group signal has no window
#   130. a SIGTERM that the QA command itself sends to the wrapper's PID as it starts is
#        processed once the PID is known: the run is killed after the grace period, one page,
#        the wrapper dies of SIGTERM, no process is left (#824, the launch window)
# Run: bash scripts/benchmarking/feature_matrix/test_feature_matrix_wrappers.sh
set -euo pipefail

HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PASS=0; FAIL=0
ok()    { printf 'ok - %s\n' "$1"; PASS=$((PASS + 1)); }
notok() { printf 'not ok - %s\n' "$1"; FAIL=$((FAIL + 1)); }

T="$(mktemp -d)"; trap 'rm -rf "$T"' EXIT
export HOME="$T/home"; mkdir -p "$HOME"
export ARCHI_DIR="$T/archi" FM_OUT="$T/out"
export FM_DOCKER="$T/bin/docker" FM_ARCHI="$T/bin/archi" FM_PYTHON="${FM_PYTHON:-python3}"
export FM_MAIL="$T/bin/mail"
export FM_POLL_SECONDS=0
unset RAGAS_ENV_FILE HUIT_API_KEY_FILE OPENAI_API_KEY FM_AGENT_SPEC FM_PAGE_MAIL_TO FM_MAIL_TIMEOUT
mkdir -p "$T/bin" "$T/state" "$FM_OUT"
printf 'sha256:abc\n' > "$T/fp"
printf 'sha256:map1\n' > "$T/mapfp"   # the live category-map digest the data-manager reports

# --- stubs -----------------------------------------------------------------------------
cat > "$T/bin/docker" <<EOF
#!/usr/bin/env bash
printf '%s\n' "\$*" >> "$T/docker.calls"
case "\$1" in
  inspect) [ -f "$T/state/\$2" ] && { cat "$T/state/\$2"; exit 0; } || exit 1 ;;
  exec)    sql="\$*"
           case "\$sql" in
             *container_category_map_digest*) cat "$T/mapfp" ;;
             *benchmark_provenance*) [ -f "$T/fp-broken" ] && exit 1; cat "$T/fp" ;;
             *document_chunks*)  [ -f "$T/nocounts" ] || echo 6096 ;;
             *documents*)        [ -f "$T/nocounts" ] || echo 1132 ;;
           esac ;;
  *) exit 0 ;;
esac
EOF
cat > "$T/bin/archi" <<EOF
#!/usr/bin/env bash
printf '%s\n' "\$*" >> "$T/archi.calls"
# like the real CLI, \`qa\` creates its --output-dir
OUTDIR=""
prev=""; for a in "\$@"; do [ "\$prev" = "--output-dir" ] && { mkdir -p "\$a"; OUTDIR="\$a"; }; prev="\$a"; done
# the run manifest records the retrieval identity when the test provides one
[ -n "\$OUTDIR" ] && [ -f "$T/qa-identity" ] && cp "$T/qa-identity" "\$OUTDIR/manifest.json"
# a corpus that drifts WHILE the QA run is in flight
# a slow QA run: the stub becomes one `sleep` process (exec), as `archi qa` is one process,
# so a signal forwarded to its PID must end it (#817)
[ "\$1" = "qa" ] && [ -f "$T/qa-slow" ] && { touch "$T/qa-started"; exec sleep 30; }
# the same slow run, but it ignores SIGTERM (an ignored signal survives exec)
[ "\$1" = "qa" ] && [ -f "$T/qa-slow-noterm" ] && { trap '' TERM; touch "$T/qa-started"; exec sleep 30; }
# the same, but it first sends SIGTERM to the wrapper (its parent) itself, as early in the
# launch as a real signal can arrive (#824); it ignores TERM before that, so the wrapper's
# forwarded TERM cannot end it and its fate is always the grace-period KILL
[ "\$1" = "qa" ] && [ -f "$T/qa-slow-selfterm" ] && { trap '' TERM; kill -TERM \$PPID; touch "$T/qa-started"; exec sleep 30; }
# exit 1 from the QA run itself when qa-fail exists
[ "\$1" = "qa" ] && [ -f "$T/qa-fail" ] && exit 1
[ "\$1" = "qa" ] && [ -f "$T/drift-after-qa" ] && printf 'sha256:moved\n' > "$T/fp"
# touch fp-broken after qa when fp-fail-after-qa exists, so fm_fingerprint fails
[ "\$1" = "qa" ] && [ -f "$T/fp-fail-after-qa" ] && touch "$T/fp-broken"
# exit 1 on qa score when qa-score-fail exists
[ "\$1 \${2:-}" = "qa score" ] && [ -f "$T/qa-score-fail" ] && exit 1
# summary.json is written only by the scoring phase: the single-arm combined call
# (qa --output-dir <dir>, no subcommand) and the sweep score call (qa score
# <dir>) — never qa run or qa prepare.
write_summary() {
  [ -f "$T/qa-no-summary" ] && return 0
  if [ -f "$T/qa-summary" ]; then
    cp "$T/qa-summary" "\$1/summary.json"
  else
    printf '{"attempt_lifecycle_counts": {"scored": 3, "execution_failed": 0, "evaluation_failed": 0}}' > "\$1/summary.json"
  fi
}
if [ "\$1" = "qa" ]; then
  case "\${2:-}" in
    run|prepare) : ;;
    score) write_summary "\$3" ;;
    *) [ -n "\$OUTDIR" ] && write_summary "\$OUTDIR" ;;
  esac
fi
exit 0
EOF
cat > "$T/bin/git" <<EOF
#!/usr/bin/env bash
case "\$1" in
  rev-parse) cat "$T/codesha" ;;
  status)    cat "$T/dirty" 2>/dev/null || true ;;
  *) exit 0 ;;
esac
EOF
cat > "$T/bin/mail" <<EOF
#!/usr/bin/env bash
{ printf 'ARGS: %s\n' "\$*"; cat; } >> "$T/mail.calls"
EOF
cat > "$T/bin/mail-fail" <<EOF
#!/usr/bin/env bash
exit 1
EOF
cat > "$T/bin/mail-hang" <<EOF
#!/usr/bin/env bash
exec sleep 30
EOF
# an ignored signal stays ignored across exec, so this sleep does not die on SIGTERM
cat > "$T/bin/mail-hang-noterm" <<EOF
#!/usr/bin/env bash
trap '' TERM
exec sleep 30
EOF
chmod +x "$T/bin/docker" "$T/bin/archi" "$T/bin/git" "$T/bin/mail" "$T/bin/mail-fail" "$T/bin/mail-hang" "$T/bin/mail-hang-noterm"
export FM_GIT="$T/bin/git"; printf 'c0ffee00\n' > "$T/codesha"; : > "$T/dirty"

# --- fake stack fm-00 --------------------------------------------------------------------
S="$ARCHI_DIR/archi-fm-00"; mkdir -p "$S/configs" "$S/secrets"
: > "$S/compose.yaml"; printf 'pw\n' > "$S/secrets/pg_password.txt"; printf 'k\n' > "$S/secrets/huit_api_key.txt"
cat > "$S/configs/config.yaml" <<'EOF'
name: fm-00
services:
  chat_app:
    agent_class: CMSCompOpsAgent
    default_provider: local
    default_model: llama3.2
    evaluations:
      enabled: false
    providers:
      openai:
        api_key: EMPTY
        base_url: http://archi.rc.fas.harvard.edu:8001/v1
  benchmarking:
    agent_class: FASRCDocsAgent
    provider: openai
    model: palmfuture/Qwen3.6-35B-A3B-GPTQ-Int4
  postgres:
    host: localhost
    port: 5434
data_manager:
  chunking:
    strategy: sentence
  processing:
    html_to_markdown:
      enabled: true
    categorization:
      enabled: true
  stemming:
    enabled: false
  retrievers:
    hierarchical_rerank:
      enabled: true
      candidate_pool_size: 20
      num_documents_to_retrieve: 5
EOF
printf 'running\n' > "$T/state/postgres-fm-00"; printf 'running\n' > "$T/state/data-manager-fm-00"
printf 'exited\n' > "$T/state/benchmarking-fm-00"

# --- arm fixtures ------------------------------------------------------------------------
# Every arm YAML carries the same pinned inputs (bank, anchors, prompt, sources, SUT, judge)
# and differs only in the factor keys, exactly like the real files in archi-config.
mkdir -p "$T/arms" "$T/variants" "$T/cfg/qa" "$FM_OUT/qa"
printf '[{"user_input": "q1", "reference": "a1"}]\n' > "$T/cfg/bank.json"
printf '[{"user_input": "anchor", "reference": "r", "anchor_type": "should_refuse"}]\n' > "$T/cfg/anchors.json"
printf 'https://docs.example/kb/\n' > "$T/cfg/sources.list"
printf -- '---\nname: x\ntools: []\n---\n' > "$T/cfg/spec.md"
printf 'version: 1\n' > "$T/cfg/qa/profile.yaml"
printf '{"format":"qa-dataset-v2","items":[]}\n' > "$FM_OUT/qa/fasrc_ragas_queries.qa-v2.json"
mk_arm() { # path name strategy html categorization stemming rerank k [bank]
  cat > "$1" <<EOF
name: $2
data_manager:
  sources: {links: {input_lists: [$T/cfg/sources.list]}}
  embedding_name: HuggingFaceEmbeddings
  chunking: {strategy: $3}
  processing: {html_to_markdown: {enabled: $4}, categorization: {enabled: $5}}
  stemming: {enabled: $6}
  retrievers: {hierarchical_rerank: {enabled: $7, candidate_pool_size: 20, num_documents_to_retrieve: $8}}
services:
  benchmarking:
    agent_class: FASRCDocsAgent
    provider: openai
    model: palmfuture/Qwen3.6-35B-A3B-GPTQ-Int4
    queries_path: ${9:-$T/cfg/bank.json}
    agent_md_file: $T/cfg/spec.md
    anchors: {enabled: true, path: $T/cfg/anchors.json}
    modes: [RAGAS, SOURCES]
    mode_settings: {ragas_settings: {embedding_model: HuggingFace, evaluator_provider: huit_bedrock, evaluator_model: sonnet-4-5, enabled_metrics: [answer_relevancy, faithfulness], timeout: 300}}
  chat_app:
    providers: {openai: {base_url: http://sut:8001/v1, extra_kwargs: {temperature: 0.3}}}
EOF
}
mk_arm "$T/arms/00-baseline.yaml"           fm-00  sentence  true true false true  5
mk_arm "$T/arms/05a-k3.yaml"                fm-05a sentence  true true false true  3
mk_arm "$T/arms/01-rerank-off.yaml"         fm-01  sentence  true true false false 5
mk_arm "$T/arms/02-chunking-character.yaml" fm-02  character true true false false 5
mk_arm "$T/arms/03-categorization-off.yaml" fm-03  sentence  true false false true 5
printf 'HUIT_API_KEY=x\n' > "$T/judge.env"

artifact() { # $1 = path, $2 = divergence JSON, $3 = fingerprint, $4 = k in the recorded running configuration (default 5), $5 = fingerprint BEFORE the run (default = $3)
  # FP_PREFIX (default sha256:) is the digest version prefix; IDENTITY (default null) is the recorded retrieval_identity
  # TAGS (default: key absent) is the recorded embedding_tags_unchanged_at_endpoints JSON value.
  # Built here, not as ${TAGS:+ \"...\"} inside the heredoc: whether a heredoc strips those
  # backslashes varies by bash version, and bash 4.4 (RHEL 8) keeps them -> invalid JSON.
  local tags_kv=""
  [ -n "${TAGS:-}" ] && tags_kv=" \"embedding_tags_unchanged_at_endpoints\": $TAGS,"
  cat > "$1" <<EOF
{"metadata": {"corpus_snapshot_id": "snap-1", "code_version": {"digest": "sha256:code"}},
 "benchmarking_results": [{
   "configuration_file": "configs/config.yaml",
   "running_configuration": {"data_manager": {"chunking": {"strategy": "sentence"},
     "processing": {"html_to_markdown": {"enabled": true}, "categorization": {"enabled": true}},
     "stemming": {"enabled": false},
     "retrievers": {"hierarchical_rerank": {"enabled": true, "candidate_pool_size": 20, "num_documents_to_retrieve": ${4:-5}}}}},
   "config_version": {"digest": "sha256:cfg", "divergence_from_selected_file": $2},
   "retrieval_identity": ${IDENTITY:-null},$tags_kv
   "corpus_fingerprint": "${FP_PREFIX:-sha256:}$3", "corpus_fingerprint_before": "${FP_PREFIX:-sha256:}${5:-$3}", "corpus_unchanged_at_endpoints": $( [ "${5:-$3}" = "$3" ] && echo true || echo false ), "ingest_wall_seconds": 4321.0,
   "total_results": {"aggregate_context_precision": 0.5, "context_precision_scored": "3 of 3", "aggregate_faithfulness": 0.6},
   "single_question_results": {
     "question_1": {"question": "q1", "status": "ok", "context_precision": 0.4, "faithfulness": 0.6, "time_elapsed": 10},
     "question_2": {"question": "q2", "status": "ok", "context_precision": NaN, "faithfulness": 0.7, "time_elapsed": 12},
     "question_3": {"question": "q3", "status": "degraded", "context_precision": 0.9, "faithfulness": 0.5, "time_elapsed": 90}}}]}
EOF
}

run() { set +e; "$@" >"$T/stdout" 2>"$T/stderr"; RC=$?; set -e; }

# 24: nothing runs before the campaign is locked
run env RAGAS_ENV_FILE="$T/judge.env" bash "$HERE/run_arm.sh" 00 "$T/arms/00-baseline.yaml"
[ "$RC" = 2 ] && grep -q "no campaign lock" "$T/stderr" && ok "run_arm refuses before the campaign is locked" || notok "lock precondition (rc=$RC: $(cat "$T/stderr"))"

# 25: lock_campaign writes the lock once; a second lock needs --relock
run bash "$HERE/lock_campaign.sh" "$T/arms/00-baseline.yaml" --arms-dir "$T/arms" --qa-dataset "$FM_OUT/qa/fasrc_ragas_queries.qa-v2.json" --qa-profile "$T/cfg/qa/profile.yaml"
R1=$RC
run bash "$HERE/lock_campaign.sh" "$T/arms/00-baseline.yaml" --arms-dir "$T/arms" --qa-dataset "$FM_OUT/qa/fasrc_ragas_queries.qa-v2.json" --qa-profile "$T/cfg/qa/profile.yaml"
if [ "$R1" = 0 ] && [ "$RC" = 2 ] && grep -q "already locked" "$T/stderr" && "$FM_PYTHON" -c "import json,sys; l=json.load(open('$FM_OUT/campaign.lock')); sys.exit(0 if set(l['files'])=={'bank','anchors','prompt','sources[0]'} and l['values']['judge.model']=='sonnet-4-5' and l['values']['judge.timeout']==300 and l['code_tree'].startswith('src=c0ffee00') and 'pyproject.toml=c0ffee00' in l['code_tree'] and set(l['arms'])=={'00','01','02','03','05a'} and l['arms']['05a']['factors']['retrievers.hierarchical_rerank.num_documents_to_retrieve']==3 and 'data_manager_rest' in l and l['qa']['dataset_sha256'] else 1)"; then ok "lock_campaign records the pinned inputs and refuses a silent re-lock"; else notok "lock_campaign (rc1=$R1 rc2=$RC: $(cat "$T/stderr"))"; fi
rm -f "$FM_OUT/qa/fasrc_ragas_queries.qa-v2.json"    # checks 12/14 expect it absent until they create it

# 1
run bash "$HERE/run_arm.sh" "0x" "$T/arms/01-rerank-off.yaml"
[ "$RC" = 2 ] && grep -q "bad arm label" "$T/stderr" && ok "bad arm label refused" || notok "bad arm label refused (rc=$RC)"

# 2
: > "$T/archi.calls"
run env RAGAS_ENV_FILE="$T/judge.env" bash "$HERE/run_arm.sh" 00 "$T/arms/00-baseline.yaml"
if [ "$RC" = 0 ] && grep -qx "evaluate --name fm-00 --config $T/arms/00-baseline.yaml --env-file $T/judge.env --hostmode" "$T/archi.calls"; then ok "run_arm calls archi evaluate --hostmode"; else notok "run_arm calls archi evaluate --hostmode (rc=$RC: $(cat "$T/archi.calls" "$T/stderr"))"; fi

# 3
run bash "$HERE/run_arm.sh" 00 "$T/arms/00-baseline.yaml"
[ "$RC" = 2 ] && grep -q "RAGAS_ENV_FILE" "$T/stderr" && ok "run_arm refuses without the judge env file" || notok "run_arm refuses without the judge env file (rc=$RC)"

# 4
run bash "$HERE/run_arm.sh" 00 --rerun
[ "$RC" = 2 ] && grep -q "no corpus pin" "$T/stderr" && ok "rerun refuses without a pin" || notok "rerun refuses without a pin (rc=$RC: $(cat "$T/stderr"))"

# 5  (the ledger already holds the ragas-start rows from checks 2 and 4; a refusal must add nothing)
ledger_rows() { "$FM_PYTHON" -c "import json,sys; print(len(json.load(open(sys.argv[1]))) if __import__('os').path.exists(sys.argv[1]) else 0)" "$FM_OUT/ledger.json"; }
artifact "$FM_OUT/benchmarking-fm-00-20260903_000001.json" '["data_manager.retrievers.hierarchical_rerank.enabled"]' abc
BEFORE="$(ledger_rows)"
run bash "$HERE/archive_run.sh" 00 1 "$T/arms/00-baseline.yaml"
if [ "$RC" = 2 ] && grep -q "divergence_from_selected_file" "$T/stderr" && [ "$(ledger_rows)" = "$BEFORE" ] && [ ! -f "$FM_OUT/corpus-pin-fm-00" ]; then ok "archive refuses a diverged run, writes nothing"; else notok "archive refuses a diverged run (rc=$RC: $(cat "$T/stderr"))"; fi
# 67: the same refusal comes from the ENTRY validator (after the preliminary check passed);
# with paging on it pages once, with the refusal reason in the body, and still writes nothing;
# the terminal output stays the validator's own REFUSED line, with no generic refusal added
: > "$T/mail.calls"
run env FM_PAGE_MAIL_TO=ops@example.org bash "$HERE/archive_run.sh" 00 1 "$T/arms/00-baseline.yaml"
if [ "$RC" = 2 ] && grep -q "divergence_from_selected_file" "$T/stderr" && [ "$(ledger_rows)" = "$BEFORE" ] && [ ! -f "$FM_OUT/corpus-pin-fm-00" ] \
   && ! grep -q "^feature_matrix: refusing to archive" "$T/stderr" \
   && [ "$(grep -c '^ARGS:' "$T/mail.calls")" = 1 ] \
   && grep -q "ARGS: -s feature_matrix: stack fm-00 arm 00: refusing to archive" "$T/mail.calls" \
   && grep -q "divergence_from_selected_file" "$T/mail.calls"; then
  ok "an ENTRY-validator refusal pages once with the refusal reason"; else notok "archive ENTRY page-on-refuse (rc=$RC: $(cat "$T/mail.calls" "$T/stderr"))"; fi
rm -f "$FM_OUT"/benchmarking-fm-00-*.json

# 6
artifact "$FM_OUT/benchmarking-fm-00-20260903_000002.json" '[]' abc
run bash "$HERE/archive_run.sh" 00 1 "$T/arms/00-baseline.yaml"
if [ "$RC" = 0 ] && [ "$(cat "$FM_OUT/corpus-pin-fm-00")" = sha256:abc ] && "$FM_PYTHON" - "$FM_OUT/ledger.json" <<'EOF'
import json, sys
rows = json.load(open(sys.argv[1])); e = rows[-1]
assert e["kind"] == "ragas" and e["run"] == 1 and e["arm"] == "00", e
assert e["corpus_fingerprint"] == "sha256:abc" and e["documents"] == 1132 and e["chunks"] == 6096, e
assert e["scored"]["context_precision"] == "1 of 3", e["scored"]      # q2 NaN, q3 degraded
assert e["scored"]["faithfulness"] == "2 of 3", e["scored"]
assert e["degraded"] == 1 and e["ingest_wall_seconds"] == 4321.0 and e["code_digest"] == "sha256:code", e
EOF
then ok "archive records the run, recomputes scored counts, writes the pin"; else notok "archive records the run (rc=$RC: $(cat "$T/stderr"))"; fi

# 7
: > "$T/docker.calls"
run bash "$HERE/run_arm.sh" 00 --rerun
if [ "$RC" = 0 ] && grep -q "compose -f $S/compose.yaml up --no-deps -d benchmark" "$T/docker.calls" && ! grep -q -E "up.*(postgres|data-manager)" "$T/docker.calls"; then ok "rerun recreates only the benchmark service"; else notok "rerun recreates only the benchmark service (rc=$RC: $(cat "$T/stderr"))"; fi

# 8
printf 'sha256:zzz\n' > "$T/fp"
run bash "$HERE/run_arm.sh" 00 --rerun
[ "$RC" = 2 ] && grep -q "fingerprint sha256:zzz != pin sha256:abc" "$T/stderr" && ok "rerun refuses a drifted corpus" || notok "rerun refuses a drifted corpus (rc=$RC: $(cat "$T/stderr"))"
printf 'sha256:abc\n' > "$T/fp"

# 9
cp "$S/configs/config.yaml" "$T/rendered.before"
run bash "$HERE/reseed_arm.sh" 02 "$T/arms/02-chunking-character.yaml" --stack fm-00
if [ "$RC" = 2 ] && grep -q "ingest-side" "$T/stderr" && cmp -s "$S/configs/config.yaml" "$T/rendered.before"; then ok "reseed refuses an ingest-side arm"; else notok "reseed refuses an ingest-side arm (rc=$RC: $(cat "$T/stderr"))"; fi

# 14 (before the re-seed: the stack is still on the baseline, so arm 01 must be refused)
mkdir -p "$FM_OUT/qa"; printf '{"format":"qa-dataset-v2","items":[]}\n' > "$FM_OUT/qa/fasrc_ragas_queries.qa-v2.json"
: > "$T/archi.calls"
run env FM_AGENT_SPEC="$T/cfg/spec.md" bash "$HERE/qa_arm.sh" 01 "$T/arms/01-rerank-off.yaml" --stack fm-00 --profile "$T/cfg/qa/profile.yaml"
if [ "$RC" = 2 ] && grep -q "factor retrievers.hierarchical_rerank.enabled: arm=False stack=True" "$T/stderr" && [ ! -s "$T/archi.calls" ]; then ok "qa_arm refuses a stack that is not on the requested arm"; else notok "qa_arm refuses a stack not on the arm (rc=$RC: $(cat "$T/stderr"))"; fi
rm -f "$FM_OUT/qa/fasrc_ragas_queries.qa-v2.json"

# 10
: > "$T/docker.calls"
run bash "$HERE/reseed_arm.sh" 01 "$T/arms/01-rerank-off.yaml" --stack fm-00
if [ "$RC" = 0 ] && grep -q "up --force-recreate config-seed" "$T/docker.calls" && [ -f "$S/fm-backup/config.yaml" ] && [ "$(ls "$S/configs" | wc -l)" = 1 ] \
   && "$FM_PYTHON" -c "import yaml,sys; c=yaml.safe_load(open('$S/configs/config.yaml')); hr=c['data_manager']['retrievers']['hierarchical_rerank']; sys.exit(0 if hr['enabled'] is False and hr['num_documents_to_retrieve']==5 and c['data_manager']['chunking']['strategy']=='sentence' else 1)"; then
  ok "reseed writes the retrieval key, backs up outside configs/, recreates config-seed"; else notok "reseed writes the retrieval key (rc=$RC: $(cat "$T/stderr"))"; fi

# 12 (before 11: the dataset does not exist yet)
run bash "$HERE/qa_arm.sh" 01 "$T/arms/01-rerank-off.yaml" --stack fm-00 --profile "$T/cfg/qa/profile.yaml"
[ "$RC" = 2 ] && grep -q "QA dataset not found" "$T/stderr" && ok "qa_arm refuses without the converted dataset" || notok "qa_arm refuses without the converted dataset (rc=$RC: $(cat "$T/stderr"))"

# 11 + 15
mkdir -p "$FM_OUT/qa"; printf '{"format":"qa-dataset-v2","items":[]}\n' > "$FM_OUT/qa/fasrc_ragas_queries.qa-v2.json"
: > "$T/archi.calls"
run env FM_AGENT_SPEC="$T/cfg/spec.md" bash "$HERE/qa_arm.sh" 01 "$T/arms/01-rerank-off.yaml" --stack fm-00 --profile "$T/cfg/qa/profile.yaml"
if [ "$RC" = 0 ] && grep -q -- "qa --dataset $FM_OUT/qa/fasrc_ragas_queries.qa-v2.json --agent-config $FM_OUT/qa/01.agent-config.yaml --agent-spec $T/cfg/spec.md --evaluator-profile $T/cfg/qa/profile.yaml --output-dir $FM_OUT/qa/fm-00-arm01-r1 --attempts 1 --run-workers 1 --score-workers 4" "$T/archi.calls" \
   && "$FM_PYTHON" -c "import yaml,sys; c=yaml.safe_load(open('$FM_OUT/qa/01.agent-config.yaml'))['services']['chat_app']; sys.exit(0 if (c['agent_class'],c['default_provider'],c['default_model'])==('FASRCDocsAgent','openai','palmfuture/Qwen3.6-35B-A3B-GPTQ-Int4') and 'evaluations' not in c and c['providers']['openai']['api_key']=='EMPTY' else 1)" \
   && "$FM_PYTHON" -c "import json,sys; e=json.load(open('$FM_OUT/ledger.json'))[-1]; sys.exit(0 if e['kind']=='qa' and e['arm']=='01' and e['stack']=='fm-00' else 1)"; then
  ok "qa_arm overwrites the SUT fields, drops evaluations, calls archi qa serially"; else notok "qa_arm agent config + call (rc=$RC: $(cat "$T/archi.calls" "$T/stderr"))"; fi
EXPECT_SHA="$(sha256sum "$S/configs/config.yaml" | cut -d' ' -f1)"
if "$FM_PYTHON" -c "import json,sys; e=json.load(open('$FM_OUT/ledger.json'))[-1]; sys.exit(0 if e.get('rendered_config_sha256')=='$EXPECT_SHA' and e.get('corpus_fingerprint')=='sha256:abc' and e.get('arm_config')=='$T/arms/01-rerank-off.yaml' else 1)"; then ok "qa_arm records the rendered config sha256, the arm config, and the corpus fingerprint"; else notok "qa_arm ledger identity fields"; fi

# 47: qa_arm reads the category map around the QA run and writes the readings compare_runs joins on
if "$FM_PYTHON" -c "import json,sys; r=json.load(open('$FM_OUT/qa/fm-00-arm01-r1/category_map_readings.json')); e=json.load(open('$FM_OUT/ledger.json'))[-1]; sys.exit(0 if r=={'start':'sha256:map1','end':'sha256:map1'} and e.get('category_map_sha256_start')=='sha256:map1' and e.get('category_map_sha256_end')=='sha256:map1' else 1)" 2>/dev/null; then ok "qa_arm writes category_map_readings.json and records both map digests"; else notok "qa_arm map readings"; fi

# 13: a drifted fingerprint is refused; --new-corpus is refused after a re-run, honoured only after a fresh deploy of arm 00
rm -f "$FM_OUT"/benchmarking-fm-00-*.json
artifact "$FM_OUT/benchmarking-fm-00-20260903_000003.json" '[]' def
run bash "$HERE/archive_run.sh" 00 2 "$T/arms/00-baseline.yaml"
R1=$RC
run bash "$HERE/archive_run.sh" 00 2 "$T/arms/00-baseline.yaml" --new-corpus
R2=$RC; grep -q "needs a fresh deploy" "$T/stderr" && R2M=1 || R2M=0
run env RAGAS_ENV_FILE="$T/judge.env" bash "$HERE/run_arm.sh" 00 "$T/arms/00-baseline.yaml"   # a fresh deploy start for fm-00
touch "$FM_OUT/benchmarking-fm-00-20260903_000003.json"                                          # the artifact that deploy wrote
run bash "$HERE/archive_run.sh" 00 2 "$T/arms/00-baseline.yaml" --new-corpus
if [ "$R1" = 2 ] && [ "$R2" = 2 ] && [ "$R2M" = 1 ] && [ "$RC" = 0 ] && [ "$(cat "$FM_OUT/corpus-pin-fm-00")" = sha256:def ] \
   && "$FM_PYTHON" -c "import json,sys; e=json.load(open('$FM_OUT/ledger.json'))[-1]; sys.exit(0 if e['repinned_from']=='sha256:abc' and e['corpus_fingerprint']=='sha256:def' else 1)"; then
  ok "archive refuses a drifted fingerprint; --new-corpus re-pins only after a fresh arm-00 deploy and records the old pin"; else notok "archive fingerprint gate (rc1=$R1 rc2=$R2 m=$R2M rc3=$RC: $(cat "$T/stderr"))"; fi

# 16: the same artifact again → refused, ledger unchanged
BEFORE="$(ledger_rows)"
run bash "$HERE/archive_run.sh" 00 3 "$T/arms/00-baseline.yaml"
if [ "$RC" = 2 ] && grep -q "already archived as arm 00 run 2" "$T/stderr" && [ "$(ledger_rows)" = "$BEFORE" ]; then ok "archive refuses an artifact already in the ledger"; else notok "archive duplicate guard (rc=$RC: $(cat "$T/stderr"))"; fi

# 17: a re-run that produced nothing leaves run 2's file as the newest; the file predates
# the new ragas-start, so archiving "run 3" must refuse
rm -f "$FM_OUT"/benchmarking-fm-00-*.json
artifact "$FM_OUT/benchmarking-fm-00-20260903_000004.json" '[]' def
touch -d '2020-01-01T00:00:00Z' "$FM_OUT/benchmarking-fm-00-20260903_000004.json"
run bash "$HERE/run_arm.sh" 00 --rerun          # appends a fresh ragas-start for fm-00
run bash "$HERE/archive_run.sh" 00 3 "$T/arms/00-baseline.yaml"
if [ "$RC" = 2 ] && grep -q "before the latest ragas-start" "$T/stderr"; then ok "archive refuses an artifact older than the latest ragas-start"; else notok "archive stale-artifact guard (rc=$RC: $(cat "$T/stderr"))"; fi

# 18: the operator's label must match the YAML's own name
run env RAGAS_ENV_FILE="$T/judge.env" bash "$HERE/run_arm.sh" 01 "$T/arms/05a-k3.yaml"
[ "$RC" = 2 ] && grep -q "arm label 01 does not match" "$T/stderr" && ok "run_arm refuses a label that does not match the YAML's name" || notok "label/YAML mismatch guard (rc=$RC: $(cat "$T/stderr"))"

# 19: the artifact proves which arm ran — a baseline artifact archived as arm 05a is refused
rm -f "$FM_OUT"/benchmarking-fm-00-*.json
artifact "$FM_OUT/benchmarking-fm-00-20260903_000005.json" '[]' def 5
run bash "$HERE/archive_run.sh" 05a 1 "$T/arms/05a-k3.yaml" --stack fm-00
[ "$RC" = 2 ] && grep -q "artifact ran factor retrievers.hierarchical_rerank.num_documents_to_retrieve=5, arm 05a wants 3" "$T/stderr" && ok "archive refuses an artifact whose running configuration is not the arm's" || notok "archive running-configuration guard (rc=$RC: $(cat "$T/stderr"))"

# 20: the same artifact recorded with k=3 archives as 05a and carries the arm config + fingerprint source
rm -f "$FM_OUT"/benchmarking-fm-00-*.json
artifact "$FM_OUT/benchmarking-fm-00-20260903_000006.json" '[]' def 3
run bash "$HERE/archive_run.sh" 05a 1 "$T/arms/05a-k3.yaml" --stack fm-00
if [ "$RC" = 0 ] && "$FM_PYTHON" -c "import json,sys; e=json.load(open('$FM_OUT/ledger.json'))[-1]; sys.exit(0 if e['arm']=='05a' and e['arm_config']=='$T/arms/05a-k3.yaml' and e['configuration_file']=='configs/config.yaml' and e['fingerprint_source']=='artifact' else 1)"; then ok "archive records the arm config, the selected file, and the fingerprint source"; else notok "archive identity fields (rc=$RC: $(cat "$T/stderr"))"; fi

# 21: qa_arm refuses a corpus that drifted from the pin (pin is now def, live is abc)
printf 'sha256:abc\n' > "$T/fp"
run env FM_AGENT_SPEC="$T/cfg/spec.md" bash "$HERE/qa_arm.sh" 01 "$T/arms/01-rerank-off.yaml" --stack fm-00 --profile "$T/cfg/qa/profile.yaml" --run 2
[ "$RC" = 2 ] && grep -q "fingerprint sha256:abc != pin sha256:def" "$T/stderr" && [ ! -e "$FM_OUT/qa/fm-00-arm01-r2" ] && ok "qa_arm refuses a corpus that drifted from the pin" || notok "qa_arm pin guard (rc=$RC: $(cat "$T/stderr"))"

# 22: a sparse arm YAML (no stemming key) is refused everywhere the YAML is accepted
cat > "$T/variants/sparse.yaml" <<'EOF'
name: fm-00
data_manager:
  chunking: {strategy: sentence}
  processing: {html_to_markdown: {enabled: true}, categorization: {enabled: true}}
  retrievers: {hierarchical_rerank: {enabled: true, candidate_pool_size: 20, num_documents_to_retrieve: 5}}
EOF
run env RAGAS_ENV_FILE="$T/judge.env" bash "$HERE/run_arm.sh" 00 "$T/variants/sparse.yaml"
[ "$RC" = 2 ] && grep -q "lacks factor key(s): stemming.enabled" "$T/stderr" && ok "a sparse arm YAML is refused (fail closed)" || notok "sparse YAML guard (rc=$RC: $(cat "$T/stderr"))"

# 23: an artifact without running_configuration (pre-#269) cannot prove an arm and is refused
rm -f "$FM_OUT"/benchmarking-fm-00-*.json
cat > "$FM_OUT/benchmarking-fm-00-20260903_000007.json" <<'EOF'
{"metadata": {"corpus_snapshot_id": "snap-1", "code_version": {"digest": "sha256:code"}},
 "benchmarking_results": [{"configuration_file": "configs/config.yaml", "configuration": {"data_manager": {"chunking": {"strategy": "sentence"}}},
   "config_version": {"digest": "sha256:cfg", "divergence_from_selected_file": null}, "corpus_fingerprint": "sha256:def", "corpus_fingerprint_before": "sha256:def", "corpus_unchanged_at_endpoints": true,
   "total_results": {}, "single_question_results": {"question_1": {"question": "q1", "status": "ok", "faithfulness": 0.5, "time_elapsed": 1}}}]}
EOF
run bash "$HERE/archive_run.sh" 00 4 "$T/arms/00-baseline.yaml"
[ "$RC" = 2 ] && grep -q "no running_configuration" "$T/stderr" && ok "archive refuses an artifact without running_configuration" || notok "archive legacy-artifact guard (rc=$RC: $(cat "$T/stderr"))"

# 26: a same-label YAML that names a different bank is refused by the lock
printf '[{"user_input": "q1 changed", "reference": "a1"}]\n' > "$T/cfg/bank2.json"
mk_arm "$T/variants/00-altbank.yaml" fm-00 sentence true true false true 5 "$T/cfg/bank2.json"
run env RAGAS_ENV_FILE="$T/judge.env" bash "$HERE/run_arm.sh" 00 "$T/variants/00-altbank.yaml"
[ "$RC" = 2 ] && grep -q "fixed factor bank: locked sha256" "$T/stderr" && ok "a same-label YAML with a different bank is refused by the lock" || notok "lock bank guard (rc=$RC: $(cat "$T/stderr"))"

# 27: qa_arm refuses a dataset whose content differs from the lock, even though the file exists
printf 'sha256:abc\n' > "$T/fp"; printf 'sha256:abc\n' > "$FM_OUT/corpus-pin-fm-00"
printf '{"format":"qa-dataset-v2","items":[{"id":"x"}]}\n' > "$T/cfg/other-dataset.json"
run env FM_AGENT_SPEC="$T/cfg/spec.md" bash "$HERE/qa_arm.sh" 01 "$T/arms/01-rerank-off.yaml" --stack fm-00 --profile "$T/cfg/qa/profile.yaml" --dataset "$T/cfg/other-dataset.json" --run 3
[ "$RC" = 2 ] && grep -q "does not match the campaign lock" "$T/stderr" && [ ! -e "$FM_OUT/qa/fm-00-arm01-r3" ] && ok "qa_arm refuses a dataset that differs from the lock" || notok "lock dataset guard (rc=$RC: $(cat "$T/stderr"))"

# 28: --new-corpus is never valid for a non-baseline arm
rm -f "$FM_OUT"/benchmarking-fm-00-*.json
artifact "$FM_OUT/benchmarking-fm-00-20260903_000008.json" '[]' ghi 3
run bash "$HERE/archive_run.sh" 05a 2 "$T/arms/05a-k3.yaml" --stack fm-00 --new-corpus
[ "$RC" = 2 ] && grep -q "only valid for arm 00" "$T/stderr" && ok "--new-corpus is refused for a non-baseline arm" || notok "new-corpus arm guard (rc=$RC: $(cat "$T/stderr"))"

# 29: a run whose corpus changed between its endpoints is void, pin or no pin
rm -f "$FM_OUT"/benchmarking-fm-00-*.json
artifact "$FM_OUT/benchmarking-fm-00-20260903_000009.json" '[]' def 5 abc
run bash "$HERE/archive_run.sh" 00 5 "$T/arms/00-baseline.yaml"
[ "$RC" = 2 ] && grep -q "corpus changed during the run" "$T/stderr" && ok "archive refuses an artifact whose corpus changed between its endpoints" || notok "endpoint fingerprint gate (rc=$RC: $(cat "$T/stderr"))"

# 30: the agent class is a locked fixed factor
sed 's/agent_class: FASRCDocsAgent/agent_class: CMSCompOpsAgent/' "$T/arms/00-baseline.yaml" > "$T/variants/00-otheragent.yaml"
run env RAGAS_ENV_FILE="$T/judge.env" bash "$HERE/run_arm.sh" 00 "$T/variants/00-otheragent.yaml"
[ "$RC" = 2 ] && grep -q "fixed factor sut.agent_class: locked 'FASRCDocsAgent'" "$T/stderr" && ok "a different agent class is refused by the lock" || notok "agent class lock (rc=$RC: $(cat "$T/stderr"))"

# 31/32: the locked code revision is enforced for fresh deploys and QA runs
printf 'deadbeef\n' > "$T/codesha"
run env RAGAS_ENV_FILE="$T/judge.env" bash "$HERE/run_arm.sh" 00 "$T/arms/00-baseline.yaml"
R1=$RC; grep -q "are not the locked campaign code" "$T/stderr" && M1=1 || M1=0
printf 'c0ffee00\n' > "$T/codesha"; printf ' M src/x.py\n' > "$T/dirty"
: > "$T/archi.calls"
run env FM_AGENT_SPEC="$T/cfg/spec.md" bash "$HERE/qa_arm.sh" 01 "$T/arms/01-rerank-off.yaml" --stack fm-00 --profile "$T/cfg/qa/profile.yaml" --run 4
R2=$RC; grep -q "uncommitted source changes" "$T/stderr" && M2=1 || M2=0
: > "$T/dirty"
if [ "$R1" = 2 ] && [ "$M1" = 1 ] && [ "$R2" = 2 ] && [ "$M2" = 1 ] && [ ! -s "$T/archi.calls" ]; then ok "a checkout that moved or is dirty is refused by the code lock"; else notok "code lock (rc1=$R1 m1=$M1 rc2=$R2 m2=$M2: $(cat "$T/stderr"))"; fi

# 33: restoring the baseline with --no-run re-seeds without launching a benchmark
: > "$T/docker.calls"
run bash "$HERE/reseed_arm.sh" 00 "$T/arms/00-baseline.yaml" --stack fm-00 --no-run
if [ "$RC" = 0 ] && grep -q "up --force-recreate config-seed" "$T/docker.calls" && ! grep -q "up --no-deps -d benchmark" "$T/docker.calls" \
   && "$FM_PYTHON" -c "import json,sys; e=json.load(open('$FM_OUT/ledger.json'))[-1]; sys.exit(0 if e['kind']=='reseed' and e['arm']=='00' else 1)"; then ok "reseed --no-run restores the config without starting a run"; else notok "reseed --no-run (rc=$RC: $(cat "$T/docker.calls" "$T/stderr"))"; fi

# 34: the same (arm, stack, run) identity cannot be archived twice
rm -f "$FM_OUT"/benchmarking-fm-00-*.json
artifact "$FM_OUT/benchmarking-fm-00-20260903_000010.json" '[]' def 3
run bash "$HERE/archive_run.sh" 05a 1 "$T/arms/05a-k3.yaml" --stack fm-00
[ "$RC" = 2 ] && grep -q "arm 05a run 1 on fm-00 is already archived" "$T/stderr" && ok "archive refuses a duplicate (arm, stack, run) identity" || notok "duplicate identity gate (rc=$RC: $(cat "$T/stderr"))"

# 35: a non-numeric QA run number is refused before anything runs
: > "$T/archi.calls"
run env FM_AGENT_SPEC="$T/cfg/spec.md" bash "$HERE/qa_arm.sh" 01 "$T/arms/01-rerank-off.yaml" --stack fm-00 --profile "$T/cfg/qa/profile.yaml" --run two
[ "$RC" = 2 ] && grep -q "run number must be a positive integer" "$T/stderr" && [ ! -s "$T/archi.calls" ] && ok "qa_arm refuses a non-numeric run number up front" || notok "run number validation (rc=$RC: $(cat "$T/stderr"))"

# 36: a stack with no pin accepts only run 1 first
artifact "$FM_OUT/benchmarking-fm-03-20260903_000011.json" '[]' ggg 5
mkdir -p "$ARCHI_DIR/archi-fm-03"; sha256sum "$FM_OUT/campaign.lock" | cut -d' ' -f1 > "$ARCHI_DIR/archi-fm-03/fm-lock.sha256"   # deployed under the active lock
run bash "$HERE/archive_run.sh" 03 2 "$T/arms/03-categorization-off.yaml"
[ "$RC" = 2 ] && grep -q "archive run 1 first" "$T/stderr" && [ ! -f "$FM_OUT/corpus-pin-fm-03" ] && ok "archive refuses run 2 before run 1 has pinned the stack" || notok "pin-by-run-1 gate (rc=$RC: $(cat "$T/stderr"))"

# 37: a same-label YAML with a different judge timeout is refused by the lock
sed 's/timeout: 300/timeout: 180/' "$T/arms/00-baseline.yaml" > "$T/variants/00-timeout.yaml"
run env RAGAS_ENV_FILE="$T/judge.env" bash "$HERE/run_arm.sh" 00 "$T/variants/00-timeout.yaml"
[ "$RC" = 2 ] && grep -q "fixed factor judge.timeout: locked 300, arm has 180" "$T/stderr" && ok "a different judge timeout is refused by the lock" || notok "judge timeout lock (rc=$RC: $(cat "$T/stderr"))"

# 75-77: fm_fixed_factors_json mirrors _positive_number / _positive_int (#521)
fixed_factor() { # $1 = arm YAML, $2 = values key → prints the locked value as JSON, or fails
  "$(command -v bash)" -c 'source "$1"; fm_fixed_factors_json "$2"' _ "$HERE/lib.sh" "$1" 2>"$T/stderr" \
    | "$FM_PYTHON" -c "import json,sys; print(json.dumps(json.load(sys.stdin)['values']['$2']))"
}
HUGE="1$(printf '0%.0s' $(seq 309))"
sed "s/timeout: 300/timeout: $HUGE/" "$T/arms/00-baseline.yaml" > "$T/variants/00-timeout-huge.yaml"
V="$(fixed_factor "$T/variants/00-timeout-huge.yaml" judge.timeout || true)"
[ "$V" = 180 ] && ok "an oversized judge timeout locks as the 180 default" || notok "oversized judge timeout (got '$V': $(cat "$T/stderr"))"
sed 's/timeout: 300/timeout: 600.0/' "$T/arms/00-baseline.yaml" > "$T/variants/00-timeout-float.yaml"
V="$(fixed_factor "$T/variants/00-timeout-float.yaml" judge.timeout || true)"
[ "$V" = 600 ] && ok "an integral float judge timeout locks as the int" || notok "integral float judge timeout (got '$V': $(cat "$T/stderr"))"
sed "s/timeout: 300/timeout: 300, max_workers: $HUGE/" "$T/arms/00-baseline.yaml" > "$T/variants/00-workers-huge.yaml"
V="$(fixed_factor "$T/variants/00-workers-huge.yaml" judge.max_workers || true)"
[ "$V" = "$HUGE" ] && ok "an oversized max_workers is kept" || notok "oversized max_workers (got '$V': $(cat "$T/stderr"))"

# 38: qa_arm picks the next unused run number when --run is omitted (the stack is back on arm 00 since check 33)
run env FM_AGENT_SPEC="$T/cfg/spec.md" bash "$HERE/qa_arm.sh" 00 "$T/arms/00-baseline.yaml" --profile "$T/cfg/qa/profile.yaml"
R1=$RC; : > "$T/archi.calls"
run env FM_AGENT_SPEC="$T/cfg/spec.md" bash "$HERE/qa_arm.sh" 00 "$T/arms/00-baseline.yaml" --profile "$T/cfg/qa/profile.yaml"
if [ "$R1" = 0 ] && [ "$RC" = 0 ] && grep -q -- "--output-dir $FM_OUT/qa/fm-00-arm00-r2 " "$T/archi.calls"; then ok "qa_arm defaults to the next unused run number"; else notok "qa run auto-number (rc1=$R1 rc=$RC: $(cat "$T/archi.calls" "$T/stderr"))"; fi

# 39: an artifact whose run started under an earlier lock is refused after a --relock
run env RAGAS_ENV_FILE="$T/judge.env" bash "$HERE/run_arm.sh" 00 "$T/arms/00-baseline.yaml"      # start under the current lock
printf '{"format":"qa-dataset-v2","items":[]}\n' > "$FM_OUT/qa/fasrc_ragas_queries.qa-v2.json"
sed -i 's/timeout: 300/timeout: 240/' "$T/arms/00-baseline.yaml"                                  # the campaign inputs change ...
run bash "$HERE/lock_campaign.sh" "$T/arms/00-baseline.yaml" --arms-dir "$T/arms" --qa-dataset "$FM_OUT/qa/fasrc_ragas_queries.qa-v2.json" --qa-profile "$T/cfg/qa/profile.yaml" --relock
R1=$RC
rm -f "$FM_OUT"/benchmarking-fm-00-*.json
artifact "$FM_OUT/benchmarking-fm-00-20260903_000012.json" '[]' def 5                            # ... and the old run's artifact lands
run bash "$HERE/archive_run.sh" 00 6 "$T/arms/00-baseline.yaml"
R2=$RC; grep -q "was deployed under lock" "$T/stderr" && M2=1 || M2=0
run bash "$HERE/run_arm.sh" 00 --rerun
if [ "$R1" = 0 ] && [ "$R2" = 2 ] && [ "$M2" = 1 ] && [ "$RC" = 2 ] && grep -q "was deployed under lock" "$T/stderr"; then ok "after a --relock, archive and re-run refuse a stack deployed under the previous lock"; else notok "stack lock stamp gate (rc1=$R1 rc2=$R2 m2=$M2 rc3=$RC: $(cat "$T/stderr"))"; fi
# restore the canonical baseline and lock so the remaining checks run under one consistent lock
sed -i 's/timeout: 240/timeout: 300/' "$T/arms/00-baseline.yaml"
run bash "$HERE/lock_campaign.sh" "$T/arms/00-baseline.yaml" --arms-dir "$T/arms" --qa-dataset "$FM_OUT/qa/fasrc_ragas_queries.qa-v2.json" --qa-profile "$T/cfg/qa/profile.yaml" --relock
[ "$RC" = 0 ] || notok "could not restore the canonical lock after check 39 ($(cat "$T/stderr"))"

# 40: an artifact with no ragas-start row for its stack cannot be archived (nothing ties it to a lock or a time)
mkdir -p "$ARCHI_DIR/archi-fm-01"; sha256sum "$FM_OUT/campaign.lock" | cut -d' ' -f1 > "$ARCHI_DIR/archi-fm-01/fm-lock.sha256"
artifact "$FM_OUT/benchmarking-fm-01-20260903_000013.json" '[]' hhh 5
sed -i 's/"enabled": true, "candidate_pool_size"/"enabled": false, "candidate_pool_size"/' "$FM_OUT/benchmarking-fm-01-20260903_000013.json"
run bash "$HERE/archive_run.sh" 01 1 "$T/arms/01-rerank-off.yaml"
[ "$RC" = 2 ] && grep -q "no ragas-start row for fm-01" "$T/stderr" && ok "archive refuses an artifact with no start row for its stack" || notok "start-row gate (rc=$RC: $(cat "$T/stderr"))"

# 41: unreadable live counts refuse the archive (the stack is deleted right after, so now or never)
# (the relock in 39 left fm-00 stamped with the OLD lock; re-stamp it to the active lock for the remaining checks)
sha256sum "$FM_OUT/campaign.lock" | cut -d' ' -f1 > "$S/fm-lock.sha256"; printf 'sha256:def\n' > "$T/fp"
run env RAGAS_ENV_FILE="$T/judge.env" bash "$HERE/run_arm.sh" 00 "$T/arms/00-baseline.yaml"
rm -f "$FM_OUT"/benchmarking-fm-00-*.json; artifact "$FM_OUT/benchmarking-fm-00-20260903_000014.json" '[]' def 5
touch "$T/nocounts"
run bash "$HERE/archive_run.sh" 00 7 "$T/arms/00-baseline.yaml"
R1=$RC; grep -q "could not read the live document/chunk counts" "$T/stderr" && M1=1 || M1=0
# 68: the same count refusal follows the finished run, so with paging on it pages once
: > "$T/mail.calls"
run env FM_PAGE_MAIL_TO=ops@example.org bash "$HERE/archive_run.sh" 00 7 "$T/arms/00-baseline.yaml"
if [ "$RC" = 2 ] && [ "$(grep -c '^ARGS:' "$T/mail.calls")" = 1 ] \
   && grep -q "ARGS: -s feature_matrix: stack fm-00 arm 00: could not read the live document/chunk counts" "$T/mail.calls"; then
  ok "an unreadable live count pages once"; else notok "archive count page (rc=$RC: $(cat "$T/mail.calls" "$T/stderr"))"; fi
rm -f "$T/nocounts"
[ "$R1" = 2 ] && [ "$M1" = 1 ] && ok "archive refuses when the live counts cannot be read" || notok "count gate (rc=$R1 m=$M1: $(cat "$T/stderr"))"

# 42: a corpus that drifts DURING the QA run voids it: no ledger row, output kept
printf 'sha256:def\n' > "$T/fp"; printf 'sha256:def\n' > "$FM_OUT/corpus-pin-fm-00"; touch "$T/drift-after-qa"
BEFORE="$(ledger_rows)"
run env FM_AGENT_SPEC="$T/cfg/spec.md" bash "$HERE/qa_arm.sh" 00 "$T/arms/00-baseline.yaml" --profile "$T/cfg/qa/profile.yaml"
rm -f "$T/drift-after-qa"; printf 'sha256:def\n' > "$T/fp"
[ "$RC" = 2 ] && grep -q "corpus changed during the QA run" "$T/stderr" && [ "$(ledger_rows)" = "$BEFORE" ] && ok "qa_arm refuses when the corpus changed during the run" || notok "qa post-run corpus check (rc=$RC: $(cat "$T/stderr"))"

# 43: an arm YAML that is not the locked file for its label is refused (05a with k=4 is not the pre-registered k=3)
mk_arm "$T/variants/05a-k4.yaml" fm-05a sentence true true false true 4
run env RAGAS_ENV_FILE="$T/judge.env" bash "$HERE/run_arm.sh" 05a "$T/variants/05a-k4.yaml"
[ "$RC" = 2 ] && grep -q "is not the locked arm 05a config" "$T/stderr" && ok "a same-label YAML with a different treatment value is refused by the arm manifest" || notok "arm manifest gate (rc=$RC: $(cat "$T/stderr"))"

# 44: a non-factor data_manager setting (a chunk size) is a fixed factor too
mk_arm "$T/variants/00-chunksize.yaml" fm-00 sentence true true false true 5
sed -i 's/  chunking: {strategy: sentence}/  chunking: {strategy: sentence, parent_chunk_size: 1024}/' "$T/variants/00-chunksize.yaml"
run env RAGAS_ENV_FILE="$T/judge.env" bash "$HERE/run_arm.sh" 00 "$T/variants/00-chunksize.yaml"
[ "$RC" = 2 ] && grep -q "data_manager.chunking.parent_chunk_size: locked None, arm has 1024 (not an arm factor)" "$T/stderr" && ok "a non-factor data_manager change is refused by the lock" || notok "data_manager rest gate (rc=$RC: $(cat "$T/stderr"))"

# 45: the printed archive hint names the NEXT run number for a reused (arm, stack)
run env RAGAS_ENV_FILE="$T/judge.env" bash "$HERE/run_arm.sh" 00 "$T/arms/00-baseline.yaml"
NEXT="$("$FM_PYTHON" -c "import json; r=[int(e['run']) for e in json.load(open('$FM_OUT/ledger.json')) if e.get('kind')=='ragas' and e.get('arm')=='00' and e.get('stack')=='fm-00']; print(max(r)+1)")"
[ "$RC" = 0 ] && grep -q "archive_run.sh 00 $NEXT " "$T/stdout" && [ "$NEXT" -gt 1 ] && ok "run_arm prints the next unused run number in its archive hint" || notok "archive hint run number (rc=$RC next=$NEXT: $(cat "$T/stdout"))"

# 46: two ragas-start rows for one stack can share a UTC second — fm_now has second
# resolution. The run that started is the LAST of them, the way the --new-corpus check
# already reads it (starts[-1]). Picking by timestamp alone returns the first row seen,
# so a stale row from before a --relock would decide the lock check and refuse a run that
# started under the active lock. This is how check 41 failed in CI on 2026-09-04 while
# passing on a host whose checks 39 and 41 straddled a second boundary.
run env RAGAS_ENV_FILE="$T/judge.env" bash "$HERE/run_arm.sh" 00 "$T/arms/00-baseline.yaml"
"$FM_PYTHON" - "$FM_OUT/ledger.json" <<'PY'
import json, sys
path = sys.argv[1]
rows = json.load(open(path))
i = max(n for n, r in enumerate(rows) if r.get("kind") == "ragas-start" and r.get("stack") == "fm-00")
stale = dict(rows[i]); stale["lock_sha256"] = "0" * 64   # a lock from before a --relock
rows.insert(i, stale)                                    # same second, earlier position
json.dump(rows, open(path, "w"))
PY
rm -f "$FM_OUT"/benchmarking-fm-00-*.json
artifact "$FM_OUT/benchmarking-fm-00-20260903_000015.json" '[]' def 5
run bash "$HERE/archive_run.sh" 00 9 "$T/arms/00-baseline.yaml"
if [ "$RC" = 0 ] && ! grep -q "started under lock" "$T/stderr"; then ok "a stale ragas-start row sharing the newest second does not decide the lock check"; else notok "same-second start row (rc=$RC: $(cat "$T/stderr"))"; fi

# --- sweep mode (checks 48-53) -------------------------------------------------------------
# One stack, three arms generated from one manifest; every path absolute so the wrappers'
# working directory does not matter.
SW="$T/sweep"; mkdir -p "$SW/prompts" "$SW/qa"
KB=https://docs.rc.fas.harvard.edu/kb
printf '[{"user_input": "How do I submit a job?", "sources": ["%s/jobs"]}]\n' "$KB" > "$SW/bank.json"
printf '[]\n' > "$SW/anchors.json"
printf 'control\n' > "$SW/prompts/fasrc-docs.md"
printf 'control\n## Category routing\n\n- A\n' > "$SW/prompts/fasrc-docs-r0a-category.md"
printf 'control\n## Worked examples\n\nQuestion: How do I request FASSE access?\n\nAnswer: [x](%s/fasse)\n' "$KB" > "$SW/prompts/fasrc-docs-r0b-icl.md"
cat > "$SW/base.yaml" <<EOF
name: r0
services:
  benchmarking: {queries_path: $SW/bank.json, anchors: {path: $SW/anchors.json}, agent_md_file: $SW/prompts/fasrc-docs.md,
                 agent_class: FASRCDocsAgent, provider: openai, model: m}
EOF
cat > "$SW/manifest.yaml" <<EOF
base_config: $SW/base.yaml
out_dir: $SW/configs
prompts: [$SW/prompts/fasrc-docs.md, $SW/prompts/fasrc-docs-r0a-category.md, $SW/prompts/fasrc-docs-r0b-icl.md]
EOF
(cd "$HERE/../../.." && "$FM_PYTHON" scripts/benchmarking/generate_prompt_sweep.py --manifest "$SW/manifest.yaml" >/dev/null)
printf '{"format":"qa-dataset-v2","items":[]}\n' > "$SW/qa/dataset.json"; printf 'judge: x\n' > "$SW/qa/profile.yaml"
R0="$ARCHI_DIR/archi-r0"; mkdir -p "$R0/configs" "$R0/secrets"; : > "$R0/compose.yaml"
cp "$S/configs/config.yaml" "$R0/configs/config.yaml"; printf 'pw\n' > "$R0/secrets/pg_password.txt"
printf 'running\n' > "$T/state/postgres-r0"; printf 'running\n' > "$T/state/data-manager-r0"; printf 'exited\n' > "$T/state/benchmarking-r0"

# 48: qa_prepare prepares the gold atoms once, before the lock
: > "$T/archi.calls"
run bash "$HERE/qa_prepare.sh" --sweep r0 --qa-dataset "$SW/qa/dataset.json" --qa-profile "$SW/qa/profile.yaml"
if [ "$RC" = 0 ] && grep -qx "qa prepare $SW/qa/dataset.json --evaluator-profile $SW/qa/profile.yaml --output-dir $FM_OUT/qa/r0-prepared" "$T/archi.calls"; then ok "qa_prepare --sweep prepares the gold atoms into the stack's prepared workspace"; else notok "qa_prepare (rc=$RC: $(cat "$T/archi.calls" "$T/stderr"))"; fi
printf '{"item_id": "x"}\n' > "$FM_OUT/qa/r0-prepared/preparation.jsonl"

# 49: lock_campaign --sweep writes the sweep lock once; prepare is refused after it
run bash "$HERE/lock_campaign.sh" --sweep "$SW/configs" --manifest "$SW/manifest.yaml" --stack r0 --qa-dataset "$SW/qa/dataset.json" --qa-profile "$SW/qa/profile.yaml"
R1=$RC
run bash "$HERE/lock_campaign.sh" --sweep "$SW/configs" --manifest "$SW/manifest.yaml" --stack r0 --qa-dataset "$SW/qa/dataset.json" --qa-profile "$SW/qa/profile.yaml"
R2=$RC; grep -q "already locked" "$T/stderr" && R2M=1 || R2M=0
run bash "$HERE/qa_prepare.sh" --sweep r0 --qa-dataset "$SW/qa/dataset.json" --qa-profile "$SW/qa/profile.yaml"
if [ "$R1" = 0 ] && [ "$R2" = 2 ] && [ "$R2M" = 1 ] && [ "$RC" = 2 ] && grep -q "already locked" "$T/stderr" \
   && "$FM_PYTHON" -c "import json,sys; l=json.load(open('$FM_OUT/sweep-r0.lock')); sys.exit(0 if len(l['arms'])==3 and l['arms']['fasrc-docs-r0b-icl']['disjointness']['passed'] and l['qa']['preparation_sha256'] else 1)"; then
  ok "lock_campaign --sweep pins every arm once and blocks a later prepare"; else notok "sweep lock (rc1=$R1 rc2=$R2 rc=$RC: $(cat "$T/stderr"))"; fi

# 50: run_arm --sweep deploys every arm in one --config-dir run and stamps the stack
: > "$T/archi.calls"
run env RAGAS_ENV_FILE="$T/judge.env" bash "$HERE/run_arm.sh" --sweep "$SW/configs" --stack r0
if [ "$RC" = 0 ] && grep -qx "evaluate --config-dir $SW/configs --name r0 --env-file $T/judge.env --hostmode" "$T/archi.calls" \
   && [ "$(cat "$R0/fm-lock.sha256")" = "$(sha256sum "$FM_OUT/sweep-r0.lock" | cut -d' ' -f1)" ] \
   && "$FM_PYTHON" -c "import json,sys; e=json.load(open('$FM_OUT/ledger.json'))[-1]; sys.exit(0 if e['kind']=='ragas-start' and e['stack']=='r0' and e.get('sweep') is True else 1)"; then
  ok "run_arm --sweep deploys the sweep in one run and stamps the stack with the sweep lock"; else notok "run_arm --sweep (rc=$RC: $(cat "$T/archi.calls" "$T/stderr"))"; fi

# 51: the rerun needs both pins; a moved category map is refused before any container is touched
cp "$T/fp" "$FM_OUT/corpus-pin-r0"; printf 'sha256:other\n' > "$FM_OUT/category-map-pin-r0"   # the corpus pin is the live value
: > "$T/docker.calls"
run bash "$HERE/run_arm.sh" --sweep "$SW/configs" --stack r0 --rerun
R1=$RC; grep -q "map pin" "$T/stderr" && R1M=1 || R1M=0; grep -q " up " "$T/docker.calls" && R1U=1 || R1U=0
printf 'sha256:map1\n' > "$FM_OUT/category-map-pin-r0"
run bash "$HERE/run_arm.sh" --sweep "$SW/configs" --stack r0 --rerun
if [ "$R1" = 2 ] && [ "$R1M" = 1 ] && [ "$R1U" = 0 ] && [ "$RC" = 0 ] && grep -q "compose -f $R0/compose.yaml up --no-deps -d benchmark" "$T/docker.calls"; then
  ok "run_arm --sweep --rerun checks both pins and recreates only the benchmark container"; else notok "sweep rerun (r1=$R1/$R1M/$R1U rc=$RC: $(cat "$T/stderr"))"; fi

# 52: qa_arm --sweep runs one arm's prompt on a copy of the prepared workspace
: > "$T/archi.calls"
run bash "$HERE/qa_arm.sh" --sweep "$SW/configs" --stack r0 --arm fasrc-docs-r0b-icl
QA="$FM_OUT/qa/r0-fasrc-docs-r0b-icl-r1"
if [ "$RC" = 0 ] && grep -q "qa run $QA --agent-config .* --agent-spec $SW/prompts/fasrc-docs-r0b-icl.md --attempts 1 --run-workers 1" "$T/archi.calls" \
   && grep -q "qa score $QA --evaluator-profile $SW/qa/profile.yaml" "$T/archi.calls" \
   && [ -f "$QA/preparation.jsonl" ] \
   && "$FM_PYTHON" -c "import json,sys; r=json.load(open('$QA/category_map_readings.json')); sys.exit(0 if r=={'start':'sha256:map1','end':'sha256:map1'} else 1)"; then
  ok "qa_arm --sweep runs and scores one arm on the prepared atoms and writes its map readings"; else notok "qa_arm --sweep (rc=$RC: $(cat "$T/archi.calls" "$T/stderr"))"; fi

# 53: archive_run --sweep records every arm of run 1 with the census, in one ledger write
rm -f "$FM_OUT/corpus-pin-r0" "$FM_OUT/category-map-pin-r0"
"$FM_PYTHON" - "$FM_OUT" "$SW" <<'PY'
import hashlib, json, pathlib, sys
sys.path.insert(0, str(pathlib.Path(sys.argv[2]).resolve()))
out, sw = pathlib.Path(sys.argv[1]), pathlib.Path(sys.argv[2])
lock = json.loads((out / "sweep-r0.lock").read_text())
records = ["https://docs.rc.fas.harvard.edu/kb/jobs\tCluster Usage"]
text = "\n".join(records)
digest = "sha256:" + hashlib.sha256(text.encode()).hexdigest()
stem = "benchmarking-r0-20991231_000000"
entries = []
for i, (name, arm) in enumerate(sorted(lock["arms"].items()), 1):
    (out / f"{stem}_category_map_{i}.tsv").write_text(text)
    entries.append({"configuration": {"services": {"benchmarking": {"name": name}}},
                    "corpus_fingerprint_before": "sha256:abc", "corpus_fingerprint": "sha256:abc",
                    "corpus_unchanged_at_endpoints": True,
                    "category_map_sha256_start": digest, "category_map_sha256_end": digest,
                    "category_map_unchanged_at_endpoints": True,
                    "category_map_file": f"{stem}_category_map_{i}.tsv",
                    "agent_md_sha256": arm["prompt_text_sha256"]})
(out / f"{stem}.json").write_text(json.dumps({"benchmarking_results": entries, "metadata": {}}))
routing = lock["arms"][lock["routing_arm"]]["prompt_sha256"]
exemplar = lock["arms"][lock["exemplar_arm"]]["prompt_sha256"]
(out / "census.json").write_text(json.dumps({"passed": True, "corpus_fingerprint": "sha256:abc",
    "category_map_digest": digest, "inputs": {"bank_sha256": lock["bank"]["sha256"],
    "anchors_sha256": lock["anchors"]["sha256"], "routing_prompt_sha256": routing,
    "exemplar_prompt_sha256": exemplar, "similarity_threshold": lock["similarity_threshold"]}}))
PY
BEFORE="$(ledger_rows)"
run bash "$HERE/archive_run.sh" --sweep "$SW/configs" --stack r0 --run 1 --census "$FM_OUT/census.json"
if [ "$RC" = 0 ] && [ "$(ledger_rows)" = $((BEFORE + 3)) ] && [ "$(cat "$FM_OUT/corpus-pin-r0")" = "sha256:abc" ] && [ -s "$FM_OUT/category-map-pin-r0" ]; then
  ok "archive_run --sweep records one row per arm and writes both pins on run 1"; else notok "archive_run --sweep (rc=$RC: $(cat "$T/stderr"))"; fi

# 54: the container snippets call the shared routines; an old image says to rebuild
OLD="$T/old-image"; mkdir -p "$OLD/src/utils"; : > "$OLD/src/__init__.py"; : > "$OLD/src/utils/__init__.py"
printf 'def corpus_fingerprint(rows):\n    return "sha256:old"\n' > "$OLD/src/utils/benchmark_provenance.py"
SNIPPETS="$(bash -c '. "$1/lib.sh"; printf "%s\n@@\n%s" "$FM_FINGERPRINT_PY" "$FM_CATEGORY_MAP_PY"' _ "$HERE")"
FP_PY="${SNIPPETS%%@@*}"; MAP_PY="${SNIPPETS#*@@}"
OLD_OUT="$(cd "$OLD" && "$FM_PYTHON" -c "$FP_PY" 2>&1)" && OLD_RC=0 || OLD_RC=$?
MAP_OUT="$(cd "$OLD" && "$FM_PYTHON" -c "$MAP_PY" 2>&1)"
if [ "$OLD_RC" != 0 ] && printf '%s' "$OLD_OUT" | grep -q "no container_corpus_fingerprint" \
   && printf '%s' "$OLD_OUT" | grep -q "rebuild the stack from the campaign SHA" \
   && printf '%s' "$MAP_OUT" | grep -q "^<unavailable: " \
   && grep -q "container_corpus_fingerprint" "$T/docker.calls" \
   && grep -q "container_category_map_digest" "$T/docker.calls" \
   && ! grep -q "service_benchmark.py\|CORPUS_STATE_QUERY\|CATEGORY_MAP_QUERY" "$HERE/lib.sh"; then
  ok "container snippets call the shared v2 routines and an old image says to rebuild"
else notok "container snippets (rc=$OLD_RC: $OLD_OUT | $MAP_OUT)"; fi

# 55 + 57: a fresh stack pins from an artifact whose two readings are equal v2 digests; the row carries the identity
mkdir -p "$ARCHI_DIR/archi-fm-v2"
run env RAGAS_ENV_FILE="$T/judge.env" bash "$HERE/run_arm.sh" 00 "$T/arms/00-baseline.yaml" --stack fm-v2
FP_PREFIX=sha256/v2: IDENTITY='{"collection": "fasrc_with_HuggingFaceEmbeddings", "embedding_name": "HuggingFaceEmbeddings", "embedding_model": "all-MiniLM-L6-v2"}' \
  artifact "$FM_OUT/benchmarking-fm-v2-20260903_000016.json" '[]' vvv 5
run bash "$HERE/archive_run.sh" 00 1 "$T/arms/00-baseline.yaml" --stack fm-v2
if [ "$RC" = 0 ] && [ "$(cat "$FM_OUT/corpus-pin-fm-v2" 2>/dev/null)" = sha256/v2:vvv ] \
   && "$FM_PYTHON" -c "import json,sys; e=json.load(open('$FM_OUT/ledger.json'))[-1]; sys.exit(0 if e['corpus_fingerprint']=='sha256/v2:vvv' else 1)"; then
  ok "archive records the pin from equal sha256/v2: readings"; else notok "archive v2 artifact (rc=$RC: $(cat "$T/stderr"))"; fi
if "$FM_PYTHON" - "$FM_OUT/ledger.json" "$FM_OUT/benchmarking-fm-00-20260903_000002.json" <<'PY2'
import json, sys
rows = json.load(open(sys.argv[1]))
e = rows[-1]
assert e["kind"] == "ragas" and e["stack"] == "fm-v2", e
assert e["collection"] == "fasrc_with_HuggingFaceEmbeddings" and e["embedding_model"] == "all-MiniLM-L6-v2", e
old = [r for r in rows if r.get("artifact") == sys.argv[2]][0]   # check 6: the artifact recorded no identity
assert "collection" in old and old["collection"] is None and "embedding_model" in old and old["embedding_model"] is None, old
PY2
then ok "archive copies collection and embedding_model into the ledger row, null when unrecorded"; else notok "archive ledger identity fields"; fi

# 56: a v1 pin against a v2 artifact is refused with the version reason, not a corpus reason
run env RAGAS_ENV_FILE="$T/judge.env" bash "$HERE/run_arm.sh" 00 "$T/arms/00-baseline.yaml"
rm -f "$FM_OUT"/benchmarking-fm-00-*.json
FP_PREFIX=sha256/v2: artifact "$FM_OUT/benchmarking-fm-00-20260903_000017.json" '[]' def 5
BEFORE="$(ledger_rows)"
run bash "$HERE/archive_run.sh" 00 10 "$T/arms/00-baseline.yaml"
if [ "$RC" = 2 ] && grep -q "fingerprint versions differ" "$T/stderr" && [ "$(cat "$FM_OUT/corpus-pin-fm-00")" = sha256:def ] && [ "$(ledger_rows)" = "$BEFORE" ]; then
  ok "archive refuses a sha256: pin against a sha256/v2: artifact with a version reason"; else notok "archive version mix (rc=$RC: $(cat "$T/stderr"))"; fi

# 59: the closing baseline (arm 00, fresh deploy, --new-corpus) moves a v1 pin to v2 and keeps the old pin
touch "$FM_OUT/benchmarking-fm-00-20260903_000017.json"   # the artifact the check-56 fresh deploy wrote
run bash "$HERE/archive_run.sh" 00 11 "$T/arms/00-baseline.yaml" --new-corpus
if [ "$RC" = 0 ] && [ "$(cat "$FM_OUT/corpus-pin-fm-00")" = sha256/v2:def ] \
   && "$FM_PYTHON" -c "import json,sys; e=json.load(open('$FM_OUT/ledger.json'))[-1]; sys.exit(0 if e['repinned_from']=='sha256:def' and e['corpus_fingerprint']=='sha256/v2:def' else 1)"; then
  ok "the closing baseline re-pins a v1 stack under v2 and records the old pin"; else notok "cross-version re-pin (rc=$RC: $(cat "$T/stderr"))"; fi
printf 'sha256:def\n' > "$FM_OUT/corpus-pin-fm-00"   # the later checks run on the v1 fixture pin

# 58: qa_arm copies the identity from the run manifest; a run with no manifest identity records nulls
printf '{"retrieval_identity": {"collection": "fasrc_with_HuggingFaceEmbeddings", "embedding_name": "HuggingFaceEmbeddings", "embedding_model": "all-MiniLM-L6-v2"}}\n' > "$T/qa-identity"
run env FM_AGENT_SPEC="$T/cfg/spec.md" bash "$HERE/qa_arm.sh" 00 "$T/arms/00-baseline.yaml" --profile "$T/cfg/qa/profile.yaml"
rm -f "$T/qa-identity"
if [ "$RC" = 0 ] && "$FM_PYTHON" - "$FM_OUT/ledger.json" "$FM_OUT/qa/fm-00-arm00-r1" <<'PY2'
import json, sys
rows = json.load(open(sys.argv[1]))
e = rows[-1]
assert e["kind"] == "qa" and e["collection"] == "fasrc_with_HuggingFaceEmbeddings" and e["embedding_model"] == "all-MiniLM-L6-v2", e
old = [r for r in rows if r.get("output_dir") == sys.argv[2]][0]   # check 38: no manifest identity
assert "collection" in old and old["collection"] is None and "embedding_model" in old and old["embedding_model"] is None, old
PY2
then ok "qa_arm copies collection and embedding_model from the run manifest, null when unrecorded"; else notok "qa_arm ledger identity fields (rc=$RC: $(cat "$T/stderr"))"; fi

# --- operator paging (#504, #624): archive_run.sh and qa_arm.sh page by mail on the four refusals
# that follow long unattended work; after long work starts, any other failure exit, and a
# SIGHUP, SIGINT or SIGTERM, pages once (#624). Preconditions and paging-off never run the mail binary.

# 60: a refused arm-mode archive (the duplicate-artifact guard at archive_run.sh's archive
# site) pages once, with the stack and arm in the subject and the refusal reason in the body
: > "$T/mail.calls"
BEFORE="$(ledger_rows)"
run env FM_PAGE_MAIL_TO=ops@example.org bash "$HERE/archive_run.sh" 00 11 "$T/arms/00-baseline.yaml"
if [ "$RC" = 2 ] && [ "$(ledger_rows)" = "$BEFORE" ] && [ "$(grep -c '^ARGS:' "$T/mail.calls")" = 1 ] \
   && grep -q "ARGS: -s feature_matrix: stack fm-00 arm 00: refusing to archive" "$T/mail.calls" \
   && grep -q "ops@example.org$" "$T/mail.calls" && grep -q "already archived" "$T/mail.calls"; then
  ok "a refused arm-mode archive pages once with the refusal reason"; else notok "archive page-on-refuse (rc=$RC: $(cat "$T/mail.calls" "$T/stderr"))"; fi

# 61: the same refusal with paging off sends no mail
: > "$T/mail.calls"
run bash "$HERE/archive_run.sh" 00 11 "$T/arms/00-baseline.yaml"
[ "$RC" = 2 ] && grep -q "already archived" "$T/stderr" && [ ! -s "$T/mail.calls" ] && ok "paging off sends no mail on the same refusal" || notok "archive paging-off (rc=$RC: $(cat "$T/mail.calls" "$T/stderr"))"

# 62: a failing mail binary still refuses with the same message and reports "page failed"
run env FM_PAGE_MAIL_TO=ops@example.org FM_MAIL="$T/bin/mail-fail" bash "$HERE/archive_run.sh" 00 11 "$T/arms/00-baseline.yaml"
[ "$RC" = 2 ] && grep -q "already archived" "$T/stderr" && grep -q "page failed" "$T/stderr" && ok "a failing mail binary keeps the refusal and reports page failed" || notok "archive mail-fail (rc=$RC: $(cat "$T/stderr"))"

# 69: a mail binary that never returns is cut off after FM_MAIL_TIMEOUT seconds; the wrapper
# still refuses with the same message and reports "page failed"
T0=$SECONDS
run env FM_PAGE_MAIL_TO=ops@example.org FM_MAIL="$T/bin/mail-hang" FM_MAIL_TIMEOUT=1 bash "$HERE/archive_run.sh" 00 11 "$T/arms/00-baseline.yaml"
[ "$RC" = 2 ] && [ $((SECONDS - T0)) -lt 15 ] && grep -q "already archived" "$T/stderr" && grep -q "page failed" "$T/stderr" && ok "a hung mail binary times out, keeps the refusal and reports page failed" || notok "archive mail-hang (rc=$RC after $((SECONDS - T0))s: $(cat "$T/stderr"))"

# 71: a hung mail binary that ignores SIGTERM is killed after the grace period; the wrapper
# still refuses with the same message and reports "page failed"
T0=$SECONDS
run env FM_PAGE_MAIL_TO=ops@example.org FM_MAIL="$T/bin/mail-hang-noterm" FM_MAIL_TIMEOUT=1 bash "$HERE/archive_run.sh" 00 11 "$T/arms/00-baseline.yaml"
[ "$RC" = 2 ] && [ $((SECONDS - T0)) -lt 15 ] && grep -q "already archived" "$T/stderr" && grep -q "page failed" "$T/stderr" && ok "a hung mail binary that ignores SIGTERM is killed, keeps the refusal and reports page failed" || notok "archive mail-hang-noterm (rc=$RC after $((SECONDS - T0))s: $(cat "$T/stderr"))"

# 72: `timeout 0` disables the bound and a non-duration makes `timeout` itself fail, so an
# FM_MAIL_TIMEOUT that is zero or not a positive duration falls back to the 60-second default
mkdir -p "$T/fakebound"
cat > "$T/fakebound/timeout" <<EOF
#!/usr/bin/env bash
printf '%s\n' "\$*" >> "$T/timeout.calls"
shift 3; exec "\$@"
EOF
chmod +x "$T/fakebound/timeout"
for bad in 0 00 0.0 abc -5 ""; do
  : > "$T/timeout.calls"; : > "$T/mail.calls"
  PATH="$T/fakebound:$PATH" FM_PAGE_MAIL_TO=ops@example.org FM_MAIL="$T/bin/mail" FM_MAIL_TIMEOUT="$bad" bash -c 'source "$1"; fm_page "probe" "probe body"' _ "$HERE/lib.sh" 2>"$T/stderr" && RC=0 || RC=$?
  [ "$RC" = 0 ] && grep -qx -- "-k 5 60 $T/bin/mail -s feature_matrix: probe ops@example.org" "$T/timeout.calls" && grep -q "ARGS: -s feature_matrix: probe" "$T/mail.calls" \
    && ok "FM_MAIL_TIMEOUT='$bad' falls back to the 60-second bound" || notok "FM_MAIL_TIMEOUT='$bad' fallback (rc=$RC: $(cat "$T/timeout.calls" "$T/stderr"))"
done
for good in 1 2.5 90; do
  : > "$T/timeout.calls"
  PATH="$T/fakebound:$PATH" FM_PAGE_MAIL_TO=ops@example.org FM_MAIL="$T/bin/mail" FM_MAIL_TIMEOUT="$good" bash -c 'source "$1"; fm_page "probe" "probe body"' _ "$HERE/lib.sh" 2>"$T/stderr" && RC=0 || RC=$?
  [ "$RC" = 0 ] && grep -q -- "^-k 5 $good " "$T/timeout.calls" && ok "FM_MAIL_TIMEOUT='$good' is kept" || notok "FM_MAIL_TIMEOUT='$good' kept (rc=$RC: $(cat "$T/timeout.calls" "$T/stderr"))"
done

# 70: on a host without `timeout`, fm_page still sends the page (unbounded), not "page failed"
mkdir -p "$T/notimeout"; for c in env bash cat; do ln -sf "$(command -v "$c")" "$T/notimeout/$c"; done
: > "$T/mail.calls"
PATH="$T/notimeout" FM_PAGE_MAIL_TO=ops@example.org FM_MAIL="$T/bin/mail" "$(command -v bash)" -c 'source "$1"; fm_page "stack fm-00 arm 00: probe" "probe body"' _ "$HERE/lib.sh" 2>"$T/stderr" && RC=0 || RC=$?
[ "$RC" = 0 ] && grep -q "ARGS: -s feature_matrix: stack fm-00 arm 00: probe ops@example.org" "$T/mail.calls" && ! grep -q "page failed" "$T/stderr" && ok "without timeout on PATH the page is still sent" || notok "no-timeout page (rc=$RC: $(cat "$T/mail.calls" "$T/stderr"))"

# 83: notimeout+sleep PATH, hung mail → rc 0, page failed, under 15 s
mkdir -p "$T/notimeout-sleep"; for c in env bash cat sleep; do ln -sf "$(command -v "$c")" "$T/notimeout-sleep/$c"; done
: > "$T/mail.calls"
T0=$SECONDS
PATH="$T/notimeout-sleep" FM_PAGE_MAIL_TO=ops@example.org FM_MAIL="$T/bin/mail-hang" FM_MAIL_TIMEOUT=1 "$(command -v bash)" -c 'set -euo pipefail; source "$1"; fm_page "probe" "probe body"' _ "$HERE/lib.sh" 2>"$T/stderr" && RC=0 || RC=$?
[ "$RC" = 0 ] && [ $((SECONDS - T0)) -lt 15 ] && grep -q "page failed" "$T/stderr" && ok "watchdog without timeout cuts off hung mail" || notok "watchdog no-timeout hang (rc=$RC after $((SECONDS - T0))s: $(cat "$T/stderr"))"

# 84: notimeout+sleep PATH, hung noterm mail → rc 0, page failed, under 15 s
T0=$SECONDS
PATH="$T/notimeout-sleep" FM_PAGE_MAIL_TO=ops@example.org FM_MAIL="$T/bin/mail-hang-noterm" FM_MAIL_TIMEOUT=1 "$(command -v bash)" -c 'set -euo pipefail; source "$1"; fm_page "probe" "probe body"' _ "$HERE/lib.sh" 2>"$T/stderr" && RC=0 || RC=$?
[ "$RC" = 0 ] && [ $((SECONDS - T0)) -lt 15 ] && grep -q "page failed" "$T/stderr" && ok "watchdog without timeout kills SIGTERM-immune mail" || notok "watchdog no-timeout hang-noterm (rc=$RC after $((SECONDS - T0))s: $(cat "$T/stderr"))"

# 85: notimeout+sleep PATH, fast mail via pipe capture → rc 0, page sent, no page failed, under 10 s
: > "$T/mail.calls"
T0=$SECONDS
out="$(PATH="$T/notimeout-sleep" FM_PAGE_MAIL_TO=ops@example.org FM_MAIL="$T/bin/mail" FM_MAIL_TIMEOUT=20 "$(command -v bash)" -c 'set -euo pipefail; source "$1"; fm_page "probe" "probe body"' _ "$HERE/lib.sh" 2>&1)" && RC=0 || RC=$?
elapsed=$((SECONDS - T0))
[ "$RC" = 0 ] && [ "$elapsed" -lt 10 ] && grep -q "ARGS: -s feature_matrix: probe" "$T/mail.calls" && ! printf '%s\n' "$out" | grep -q "page failed" && ok "watchdog no-timeout fast mail completes quickly (${elapsed}s)" || notok "watchdog no-timeout fast-mail (rc=$RC after ${elapsed}s: $out)"

# 86: notimeout+sleep PATH, failing mail → rc 0, page failed on stderr
PATH="$T/notimeout-sleep" FM_PAGE_MAIL_TO=ops@example.org FM_MAIL="$T/bin/mail-fail" FM_MAIL_TIMEOUT=20 "$(command -v bash)" -c 'set -euo pipefail; source "$1"; fm_page "probe" "probe body"' _ "$HERE/lib.sh" 2>"$T/stderr" && RC=0 || RC=$?
[ "$RC" = 0 ] && grep -q "page failed" "$T/stderr" && ok "watchdog without timeout reports page failed on mail exit 1" || notok "watchdog no-timeout mail-fail (rc=$RC: $(cat "$T/stderr"))"

# 87: notimeout+sleep PATH, hung mail that exits 0 on SIGTERM → still page failed (the deadline fired)
cat > "$T/bin/mail-term-ok" <<'EOF2'
#!/usr/bin/env bash
sleep 30 & s=$!
trap 'kill "$s"; exit 0' TERM
wait "$s"
EOF2
chmod +x "$T/bin/mail-term-ok"
T0=$SECONDS
PATH="$T/notimeout-sleep" FM_PAGE_MAIL_TO=ops@example.org FM_MAIL="$T/bin/mail-term-ok" FM_MAIL_TIMEOUT=1 "$(command -v bash)" -c 'set -euo pipefail; source "$1"; fm_page "probe" "probe body"' _ "$HERE/lib.sh" 2>"$T/stderr" && RC=0 || RC=$?
[ "$RC" = 0 ] && [ $((SECONDS - T0)) -lt 15 ] && grep -q "page failed" "$T/stderr" && ok "watchdog reports a timed-out mail that exits 0 on SIGTERM" || notok "watchdog term-ok mail (rc=$RC after $((SECONDS - T0))s: $(cat "$T/stderr"))"

# 88: notimeout PATH with an integer-only sleep (POSIX), fractional FM_MAIL_TIMEOUT, hung mail → bounded
mkdir -p "$T/notimeout-intsleep"; for c in env bash cat; do ln -sf "$(command -v "$c")" "$T/notimeout-intsleep/$c"; done
printf '#!%s\n[[ "$1" =~ ^[0-9]+$ ]] || exit 1\nexec %s "$1"\n' "$(command -v bash)" "$(command -v sleep)" > "$T/notimeout-intsleep/sleep"
chmod +x "$T/notimeout-intsleep/sleep"
T0=$SECONDS
PATH="$T/notimeout-intsleep" FM_PAGE_MAIL_TO=ops@example.org FM_MAIL="$T/bin/mail-hang" FM_MAIL_TIMEOUT=1.5 "$(command -v bash)" -c 'set -euo pipefail; source "$1"; fm_page "probe" "probe body"' _ "$HERE/lib.sh" 2>"$T/stderr" && RC=0 || RC=$?
[ "$RC" = 0 ] && [ $((SECONDS - T0)) -lt 15 ] && grep -q "page failed" "$T/stderr" && ok "watchdog bounds a fractional timeout with an integer-only sleep" || notok "watchdog int-sleep fractional (rc=$RC after $((SECONDS - T0))s: $(cat "$T/stderr"))"

# 89: notimeout+sleep PATH, an FM_MAIL_TIMEOUT too large for bash arithmetic does not fire the watchdog at once
printf '#!/usr/bin/env bash\nsleep 2\nexec "%s" "$@"\n' "$T/bin/mail" > "$T/bin/mail-slow"
chmod +x "$T/bin/mail-slow"
: > "$T/mail.calls"
PATH="$T/notimeout-sleep" FM_PAGE_MAIL_TO=ops@example.org FM_MAIL="$T/bin/mail-slow" FM_MAIL_TIMEOUT=9223372036854775808 "$(command -v bash)" -c 'set -euo pipefail; source "$1"; fm_page "probe" "probe body"' _ "$HERE/lib.sh" 2>"$T/stderr" && RC=0 || RC=$?
[ "$RC" = 0 ] && grep -q "ARGS: -s feature_matrix: probe" "$T/mail.calls" && ! grep -q "page failed" "$T/stderr" && ok "watchdog keeps an oversized FM_MAIL_TIMEOUT as a long deadline" || notok "watchdog oversized timeout (rc=$RC: $(cat "$T/stderr"))"

# 63: a corpus drift during qa_arm.sh (reuse the drift-after-qa mechanism of case 42) pages once
: > "$T/mail.calls"
printf 'sha256:def\n' > "$T/fp"; printf 'sha256:def\n' > "$FM_OUT/corpus-pin-fm-00"; touch "$T/drift-after-qa"
BEFORE="$(ledger_rows)"
run env FM_AGENT_SPEC="$T/cfg/spec.md" FM_PAGE_MAIL_TO=ops@example.org bash "$HERE/qa_arm.sh" 00 "$T/arms/00-baseline.yaml" --profile "$T/cfg/qa/profile.yaml"
rm -f "$T/drift-after-qa"; printf 'sha256:def\n' > "$T/fp"
if [ "$RC" = 2 ] && [ "$(ledger_rows)" = "$BEFORE" ] && [ "$(grep -c '^ARGS:' "$T/mail.calls")" = 1 ] \
   && grep -q "ARGS: -s feature_matrix: stack fm-00 arm 00: corpus changed during the QA run" "$T/mail.calls" \
   && grep -q "ops@example.org$" "$T/mail.calls"; then
  ok "a corpus drift during qa_arm.sh pages once"; else notok "qa_arm page-on-drift (rc=$RC: $(cat "$T/mail.calls" "$T/stderr"))"; fi

# 64: a bad arm label with paging on sends nothing (preconditions before long work never page)
: > "$T/mail.calls"
run env FM_PAGE_MAIL_TO=ops@example.org bash "$HERE/archive_run.sh" "0x" 1 "$T/arms/01-rerank-off.yaml"
[ "$RC" = 2 ] && grep -q "bad arm label" "$T/stderr" && [ ! -s "$T/mail.calls" ] && ok "a bad arm label with paging on sends nothing" || notok "precondition no-page (rc=$RC: $(cat "$T/mail.calls" "$T/stderr"))"

# 65: a refused sweep-mode archive (run 1 of stack r0 is already archived by check 53) pages
# once from the sweep site, with the stack in the subject and the refusal reason in the body
: > "$T/mail.calls"
BEFORE="$(ledger_rows)"
run env FM_PAGE_MAIL_TO=ops@example.org bash "$HERE/archive_run.sh" --sweep "$SW/configs" --stack r0 --run 1 --census "$FM_OUT/census.json"
if [ "$RC" = 2 ] && [ "$(ledger_rows)" = "$BEFORE" ] && [ "$(grep -c '^ARGS:' "$T/mail.calls")" = 1 ] \
   && grep -q "ARGS: -s feature_matrix: stack r0 sweep: refusing to archive" "$T/mail.calls" \
   && grep -q "ops@example.org$" "$T/mail.calls" && [ "$(grep -vc '^ARGS:' "$T/mail.calls")" -ge 1 ]; then
  ok "a refused sweep-mode archive pages once with the refusal reason"; else notok "sweep archive page-on-refuse (rc=$RC: $(cat "$T/mail.calls" "$T/stderr"))"; fi

# 66: a corpus drift during qa_arm.sh --sweep (same drift-after-qa mechanism) pages once
: > "$T/mail.calls"
printf 'sha256:def\n' > "$T/fp"; printf 'sha256:def\n' > "$FM_OUT/corpus-pin-r0"; touch "$T/drift-after-qa"
BEFORE="$(ledger_rows)"
run env FM_PAGE_MAIL_TO=ops@example.org bash "$HERE/qa_arm.sh" --sweep "$SW/configs" --stack r0 --arm fasrc-docs-r0b-icl
rm -f "$T/drift-after-qa"; printf 'sha256:def\n' > "$T/fp"
if [ "$RC" = 2 ] && [ "$(ledger_rows)" = "$BEFORE" ] && [ "$(grep -c '^ARGS:' "$T/mail.calls")" = 1 ] \
   && grep -q "ARGS: -s feature_matrix: stack r0 arm fasrc-docs-r0b-icl: corpus changed during the QA run" "$T/mail.calls" \
   && grep -q "ops@example.org$" "$T/mail.calls"; then
  ok "a corpus drift during qa_arm.sh --sweep pages once"; else notok "sweep qa_arm page-on-drift (rc=$RC: $(cat "$T/mail.calls" "$T/stderr"))"; fi

# 73: an artifact whose embedding model tags changed during the run is void (#573)
mkdir -p "$ARCHI_DIR/archi-fm-tags"
run env RAGAS_ENV_FILE="$T/judge.env" bash "$HERE/run_arm.sh" 00 "$T/arms/00-baseline.yaml" --stack fm-tags
TAGS=false artifact "$FM_OUT/benchmarking-fm-tags-20260903_000020.json" '[]' def 5
BEFORE="$(ledger_rows)"
run bash "$HERE/archive_run.sh" 00 1 "$T/arms/00-baseline.yaml" --stack fm-tags
if [ "$RC" = 2 ] && grep -q "^REFUSED: the embedding model tags changed during the run" "$T/stderr" \
   && [ "$(ledger_rows)" = "$BEFORE" ] && [ ! -e "$FM_OUT/corpus-pin-fm-tags" ]; then
  ok "archive refuses an artifact whose embedding model tags changed"; else notok "archive tag gate (rc=$RC: $(cat "$T/stderr"))"; fi

# 74: the same artifact recording unchanged tags is archived as before
TAGS=true artifact "$FM_OUT/benchmarking-fm-tags-20260903_000020.json" '[]' def 5
run bash "$HERE/archive_run.sh" 00 1 "$T/arms/00-baseline.yaml" --stack fm-tags
if [ "$RC" = 0 ] && [ "$(cat "$FM_OUT/corpus-pin-fm-tags" 2>/dev/null)" = sha256:def ] \
   && "$FM_PYTHON" -c "import json,sys; e=json.load(open('$FM_OUT/ledger.json'))[-1]; sys.exit(0 if e['stack']=='fm-tags' and e['kind']=='ragas' else 1)"; then
  ok "archive accepts an artifact whose embedding model tags did not change"; else notok "archive tag pass (rc=$RC: $(cat "$T/stderr"))"; fi

# --- #574: the pin must move only after the ledger write that records it succeeds -------
# FM_PYTHON shim: exits 1 when the script it's handed is the fm_ledger_append heredoc
# (the only script containing "rows.append(entry)"), otherwise runs the real python.
# chmod can't force this failure (the loop container may run as root, which ignores mode
# bits), so the shim fails the specific python invocation instead.
REAL_PY="$FM_PYTHON"
cat > "$T/bin/python-ledger-fail" <<SHIM
#!/usr/bin/env bash
if [ "\$1" = "-" ]; then
  shift
  tmp="\$(mktemp)"
  cat > "\$tmp"
  if grep -q 'rows.append(entry)' "\$tmp"; then
    rm -f "\$tmp"
    exit 1
  fi
  "$REAL_PY" "\$tmp" "\$@"
  rc=\$?
  rm -f "\$tmp"
  exit "\$rc"
else
  exec "$REAL_PY" "\$@"
fi
SHIM
chmod +x "$T/bin/python-ledger-fail"

# 78: a first-pin arm-mode archive (a fresh stack name, run 1) whose ledger append fails
# must leave no corpus-pin-<stack> file behind
mkdir -p "$ARCHI_DIR/archi-fm-pin78"
run env RAGAS_ENV_FILE="$T/judge.env" bash "$HERE/run_arm.sh" 00 "$T/arms/00-baseline.yaml" --stack fm-pin78
artifact "$FM_OUT/benchmarking-fm-pin78-20260903_000021.json" '[]' pin78 5
FM_PYTHON="$T/bin/python-ledger-fail"
run bash "$HERE/archive_run.sh" 00 1 "$T/arms/00-baseline.yaml" --stack fm-pin78
FM_PYTHON="$REAL_PY"
if [ "$RC" != 0 ] && [ ! -e "$FM_OUT/corpus-pin-fm-pin78" ]; then
  ok "a failed ledger append on a first-pin archive writes no pin file"; else notok "first-pin ledger-fail guard (rc=$RC: $(cat "$T/stderr"))"; fi

# 79: a closing-baseline --new-corpus re-pin (arm 00 after a fresh deploy, reusing the
# setup of checks 13 and 59) whose ledger append fails must leave the pin at its old value
run env RAGAS_ENV_FILE="$T/judge.env" bash "$HERE/run_arm.sh" 00 "$T/arms/00-baseline.yaml"   # a fresh deploy start for fm-00
rm -f "$FM_OUT"/benchmarking-fm-00-*.json
artifact "$FM_OUT/benchmarking-fm-00-20260903_000022.json" '[]' pin79 5
NEXT="$("$FM_PYTHON" -c "import json; r=[int(e['run']) for e in json.load(open('$FM_OUT/ledger.json')) if e.get('kind')=='ragas' and e.get('arm')=='00' and e.get('stack')=='fm-00']; print(max(r)+1)")"
PIN_BEFORE="$(cat "$FM_OUT/corpus-pin-fm-00")"
FM_PYTHON="$T/bin/python-ledger-fail"
run bash "$HERE/archive_run.sh" 00 "$NEXT" "$T/arms/00-baseline.yaml" --new-corpus
FM_PYTHON="$REAL_PY"
if [ "$RC" != 0 ] && [ "$(cat "$FM_OUT/corpus-pin-fm-00")" = "$PIN_BEFORE" ]; then
  ok "a failed ledger append on a closing-baseline re-pin leaves the old pin in place"; else notok "re-pin ledger-fail guard (rc=$RC: $(cat "$T/stderr"))"; fi

# 80: the ledger append succeeds, then the pin write fails. The shim runs the real ledger
# append and then puts a regular file where $FM_OUT was, so the pin's temp-file redirect
# fails with "Not a directory" (root too). The archive must fail, not report success.
cat > "$T/bin/python-pin-fail" <<SHIM
#!/usr/bin/env bash
if [ "\$1" = "-" ]; then
  shift
  tmp="\$(mktemp)"
  cat > "\$tmp"
  "$REAL_PY" "\$tmp" "\$@"
  rc=\$?
  if [ "\$rc" = 0 ] && grep -q 'rows.append(entry)' "\$tmp"; then
    mv "$FM_OUT" "$FM_OUT.moved"
    : > "$FM_OUT"
  fi
  rm -f "\$tmp"
  exit "\$rc"
else
  exec "$REAL_PY" "\$@"
fi
SHIM
chmod +x "$T/bin/python-pin-fail"
mkdir -p "$ARCHI_DIR/archi-fm-pin80"
run env RAGAS_ENV_FILE="$T/judge.env" bash "$HERE/run_arm.sh" 00 "$T/arms/00-baseline.yaml" --stack fm-pin80
artifact "$FM_OUT/benchmarking-fm-pin80-20260903_000023.json" '[]' pin80 5
FM_PYTHON="$T/bin/python-pin-fail"
run bash "$HERE/archive_run.sh" 00 1 "$T/arms/00-baseline.yaml" --stack fm-pin80
FM_PYTHON="$REAL_PY"
if [ -f "$FM_OUT" ]; then rm -f "$FM_OUT"; mv "$FM_OUT.moved" "$FM_OUT"; fi
if [ "$RC" != 0 ] && ! grep -q 'archived arm' "$T/stdout" && [ ! -e "$FM_OUT/corpus-pin-fm-pin80" ]; then
  ok "a failed pin write after the ledger append fails the archive"; else notok "pin-write failure guard (rc=$RC: $(cat "$T/stdout" "$T/stderr"))"; fi

# 81: a directory already at the pin path. The validator must refuse it by name, before the
# ledger append (check 82 covers a directory that appears after the append).
mkdir -p "$ARCHI_DIR/archi-fm-pin81"
run env RAGAS_ENV_FILE="$T/judge.env" bash "$HERE/run_arm.sh" 00 "$T/arms/00-baseline.yaml" --stack fm-pin81
artifact "$FM_OUT/benchmarking-fm-pin81-20260903_000024.json" '[]' pin81 5
mkdir -p "$FM_OUT/corpus-pin-fm-pin81"
ROWS_BEFORE="$(ledger_rows)"
run bash "$HERE/archive_run.sh" 00 1 "$T/arms/00-baseline.yaml" --stack fm-pin81
ROWS_AFTER="$(ledger_rows)"
if [ "$RC" != 0 ] && grep -q 'REFUSED: the corpus pin path .* is a directory' "$T/stderr" && ! grep -q 'archived arm' "$T/stdout" \
   && [ -z "$(ls -A "$FM_OUT/corpus-pin-fm-pin81")" ] && [ "$ROWS_BEFORE" = "$ROWS_AFTER" ] \
   && ! compgen -G "$FM_OUT/corpus-pin-fm-pin81.tmp.*" >/dev/null; then
  ok "a directory already at the pin path is refused before the ledger append; ledger is unchanged"; else notok "pin-directory guard (rc=$RC: $(cat "$T/stdout" "$T/stderr"))"; fi
rm -rf "$FM_OUT/corpus-pin-fm-pin81"

# 82: the same directory, created after the validation read the pin path and the ledger
# append succeeded (the shim makes it then). The final mv must still refuse it.
cat > "$T/bin/python-pin-dir" <<SHIM
#!/usr/bin/env bash
if [ "\$1" = "-" ]; then
  shift
  tmp="\$(mktemp)"
  cat > "\$tmp"
  "$REAL_PY" "\$tmp" "\$@"
  rc=\$?
  if [ "\$rc" = 0 ] && grep -q 'rows.append(entry)' "\$tmp"; then
    mkdir -p "$FM_OUT/corpus-pin-fm-pin82"
  fi
  rm -f "\$tmp"
  exit "\$rc"
else
  exec "$REAL_PY" "\$@"
fi
SHIM
chmod +x "$T/bin/python-pin-dir"
mkdir -p "$ARCHI_DIR/archi-fm-pin82"
run env RAGAS_ENV_FILE="$T/judge.env" bash "$HERE/run_arm.sh" 00 "$T/arms/00-baseline.yaml" --stack fm-pin82
artifact "$FM_OUT/benchmarking-fm-pin82-20260903_000025.json" '[]' pin82 5
FM_PYTHON="$T/bin/python-pin-dir"
run bash "$HERE/archive_run.sh" 00 1 "$T/arms/00-baseline.yaml" --stack fm-pin82
FM_PYTHON="$REAL_PY"
if [ "$RC" != 0 ] && ! grep -q 'archived arm' "$T/stdout" && [ -z "$(ls -A "$FM_OUT/corpus-pin-fm-pin82")" ]; then
  ok "a directory that appears at the pin path after the ledger append fails the archive"; else notok "late pin-directory guard (rc=$RC: $(cat "$T/stdout" "$T/stderr"))"; fi
rm -rf "$FM_OUT/corpus-pin-fm-pin82" "$FM_OUT"/corpus-pin-fm-pin82.tmp.*

# 90: qa_arm refuses when summary.json records scored: 0 (single-arm)
printf '{"attempt_lifecycle_counts": {"scored": 0, "execution_failed": 0, "evaluation_failed": 0}}' > "$T/qa-summary"
BEFORE="$(ledger_rows)"
run env FM_AGENT_SPEC="$T/cfg/spec.md" bash "$HERE/qa_arm.sh" 00 "$T/arms/00-baseline.yaml" --profile "$T/cfg/qa/profile.yaml"
rm -f "$T/qa-summary"
if [ "$RC" = 2 ] && grep -q 'summary.json' "$T/stderr" && grep -q 'NOT recorded' "$T/stderr" && [ "$(ledger_rows)" = "$BEFORE" ]; then
  ok "qa_arm refuses when scored: 0 in summary.json"; else notok "scored-0 refusal (rc=$RC: $(cat "$T/stderr"))"; fi

# 91: qa_arm refuses when summary.json is missing (single-arm)
touch "$T/qa-no-summary"
BEFORE="$(ledger_rows)"
run env FM_AGENT_SPEC="$T/cfg/spec.md" bash "$HERE/qa_arm.sh" 00 "$T/arms/00-baseline.yaml" --profile "$T/cfg/qa/profile.yaml"
rm -f "$T/qa-no-summary"
if [ "$RC" = 2 ] && grep -q 'summary.json' "$T/stderr" && grep -q 'NOT recorded' "$T/stderr" && [ "$(ledger_rows)" = "$BEFORE" ]; then
  ok "qa_arm refuses when summary.json is missing"; else notok "missing-summary refusal (rc=$RC: $(cat "$T/stderr"))"; fi

# 92: qa_arm refuses when summary.json is not valid JSON (single-arm)
printf 'not json{' > "$T/qa-summary"
BEFORE="$(ledger_rows)"
run env FM_AGENT_SPEC="$T/cfg/spec.md" bash "$HERE/qa_arm.sh" 00 "$T/arms/00-baseline.yaml" --profile "$T/cfg/qa/profile.yaml"
rm -f "$T/qa-summary"
if [ "$RC" = 2 ] && grep -q 'summary.json' "$T/stderr" && grep -q 'NOT recorded' "$T/stderr" && [ "$(ledger_rows)" = "$BEFORE" ]; then
  ok "qa_arm refuses when summary.json is not valid JSON"; else notok "invalid-json refusal (rc=$RC: $(cat "$T/stderr"))"; fi

# 93: qa_arm accepts scored: 3 with execution_failed: 2 (single-arm)
printf '{"attempt_lifecycle_counts": {"scored": 3, "execution_failed": 2, "evaluation_failed": 0}}' > "$T/qa-summary"
BEFORE="$(ledger_rows)"
run env FM_AGENT_SPEC="$T/cfg/spec.md" bash "$HERE/qa_arm.sh" 00 "$T/arms/00-baseline.yaml" --profile "$T/cfg/qa/profile.yaml"
rm -f "$T/qa-summary"
if [ "$RC" = 0 ] && [ "$(ledger_rows)" = "$((BEFORE + 1))" ]; then
  ok "qa_arm accepts scored: 3 with execution_failed: 2"; else notok "scored-3 accept (rc=$RC: $(cat "$T/stderr"))"; fi

# 94: qa_arm --sweep refuses scored: 0 with no ledger row; then the same arm with the next
# --run and the default summary (scored: 3) succeeds and adds one row
printf '{"attempt_lifecycle_counts": {"scored": 0, "execution_failed": 0, "evaluation_failed": 0}}' > "$T/qa-summary"
BEFORE="$(ledger_rows)"
run bash "$HERE/qa_arm.sh" --sweep "$SW/configs" --stack r0 --arm fasrc-docs-r0b-icl --run 7
RC94="$RC"; STDERR94="$(cat "$T/stderr")"; ROWS94="$(ledger_rows)"
rm -f "$T/qa-summary"
run bash "$HERE/qa_arm.sh" --sweep "$SW/configs" --stack r0 --arm fasrc-docs-r0b-icl --run 8
if [ "$RC94" = 2 ] && printf '%s' "$STDERR94" | grep -q 'summary.json' && printf '%s' "$STDERR94" | grep -q 'NOT recorded' \
   && [ "$ROWS94" = "$BEFORE" ] && [ "$RC" = 0 ] && [ "$(ledger_rows)" = "$((BEFORE + 1))" ]; then
  ok "qa_arm --sweep refuses scored: 0 with no ledger row, then accepts the next run with a valid summary"; else notok "sweep scored refusal and accept (rc7=$RC94 rc8=$RC: $(cat "$T/stderr"))"; fi

# --- judge gates G11/G12 (judge offload, #733) -------------------------------------------
# A fresh campaign: every row of the shared ledger above records the legacy judge identity,
# and a recorded identity never equals it, so a judged run must start its own campaign.
JO="$T/out-judge"; mkdir -p "$JO/qa" "$ARCHI_DIR/archi-fm-judge"
printf '{"format":"qa-dataset-v2","items":[]}\n' > "$JO/qa/fasrc_ragas_queries.qa-v2.json"
run env FM_OUT="$JO" bash "$HERE/lock_campaign.sh" "$T/arms/00-baseline.yaml" --arms-dir "$T/arms" --qa-dataset "$JO/qa/fasrc_ragas_queries.qa-v2.json" --qa-profile "$T/cfg/qa/profile.yaml"
run env FM_OUT="$JO" RAGAS_ENV_FILE="$T/judge.env" bash "$HERE/run_arm.sh" 00 "$T/arms/00-baseline.yaml" --stack fm-judge
judge_rows() { "$FM_PYTHON" -c "import json,sys,os; p=sys.argv[1]; print(len(json.load(open(p))) if os.path.exists(p) else 0)" "$JO/ledger.json"; }
judge_fields() { # $1 = artifact, $2 = judge_status, $3 = ragas_judge_identity_effective JSON
  "$FM_PYTHON" - "$1" "$2" "$3" <<'PY'
import json, sys
d = json.loads(open(sys.argv[1]).read().replace("NaN", "null"))
for arm in d["benchmarking_results"]:
    arm["judge_status"] = sys.argv[2]
    arm["ragas_judge_identity_effective"] = json.loads(sys.argv[3])
open(sys.argv[1], "w").write(json.dumps(d))
PY
}
SONNET_ID='{"provider": "huit_bedrock", "model": "sonnet", "base_url": null, "mode": null}'
JP="$JO/benchmarking-fm-judge-20260903_000030.json"

# 95: a pending artifact is refused, the judged file to wait for is named, nothing is written
artifact "$JP" '[]' def 5; judge_fields "$JP" pending null
BEFORE="$(judge_rows)"
run env FM_OUT="$JO" bash "$HERE/archive_run.sh" 00 1 "$T/arms/00-baseline.yaml" --stack fm-judge
if [ "$RC" = 2 ] && grep -q "G11 refused" "$T/stderr" && grep -qF "${JP%.json}.judged.json" "$T/stderr" \
   && [ "$(judge_rows)" = "$BEFORE" ] && [ ! -e "$JO/corpus-pin-fm-judge" ]; then
  ok "archive refuses a pending artifact and names the judged file"; else notok "archive G11 pending (rc=$RC: $(cat "$T/stderr"))"; fi

# 96: its judged file beside it is archived, and the row records the arm's judge identity
cp "$JP" "${JP%.json}.judged.json"; judge_fields "${JP%.json}.judged.json" scored "$SONNET_ID"
run env FM_OUT="$JO" bash "$HERE/archive_run.sh" 00 1 "$T/arms/00-baseline.yaml" --stack fm-judge
if [ "$RC" = 0 ] && "$FM_PYTHON" - "$JO/ledger.json" "${JP%.json}.judged.json" <<'PY'
import json, sys
e = json.load(open(sys.argv[1]))[-1]
assert e["kind"] == "ragas" and e["artifact"] == sys.argv[2], e
assert e["ragas_judge_identity_effective"]["model"] == "sonnet", e
PY
then ok "archive takes the judged file and records its judge identity"; else notok "archive G11 judged (rc=$RC: $(cat "$T/stderr"))"; fi

# 97: a later run scored by another judge is refused with the field named; nothing is written
JQ="$JO/benchmarking-fm-judge-20260903_000031.json"
artifact "$JQ" '[]' def 5; judge_fields "$JQ" inline '{"provider": "huit_bedrock", "model": "haiku", "base_url": null, "mode": null}'
BEFORE="$(judge_rows)"
run env FM_OUT="$JO" bash "$HERE/archive_run.sh" 00 2 "$T/arms/00-baseline.yaml" --stack fm-judge
if [ "$RC" = 2 ] && grep -q "G12 refused" "$T/stderr" && grep -q "model (" "$T/stderr" && [ "$(judge_rows)" = "$BEFORE" ]; then
  ok "archive refuses a run whose judge differs from the campaign's rows"; else notok "archive G12 (rc=$RC: $(cat "$T/stderr"))"; fi

# 98: a fingerprint-read failure after qa in arm mode pages once and exits non-zero
touch "$T/fp-fail-after-qa"
: > "$T/mail.calls"; BEFORE="$(ledger_rows)"
run env FM_AGENT_SPEC="$T/cfg/spec.md" FM_PAGE_MAIL_TO=ops@example.org bash "$HERE/qa_arm.sh" 00 "$T/arms/00-baseline.yaml" --profile "$T/cfg/qa/profile.yaml"
rm -f "$T/fp-fail-after-qa" "$T/fp-broken"
if [ "$RC" != 0 ] && [ "$(grep -c '^ARGS:' "$T/mail.calls")" = 1 ] \
   && grep -q "ARGS: -s feature_matrix: stack fm-00 arm 00" "$T/mail.calls" \
   && [ "$(ledger_rows)" = "$BEFORE" ]; then
  ok "a fingerprint-read failure after qa in arm mode pages once and exits non-zero"; else notok "qa_arm arm trap on fingerprint fail (rc=$RC: $(cat "$T/mail.calls" "$T/stderr"))"; fi

# 99: a fingerprint-read failure after qa in qa_arm.sh --sweep pages exactly once
touch "$T/fp-fail-after-qa"
: > "$T/mail.calls"; BEFORE="$(ledger_rows)"
run env FM_PAGE_MAIL_TO=ops@example.org bash "$HERE/qa_arm.sh" --sweep "$SW/configs" --stack r0 --arm fasrc-docs-r0b-icl
rm -f "$T/fp-fail-after-qa" "$T/fp-broken"
if [ "$RC" != 0 ] && [ "$(grep -c '^ARGS:' "$T/mail.calls")" = 1 ] \
   && grep -q "ARGS: -s feature_matrix: stack r0 arm fasrc-docs-r0b-icl" "$T/mail.calls" \
   && [ "$(ledger_rows)" = "$BEFORE" ]; then
  ok "a fingerprint-read failure in qa_arm.sh --sweep pages exactly once"; else notok "qa_arm sweep trap on fingerprint fail (rc=$RC: $(cat "$T/mail.calls" "$T/stderr"))"; fi

# 100: a qa-score failure in qa_arm.sh --sweep exits non-zero and pages exactly once
touch "$T/qa-score-fail"
: > "$T/mail.calls"; BEFORE="$(ledger_rows)"
run env FM_PAGE_MAIL_TO=ops@example.org bash "$HERE/qa_arm.sh" --sweep "$SW/configs" --stack r0 --arm fasrc-docs-r0b-icl
STATUS100=$RC; rm -f "$T/qa-score-fail"
if [ "$STATUS100" != 0 ] && [ "$(grep -c '^ARGS:' "$T/mail.calls")" = 1 ] \
   && grep -q "ARGS: -s feature_matrix: stack r0 arm fasrc-docs-r0b-icl" "$T/mail.calls" \
   && [ "$(ledger_rows)" = "$BEFORE" ]; then
  ok "a qa-score failure in qa_arm.sh --sweep exits non-zero and pages exactly once"; else notok "qa_arm sweep trap on score fail (rc=$STATUS100: $(cat "$T/mail.calls" "$T/stderr"))"; fi

# 101: with FM_PAGE_MAIL_TO empty the same score failure sends no mail and exits with the same status
touch "$T/qa-score-fail"
: > "$T/mail.calls"; BEFORE="$(ledger_rows)"
run bash "$HERE/qa_arm.sh" --sweep "$SW/configs" --stack r0 --arm fasrc-docs-r0b-icl
STATUS101=$RC; rm -f "$T/qa-score-fail"
if [ "$STATUS101" = "$STATUS100" ] && [ ! -s "$T/mail.calls" ] \
   && [ "$(ledger_rows)" = "$BEFORE" ]; then
  ok "with FM_PAGE_MAIL_TO empty the score failure sends no mail and exits with the same status"; else notok "qa_arm sweep trap on score fail no-page (rc=$STATUS101 vs $STATUS100: $(cat "$T/mail.calls" "$T/stderr"))"; fi

# The line of the ledger-append command in lib.sh; checks 102 and 106 expect it in the page body.
LEDGER_LINE="$(grep -n 'FM_LEDGER="\$ledger" FM_ENTRY' "$HERE/lib.sh" | cut -d: -f1)"

# 102: a failed ledger append in qa_arm.sh arm mode pages once, and the body names the failed command and its file:line
: > "$T/mail.calls"; BEFORE="$(ledger_rows)"
FM_PYTHON="$T/bin/python-ledger-fail"
run env FM_AGENT_SPEC="$T/cfg/spec.md" FM_PAGE_MAIL_TO=ops@example.org bash "$HERE/qa_arm.sh" 00 "$T/arms/00-baseline.yaml" --profile "$T/cfg/qa/profile.yaml"
FM_PYTHON="$REAL_PY"
if [ "$RC" = 1 ] && [ "$(grep -c '^ARGS:' "$T/mail.calls")" = 1 ] \
   && grep -q "ARGS: -s feature_matrix: stack fm-00 arm 00: failed after long work (exit 1)" "$T/mail.calls" \
   && [[ "$LEDGER_LINE" =~ ^[0-9]+$ ]] && grep -q "qa_arm.sh exited 1 at lib.sh:$LEDGER_LINE: FM_LEDGER=" "$T/mail.calls" \
   && [ "$(ledger_rows)" = "$BEFORE" ]; then
  ok "a failed ledger append in qa_arm.sh arm mode pages once and names the failed command"; else notok "qa_arm ledger-fail page (rc=$RC: $(cat "$T/mail.calls" "$T/stderr"))"; fi

# 103: a QA run that scored nothing pages once through the failure trap, and the body carries the refusal
printf '{"attempt_lifecycle_counts": {"scored": 0, "execution_failed": 0, "evaluation_failed": 0}}' > "$T/qa-summary"
: > "$T/mail.calls"; BEFORE="$(ledger_rows)"
run env FM_AGENT_SPEC="$T/cfg/spec.md" FM_PAGE_MAIL_TO=ops@example.org bash "$HERE/qa_arm.sh" 00 "$T/arms/00-baseline.yaml" --profile "$T/cfg/qa/profile.yaml"
rm -f "$T/qa-summary"
if [ "$RC" = 2 ] && grep -q 'QA run scored nothing' "$T/stderr" && [ "$(grep -c '^ARGS:' "$T/mail.calls")" = 1 ] \
   && grep -q "ARGS: -s feature_matrix: stack fm-00 arm 00: failed after long work (exit 2)" "$T/mail.calls" \
   && grep -q "qa_arm.sh exited 2: feature_matrix: QA run scored nothing" "$T/mail.calls" \
   && [ "$(ledger_rows)" = "$BEFORE" ]; then
  ok "a QA run that scored nothing pages once with the refusal in the body"; else notok "qa_arm scored-0 page (rc=$RC: $(cat "$T/mail.calls" "$T/stderr"))"; fi

# signal launcher (checks 104-105): starts the command in its own session (its own process
# group), waits for the ready file, signals the whole group, and prints the wait status
# (negative = killed by that signal) and whether any process of the group was left.
cat > "$T/bin/signal-launch.py" <<'PY'
import os, signal, subprocess, sys, time
signame, ready, out, err, cmd = sys.argv[1], sys.argv[2], sys.argv[3], sys.argv[4], sys.argv[5:]
p = subprocess.Popen(cmd, start_new_session=True, stdout=open(out, "w"), stderr=open(err, "w"),
                     preexec_fn=lambda: signal.signal(signal.SIGINT, signal.SIG_DFL))
deadline = time.monotonic() + 30
while not os.path.exists(ready) and p.poll() is None and time.monotonic() < deadline:
    time.sleep(0.05)
if p.poll() is None:
    os.killpg(p.pid, getattr(signal, "SIG" + signame))
try:
    rc = p.wait(timeout=30)
except subprocess.TimeoutExpired:
    rc = "hung"
try:
    os.killpg(p.pid, signal.SIGKILL)
    left = "leftover"
except ProcessLookupError:
    left = "clean"
print(rc, left)
PY

# 104-105: a SIGTERM or SIGHUP to qa_arm.sh arm mode during the QA run pages once, and the
# wrapper then dies of that signal (so a calling shell sees a signal death, not an exit)
for SIGCASE in "104 TERM 143 -15" "105 HUP 129 -1" "112 INT 130 -2"; do
  read -r N SIG CODE WANT <<<"$SIGCASE"
  touch "$T/qa-slow"; rm -f "$T/qa-started"
  : > "$T/mail.calls"; BEFORE="$(ledger_rows)"
  OUT="$(env FM_AGENT_SPEC="$T/cfg/spec.md" FM_PAGE_MAIL_TO=ops@example.org "$REAL_PY" "$T/bin/signal-launch.py" "$SIG" "$T/qa-started" "$T/stdout" "$T/stderr" bash "$HERE/qa_arm.sh" 00 "$T/arms/00-baseline.yaml" --profile "$T/cfg/qa/profile.yaml")"
  rm -f "$T/qa-slow" "$T/qa-started"
  if [ "$OUT" = "$WANT clean" ] && [ "$(grep -c '^ARGS:' "$T/mail.calls")" = 1 ] \
     && grep -q "ARGS: -s feature_matrix: stack fm-00 arm 00: failed after long work (exit $CODE)" "$T/mail.calls" \
     && [ "$(ledger_rows)" = "$BEFORE" ]; then
    ok "a SIG$SIG during the QA run pages once and the wrapper dies of SIG$SIG ($N)"; else notok "qa_arm SIG$SIG page ($N: launcher=$OUT: $(cat "$T/mail.calls" "$T/stderr"))"; fi
done

# 106: a failed ledger append in archive_run.sh arm mode pages once and leaves no pin
mkdir -p "$ARCHI_DIR/archi-fm-pin624"
run env RAGAS_ENV_FILE="$T/judge.env" bash "$HERE/run_arm.sh" 00 "$T/arms/00-baseline.yaml" --stack fm-pin624
artifact "$FM_OUT/benchmarking-fm-pin624-20260903_000040.json" '[]' pin624 5
: > "$T/mail.calls"; BEFORE="$(ledger_rows)"
FM_PYTHON="$T/bin/python-ledger-fail"
run env FM_PAGE_MAIL_TO=ops@example.org bash "$HERE/archive_run.sh" 00 1 "$T/arms/00-baseline.yaml" --stack fm-pin624
FM_PYTHON="$REAL_PY"
if [ "$RC" = 1 ] && [ "$(grep -c '^ARGS:' "$T/mail.calls")" = 1 ] \
   && grep -q "ARGS: -s feature_matrix: stack fm-pin624 arm 00: failed after long work (exit 1)" "$T/mail.calls" \
   && [[ "$LEDGER_LINE" =~ ^[0-9]+$ ]] && grep -q "archive_run.sh exited 1 at lib.sh:$LEDGER_LINE: FM_LEDGER=" "$T/mail.calls" \
   && [ ! -e "$FM_OUT/corpus-pin-fm-pin624" ] && [ "$(ledger_rows)" = "$BEFORE" ]; then
  ok "a failed ledger append in archive_run.sh pages once and leaves no pin"; else notok "archive ledger-fail page (rc=$RC: $(cat "$T/mail.calls" "$T/stderr"))"; fi

# 107: "nothing archived" (no artifact) with paging on still sends nothing: it is a precondition
mkdir -p "$ARCHI_DIR/archi-fm-noart"
run env RAGAS_ENV_FILE="$T/judge.env" bash "$HERE/run_arm.sh" 00 "$T/arms/00-baseline.yaml" --stack fm-noart
: > "$T/mail.calls"
run env FM_PAGE_MAIL_TO=ops@example.org bash "$HERE/archive_run.sh" 00 1 "$T/arms/00-baseline.yaml" --stack fm-noart
if [ "$RC" = 2 ] && grep -q "nothing archived for stack fm-noart" "$T/stderr" && [ ! -s "$T/mail.calls" ]; then
  ok "no artifact with paging on sends nothing"; else notok "no-artifact no-page (rc=$RC: $(cat "$T/mail.calls" "$T/stderr"))"; fi

# 108: a precondition refusal in qa_arm.sh arm mode (agent spec not found) with paging on sends nothing
: > "$T/mail.calls"
run env FM_AGENT_SPEC="$T/cfg/no-such-spec.md" FM_PAGE_MAIL_TO=ops@example.org bash "$HERE/qa_arm.sh" 00 "$T/arms/00-baseline.yaml" --profile "$T/cfg/qa/profile.yaml"
if [ "$RC" = 2 ] && grep -q "agent spec not found" "$T/stderr" && [ ! -s "$T/mail.calls" ]; then
  ok "a missing agent spec in qa_arm.sh with paging on sends nothing"; else notok "qa_arm missing-spec no-page (rc=$RC: $(cat "$T/mail.calls" "$T/stderr"))"; fi

# 109: the last precondition before the qa_arm.sh arm point (output dir exists) with paging on sends nothing
: > "$T/mail.calls"
run env FM_AGENT_SPEC="$T/cfg/spec.md" FM_PAGE_MAIL_TO=ops@example.org bash "$HERE/qa_arm.sh" 00 "$T/arms/00-baseline.yaml" --profile "$T/cfg/qa/profile.yaml" --run 1
if [ "$RC" = 2 ] && grep -q "output dir exists" "$T/stderr" && [ ! -s "$T/mail.calls" ]; then
  ok "an existing output dir in qa_arm.sh with paging on sends nothing"; else notok "qa_arm outdir-exists no-page (rc=$RC: $(cat "$T/mail.calls" "$T/stderr"))"; fi

# 110: an arm missing from the sweep lock in qa_arm.sh --sweep with paging on sends nothing
: > "$T/mail.calls"
run env FM_PAGE_MAIL_TO=ops@example.org bash "$HERE/qa_arm.sh" --sweep "$SW/configs" --stack r0 --arm no-such-arm
if [ "$RC" = 2 ] && grep -q "not in the sweep lock" "$T/stderr" && [ ! -s "$T/mail.calls" ]; then
  ok "an arm missing from the sweep lock with paging on sends nothing"; else notok "qa_arm sweep bad-arm no-page (rc=$RC: $(cat "$T/mail.calls" "$T/stderr"))"; fi

# 111: archive_run.sh --sweep on a stack with no sweep lock, with paging on, sends nothing
: > "$T/mail.calls"
run env FM_PAGE_MAIL_TO=ops@example.org bash "$HERE/archive_run.sh" --sweep "$SW/configs" --stack r0-noart --run 1
if [ "$RC" = 2 ] && grep -q "no sweep lock" "$T/stderr" && [ ! -s "$T/mail.calls" ]; then
  ok "archive_run.sh --sweep with no sweep lock and paging on sends nothing"; else notok "archive sweep no-lock no-page (rc=$RC: $(cat "$T/mail.calls" "$T/stderr"))"; fi
# --- #677: a retry after a failed pin write finishes the pin -----------------------------
A80="$FM_OUT/benchmarking-fm-pin80-20260903_000023.json"
pin80_rows() { "$FM_PYTHON" -c "import json,sys; print(sum(1 for e in json.load(open(sys.argv[1])) if e.get('kind')=='ragas' and e.get('stack')=='fm-pin80'))" "$FM_OUT/ledger.json"; }

# 113: check 80 left a durable ledger row and no pin. The same archive, retried with the
# real python, finishes the pin write and exits 0; it appends no second row for the run.
ROWS_BEFORE="$(ledger_rows)"
run bash "$HERE/archive_run.sh" 00 1 "$T/arms/00-baseline.yaml" --stack fm-pin80
if [ "$RC" = 0 ] && grep -q 'repaired the corpus pin for fm-pin80' "$T/stdout" && ! grep -q 'archived arm' "$T/stdout" \
   && [ "$(cat "$FM_OUT/corpus-pin-fm-pin80" 2>/dev/null)" = sha256:pin80 ] && [ "$(ledger_rows)" = "$ROWS_BEFORE" ] \
   && [ "$(pin80_rows)" = 1 ] && ! compgen -G "$FM_OUT/corpus-pin-fm-pin80.tmp.*" >/dev/null; then
  ok "a retry after a failed pin write finishes the pin and exits 0"; else notok "pin repair on retry (rc=$RC: $(cat "$T/stdout" "$T/stderr"))"; fi

# 114: the run is complete now, so a second archive of it is still refused as a duplicate
ROWS_BEFORE="$(ledger_rows)"
run bash "$HERE/archive_run.sh" 00 1 "$T/arms/00-baseline.yaml" --stack fm-pin80
if [ "$RC" != 0 ] && grep -q 'already archived' "$T/stderr" && ! grep -q 'repaired' "$T/stdout" \
   && [ "$(ledger_rows)" = "$ROWS_BEFORE" ] && [ "$(cat "$FM_OUT/corpus-pin-fm-pin80" 2>/dev/null)" = sha256:pin80 ]; then
  ok "a second archive of a complete run is still refused"; else notok "complete-run refusal (rc=$RC: $(cat "$T/stdout" "$T/stderr"))"; fi

# 115-117 remove the pin and change one thing the repair checks; each retry must be refused
# and must write no pin. The ledger and the artifact are restored after each check.
cp "$FM_OUT/ledger.json" "$T/ledger.677"; cp -p "$A80" "$T/artifact.677"
rm -f "$FM_OUT/corpus-pin-fm-pin80"

# 115: a row written before #677 has no artifact_sha256, so it cannot prove the file is the same
"$FM_PYTHON" -c "import json,sys; p=sys.argv[1]; rows=json.load(open(p)); [e.pop('artifact_sha256', None) for e in rows if e.get('stack')=='fm-pin80']; json.dump(rows, open(p, 'w'), indent=1)" "$FM_OUT/ledger.json"
run bash "$HERE/archive_run.sh" 00 1 "$T/arms/00-baseline.yaml" --stack fm-pin80
cp "$T/ledger.677" "$FM_OUT/ledger.json"
if [ "$RC" != 0 ] && grep -q 'already archived' "$T/stderr" && [ ! -e "$FM_OUT/corpus-pin-fm-pin80" ]; then
  ok "a row with no artifact_sha256 is not repaired"; else notok "legacy-row repair guard (rc=$RC: $(cat "$T/stdout" "$T/stderr"))"; fi

# 116: a later ragas row on the stack means the pin may have moved since; not repaired
"$FM_PYTHON" -c "import json,sys; p=sys.argv[1]; rows=json.load(open(p)); rows.append({'kind': 'ragas', 'arm': '00', 'stack': 'fm-pin80', 'run': 2, 'artifact': 'later.json', 'corpus_fingerprint': 'sha256:pin80'}); json.dump(rows, open(p, 'w'), indent=1)" "$FM_OUT/ledger.json"
run bash "$HERE/archive_run.sh" 00 1 "$T/arms/00-baseline.yaml" --stack fm-pin80
cp "$T/ledger.677" "$FM_OUT/ledger.json"
if [ "$RC" != 0 ] && grep -q 'already archived' "$T/stderr" && [ ! -e "$FM_OUT/corpus-pin-fm-pin80" ]; then
  ok "a row that is not the stack's newest ragas row is not repaired"; else notok "newest-row repair guard (rc=$RC: $(cat "$T/stdout" "$T/stderr"))"; fi

# 117: the artifact's bytes changed since its row was written (same path, another sha256)
printf '\n' >> "$A80"
run bash "$HERE/archive_run.sh" 00 1 "$T/arms/00-baseline.yaml" --stack fm-pin80
cp -p "$T/artifact.677" "$A80"
if [ "$RC" != 0 ] && grep -q 'already archived' "$T/stderr" && [ ! -e "$FM_OUT/corpus-pin-fm-pin80" ]; then
  ok "an artifact whose bytes changed is not repaired"; else notok "artifact-digest repair guard (rc=$RC: $(cat "$T/stdout" "$T/stderr"))"; fi

# 118: a pin that holds another value was not left by a failed first-pin write; it is kept
printf 'sha256:other\n' > "$FM_OUT/corpus-pin-fm-pin80"
run bash "$HERE/archive_run.sh" 00 1 "$T/arms/00-baseline.yaml" --stack fm-pin80
if [ "$RC" != 0 ] && grep -q 'already archived' "$T/stderr" && [ "$(cat "$FM_OUT/corpus-pin-fm-pin80")" = sha256:other ]; then
  ok "a pin that holds another value is not overwritten"; else notok "other-pin repair guard (rc=$RC: $(cat "$T/stdout" "$T/stderr"))"; fi
rm -f "$FM_OUT/corpus-pin-fm-pin80"

# 119-120: a closing-baseline re-pin (--new-corpus) whose pin write fails after the ledger
# append leaves the old pin in place. A fresh stack: run 1 pins p119a; then a fresh deploy
# and a run-2 re-pin to p119b that fails at the pin write (check 80's shim).
mkdir -p "$ARCHI_DIR/archi-fm-pin119"
run env RAGAS_ENV_FILE="$T/judge.env" bash "$HERE/run_arm.sh" 00 "$T/arms/00-baseline.yaml" --stack fm-pin119
artifact "$FM_OUT/benchmarking-fm-pin119-20260903_000040.json" '[]' p119a 5
run bash "$HERE/archive_run.sh" 00 1 "$T/arms/00-baseline.yaml" --stack fm-pin119
R1=$RC
run env RAGAS_ENV_FILE="$T/judge.env" bash "$HERE/run_arm.sh" 00 "$T/arms/00-baseline.yaml" --stack fm-pin119
rm -f "$FM_OUT"/benchmarking-fm-pin119-*.json
artifact "$FM_OUT/benchmarking-fm-pin119-20260903_000041.json" '[]' p119b 5
FM_PYTHON="$T/bin/python-pin-fail"
run bash "$HERE/archive_run.sh" 00 2 "$T/arms/00-baseline.yaml" --stack fm-pin119 --new-corpus
FM_PYTHON="$REAL_PY"
R2=$RC
if [ -f "$FM_OUT" ]; then rm -f "$FM_OUT"; mv "$FM_OUT.moved" "$FM_OUT"; fi

# 119: the retry without --new-corpus is refused: moving an existing pin needs the flag
run bash "$HERE/archive_run.sh" 00 2 "$T/arms/00-baseline.yaml" --stack fm-pin119
if [ "$R1" = 0 ] && [ "$R2" != 0 ] && [ "$RC" != 0 ] && grep -q 'already archived' "$T/stderr" \
   && [ "$(cat "$FM_OUT/corpus-pin-fm-pin119" 2>/dev/null)" = sha256:p119a ]; then
  ok "a re-pin retry without --new-corpus is refused and keeps the old pin"; else notok "re-pin repair needs --new-corpus (r1=$R1 r2=$R2 rc=$RC: $(cat "$T/stdout" "$T/stderr"))"; fi

# 120: the same retry with --new-corpus finishes the re-pin and exits 0
ROWS_BEFORE="$(ledger_rows)"
run bash "$HERE/archive_run.sh" 00 2 "$T/arms/00-baseline.yaml" --stack fm-pin119 --new-corpus
if [ "$RC" = 0 ] && grep -q 'repaired the corpus pin for fm-pin119' "$T/stdout" \
   && [ "$(cat "$FM_OUT/corpus-pin-fm-pin119" 2>/dev/null)" = sha256:p119b ] && [ "$(ledger_rows)" = "$ROWS_BEFORE" ]; then
  ok "a re-pin retry with --new-corpus finishes the re-pin"; else notok "re-pin repair (rc=$RC: $(cat "$T/stdout" "$T/stderr"))"; fi

# --- #817: a signal to the wrapper's own PID stops the QA run at once --------------------
# PID-only launcher (checks 121-127): like signal-launch.py, but the signal goes to the
# wrapper's own PID only (os.kill, not os.killpg), and the wait is bounded at 5 s, so a
# wrapper that handles the signal only when its QA run ends prints `hung leftover`.
cat > "$T/bin/signal-launch-pid.py" <<'PY'
import os, signal, subprocess, sys, time
signame, ready, out, err, cmd = sys.argv[1], sys.argv[2], sys.argv[3], sys.argv[4], sys.argv[5:]
p = subprocess.Popen(cmd, start_new_session=True, stdout=open(out, "w"), stderr=open(err, "w"),
                     preexec_fn=lambda: signal.signal(signal.SIGINT, signal.SIG_DFL))
deadline = time.monotonic() + 30
while not os.path.exists(ready) and p.poll() is None and time.monotonic() < deadline:
    time.sleep(0.05)
if p.poll() is None:
    os.kill(p.pid, getattr(signal, "SIG" + signame))
try:
    rc = p.wait(timeout=5)
except subprocess.TimeoutExpired:
    rc = "hung"
try:
    os.killpg(p.pid, signal.SIGKILL)
    left = "leftover"
except ProcessLookupError:
    left = "clean"
print(rc, left)
PY

# Repeated group launcher (check 128): like signal-launch.py, but the signal goes to the whole
# group twice, 200 ms apart, and the wait is bounded at 5 s, so a wrapper whose KILL watchdog
# the second signal cancelled prints `hung leftover`.
cat > "$T/bin/signal-launch-pg2.py" <<'PY'
import os, signal, subprocess, sys, time
signame, ready, out, err, cmd = sys.argv[1], sys.argv[2], sys.argv[3], sys.argv[4], sys.argv[5:]
p = subprocess.Popen(cmd, start_new_session=True, stdout=open(out, "w"), stderr=open(err, "w"),
                     preexec_fn=lambda: signal.signal(signal.SIGINT, signal.SIG_DFL))
deadline = time.monotonic() + 30
while not os.path.exists(ready) and p.poll() is None and time.monotonic() < deadline:
    time.sleep(0.05)
for _ in range(2):
    if p.poll() is None:
        os.killpg(p.pid, getattr(signal, "SIG" + signame))
        time.sleep(0.2)
try:
    rc = p.wait(timeout=5)
except subprocess.TimeoutExpired:
    rc = "hung"
try:
    os.killpg(p.pid, signal.SIGKILL)
    left = "leftover"
except ProcessLookupError:
    left = "clean"
print(rc, left)
PY

# Disposition launcher (check 129): one signal to the wrapper's PID, then 0.5 s later the
# wrapper's own SigIgn mask from /proc: `ignored` when HUP (bit 0), INT (bit 1) and TERM
# (bit 14) are all ignored, `caught` otherwise. Then the same bounded wait and group check.
cat > "$T/bin/signal-launch-sigign.py" <<'PY'
import os, signal, subprocess, sys, time
signame, ready, out, err, cmd = sys.argv[1], sys.argv[2], sys.argv[3], sys.argv[4], sys.argv[5:]
p = subprocess.Popen(cmd, start_new_session=True, stdout=open(out, "w"), stderr=open(err, "w"),
                     preexec_fn=lambda: signal.signal(signal.SIGINT, signal.SIG_DFL))
deadline = time.monotonic() + 30
while not os.path.exists(ready) and p.poll() is None and time.monotonic() < deadline:
    time.sleep(0.05)
if p.poll() is None:
    os.kill(p.pid, getattr(signal, "SIG" + signame))
time.sleep(0.5)
disposition = "gone"
want = (1 << 0) | (1 << 1) | (1 << 14)
try:
    with open(f"/proc/{p.pid}/status") as status:
        for line in status:
            if line.startswith("SigIgn:"):
                mask = int(line.split()[1], 16)
                disposition = "ignored" if mask & want == want else "caught"
except FileNotFoundError:
    pass
try:
    rc = p.wait(timeout=5)
except subprocess.TimeoutExpired:
    rc = "hung"
try:
    os.killpg(p.pid, signal.SIGKILL)
    left = "leftover"
except ProcessLookupError:
    left = "clean"
print(rc, left, disposition)
PY

# 121-123: a SIGTERM, SIGHUP or SIGINT sent only to qa_arm.sh's own PID during the QA run
# stops the run at once: one page within 5 s that names the command and the signal, the
# wrapper dies of that signal, and no process of the wrapper's group is left
for SIGCASE in "121 TERM 143 -15" "122 HUP 129 -1" "123 INT 130 -2"; do
  read -r N SIG CODE WANT <<<"$SIGCASE"
  touch "$T/qa-slow"; rm -f "$T/qa-started"
  : > "$T/mail.calls"; BEFORE="$(ledger_rows)"
  OUT="$(env FM_AGENT_SPEC="$T/cfg/spec.md" FM_PAGE_MAIL_TO=ops@example.org "$REAL_PY" "$T/bin/signal-launch-pid.py" "$SIG" "$T/qa-started" "$T/stdout" "$T/stderr" bash "$HERE/qa_arm.sh" 00 "$T/arms/00-baseline.yaml" --profile "$T/cfg/qa/profile.yaml")"
  rm -f "$T/qa-slow" "$T/qa-started"
  if [ "$OUT" = "$WANT clean" ] && [ "$(grep -c '^ARGS:' "$T/mail.calls")" = 1 ] \
     && grep -q "ARGS: -s feature_matrix: stack fm-00 arm 00: failed after long work (exit $CODE)" "$T/mail.calls" \
     && grep -q "qa_arm.sh exited $CODE: .*archi qa .* stopped by SIG$SIG" "$T/mail.calls" \
     && [ "$(ledger_rows)" = "$BEFORE" ]; then
    ok "a SIG$SIG sent only to the wrapper's PID stops the QA run at once and pages once ($N)"; else notok "qa_arm SIG$SIG pid-only ($N: launcher=$OUT: $(cat "$T/mail.calls" "$T/stderr"))"; fi
done

# 124: a QA command that exits 1 (no signal) keeps its status: the wrapper exits 1 and pages
# once, and the body names the command and its status
touch "$T/qa-fail"
: > "$T/mail.calls"; BEFORE="$(ledger_rows)"
run env FM_AGENT_SPEC="$T/cfg/spec.md" FM_PAGE_MAIL_TO=ops@example.org bash "$HERE/qa_arm.sh" 00 "$T/arms/00-baseline.yaml" --profile "$T/cfg/qa/profile.yaml"
STATUS124=$RC; rm -f "$T/qa-fail"
if [ "$STATUS124" = 1 ] && [ "$(grep -c '^ARGS:' "$T/mail.calls")" = 1 ] \
   && grep -q "ARGS: -s feature_matrix: stack fm-00 arm 00: failed after long work (exit 1)" "$T/mail.calls" \
   && grep -q "qa_arm.sh exited 1: .*archi qa .* exited 1" "$T/mail.calls" \
   && [ "$(ledger_rows)" = "$BEFORE" ]; then
  ok "a QA command that exits 1 keeps its status and pages once with the command in the body"; else notok "qa_arm child exit status (rc=$STATUS124: $(cat "$T/mail.calls" "$T/stderr"))"; fi

# 125: with FM_PAGE_MAIL_TO empty the same failure sends no mail and exits 1
touch "$T/qa-fail"
: > "$T/mail.calls"; BEFORE="$(ledger_rows)"
run env FM_AGENT_SPEC="$T/cfg/spec.md" bash "$HERE/qa_arm.sh" 00 "$T/arms/00-baseline.yaml" --profile "$T/cfg/qa/profile.yaml"
STATUS125=$RC; rm -f "$T/qa-fail"
if [ "$STATUS125" = 1 ] && [ ! -s "$T/mail.calls" ] && [ "$(ledger_rows)" = "$BEFORE" ]; then
  ok "with FM_PAGE_MAIL_TO empty the failing QA command sends no mail and exits 1"; else notok "qa_arm child exit no-page (rc=$STATUS125: $(cat "$T/mail.calls" "$T/stderr"))"; fi

# 126: a SIGTERM sent only to the PID of qa_arm.sh --sweep during `qa run` stops it at once
touch "$T/qa-slow"; rm -f "$T/qa-started"
: > "$T/mail.calls"; BEFORE="$(ledger_rows)"
OUT="$(env FM_PAGE_MAIL_TO=ops@example.org "$REAL_PY" "$T/bin/signal-launch-pid.py" TERM "$T/qa-started" "$T/stdout" "$T/stderr" bash "$HERE/qa_arm.sh" --sweep "$SW/configs" --stack r0 --arm fasrc-docs-r0b-icl)"
rm -f "$T/qa-slow" "$T/qa-started"
if [ "$OUT" = "-15 clean" ] && [ "$(grep -c '^ARGS:' "$T/mail.calls")" = 1 ] \
   && grep -q "ARGS: -s feature_matrix: stack r0 arm fasrc-docs-r0b-icl: failed after long work (exit 143)" "$T/mail.calls" \
   && grep -q "qa_arm.sh exited 143: .*archi qa run .* stopped by SIGTERM" "$T/mail.calls" \
   && [ "$(ledger_rows)" = "$BEFORE" ]; then
  ok "a SIGTERM sent only to the PID of qa_arm.sh --sweep during qa run stops it at once and pages once"; else notok "qa_arm sweep SIGTERM pid-only (launcher=$OUT: $(cat "$T/mail.calls" "$T/stderr"))"; fi

# 127: a QA command that ignores SIGTERM is killed after FM_CHILD_GRACE seconds, and the
# wrapper still pages once (the body says so) and dies of SIGTERM within 5 s
touch "$T/qa-slow-noterm"; rm -f "$T/qa-started"
: > "$T/mail.calls"; BEFORE="$(ledger_rows)"
OUT="$(env FM_AGENT_SPEC="$T/cfg/spec.md" FM_PAGE_MAIL_TO=ops@example.org FM_CHILD_GRACE=1 "$REAL_PY" "$T/bin/signal-launch-pid.py" TERM "$T/qa-started" "$T/stdout" "$T/stderr" bash "$HERE/qa_arm.sh" 00 "$T/arms/00-baseline.yaml" --profile "$T/cfg/qa/profile.yaml")"
rm -f "$T/qa-slow-noterm" "$T/qa-started"
if [ "$OUT" = "-15 clean" ] && [ "$(grep -c '^ARGS:' "$T/mail.calls")" = 1 ] \
   && grep -q "ARGS: -s feature_matrix: stack fm-00 arm 00: failed after long work (exit 143)" "$T/mail.calls" \
   && grep -q "qa_arm.sh exited 143: .*archi qa .* killed after 1s (SIGTERM ignored)" "$T/mail.calls" \
   && [ "$(ledger_rows)" = "$BEFORE" ]; then
  ok "a QA command that ignores SIGTERM is killed after the grace period and the wrapper pages once"; else notok "qa_arm grace kill (launcher=$OUT: $(cat "$T/mail.calls" "$T/stderr"))"; fi

# 128: a second SIGTERM to the whole process group 200 ms after the first, during the grace
# period, does not cancel the KILL watchdog: the run is still killed after FM_CHILD_GRACE
# seconds, the wrapper pages once and dies of SIGTERM within 5 s (Codex round 2 on PR #823)
touch "$T/qa-slow-noterm"; rm -f "$T/qa-started"
: > "$T/mail.calls"; BEFORE="$(ledger_rows)"
OUT="$(env FM_AGENT_SPEC="$T/cfg/spec.md" FM_PAGE_MAIL_TO=ops@example.org FM_CHILD_GRACE=1 "$REAL_PY" "$T/bin/signal-launch-pg2.py" TERM "$T/qa-started" "$T/stdout" "$T/stderr" bash "$HERE/qa_arm.sh" 00 "$T/arms/00-baseline.yaml" --profile "$T/cfg/qa/profile.yaml")"
rm -f "$T/qa-slow-noterm" "$T/qa-started"
if [ "$OUT" = "-15 clean" ] && [ "$(grep -c '^ARGS:' "$T/mail.calls")" = 1 ] \
   && grep -q "ARGS: -s feature_matrix: stack fm-00 arm 00: failed after long work (exit 143)" "$T/mail.calls" \
   && grep -q "qa_arm.sh exited 143: .*archi qa .* killed after 1s (SIGTERM ignored)" "$T/mail.calls" \
   && [ "$(ledger_rows)" = "$BEFORE" ]; then
  ok "a repeated group SIGTERM during the grace period does not cancel the kill watchdog"; else notok "qa_arm grace kill under a repeated group SIGTERM (launcher=$OUT: $(cat "$T/mail.calls" "$T/stderr"))"; fi

# 129: while fm__stop_child waits out the grace period, the wrapper itself ignores HUP, INT
# and TERM (SigIgn in /proc/<pid>/status), so the KILL watchdog it forks inherits the ignore
# at the fork: a repeated group signal has no window in which to kill the watchdog before the
# watchdog's own trap runs (sync review round 4 on PR #823). The run still ends as in 127.
touch "$T/qa-slow-noterm"; rm -f "$T/qa-started"
: > "$T/mail.calls"; BEFORE="$(ledger_rows)"
OUT="$(env FM_AGENT_SPEC="$T/cfg/spec.md" FM_PAGE_MAIL_TO=ops@example.org FM_CHILD_GRACE=2 "$REAL_PY" "$T/bin/signal-launch-sigign.py" TERM "$T/qa-started" "$T/stdout" "$T/stderr" bash "$HERE/qa_arm.sh" 00 "$T/arms/00-baseline.yaml" --profile "$T/cfg/qa/profile.yaml")"
rm -f "$T/qa-slow-noterm" "$T/qa-started"
if [ "$OUT" = "-15 clean ignored" ] && [ "$(grep -c '^ARGS:' "$T/mail.calls")" = 1 ] \
   && grep -q "qa_arm.sh exited 143: .*archi qa .* killed after 2s (SIGTERM ignored)" "$T/mail.calls" \
   && [ "$(ledger_rows)" = "$BEFORE" ]; then
  ok "the wrapper ignores HUP, INT and TERM while the kill watchdog runs"; else notok "qa_arm wrapper disposition during the grace period (launcher=$OUT: $(cat "$T/mail.calls" "$T/stderr"))"; fi

# --- #824: a signal that arrives at the launch is processed once the PID is known ---------
# Self-signal launcher (check 130): like signal-launch-pid.py, but it sends no signal: the QA
# stub sends it to the wrapper itself. Waits for the ready file, then the same 5 s bounded
# wait and group check.
cat > "$T/bin/signal-launch-self.py" <<'PY'
import os, signal, subprocess, sys, time
ready, out, err, cmd = sys.argv[1], sys.argv[2], sys.argv[3], sys.argv[4:]
p = subprocess.Popen(cmd, start_new_session=True, stdout=open(out, "w"), stderr=open(err, "w"),
                     preexec_fn=lambda: signal.signal(signal.SIGINT, signal.SIG_DFL))
deadline = time.monotonic() + 30
while not os.path.exists(ready) and p.poll() is None and time.monotonic() < deadline:
    time.sleep(0.05)
try:
    rc = p.wait(timeout=5)
except subprocess.TimeoutExpired:
    rc = "hung"
try:
    os.killpg(p.pid, signal.SIGKILL)
    left = "leftover"
except ProcessLookupError:
    left = "clean"
print(rc, left)
PY

# 130: the QA stub sends SIGTERM to the wrapper's own PID as its first action (after it starts
# to ignore TERM), so the signal arrives as early in the launch as a real one can. It is
# processed once FM_CHILD_PID is known: the run is killed after FM_CHILD_GRACE seconds, the
# wrapper pages once (the body says so) and dies of SIGTERM within 5 s, and no process of the
# group is left. The window itself (between the launch and FM_CHILD_PID=$!) is microseconds
# wide, so the signal nearly always lands after it; the #824 mutant (`sleep 0.3` before that
# line, never committed) widens it, and on the pre-#824 code this check then prints
# `launcher=-15 leftover`: the wrapper paged with no PID to stop and the run outlived it.
touch "$T/qa-slow-selfterm"; rm -f "$T/qa-started"
: > "$T/mail.calls"; BEFORE="$(ledger_rows)"
OUT="$(env FM_AGENT_SPEC="$T/cfg/spec.md" FM_PAGE_MAIL_TO=ops@example.org FM_CHILD_GRACE=1 "$REAL_PY" "$T/bin/signal-launch-self.py" "$T/qa-started" "$T/stdout" "$T/stderr" bash "$HERE/qa_arm.sh" 00 "$T/arms/00-baseline.yaml" --profile "$T/cfg/qa/profile.yaml")"
rm -f "$T/qa-slow-selfterm" "$T/qa-started"
if [ "$OUT" = "-15 clean" ] && [ "$(grep -c '^ARGS:' "$T/mail.calls")" = 1 ] \
   && grep -q "ARGS: -s feature_matrix: stack fm-00 arm 00: failed after long work (exit 143)" "$T/mail.calls" \
   && grep -q "qa_arm.sh exited 143: .*archi qa .* killed after 1s (SIGTERM ignored)" "$T/mail.calls" \
   && [ "$(ledger_rows)" = "$BEFORE" ]; then
  ok "a SIGTERM sent to the wrapper's PID at the launch is processed once the PID is known"; else notok "qa_arm self-signal at launch (launcher=$OUT: $(cat "$T/mail.calls" "$T/stderr"))"; fi

# 131: the wrapper cancels the kill watchdog with USR1 once the command is gone. A USR1 that
# reaches the watchdog before its trap exists is lost (seen as checks 121-123 hanging for
# the whole grace period when the command died at once). `kill` drops every USR1 here, so
# the cancel never arrives: the watchdog must notice by itself that the command is gone,
# well inside the 10 s grace, and the fate must not read "killed after 10s".
T0=$SECONDS
OUT="$(FM_CHILD_GRACE=10 "$(command -v bash)" -c 'source "$1"
  kill() { [ "$1" = -USR1 ] && return 0; builtin kill "$@"; }
  sleep 30 & FM_CHILD_PID=$!; FM_CHILD_CMD="sleep 30"
  fm__stop_child TERM; printf "%s\n" "$FM_CHILD_FAILED"' _ "$HERE/lib.sh" 2>"$T/stderr")" && RC=0 || RC=$?
if [ "$RC" = 0 ] && [ $((SECONDS - T0)) -lt 5 ] && [ "$OUT" = "sleep 30 stopped by SIGTERM" ]; then
  ok "a lost cancel does not hold the wrapper for the grace period or misreport the command's fate"; else notok "lost watchdog cancel (rc=$RC after $((SECONDS - T0))s: $OUT $(cat "$T/stderr"))"; fi

printf '\n%d passed, %d failed\n' "$PASS" "$FAIL"
[ "$FAIL" = 0 ]
