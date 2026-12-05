#!/usr/bin/env bash
# Render build command. Stops on the first error.
set -o errexit
pip install -r requirements.txt
python manage.py collectstatic --no-input
python manage.py migrate --no-input
python manage.py createcachetable
python manage.py sync_permissions
python manage.py harden_supabase
