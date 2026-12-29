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
[[ "${EVIDENCE_DIR:?protected evidence directory}" = /* && -d "$EVIDENCE_DIR" && ! -L "$EVIDENCE_DIR" ]]
[[ "$(stat -c '%u:%a' "$EVIDENCE_DIR")" == 10001:700 ]]
invalid=$(find "$EVIDENCE_DIR" -mindepth 1 ! -type f -print -quit)
[[ -z "$invalid" ]]
evidence="${name%.sql.age}.evidence.tar.age"
tar -C "$EVIDENCE_DIR" -cf - . | age -r "$AGE_RECIPIENT" -o "$tmp"
test -s "$tmp"
ln "$tmp" "$evidence"
sha256sum "$evidence" > "$evidence.sha256"
rm -f -- "$tmp"
tmp=$(mktemp .teamfund-encrypted-XXXXXXXX)
compose=(docker compose --env-file "$ENV_FILE" -f "$OLDPWD/compose.yaml" run --rm --no-deps -T)
{
  "${compose[@]}" backup || exit 1
  printf '\n'
  "${compose[@]}" routines || exit 1
} | age -r "$AGE_RECIPIENT" -o "$tmp"
test -s "$tmp"
ln "$tmp" "$name"
sha256sum "$name" > "$name.sha256"
sha256sum -c "$name.sha256"
