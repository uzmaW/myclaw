#!/usr/bin/env bash
set -euo pipefail

ENVIRONMENT="${1:-production}"
COMPANY="stockroom-e2e"
USER="e2e-operator"

if [ "$ENVIRONMENT" = "production" ]; then
  BASE_URL="https://stockroom-sales.meenathemes.workers.dev"
  D1_ARGS=(d1 execute DB --remote)
elif [ "$ENVIRONMENT" = "staging" ]; then
  BASE_URL="https://stockroom-sales-staging.meenathemes.workers.dev"
  D1_ARGS=(d1 execute DB --env staging --remote)
else
  echo "usage: $0 [production|staging]" >&2
  exit 2
fi

if [ "$ENVIRONMENT" = "production" ]; then
  export CLAW_STOCKROOM_INTERNAL_KEY="${CLAW_STOCKROOM_INTERNAL_KEY:-}"
else
  export CLAW_STOCKROOM_INTERNAL_KEY="${CLAW_STOCKROOM_STAGING_INTERNAL_KEY:-}"
fi

if [ -z "${CLAW_STOCKROOM_INTERNAL_KEY:-}" ]; then
  echo "Set CLAW_STOCKROOM_INTERNAL_KEY or CLAW_STOCKROOM_STAGING_INTERNAL_KEY" >&2
  exit 2
fi

auth=(
  -H "x-stockroom-key: ${CLAW_STOCKROOM_INTERNAL_KEY}"
  -H "x-stockroom-company: ${COMPANY}"
  -H "x-stockroom-user: ${USER}"
  -H "x-stockroom-role: owner"
)

echo "Health: ${BASE_URL}"
curl -fsS "${BASE_URL}/api/health" >/dev/null

echo "OAuth protected resource"
curl -fsS "${BASE_URL}/.well-known/oauth-protected-resource" >/dev/null

echo "Seed isolated E2E tenant"
(cd services/stockroom && npx wrangler "${D1_ARGS[@]}" --command "INSERT OR IGNORE INTO companies (id, name, plan, created_at) VALUES ('${COMPANY}', 'Stockroom E2E', 'free', datetime('now')); INSERT OR IGNORE INTO company_settings (company_id, updated_at) VALUES ('${COMPANY}', datetime('now')); INSERT INTO members (company_id, user_id, role) VALUES ('${COMPANY}', '${USER}', 'owner') ON CONFLICT(company_id,user_id) DO UPDATE SET role='owner'; INSERT OR IGNORE INTO plans (id, name, monthly_limit, price_cents) VALUES ('free','Free',100,0);" >/dev/null)

echo "REST auth + metrics"
curl -fsS "${auth[@]}" "${BASE_URL}/api/metrics" >/dev/null
curl -fsS "${auth[@]}" "${BASE_URL}/api/plan" >/dev/null

echo "Create order"
ORDER_JSON=$(curl -fsS "${auth[@]}" -H 'content-type: application/json' \
  -X POST "${BASE_URL}/api/orders" \
  -d '{"customer":"E2E Customer","totalCents":4567,"currency":"USD"}')
ORDER_ID=$(printf '%s' "$ORDER_JSON" | python3 -c 'import json,sys; print(json.load(sys.stdin)["order"]["id"])')

echo "Queue CSV import"
CSV='customer,total_cents,currency,note,created_at
E2E Import Co,1000,USD,verified,2026-01-05T00:00:00Z'
IMPORT_PAYLOAD=$(python3 - "$CSV" <<'PY'
import json
import sys

print(json.dumps({"csv": sys.argv[1]}))
PY
)
IMPORT_JSON=$(curl -fsS "${auth[@]}" -H 'content-type: application/json' \
  -X POST "${BASE_URL}/api/imports" -d "${IMPORT_PAYLOAD}")
IMPORT_ID=$(printf '%s' "$IMPORT_JSON" | python3 -c 'import json,sys; print(json.load(sys.stdin)["importId"])')

for _ in $(seq 1 12); do
  IMPORT=$(curl -fsS "${auth[@]}" "${BASE_URL}/api/imports/${IMPORT_ID}")
  if printf '%s' "$IMPORT" | grep -q '"status":"complete"'; then
    break
  fi
  sleep 1
done
printf '%s' "$IMPORT" | grep -q '"status":"complete"'

echo "Start and poll sales report"
REPORT_JSON=$(curl -fsS "${auth[@]}" -H 'content-type: application/json' \
  -X POST "${BASE_URL}/api/reports" -d '{"year":2026,"months":12}')
RUN_ID=$(printf '%s' "$REPORT_JSON" | python3 -c 'import json,sys; print(json.load(sys.stdin)["report"]["runId"])')

for _ in $(seq 1 12); do
  REPORT=$(curl -fsS "${auth[@]}" "${BASE_URL}/api/reports/${RUN_ID}")
  if printf '%s' "$REPORT" | grep -q '"status":"completed"'; then
    break
  fi
  sleep 1
done
printf '%s' "$REPORT" | grep -q '"status":"completed"'

echo "Verify events and dashboard inputs"
curl -fsS "${auth[@]}" "${BASE_URL}/api/events?limit=5" >/dev/null

echo "Unauthenticated MCP must return 401"
if curl -sS -o /dev/null -w '%{http_code}' -X POST "${BASE_URL}/mcp" \
  -H 'content-type: application/json' -H 'accept: application/json, text/event-stream' \
  -d '{"jsonrpc":"2.0","id":1,"method":"tools/list","params":{}}' | grep -q '^401$'; then
  :
else
  echo "Expected unauthenticated MCP 401" >&2
  exit 1
fi

echo "Clean isolated E2E tenant"
(cd services/stockroom && npx wrangler "${D1_ARGS[@]}" --command "DELETE FROM import_rows WHERE import_id IN (SELECT id FROM imports WHERE company_id = '${COMPANY}'); DELETE FROM orders WHERE company_id = '${COMPANY}'; DELETE FROM imports WHERE company_id = '${COMPANY}'; DELETE FROM reports WHERE company_id = '${COMPANY}'; DELETE FROM events WHERE company_id = '${COMPANY}'; DELETE FROM audit_log WHERE company_id = '${COMPANY}'; DELETE FROM checkout_sessions WHERE company_id = '${COMPANY}'; DELETE FROM company_settings WHERE company_id = '${COMPANY}'; DELETE FROM members WHERE company_id = '${COMPANY}'; DELETE FROM companies WHERE id = '${COMPANY}';" >/dev/null)

echo "Stockroom E2E passed for ${ENVIRONMENT}"