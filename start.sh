#!/bin/sh
set -eu
# Prevent accidental startup with a fresh ephemeral SQLite database.
if [ -z "${RAILWAY_ENVIRONMENT_ID:-}" ] || [ "${RAILWAY_VOLUME_MOUNT_PATH:-}" != "/data" ] || [ ! -d /data ] || [ ! -w /data ]; then
    echo 'Attach a writable Railway volume mounted at /data before starting.' >&2
    exit 1
fi
python manage.py collectstatic --noinput
python manage.py migrate --noinput
python manage.py ensure_operator
python manage.py clearsessions
exec gunicorn config.wsgi:application --bind "0.0.0.0:${PORT:-8000}" --workers 1 --threads 2 --timeout 30
