#!/bin/bash
# Exercise a 0.3.0 backup on an isolated HOME. Pass the built earendel-setup binary.
set -euo pipefail
setup="${1:?usage: legacy_backup.sh /absolute/path/to/earendel-setup}"
umask 077
work="$(mktemp -d /tmp/earendel-old-backup.XXXXXX)"
trap 'rm -rf "$work"' EXIT
export HOME="$work" GNUPGHOME="$work/gpg" COPYFILE_DISABLE=1
mkdir -p "$GNUPGHOME" "$work/payload"
cd "$work/payload"
printf '%s\n' '{"chats":[{"id":"1","title":"Rehearsal","chat":{"messages":[{"role":"user","content":"Train at noon"}]}}],"messages":[],"files":[]}' > chats.json
# The restore only needs to recognize the envelope; no PostgreSQL instance or vectors are needed.
printf 'PGDMP' > postgres.dump
tar -cf open-webui.tar -T /dev/null
tar -cf qdrant.tar -T /dev/null
shasum -a 256 postgres.dump chats.json open-webui.tar qdrant.tar > checksums.sha256
printf '%s\n' '{"format":1,"earendel":"0.3.0"}' > manifest.json
tar -cf "$work/payload.tar" manifest.json checksums.sha256 postgres.dump chats.json open-webui.tar qdrant.tar
archive="$work/earendel-20261030T000000Z.tar.gpg"
printf '%064d\n' 7 > "$work/backup.key"
gpg_args=(--batch --quiet --pinentry-mode loopback --no-symkey-cache --passphrase-file "$work/backup.key")
gpg "${gpg_args[@]}" --symmetric --cipher-algo AES256 --output "$archive" "$work/payload.tar"
gpg "${gpg_args[@]}" --decrypt "$archive" | tar -xOf - chats.json | cmp - chats.json
for language in it en; do
    status=0
    message="$(EARENDEL_LANGUAGE="$language" "$setup" backup restore "$archive" 2>&1)" || status=$?
    [[ "$status" == 1 && "$message" == *'restore.sh --yes'* && "$message" == *'backup.key'* ]] || { echo "Unexpected restore result ($status): $message" >&2; exit 1; }
    case "$language" in
        it) [[ "$message" == 'Su un Mac di recupero'* ]] || exit 1 ;;
        en) [[ "$message" == 'On a recovery Mac'* ]] || exit 1 ;;
    esac
done
[[ ! -e "$HOME/Library/Application Support/Earendel" ]] || exit 1
echo 'PASS'
