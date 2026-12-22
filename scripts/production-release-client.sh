#!/usr/bin/env bash
# GitHub-hosted client of the restricted release account (see tools/production_release.py).
# Usage: production-release-client.sh "<request>"; the request carries the run ID, so a
# repeated call after a lost connection follows the same job instead of starting another.
# RELEASE_ACCESS is the value printed once by deploy/production/install-release-access.sh.
set -euo pipefail
umask 077

[[ $# == 1 && "$1" =~ ^(status|rollback|deploy)\ [0-9]+-[0-9]+(\ [0-9a-f]{40})?$ ]] || { echo 'Invalid request.' >&2; exit 2; }
[[ -n "${RELEASE_ACCESS:-}" ]] || { echo 'RELEASE_ACCESS_SECRET_MISSING: add it to the production environment.' >&2; exit 1; }
WORK="$(mktemp -d)"
trap 'rm -rf "$WORK"' EXIT
ACCESS="$(printf '%s\n' "$RELEASE_ACCESS" | tr -d '\r' | sed 's/^[[:space:]]*//; s/[[:space:]]*$//')"
field() { sed -n "s/^$1 //p" <<< "$ACCESS" | head -1; }
HOST="$(field host)"
PORT="$(field port)"
HOST_KEY="$(field hostkey)"
[[ -z "$HOST" ]] || echo "::add-mask::$HOST"
sed -n '/^-----BEGIN /,/^-----END /p' <<< "$ACCESS" > "$WORK/key"
if [[ ! "$HOST" =~ ^[A-Za-z0-9][A-Za-z0-9.:-]*$ || ! "$PORT" =~ ^[0-9]{1,5}$ || ! "$HOST_KEY" =~ ^ssh-ed25519\ [A-Za-z0-9+/=]+$ ]] \
        || ! ssh-keygen -y -P '' -f "$WORK/key" >/dev/null 2>&1; then
    echo 'RELEASE_ACCESS_SECRET_INCOMPLETE: copy the whole block from the installer again.' >&2
    exit 1
fi
printf 'gamerhq-release-host %s\n' "$HOST_KEY" > "$WORK/known_hosts"

for attempt in 1 2 3 4 5 6; do
    code=0
    ssh -F /dev/null -T -p "$PORT" -i "$WORK/key" -o BatchMode=yes -o IdentitiesOnly=yes \
        -o StrictHostKeyChecking=yes -o UserKnownHostsFile="$WORK/known_hosts" -o GlobalKnownHostsFile=/dev/null \
        -o HostKeyAlias=gamerhq-release-host -o HostKeyAlgorithms=ssh-ed25519 -o ConnectTimeout=20 \
        -o ServerAliveInterval=20 -o ServerAliveCountMax=6 -o LogLevel=ERROR \
        "gamerhq-release@$HOST" "$1" < /dev/null | tee "$WORK/output" || code="${PIPESTATUS[0]}"
    if grep -q '^RELEASE_RESULT ' "$WORK/output"; then
        [[ -z "${GITHUB_STEP_SUMMARY:-}" ]] || {
            echo '```'; grep '^RELEASE_RESULT ' "$WORK/output" | tail -1; echo '```'
        } >> "$GITHUB_STEP_SUMMARY"
        exit "$code"
    fi
    echo "SSH connection ended without a result (attempt $attempt, code $code)." >&2
    sleep "${RELEASE_RETRY_SECONDS:-20}"
done
echo 'SERVER_NOT_REACHABLE: the job on the server, if started, continues on its own.' >&2
exit 1
