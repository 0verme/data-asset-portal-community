# Linux disposable host fixture; invoked only by test_demo_update_rollback.py.
set -eu -o pipefail
HELPER=$1; ROOT=$2; DEMO_SYSTEM_PYTHON=$3; fault=$4
REPO=$ROOT/checkout; WEB_RELEASES=$ROOT/releases; OPS_DIR=$ROOT/ops
CURRENT_RELEASE=$WEB_RELEASES/current; DB_FILE=$ROOT/demo.sqlite
PY=$REPO/backend/.venv/bin/python; DEMO_CHECKPOINT_DIR=$ROOT/checkpoints
DEMO_HELPERS=$(dirname "$HELPER"); LOCK_FILE=$ROOT/lock
OLD_SHA=$(printf 'a%.0s' {1..40}); NEW_SHA=$(printf 'b%.0s' {1..40})
DB_PROFILE=public_demo; SERVICE=fixture; HEALTH_LOCAL=http://fixture/api/capabilities
STAGE=initial; state=active; revision=$OLD_SHA
mkdir -p "$WEB_RELEASES/$OLD_SHA-remote" "$OPS_DIR/deliveries/$NEW_SHA/"{backend,dist} "$OPS_DIR/wheels/$NEW_SHA" \
    "$REPO/backend/.venv/bin" "$REPO/backend/app/fastapi" "$DEMO_CHECKPOINT_DIR"
ln -s "$WEB_RELEASES/$OLD_SHA-remote" "$CURRENT_RELEASE"
touch "$REPO/backend/app/fastapi/demo_deployment.py" "$OPS_DIR/deliveries/$NEW_SHA/backend/build-info.json"
printf 'new asset' > "$OPS_DIR/deliveries/$NEW_SHA/dist/index.html"
printf 'old runtime' > "$REPO/backend/.venv/runtime"
printf 'old asset' > "$WEB_RELEASES/$OLD_SHA-remote/index.html"
printf 'fixture profile' > "$ROOT/profile"
sql() {
    "$DEMO_SYSTEM_PYTHON" - "$DB_FILE" "$1" <<'PY'
import sqlite3, sys
with sqlite3.connect(sys.argv[1]) as db:
    cursor = db.execute(sys.argv[2]); print(' '.join(str(row[0]) for row in cursor))
PY
}
sql 'CREATE TABLE alembic_version(version_num)'; sql "INSERT INTO alembic_version VALUES('old')"
sql 'CREATE TABLE usage(used)'; sql 'INSERT INTO usage VALUES(17)'
cd "$REPO"
source "$HELPER"
log() { printf '%s\n' "$*"; }
systemctl() { printf '%s\n' "$state"; }
sudo() { [[ "$*" == '-n /usr/bin/systemctl stop fixture' ]]; touch "$ROOT/stopped"; state=inactive; }
git() {
    case "$1" in
        merge-base) return 0;;
        archive) tar -cf - backend/app;;
        merge) revision=$NEW_SHA;;
        reset) revision=$OLD_SHA;;
        rev-parse) printf '%s\n' "$revision";;
        *) return 91;;
    esac
}
curl() {
    while (( $# )); do
        if [[ "$1" == -D ]]; then printf 'X-DAP-Demo-Deployment: frozen\r\n' > "$2"; shift; fi
        shift
    done
    printf '503'
}
_demo_identity() { [[ "$fault:$1" != "identity:$NEW_SHA" && "$1" == "$revision" && "$state" == active && $(readlink "$CURRENT_RELEASE") == "$WEB_RELEASES/$1-remote" ]]; }
_demo_config() { printf '%s\n' "$ROOT/profile"; }
if [[ "$fault" == finish-sync ]]; then
    sync() { [[ ! -d "$DEMO_CHECKPOINT_DIR/finishing" ]]; }
elif [[ "$fault" == uncertain || "$fault" == freeze ]]; then
    _demo_checkpoint() {
        "$DEMO_SYSTEM_PYTHON" "$DEMO_HELPERS/update-sqlite.py" "$1" --lock "$LOCK_FILE" \
            --database "$DB_FILE" --state "$DEMO_STATE" || return $?
        # Simulate the helper being interrupted after touching the marker.
        [[ "$fault:$1" != uncertain:clear && "$fault:$1" != freeze:freeze ]]
    }
fi
_demo_verify_schema() {
    local ledger; ledger=$(sql 'SELECT version_num FROM alembic_version')
    [[ "$ledger:$revision" == "old:$OLD_SHA" || "$ledger:$revision" == "new:$NEW_SHA" ]]
}
_demo_delivery() {
    if [[ "$1" == "$OLD_SHA" ]]; then
        printf 'old\n'
    elif [[ "$fault" == untrusted ]]; then
        return 16
    else
        printf 'new\n'
    fi
}
_demo_install() {
    if [[ "$1" != "$REPO" ]]; then
        [[ "$state:$revision" == "active:$OLD_SHA" && ! -e "$DB_FILE.deploying" ]] || return 91
        if [[ "$fault" == build ]]; then return 17; fi
    fi
    mkdir -p "$1/backend/.venv/bin"
    printf '#!/bin/bash\nprintf "new\\n"\n' > "$1/backend/.venv/bin/python"
    chmod 700 "$1/backend/.venv/bin/python"
    printf 'candidate runtime' > "$1/backend/.venv/runtime"
    printf 'packages' > "$1/backend/.venv/packages.txt"
}
run_migration() {
    [[ "$state" == inactive && -e "$DB_FILE.deploying" && "$ASSET_DB_PROFILE" == public_demo && "$ASSET_DB_CONFIG_PATH" == "$ROOT/profile" ]] || return 91
    sql "UPDATE alembic_version SET version_num='new'"; sql 'UPDATE usage SET used=99'
    if [[ "$fault" == migrate ]]; then return 18; fi
}
restart_and_verify() {
    [[ "$state" == inactive ]] || return 91
    _demo_verify_schema || return 91
    if [[ "$revision" == "$OLD_SHA" ]]; then
        [[ $(sql 'SELECT used FROM usage') == 17 ]] || return 91
        [[ $(<"$REPO/backend/.venv/runtime") == 'old runtime' ]] || return 91
        [[ $(readlink "$CURRENT_RELEASE") == "$WEB_RELEASES/$OLD_SHA-remote" ]] || return 91
    fi
    state=active
}
if [[ "$fault" == corrupt || "$fault" == publish ]]; then
    _demo_publish() {
        if [[ "$fault" == corrupt ]]; then printf 'corrupt backup' > "$DEMO_STATE/database.sqlite"; fi
        return 19
    }
fi
exec 9>>"$LOCK_FILE"; flock -x 9
demo_update_guard
rc=0; demo_update_with_rollback || rc=$?
printf 'result=%s state=%s ledger=%s\n' "$rc" "$state" "$(sql 'SELECT version_num FROM alembic_version')"
case "$fault" in
    untrusted|build) [[ "$state" == active && "$revision" == "$OLD_SHA" && ! -e "$ROOT/stopped" &&
        "$(sql 'SELECT used FROM usage')" == 17 && $(<"$REPO/backend/.venv/runtime") == 'old runtime' &&
        $(readlink "$CURRENT_RELEASE") == "$WEB_RELEASES/$OLD_SHA-remote" ]]; demo_jobs_unblocked;;
    migrate|identity) [[ "$revision:$state" == "$OLD_SHA:active" && ! -e "$DB_FILE.deploying" ]]; demo_jobs_unblocked;;
    success) [[ $(<"$CURRENT_RELEASE/index.html") == 'new asset' && "$rc:$state" == '0:active' && "$revision" == "$NEW_SHA" && ! -e "$DB_FILE.deploying" ]]; demo_jobs_unblocked;;
    publish) [[ "$rc:$state" == '19:active' && "$revision" == "$OLD_SHA" && ! -e "$DB_FILE.deploying" ]]; demo_jobs_unblocked;;
    freeze) [[ "$rc:$state" == '1:active' && "$revision" == "$OLD_SHA" && ! -e "$DB_FILE.deploying" ]]; demo_jobs_unblocked;;
    uncertain|finish-sync) [[ "$rc:$state" == '3:active' && "$revision" == "$NEW_SHA" && ! -e "$DB_FILE.deploying" ]]
        if demo_jobs_unblocked; then exit 92; fi
        if demo_update_guard; then exit 93; fi;;
    corrupt) [[ "$rc:$state" == '3:inactive' && "$revision" == "$NEW_SHA" && -f "$DB_FILE.deploying" ]]
        rm "$DB_FILE.deploying"  # Prove the host interlock works independently.
        if demo_jobs_unblocked; then exit 92; fi
        if demo_update_guard; then exit 93; fi;;
    *) exit 91;;
esac
