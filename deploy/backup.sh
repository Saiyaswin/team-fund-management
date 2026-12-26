#!/usr/bin/env bash
set -euo pipefail
umask 077
: "${BACKUP_DIR:?external protected backup directory}" "${AGE_RECIPIENT:?approved age recipient}" "${ENV_FILE:?compose config}"
cd "$(dirname "$0")"
[[ "$BACKUP_DIR" = /* && -d "$BACKUP_DIR" && "$ENV_FILE" = /* ]]
cd "$BACKUP_DIR"
name="teamfund-$(date -u +%Y%m%dT%H%M%SZ).sql.age"
tmp=$(mktemp .teamfund-encrypted-XXXXXXXX)
trap 'rm -f -- "$tmp"' EXIT
docker compose --env-file "$ENV_FILE" -f "$OLDPWD/compose.yaml" run --rm --no-deps -T backup |
  age -r "$AGE_RECIPIENT" -o "$tmp"
test -s "$tmp"
ln "$tmp" "$name"
sha256sum "$name" > "$name.sha256"
sha256sum -c "$name.sha256"
