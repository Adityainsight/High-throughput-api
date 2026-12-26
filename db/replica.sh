#!/bin/sh
set -e
if [ ! -s "$PGDATA/PG_VERSION" ]; then
  until PGPASSWORD=repl pg_basebackup -h postgres -U repl -D "$PGDATA" -R -X stream; do
    rm -rf "${PGDATA:?}"/*; sleep 2
  done
  chmod 700 "$PGDATA"
fi
exec postgres
