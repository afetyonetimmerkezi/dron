#!/bin/sh
set -eu
python manage.py migrate --noinput
python manage.py initialize
python render-admin.py
exec gunicorn --bind "0.0.0.0:${PORT:-10000}" wsgi:application
