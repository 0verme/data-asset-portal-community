#!/bin/sh
set -eu

read_secret() {
    value=$(cat "/run/secrets/$1") || exit 1
    case "$value" in
        *[!0-9a-f]*) value= ;;
    esac
    if [ "${#value}" -ne 64 ]; then
        echo "Invalid secret $1; see Docker Compose setup." >&2
        exit 1
    fi
    printf '%s' "$value"
}

ASSET_DB_PASSWORD=$(read_secret dap_db_password)
APP_SECRET_KEY=$(read_secret dap_session_key)
export ASSET_DB_PASSWORD APP_SECRET_KEY

if [ "${1:-}" = serve ]; then
    python -m backend.scripts.schema_migrate apply --profile "$ASSET_DB_PROFILE"
    python -m backend.scripts.schema_migrate verify --profile "$ASSET_DB_PROFILE"
    exec python -m uvicorn backend.asgi:app --host 0.0.0.0 --port 15099 --no-proxy-headers
fi
exec "$@"
