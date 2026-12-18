#!/usr/bin/env bash
# Daily backup: pg_dump -> AES-256 encryption -> private Supabase Storage bucket; keeps 30 days.
# Never prints secrets. The plain dump never leaves this machine and is deleted at the end.
set -euo pipefail
: "${DATABASE_URL:?missing}" "${BACKUP_PASSPHRASE:?missing}" "${SUPABASE_URL:?missing}" "${SUPABASE_SERVICE_ROLE_KEY:?missing}"
BUCKET="${BACKUP_BUCKET:-toklak-backups}"
KEEP_DAYS="${BACKUP_KEEP_DAYS:-30}"
PG_DUMP="${PG_DUMP:-pg_dump}"
STAMP="$(date -u +%Y-%m-%d)"
WORK="$(mktemp -d)"
trap 'rm -rf "$WORK"' EXIT

echo "Dumping the database…"
"$PG_DUMP" "$DATABASE_URL" --format=custom --no-owner --no-privileges --file="$WORK/db.dump"
SIZE=$(stat -c %s "$WORK/db.dump")
[ "$SIZE" -gt 1000 ] || { echo "Dump is suspiciously small ($SIZE bytes)"; exit 1; }

echo "Encrypting…"
openssl enc -aes-256-cbc -pbkdf2 -iter 200000 -salt -in "$WORK/db.dump" -out "$WORK/db.dump.enc" -pass env:BACKUP_PASSPHRASE
rm -f "$WORK/db.dump"

NAME="daily/toklak-$STAMP.dump.enc"
echo "Uploading $NAME…"
curl -fsS -X POST "$SUPABASE_URL/storage/v1/object/$BUCKET/$NAME" \
  -H "Authorization: Bearer $SUPABASE_SERVICE_ROLE_KEY" -H "x-upsert: true" \
  -H "Content-Type: application/octet-stream" --data-binary @"$WORK/db.dump.enc" > /dev/null

echo "Removing backups older than $KEEP_DAYS days…"
CUTOFF="$(date -u -d "-$KEEP_DAYS days" +%Y-%m-%d)"
LIST=$(curl -fsS -X POST "$SUPABASE_URL/storage/v1/object/list/$BUCKET" \
  -H "Authorization: Bearer $SUPABASE_SERVICE_ROLE_KEY" -H "Content-Type: application/json" \
  -d '{"prefix":"daily/","limit":1000}')
OLD=$(echo "$LIST" | python3 -c "
import json,sys,re
cut=sys.argv[1]
names=[o['name'] for o in json.load(sys.stdin) if re.match(r'toklak-(\d{4}-\d{2}-\d{2})', o.get('name',''))]
print(json.dumps({'prefixes':['daily/'+n for n in names if re.match(r'toklak-(\d{4}-\d{2}-\d{2})',n).group(1) < cut]}))
" "$CUTOFF")
if [ "$(echo "$OLD" | python3 -c 'import json,sys;print(len(json.load(sys.stdin)["prefixes"]))')" != "0" ]; then
  curl -fsS -X DELETE "$SUPABASE_URL/storage/v1/object/$BUCKET" \
    -H "Authorization: Bearer $SUPABASE_SERVICE_ROLE_KEY" -H "Content-Type: application/json" -d "$OLD" > /dev/null
fi
echo "Backup finished: $NAME ($(stat -c %s "$WORK/db.dump.enc") bytes encrypted)."
