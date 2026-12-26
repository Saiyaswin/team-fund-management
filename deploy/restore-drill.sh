#!/usr/bin/env bash
# Dedicated disposable, network-isolated Docker host only. Never import into a running application.
set -euo pipefail
umask 077
: "${AGE_IDENTITY:?private recovery key file}" "${DRILL_SECRET_DIR:?absolute directory with drill-only root and client files}"
[[ "$DRILL_SECRET_DIR" = /* && "$1" =~ ^teamfund-[0-9]{8}T[0-9]{6}Z\.sql\.age$ ]]
expected=$(sha256sum "$1")
[[ "$expected" == "$(cat "$1.sha256")" ]]
age -d -i "$AGE_IDENTITY" "$1" >/dev/null
name="tf-drill-$(date +%s)-$$"
docker run -d --name "$name" --network none --platform linux/amd64 \
  --mount "type=bind,src=$DRILL_SECRET_DIR,dst=/drill,readonly" \
  -e MYSQL_ROOT_PASSWORD_FILE=/drill/root -e MYSQL_ROOT_HOST=localhost -e MYSQL_DATABASE=teamfund \
  mysql:8.4.13.1@sha256:40cbe63f35f4ebcf8261d4bf3eceabce8a7d0043fef38b36315206a0c91a60ea >/dev/null
trap 'docker rm -fv "$name" >/dev/null' EXIT
client() { docker exec -i "$name" mysql --defaults-file=/drill/client.cnf --protocol=socket -N -B teamfund; }
for n in {1..90}; do
  if docker exec "$name" mysqladmin --protocol=tcp -h127.0.0.1 ping --silent >/dev/null 2>&1; then break; fi
  sleep 2
done
client -e "CREATE USER 'tf_migrator'@'%' ACCOUNT LOCK;"
age -d -i "$AGE_IDENTITY" "$1" | client 2>/dev/null
client -e "GRANT SELECT, INSERT, DELETE ON teamfund.admin_slots TO 'tf_migrator'@'%'; SELECT 1 FROM secondary_slots LIMIT 0;"
[[ "$(client -e 'SELECT version_num FROM alembic_version')" == 0005 ]]
[[ "$(client -e 'SELECT COUNT(*) FROM (SELECT j.id FROM journals j LEFT JOIN journal_lines l ON l.journal=j.id GROUP BY j.id HAVING COUNT(l.id)<2 OR SUM(l.delta)<>0) bad')" == 0 ]]
[[ "$(client -e 'SELECT COUNT(*) FROM obligations o JOIN (SELECT obligation_id,SUM(amount) paid FROM (SELECT obligation_id,amount FROM payment_splits UNION ALL SELECT obligation_id,amount FROM verified_allocations) a GROUP BY obligation_id) s ON o.id=s.obligation_id WHERE paid<0 OR paid>o.due')" == 0 ]]
echo "Isolated schema and balance checks passed. Compare the following private totals with the snapshot manifest."
client -e "SELECT COUNT(*) FROM users; SELECT COUNT(*) FROM journals; SELECT account,SUM(delta) FROM journal_lines GROUP BY account ORDER BY account;"
