#!/bin/sh
# The official entrypoint may source this file; isolate shell state.
(
set -eu

# Only on a fresh volume. Keep the application role out of the superuser role.
password=$(cat /run/secrets/dap_db_password)
for value in "$password" "$POSTGRES_PASSWORD"; do
    case "$value" in
        *[!0-9a-f]*) value= ;;
    esac
    if [ "${#value}" -ne 64 ]; then
        echo 'Invalid database secret; see Docker Compose setup.' >&2
        exit 1
    fi
done
psql -X -v ON_ERROR_STOP=1 --username postgres --dbname dap <<'SQL'
CREATE ROLE dap LOGIN;
ALTER DATABASE dap OWNER TO dap;
SQL
# psql hashes the password client-side, avoiding plaintext SQL or process arguments.
printf '%s\n%s\n' "$password" "$password" | \
    psql -X -v ON_ERROR_STOP=1 --username postgres --dbname dap -c '\password dap'
)
