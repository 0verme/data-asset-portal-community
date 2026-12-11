#!/bin/sh
# Run once from a dedicated Compose checkout. Never replace existing secrets.
set -eu
cd "$(dirname "$0")/../.."
if [ -e .env ] || [ -L .env ]; then
    echo '.env already exists; not replacing it. See Docker Compose setup.' >&2
    exit 1
fi
umask 077
secrets=$(mktemp .env.dap.XXXXXXXX)
trap 'rm -f "$secrets"' EXIT
for name in DAP_POSTGRES_PASSWORD DAP_DB_PASSWORD DAP_SESSION_KEY; do
    value=$(openssl rand -hex 32)
    printf '%s=%s\n' "$name" "$value" >> "$secrets"
done
# Atomic creation without overwriting an existing file, even on a concurrent run.
ln "$secrets" .env
