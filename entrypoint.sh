#!/usr/bin/env bash
set -euo pipefail

# Run any pending DB migrations before starting the app
alembic upgrade head

exec "$@"
