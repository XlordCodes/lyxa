#!/bin/sh

# 1. Wait for Postgres (Using Python instead of netcat)
echo "Waiting for postgres at $POSTGRES_HOST:$POSTGRES_PORT..."

# Loop until Python can connect to the DB port
while ! python -c "import socket; s = socket.socket(); s.connect(('$POSTGRES_HOST', int('$POSTGRES_PORT')))" 2>/dev/null; do
  sleep 1
done

echo "✅ PostgreSQL started"

# 2. Run Migrations (Only on the API container)
# We check if the command passed is 'uvicorn' (which is what the API runs)
if echo "$@" | grep -q "uvicorn"; then
    echo "Running Alembic Migrations..."
    alembic upgrade head
fi

# 3. The document volume, then drop privileges.
#
# A mounted volume arrives owned by root, and this image runs as appuser, so the
# app cannot write to it. The container therefore starts as root on the deploy
# (RAILWAY_RUN_UID=0) only so this block can take ownership of the storage path
# and hand the process back to appuser: running the API itself as root would undo
# the non-root user the image sets up. The alternative, chown at build time, does
# nothing because the mount replaces the directory.
#
# Startup refuses to serve when the storage path is not a mount or is not
# writable, so a wrong setting fails loudly instead of losing files quietly.
if [ -n "${FILE_STORAGE_DIR:-}" ] && [ "$(id -u)" = "0" ]; then
    mkdir -p "$FILE_STORAGE_DIR"
    chown -R appuser:appuser "$FILE_STORAGE_DIR"
    echo "Document storage $FILE_STORAGE_DIR owned by appuser"
    exec gosu appuser "$@"
fi

# 4. Exec the passed command
exec "$@"