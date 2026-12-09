# shellcheck shell=bash
# Source from the host updater under its shared lock, before NO_UPDATE.
# This file and the two Python helpers must live outside the mutable checkout.

_demo_checkpoint() {
    "${DEMO_SYSTEM_PYTHON:-/usr/bin/python3}" "$DEMO_HELPERS/update-sqlite.py" "$1" \
        --lock "$LOCK_FILE" --database "$DB_FILE" --state "$DEMO_STATE"
}

_demo_target() {
    "$PY" "$DEMO_HELPERS/update-sqlite.py" target \
        --lock "$LOCK_FILE" --database "$DB_FILE" --state "$DEMO_STATE"
}

_demo_identity() {
    local sha=$1 release="$WEB_RELEASES/$1-remote" version served path expected actual
    [[ "$(readlink -f -- "$CURRENT_RELEASE")" == "$release" ]] || return 1
    version=$(jq -er --arg sha "$sha" 'select(.buildSha == $sha) | .productVersion | select(type == "string" and length > 0)' "$release/build-info.json") || return 1
    for path in "$PUBLIC_BASE/build-info.json" "$PUBLIC_BASE/api/version" "${HEALTH_LOCAL%/api/capabilities}/api/version"; do
        served=$(curl -fsS --max-time 20 -H 'Cache-Control: no-cache' "$path?deploycheck=$sha" |
            jq -er --arg sha "$sha" 'select(.buildSha == $sha) | .productVersion') || return 1
        [[ "$served" == "$version" ]] || return 1
    done
    # Compare the actual public entry assets, not just the file names or a
    # version stamp. Do not trust asset URLs from remote HTML as file paths.
    served=$(grep -oE '/assets/[A-Za-z0-9_-]+\.(js|css)' "$release/index.html" | sort -u) || return 1
    [[ "$served" == *.js* ]] || return 1
    while IFS= read -r path; do
        expected=$(sha256sum "$release$path") || return 1
        actual=$(curl -fsS --max-time 20 "$PUBLIC_BASE$path" | sha256sum) || return 1
        [[ "${expected%% *}" == "${actual%% *}" ]] || return 1
    done <<< "$served"
    expected=$(sha256sum "$release/index.html") || return 1
    actual=$(curl -fsS --max-time 20 -H 'Cache-Control: no-cache' "$PUBLIC_BASE/?deploycheck=$sha" | sha256sum) || return 1
    [[ "${expected%% *}" == "${actual%% *}" ]]
}

_demo_config() {
    # Only fingerprints are stored. This also re-resolves the configured DB
    # using the selected runtime before either revision is allowed to start.
    local target
    target=$(_demo_target) || return 1
    printf '%s\n' "$target"
    sha256sum "$REPO/backend/.env.local" "$OPS_DIR/personal-overrides.json"
}

# Both host wrappers call this AFTER acquiring the same flock. The jobs
# interlock survives both a checkout rollback and removal of the HTTP gate.
demo_jobs_unblocked() {
    local pending="$DEMO_CHECKPOINT_DIR/pending" finishing="$DEMO_CHECKPOINT_DIR/finishing"
    if [[ ! -d "$DEMO_CHECKPOINT_DIR" || ! -x "$DEMO_CHECKPOINT_DIR" ||
        ! -x "${DB_FILE%/*}" || -e "$pending" || -L "$pending" ||
        -e "$finishing" || -L "$finishing" || -e "$DB_FILE.deploying" || -L "$DB_FILE.deploying" ]]; then
        log 'ABORT: unfinished Demo deployment; recovery required'
        return 2
    fi
}

demo_update_guard() {
    demo_jobs_unblocked || return $?
    if [[ "$DB_PROFILE" != public_demo ]] || [[ "$(systemctl is-active "$SERVICE" || true)" != active ]]; then
        log 'ABORT: invalid Demo profile or unfinished deployment; recovery required'
        return 2
    fi
}

_demo_verify_schema() {
    local expected verified
    expected=$("$PY" backend/scripts/schema_migrate.py head) || return $?
    verified=$("$PY" backend/scripts/schema_migrate.py verify --profile public_demo --config "$DEMO_PROFILE_PATH") || return $?
    printf '%s\n' "$verified"
    [[ -n "$expected" ]] && grep -Fxq "verify=ok revision=$expected" <<< "$verified"
}

_demo_stop() {
    local status
    sudo -n /usr/bin/systemctl stop "$SERVICE" || return $?
    status=$(systemctl is-active "$SERVICE" || true)
    [[ "$status" == inactive || "$status" == failed ]] || return 1
}

_demo_switch_old_frontend() {
    local target="$WEB_RELEASES/$OLD_SHA-remote" tmp="$WEB_RELEASES/.demo-rollback.$$"
    sha256sum --strict --quiet -c "$DEMO_STATE/frontend.sha256" || return $?
    ln -s -- "$target" "$tmp" || return $?
    if ! mv -Tf -- "$tmp" "$CURRENT_RELEASE"; then
        rm -f -- "$tmp"
        return 1
    fi
}

_demo_deploy() {
    STAGE=checkpoint
    _demo_checkpoint capture || return $?
    _demo_checkpoint freeze || return $?
    DEMO_FROZEN=1
    STAGE=merge
    git merge --ff-only "$NEW_SHA" || return $?
    [[ "$(git rev-parse HEAD)" == "$NEW_SHA" ]] || return 1
    # Do not start a revision that predates the write gate.
    [[ -f "$REPO/backend/app/fastapi/demo_deployment.py" ]] || return 1
    log "RESULT: merge PASS HEAD=$NEW_SHA"
    build_frontend || return $?

    STAGE=backend-runtime-checkpoint
    DEMO_PREVIOUS_VENV=$(mktemp -d "$REPO/backend/.demo-venv.XXXXXX") || return $?
    rmdir -- "$DEMO_PREVIOUS_VENV" || return $?
    mv -T -- "$REPO/backend/.venv" "$DEMO_PREVIOUS_VENV" || return $?
    DEMO_VENV_MOVED=1
    # The deployment venv contains absolute paths. Its original stays intact;
    # the disposable copy is used at the same path by the candidate.
    cp -a -- "$DEMO_PREVIOUS_VENV" "$REPO/backend/.venv" || return $?
    sync_backend_deps || return $?
    STAGE=config-identity
    _demo_config > "$DEMO_STATE/candidate.config" || return $?
    cmp -s "$DEMO_STATE/config.sha256" "$DEMO_STATE/candidate.config" || return 1

    STAGE=db-migration
    # Even a failed/partially committed migration can alter the DB.
    DEMO_MIGRATION_ATTEMPTED=1
    ASSET_DB_PROFILE=public_demo ASSET_DB_CONFIG_PATH="$DEMO_PROFILE_PATH" run_migration || return $?
    _demo_verify_schema || return $?
    _demo_checkpoint candidate-state || return $?

    restart_and_verify || return $?
    STAGE=write-gate
    local gate
    gate=$(curl -sS --max-time 12 -o /dev/null -D "$DEMO_STATE/gate.headers" -w '%{http_code}' \
        "${HEALTH_LOCAL%/api/capabilities}/healthz") || return $?
    [[ "$gate" == 503 ]] && grep -Eqi '^x-dap-demo-deployment:[[:space:]]*frozen[[:space:]]*$' "$DEMO_STATE/gate.headers" || return 1
    STAGE=publish-frontend
    publish_frontend_release "$NEW_SHA" || return $?
    STAGE=verify-identity
    _demo_identity "$NEW_SHA" || return $?
    STAGE=release-write-gate
    _demo_checkpoint clear || return $?
}

_demo_rollback() {
    _demo_stop || return $?
    # A freezer interrupted after open() may leave a marker without ever
    # returning success. clear checks its ownership before unlinking it.
    if [[ -e "$DB_FILE.deploying" || -L "$DB_FILE.deploying" ]]; then DEMO_FROZEN=1; fi
    if [[ "$DEMO_MIGRATION_ATTEMPTED" == 1 ]]; then
        _demo_checkpoint restore || return $?
    fi
    git reset --hard "$OLD_SHA" || return $?
    if [[ "$DEMO_VENV_MOVED" == 1 ]]; then
        rm -rf -- "$REPO/backend/.venv" || return $?
        mv -T -- "$DEMO_PREVIOUS_VENV" "$REPO/backend/.venv" || return $?
    fi
    _demo_config > "$DEMO_STATE/restored.config" || return $?
    cmp -s "$DEMO_STATE/config.sha256" "$DEMO_STATE/restored.config" || return 1
    if [[ "$DEMO_MIGRATION_ATTEMPTED" != 1 && -f "$DEMO_STATE/database.json" ]]; then
        _demo_checkpoint verify-old || return $?
    fi
    _demo_verify_schema || return $?
    _demo_switch_old_frontend || return $?
    if [[ "$DEMO_FROZEN" == 1 && ! -f "$REPO/backend/app/fastapi/demo_deployment.py" ]]; then
        # The original DB/source/runtime/asset proof is complete. A legacy
        # app opens writes on launch, so commit this restored state BEFORE
        # starting it. Never replay the pre-update snapshot after that point.
        _demo_checkpoint clear || return $?
        DEMO_FROZEN=0
        log 'ROLLBACK_STEP: restored legacy data committed before startup; do not replay checkpoint'
    fi
    if ! restart_and_verify || ! _demo_identity "$OLD_SHA"; then
        _demo_stop || log 'ROLLBACK_STEP: could not stop unverified service'
        return 1
    fi
    if [[ "$DEMO_FROZEN" == 1 ]]; then
        _demo_checkpoint clear || return $?
    fi
}

_demo_finish() {
    # Keep one interlock visible across a failed durability check. A crash
    # after removing a synced finishing marker may resurrect it (fail closed).
    mv -T -- "$DEMO_CHECKPOINT_DIR/pending" "$DEMO_CHECKPOINT_DIR/finishing" || return $?
    sync -f -- "$DEMO_CHECKPOINT_DIR" || return $?
    rmdir -- "$DEMO_CHECKPOINT_DIR/finishing" || return $?
    rm -rf -- "$DEMO_STATE" || log 'CLEANUP: could not remove completed checkpoint'
}

demo_update_with_rollback() {
    local DEMO_STATE DEMO_PREVIOUS_VENV='' DEMO_VENV_MOVED=0 DEMO_MIGRATION_ATTEMPTED=0 DEMO_FROZEN=0
    local failed_rc failed_stage DEMO_PROFILE_PATH
    [[ "$PY" == "$REPO/backend/.venv/bin/python" && ! -L "$REPO/backend/.venv" &&
       "$OLD_SHA" =~ ^[a-f0-9]{40}$ && "$NEW_SHA" =~ ^[a-f0-9]{40}$ &&
       ! -e "$DB_FILE.deploying" && ! -L "$DB_FILE.deploying" ]] || {
        log 'ABORT: unsupported runtime or unfinished deploy write gate'
        return 2
    }
    DEMO_STATE=$(mktemp -d "$DEMO_CHECKPOINT_DIR/update.XXXXXXXX") || return $?
    if ! _demo_identity "$OLD_SHA" || ! _demo_config > "$DEMO_STATE/config.sha256" ||
        ! (set -o pipefail; find "$WEB_RELEASES/$OLD_SHA-remote" -type f -print0 | sort -z | xargs -0 sha256sum) > "$DEMO_STATE/frontend.sha256"; then
        log 'ABORT: could not verify current deployment identity; no cutover'
        rm -rf -- "$DEMO_STATE" || log 'CLEANUP: could not remove rejected checkpoint'
        return 2
    fi
    if ! IFS= read -r DEMO_PROFILE_PATH < "$DEMO_STATE/config.sha256" || ! _demo_verify_schema; then
        log 'ABORT: could not verify current SQLite schema; no cutover'
        rm -rf -- "$DEMO_STATE" || log 'CLEANUP: could not remove rejected checkpoint'
        return 2
    fi
    log "CHECKPOINT: prior version and frontend verified old=$OLD_SHA checkpoint=${DEMO_STATE##*/}"
    # Make the jobs interlock durable before touching the service, even when
    # the HTTP marker later disappears with an uncertain commit outcome.
    mkdir -m 700 -- "$DEMO_CHECKPOINT_DIR/pending" || return $?
    sync -f -- "$DEMO_CHECKPOINT_DIR" || return 3
    if ! _demo_stop; then
        log 'FAILURE: stage=stop-service; no database or checkout changes'
        case "$(systemctl is-active "$SERVICE" || true)" in
            active) _demo_identity "$OLD_SHA" || return 3;;
            inactive|failed) restart_and_verify && _demo_identity "$OLD_SHA" || {
                log 'ROLLBACK_FAILED: old deployment did not recover after initial stop'
                return 3
            };;
            *) log 'ROLLBACK_FAILED: could not establish service state after initial stop'; return 3;;
        esac
        _demo_finish || return 3
        log 'ROLLBACK_SUCCEEDED: deployment_rc=1 old deployment was unchanged'
        return 1
    fi
    if _demo_deploy; then
        _demo_finish || { log 'COMMIT_UNCERTAIN: cannot finish the jobs interlock'; return 3; }
        if [[ "$DEMO_VENV_MOVED" == 1 ]]; then
            rm -rf -- "$DEMO_PREVIOUS_VENV" || log 'CLEANUP: could not remove previous venv'
        fi
        log "DEPLOYED: HEAD=$NEW_SHA OLD_SHA=$OLD_SHA NEW_SHA=$NEW_SHA"
        log 'STATUS: PASS'
        return 0
    else
        failed_rc=$? failed_stage=$STAGE
    fi
    log "FAILURE: stage=$failed_stage rc=$failed_rc"
    if [[ "$failed_stage" == release-write-gate && ! -e "$DB_FILE.deploying" && ! -L "$DB_FILE.deploying" ]]; then
        log "COMMIT_UNCERTAIN: write gate was removed; do not restore over a potentially writable DB; checkpoint=${DEMO_STATE##*/}"
        return 3
    fi
    if _demo_rollback; then
        _demo_finish || { log 'COMMIT_UNCERTAIN: cannot finish the jobs interlock after rollback'; return 3; }
        log "ROLLBACK_SUCCEEDED: deployment_rc=$failed_rc revision=$OLD_SHA"
        return "$failed_rc"
    fi
    log "ROLLBACK_FAILED: deployment_rc=$failed_rc stage=$failed_stage checkpoint=${DEMO_STATE##*/}"
    return 3
}
