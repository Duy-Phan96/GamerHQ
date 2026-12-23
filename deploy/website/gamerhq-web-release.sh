#!/usr/bin/env bash
# Installs, starts and rolls back the public website. Installed by install.sh as
# /usr/local/sbin/gamerhq-web-release. Never touches the bot, its data or its .env.
#
# From GitHub Actions through one restricted SSH key ("request"), always with a target:
#   staging|production  status | deploy COMMIT SHA256 (image archive on stdin) | rollback
# Only as root on the server:
#   staging|production  apply-settings   restart the website with its settings files
#   production  go-live | take-down      open or close the site to the public (Caddy, ports 80/443)
#
# Staging runs in the separate rootless Staging daemon and is reachable only from the
# server itself. Production accepts only the version that is healthy on Staging.
set -euo pipefail
umask 077
export LC_ALL=C

DOMAIN=gamerhq.app
LOAD_TAG=gamerhq-web:candidate
MAX_BYTES=$((600 * 1024 * 1024))
MIN_FREE_KB=$((3 * 1024 * 1024))

fail() { echo "WEB_RELEASE_FAILED: $*" >&2; exit 1; }
[[ "$(id -u)" == 0 ]] || fail 'run as root'
cd /
FROM_GITHUB=
if [[ "${1:-}" == request ]]; then
    FROM_GITHUB=yes
    [[ $# == 2 && "$2" =~ ^(staging|production)\ (status|rollback|deploy\ [0-9a-f]{40}\ [0-9a-f]{64})$ ]] || fail 'request rejected'
    # shellcheck disable=SC2086
    set -- $2
fi
TARGET="${1:-}"
OPERATION="${2:-}"
case "$TARGET" in
    production)
        ROOT=/opt/gamerhq-web
        WEB=gamerhq-web
        BOT=gamerhq-bot
        ;;
    staging)
        ROOT=/opt/gamerhq-web-staging
        WEB=gamerhq-web-staging
        BOT=gamerhq-staging-bot
        BRIDGE=gamerhq-staging-bridge
        BRIDGE_UID="$(id -u "$BRIDGE" 2>/dev/null)" || fail 'the Staging account is missing'
        # Everything below then talks to the Staging daemon as the Staging account.
        docker() {
            runuser -u "$BRIDGE" -- env -i PATH=/usr/local/bin:/usr/bin:/bin HOME=/var/lib/gamerhq-staging-auto-deploy \
                XDG_RUNTIME_DIR="/run/user/$BRIDGE_UID" DOCKER_HOST="unix:///run/user/$BRIDGE_UID/docker.sock" \
                DOCKER_CONFIG=/var/lib/gamerhq-staging-auto-deploy/docker-config docker "$@"
        }
        ;;
    *) fail 'usage: gamerhq-web-release staging|production status|deploy|rollback|apply-settings|go-live|take-down' ;;
esac
compose() { docker compose --project-directory "$ROOT" --file "$ROOT/compose.yaml" "$@"; }
image_of() { docker inspect "$1" --format '{{.Image}}' 2>/dev/null || true; }
state_of() { local out; out="$(docker inspect "$1" --format '{{if .State.Health}}{{.State.Health.Status}}{{else}}{{.State.Status}}{{end}}' 2>/dev/null)" || out=missing; echo "$out"; }
version_of() { local out; out="$(docker image inspect "$1" --format '{{index .Config.Labels "org.opencontainers.image.version"}}' 2>/dev/null)" || out=none; echo "$out"; }
saved() { [[ -f "$ROOT/$1" ]] && cat "$ROOT/$1" || true; }

start() { # COMMIT
    printf 'GAMERHQ_WEB_IMAGE=gamerhq-web:%s\n' "$1" > "$ROOT/.env"
    chmod 644 "$ROOT/.env" # only an image tag; the Staging account reads it
    compose up -d --no-build --wait --wait-timeout 120 web >"$ROOT/last-start.log" 2>&1 \
        && [[ "$(state_of "$WEB")" == healthy ]] \
        && [[ "$(docker exec "$WEB" node -e "fetch('http://127.0.0.1:3000/api/health').then(r=>r.json()).then(b=>console.log(b.version))")" == "$1" ]]
}

status() {
    echo "WEB_STATUS target=$TARGET web=$(state_of "$WEB") version=$(version_of "$(image_of "$WEB")") previous=$(v="$(saved previous)"; echo "${v:-none}") public=$([[ "$TARGET" == production ]] && state_of gamerhq-web-caddy || echo never) bot=$(state_of "$BOT") freeGB=$(($(df --output=avail -k "$ROOT" | tail -1) / 1048576)) freeMemoryMB=$(awk '/MemAvailable/ {print int($2/1024)}' /proc/meminfo)"
}

switch() { # NEW OLD: start NEW, return to OLD when it is not healthy
    if start "$1"; then
        [[ -z "$2" || "$2" == "$1" ]] || printf '%s\n' "$2" > "$ROOT/previous"
        printf '%s\n' "$1" > "$ROOT/current"
        return 0
    fi
    if [[ -n "$2" ]] && start "$2"; then fail "version $1 was not healthy; $2 runs again"; fi
    compose stop web >/dev/null 2>&1 || true
    fail "version $1 was not healthy and there is no healthy older version; the website is stopped, the bot is untouched"
}

deploy() { # COMMIT SHA256
    [[ "$1" =~ ^[0-9a-f]{40}$ && "$2" =~ ^[0-9a-f]{64}$ ]] || fail 'request rejected'
    (( $(df --output=avail -k "$ROOT" | tail -1) > MIN_FREE_KB )) || fail 'less than 3 GB free'
    if [[ "$TARGET" == production ]]; then
        [[ "$("$0" staging status 2>/dev/null)" == *" web=healthy version=$1 "* ]] || fail 'this version is not running on Staging; deploy and test it there first'
    fi
    local work bot
    work="$(mktemp -d "$ROOT/incoming.XXXXXX")"
    # shellcheck disable=SC2064
    trap "rm -rf -- '$work'; docker image rm '$LOAD_TAG' >/dev/null 2>&1 || true" EXIT
    head -c $((MAX_BYTES + 1)) > "$work/image.tar.gz"
    (( $(stat -c %s "$work/image.tar.gz") <= MAX_BYTES )) || fail 'image too large'
    [[ "$(sha256sum "$work/image.tar.gz" | cut -d' ' -f1)" == "$2" ]] || fail 'checksum mismatch'
    # An archive decides its own tag names: accept exactly ours, never the bot's.
    python3 -I - "$work/image.tar.gz" "$LOAD_TAG" <<'PY' || fail 'unexpected image archive'
import json, sys, tarfile
path, tag = sys.argv[1:]
with tarfile.open(path, "r:gz") as archive:
    found = {}
    for member in archive:
        if member.name in ("manifest.json", "index.json", "repositories"):
            assert member.isfile() and member.name not in found and member.size < 1_000_000
            found[member.name] = json.load(archive.extractfile(member))
manifest = found["manifest.json"]
assert len(manifest) == 1 and manifest[0]["RepoTags"] == [tag]
assert found.get("repositories") is None or list(found["repositories"]) == [tag.split(":")[0]]
index = found.get("index.json")
if index is not None:
    assert len(index["manifests"]) == 1
    notes = index["manifests"][0].get("annotations", {})
    assert notes.get("io.containerd.image.name", "docker.io/library/" + tag) == "docker.io/library/" + tag
    assert notes.get("org.opencontainers.image.ref.name", "candidate") == "candidate"
PY
    bot="$(docker image inspect gamerhq-bot:local --format '{{.Id}}' 2>/dev/null || true)"
    docker load --quiet < "$work/image.tar.gz" >/dev/null || fail 'image could not be loaded'
    [[ "$(docker image inspect gamerhq-bot:local --format '{{.Id}}' 2>/dev/null || true)" == "$bot" ]] || fail 'the bot image tag changed: check gamerhq-bot:local before the next bot release'
    [[ "$(version_of "$LOAD_TAG")" == "$1" ]] || fail 'the image belongs to another commit'
    docker image tag "$LOAD_TAG" "gamerhq-web:$1"
    docker image rm "$LOAD_TAG" >/dev/null
    switch "$1" "$(saved current)"
    # Keep the running and the previous version only.
    docker image ls gamerhq-web --format '{{.Tag}}' | while read -r tag; do
        [[ "$tag" == "$(saved current)" || "$tag" == "$(saved previous)" ]] || docker image rm "gamerhq-web:$tag" >/dev/null || true
    done
    echo "WEB_ACTIVE target=$TARGET version=$1"
}

rollback() {
    local target
    target="$(saved previous)"
    [[ "$target" =~ ^[0-9a-f]{40}$ ]] && docker image inspect "gamerhq-web:$target" >/dev/null 2>&1 || fail 'no previous version on this server'
    switch "$target" "$(saved current)"
    echo "WEB_ROLLED_BACK target=$TARGET version=$target"
}

apply_settings() {
    local current
    current="$(saved current)"
    [[ -n "$current" ]] || fail 'the website is not installed yet'
    start "$current" || fail "the website is not healthy with these settings, see $ROOT/last-start.log"
    echo WEB_SETTINGS_ACTIVE
}

go_live() {
    [[ "$(state_of "$WEB")" == healthy ]] || fail 'the website is not running yet'
    local name address own
    own="$(ip -o addr show scope global | awk '{split($4, a, "/"); print a[1]}')"
    for name in "$DOMAIN" "www.$DOMAIN"; do
        address="$(getent ahosts "$name" | awk '{print $1}' | sort -u || true)"
        [[ -n "$address" ]] || fail "$name has no DNS entry yet"
        while read -r line; do
            grep -qxF "$line" <<< "$own" || fail "$name points to $line, not to this server"
        done <<< "$address"
    done
    for path in /legal-notice /privacy; do
        docker exec "$WEB" node -e "fetch('http://127.0.0.1:3000$path').then(r=>process.exit(r.ok?0:1))" \
            || fail "$path is not ready: fill in /etc/gamerhq-web/site.env first"
    done
    [[ -z "$(ss -Hltn '( sport = :80 or sport = :443 )')" || "$(state_of gamerhq-web-caddy)" == running ]] || fail 'port 80 or 443 is already in use'
    compose --profile public up -d --no-build --no-recreate caddy >"$ROOT/last-start.log" 2>&1 || fail "Caddy did not start, see $ROOT/last-start.log"
    for _ in $(seq 1 30); do
        if curl -fsS --max-time 10 --output /dev/null "https://$DOMAIN/" 2>/dev/null; then echo "WEB_PUBLIC https://$DOMAIN"; return; fi
        sleep 5
    done
    compose --profile public stop caddy >/dev/null 2>&1 || true
    fail 'no valid HTTPS answer within 3 minutes; the site is closed again (check ports 80 and 443 in the provider firewall)'
}

take_down() {
    compose --profile public stop caddy >/dev/null 2>&1 || true
    echo WEB_CLOSED
}

[[ -f "$ROOT/compose.yaml" ]] || fail 'not installed'
[[ "$OPERATION" == status ]] && { status; exit 0; }
exec 9>"$ROOT/.lock"
flock -n 9 || fail 'another website release is running'
case "$OPERATION" in
    deploy) [[ $# == 4 ]] || fail 'usage: deploy COMMIT SHA256'; deploy "$3" "$4" ;;
    rollback) rollback ;;
    apply-settings) [[ -z "$FROM_GITHUB" ]] || fail 'request rejected'; apply_settings ;;
    go-live) [[ -z "$FROM_GITHUB" && "$TARGET" == production ]] || fail 'request rejected'; go_live ;;
    take-down) [[ -z "$FROM_GITHUB" && "$TARGET" == production ]] || fail 'request rejected'; take_down ;;
    *) fail 'unknown operation' ;;
esac
status
