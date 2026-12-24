#!/usr/bin/env bash
# Private connection between the running bot and the public website (#166).
# Run as root on the production server:
#
#   bash bot-api-production.sh status    only look
#   bash bot-api-production.sh enable    switch the read-only public API on (restarts the bot once)
#   bash bot-api-production.sh disable   switch it off again (restarts the bot once)
#
# The website container joins the bot's own Compose network, so compose.yaml stays
# unchanged and normal releases keep working. No port is published. The generated
# secret goes into .env and into one root-only file for the website; it is never printed.
# Same image, no database change. If anything fails, .env is restored.
set -euo pipefail
umask 077
export LC_ALL=C

ROOT=/opt/gamerhq
APP=$ROOT/app
ENV_FILE=$ROOT/.env
NETWORK=app_default
ACCESS=/etc/gamerhq-web/bot-api.env
SITE=/etc/gamerhq-web/site.env
PORT=8081

fail() { echo "BOT_API_FAILED: $*" >&2; exit 1; }
[[ $# == 1 && "$1" =~ ^(status|enable|disable)$ ]] || fail 'usage: bot-api-production.sh status|enable|disable'
[[ "$(id -u)" == 0 ]] || fail 'run as root'
[[ -z "${COMPOSE_FILE:-}${COMPOSE_ENV_FILES:-}${COMPOSE_PROJECT_NAME:-}" ]] || fail 'COMPOSE_* variables are set'
[[ -f "$ENV_FILE" && ! -L "$ENV_FILE" && "$(stat -c %a "$ENV_FILE")" == 600 ]] || fail "$ENV_FILE missing or not mode 600"

compose() { docker compose --file "$APP/compose.yaml" "$@"; }
inspect() { docker inspect gamerhq-bot --format "$1" 2>/dev/null; }
setting() { sed -n "s/^GAMERHQ_PUBLIC_API_$1=//p" "$ENV_FILE" | tail -1; }
healthy() { [[ "$(inspect '{{.State.Health.Status}}')" == healthy ]]; }

# Ask from a separate container on the same network, exactly like the website will.
# The secret arrives through an env file, never on a command line.
probe() {
    docker run --rm -i --pull never --network "$NETWORK" --read-only --cap-drop ALL \
        --security-opt no-new-privileges:true --user 10001:10001 --env-file "$ACCESS" \
        --entrypoint python "$(inspect '{{.Image}}')" -I - <<'PY'
import json, os, sys, time, urllib.error, urllib.request
url = os.environ["GAMERHQ_PUBLIC_API_URL"] + "/public/v1/games"
def ask(secret):
    request = urllib.request.Request(url, headers={"Authorization": "Bearer " + secret})
    try:
        with urllib.request.urlopen(request, timeout=5) as answer:
            return answer.status, answer.read()
    except urllib.error.HTTPError as error:
        return error.code, b""
    except OSError:
        return 0, b""
for _ in range(30):
    status, body = ask(os.environ["GAMERHQ_PUBLIC_API_SECRET"])
    if status == 200:
        break
    time.sleep(2)
else:
    sys.exit("no answer from the bot API (last status %s)" % status)
if ask("wrong")[0] != 401:
    sys.exit("the bot API accepted a wrong secret")
print("BOT_API_ANSWERS games=%d" % len(json.loads(body)["games"]))
PY
}

report() {
    local state=off
    [[ "$(setting ENABLED)" != true ]] || state=on
    echo "BOT_API_STATUS api=$state signIn=$([[ -n "$(setting CLIENT_ID)" ]] && echo on || echo off) bot=$(inspect '{{.State.Health.Status}}' || echo missing) publishedPorts=$(inspect '{{len .HostConfig.PortBindings}}' || echo '?') websiteFile=$([[ -f $ACCESS ]] && echo present || echo missing)"
}

if [[ "$1" == status ]]; then
    report
    [[ "$(setting ENABLED)" != true || ! -f "$ACCESS" ]] || probe
    exit 0
fi

exec 9>"$ROOT/.maintenance.lock"
flock -n 9 || fail 'another update or backup is running'
healthy || fail 'the bot is not healthy; nothing changed'
[[ "$(docker image inspect gamerhq-bot:local --format '{{.Id}}')" == "$(inspect '{{.Image}}')" ]] || fail 'the running image is not gamerhq-bot:local; nothing changed'
[[ "$(inspect '{{len .HostConfig.PortBindings}}')" == 0 ]] || fail 'the bot publishes a port; nothing changed'
[[ "$(inspect "{{if index .NetworkSettings.Networks \"$NETWORK\"}}yes{{end}}")" == yes ]] || fail "the bot is not on the network $NETWORK; nothing changed"
docker exec gamerhq-bot test -f /app/hosts/gamerhq/public_api.py || fail 'this bot version has no public API yet; nothing changed'

WORK="$(mktemp -d "$ROOT/bot-api.XXXXXX")"
CHANGED=
restart_bot() {
    compose up -d --no-build --pull never --force-recreate --wait --wait-timeout 240 gamerhq >"$WORK/compose.log" 2>&1 || return
    # A re-created container loses the RAM limit of scripts/update-reviewed-image.sh.
    docker update --memory 512m --memory-swap 512m gamerhq-bot >/dev/null 2>&1 \
        || echo 'BOT_API_WARNING: RAM limit not set' >&2
}
finish() {
    local rc=$?
    trap - EXIT
    if [[ $rc != 0 && -n "$CHANGED" ]]; then
        cat "$WORK/env.before" > "$ENV_FILE"
        if [[ -f "$WORK/access.before" ]]; then cat "$WORK/access.before" > "$ACCESS"; else rm -f "$ACCESS"; fi
        if restart_bot && healthy; then
            echo 'BOT_API_ROLLED_BACK: the bot runs with the previous settings' >&2
        else
            cp "$WORK/env.before" "$ROOT/.env.before-bot-api"
            echo "BOT_API_RECOVERY_REQUIRED: the bot is not healthy; previous settings: $ROOT/.env.before-bot-api" >&2
        fi
    fi
    rm -rf -- "$WORK"
    exit "$rc"
}
trap finish EXIT

# A restart also activates any other edit of .env. Refuse if there is one.
docker exec gamerhq-bot python -m tools.production_reviewed_update inventory > "$WORK/skills.json"
inspect '{{json .Config.Env}}' > "$WORK/running-env.json"
docker exec gamerhq-bot cat /app/tools/production_reviewed_update.py > "$WORK/check.py"
compose config --format json 2>/dev/null \
    | python3 "$WORK/check.py" compare "$WORK/skills.json" "$WORK/skills.json" "$WORK/running-env.json" >/dev/null \
    || fail '.env already differs from the running bot; nothing changed'

cp "$ENV_FILE" "$WORK/env.before"
[[ ! -f "$ACCESS" ]] || cp "$ACCESS" "$WORK/access.before"
SECRET="$(setting SECRET)"
# Written by sign-in.sh; empty while the Discord sign-in is off.
CLIENT_ID="$([[ ! -f "$SITE" ]] || sed -n 's/^DISCORD_CLIENT_ID=//p' "$SITE")"
[[ "$CLIENT_ID" =~ ^([0-9]{17,20})?$ ]] || fail 'the stored application ID is not valid; nothing changed'
EDIT=
[[ -z "$CLIENT_ID" ]] || ! grep -qx 'GAMERHQ_MEMBER_EDIT_ENABLED=true' "$SITE" || EDIT=true
[[ "$SECRET" =~ ^[0-9a-f]{64}$ ]] || SECRET="$(python3 -c 'import secrets; print(secrets.token_hex(32))')"
sed -E '/^GAMERHQ_PUBLIC_API_(ENABLED|HOST|PORT|SECRET|CLIENT_ID|MEMBER_WRITES)=/d' "$WORK/env.before" > "$WORK/env.after"
[[ -z "$(tail -c1 "$WORK/env.after")" ]] || echo >> "$WORK/env.after"

if [[ "$1" == enable ]]; then
    {
        echo 'GAMERHQ_PUBLIC_API_ENABLED=true'
        echo 'GAMERHQ_PUBLIC_API_HOST=0.0.0.0'
        echo "GAMERHQ_PUBLIC_API_PORT=$PORT"
        echo "GAMERHQ_PUBLIC_API_SECRET=$SECRET"
        [[ -z "$CLIENT_ID" ]] || echo "GAMERHQ_PUBLIC_API_CLIENT_ID=$CLIENT_ID"
        [[ -z "$EDIT" ]] || echo 'GAMERHQ_PUBLIC_API_MEMBER_WRITES=true'
    } >> "$WORK/env.after"
fi

# Writing into the existing file keeps its owner, mode and SELinux label.
CHANGED=yes
cat "$WORK/env.after" > "$ENV_FILE"
if [[ "$1" == enable ]]; then
    install -d -o root -g root -m 700 "$(dirname "$ACCESS")"
    printf 'GAMERHQ_PUBLIC_API_URL=http://gamerhq-bot:%s\nGAMERHQ_PUBLIC_API_SECRET=%s\n' "$PORT" "$SECRET" > "$ACCESS"
else
    rm -f "$ACCESS"
fi
echo 'Restarting the bot once (up to 4 minutes) ...'
restart_bot || fail 'the bot did not become healthy'
healthy || fail 'the bot did not become healthy'
if [[ "$1" == enable ]]; then probe || fail 'the connection test failed'; fi
CHANGED=
report
[[ "$1" == enable ]] && echo BOT_API_ENABLED || echo BOT_API_DISABLED
