#!/usr/bin/env bash
# Run the Verenta Data Quality API locally against a development PostgreSQL and MailHog.
# Development only: a random secret is generated on every start. Set APP_DATABASE_URL to your own local
# database (for example the compose `db` service, published on 127.0.0.1:55434).
set -euo pipefail
cd "$(dirname "$0")/.."
export APP_ENV=development
export APP_DATABASE_URL="${APP_DATABASE_URL:?set APP_DATABASE_URL, e.g. postgresql+psycopg://dq:YOUR_PASSWORD@localhost:55434/dq}"
export APP_SECRET_KEY="${APP_SECRET_KEY:-$(openssl rand -hex 32)}"
export APP_BASE_URL="${APP_BASE_URL:-http://localhost:3200}"
export APP_SMTP_HOST="${APP_SMTP_HOST:-localhost}" APP_SMTP_PORT="${APP_SMTP_PORT:-1025}"
export APP_COOKIE_SECURE=false
export APP_TRUSTED_PROXY=true   # requests arrive through the Next.js server, which sets X-Forwarded-For
export DQ_DATA_DIR="${DQ_DATA_DIR:-data/tenants}"
.venv/bin/alembic upgrade head
exec .venv/bin/uvicorn dqp.service.main:app --host 127.0.0.1 --port "${PORT:-8200}"
