#!/bin/sh
# Container entrypoint: apply migrations, ensure the cache table, then run the command.
# Set PROOF_SKIP_MIGRATE=1 to manage migrations yourself.
set -eu

if [ "${PROOF_SKIP_MIGRATE:-0}" != "1" ]; then
  python manage.py migrate --noinput
fi

if [ "${PROOF_CACHE:-db}" = "db" ]; then
  python manage.py createcachetable
fi

exec "$@"
