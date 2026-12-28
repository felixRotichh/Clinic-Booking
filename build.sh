#!/usr/bin/env bash
# Exit on error
set -o errexit

pip install --upgrade pip
pip install -r requirements.txt

python manage.py collectstatic --no-input
python manage.py migrate

# Seed demo data (idempotent get_or_create) so evaluators can immediately test endpoints
python manage.py seed_data
