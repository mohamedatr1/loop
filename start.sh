#!/usr/bin/env bash
# Loop one-command launcher (macOS/Linux). From the repo root:  ./start.sh
set -euo pipefail
cd "$(dirname "$0")"

if [ ! -f .env ]; then
  echo "First run: creating .env with a generated secret..."
  SECRET="$(python3 -c 'import secrets; print(secrets.token_urlsafe(48))')"
  printf 'LOOP_SECRET_KEY=%s\nLOOP_ALLOW_REGISTRATION=true\nDATABASE_URL=sqlite:///./loop.db\n' "$SECRET" > .env
fi

if [ ! -f pg_uri_live.txt ]; then
  echo "Starting local PostgreSQL (first run initializes the cluster)..."
  nohup python3 scripts/run_live_postgres.py > pg-keeper.log 2>&1 &
  for _ in $(seq 1 40); do [ -f pg_uri_live.txt ] && break; sleep 2; done
  [ -f pg_uri_live.txt ] && python3 scripts/set_pg_env.py
fi

echo "Starting backend on http://localhost:8000 ..."
nohup python3 -m uvicorn app.main:app --app-dir backend --host 127.0.0.1 --port 8000 > backend.log 2>&1 &
sleep 6

echo "Starting dashboard on http://localhost:3000 ..."
export NEXT_PUBLIC_API_BASE="http://localhost:8000"
if [ ! -f frontend/.next/BUILD_ID ]; then (cd frontend && npm install && npm run build); fi
(cd frontend && nohup npm start -- -p 3000 -H 127.0.0.1 > ../frontend.log 2>&1 &)

sleep 4
if [ -f .dev-creds.txt ]; then
  KEY="$(grep 'API Key:' .dev-creds.txt | awk '{print $3}')"
  PID="$(grep 'Project ID:' .dev-creds.txt | awk '{print $3}')"
  URL="http://localhost:3000/?loop_key=$KEY&loop_project=$PID"
else
  URL="http://localhost:3000/"
fi
echo "Loop is starting: $URL"
(command -v open >/dev/null && open "$URL") || (command -v xdg-open >/dev/null && xdg-open "$URL") || true
