#!/bin/sh
set -e
psql -U "$POSTGRES_USER" -d "$POSTGRES_DB" -c "CREATE ROLE repl REPLICATION LOGIN PASSWORD 'repl'"
echo "host replication repl all scram-sha-256" >> "$PGDATA/pg_hba.conf"
