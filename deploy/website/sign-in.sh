#!/usr/bin/env bash
# Sign-in with Discord on the public website.
# Run as root on the server, with bot-api-staging.sh / bot-api-production.sh in the same folder:
#
#   bash sign-in.sh TARGET status     only look
#   bash sign-in.sh TARGET enable     ask for the Discord application, switch the sign-in on
#   bash sign-in.sh TARGET disable    switch it off again
#   bash sign-in.sh TARGET edit-on    signed-in members may change their own profile
#   bash sign-in.sh TARGET edit-off   signed-in members can only look
#
# TARGET is staging or production. Everything but status restarts that bot and that website
# once. The client secret is typed in here, checked with Discord and stored in one
# protected file. It is never shown. If a step fails, the previous settings return.
set -euo pipefail
umask 077
export LC_ALL=C

fail() { echo "SIGN_IN_FAILED: $*" >&2; exit 1; }
[[ $# == 2 && "$1" =~ ^(staging|production)$ && "$2" =~ ^(status|enable|disable|edit-on|edit-off)$ ]] || fail 'usage: sign-in.sh staging|production status|enable|disable|edit-on|edit-off'
[[ "$(id -u)" == 0 ]] || fail 'run as root'
TARGET="$1"
HERE="$(cd "$(dirname "$0")" && pwd)"
RELEASE=/usr/local/sbin/gamerhq-web-release
if [[ "$TARGET" == staging ]]; then
    FOLDER=/etc/gamerhq-web-staging ADDRESS=http://localhost:13100 GROUP=gamerhq-staging-bridge MODE=640 CURRENT=/opt/gamerhq-web-staging/current
else
    FOLDER=/etc/gamerhq-web ADDRESS=https://gamerhq.app GROUP=root MODE=600 CURRENT=/opt/gamerhq-web/current
fi
SETTINGS=$FOLDER/site.env
REDIRECT=$ADDRESS/api/auth/discord/callback
OURS='^(DISCORD_CLIENT_ID|DISCORD_CLIENT_SECRET|DISCORD_REDIRECT_URI|SESSION_SECRET|GAMERHQ_MEMBER_LOGIN_ENABLED|GAMERHQ_MEMBER_EDIT_ENABLED)='
setting() { [[ ! -f "$SETTINGS" ]] || sed -n "s/^$1=//p" "$SETTINGS" | tail -1; }

if [[ "$2" == status ]]; then
    [[ "$(setting GAMERHQ_MEMBER_LOGIN_ENABLED)" == true ]] && STATE=on || STATE=off
    [[ "$(setting GAMERHQ_MEMBER_EDIT_ENABLED)" == true ]] && EDIT=on || EDIT=off
    ID="$(setting DISCORD_CLIENT_ID)"
    echo "SIGN_IN_STATUS target=$TARGET signIn=$STATE edit=$EDIT application=${ID:-none} redirect=$REDIRECT"
    exit 0
fi

[[ -f "$HERE/bot-api-$TARGET.sh" ]] || fail "bot-api-$TARGET.sh is missing next to this script"
[[ -f "$FOLDER/bot-api.env" ]] || fail "run bot-api-$TARGET.sh enable first"
[[ -x "$RELEASE" && -s "$CURRENT" ]] || fail 'the website is not installed yet'

WORK="$(mktemp -d)"
trap 'rm -rf -- "$WORK"' EXIT
touch "$WORK/before" "$WORK/after"
[[ ! -f "$SETTINGS" ]] || cat "$SETTINGS" > "$WORK/before"
if [[ "$2" == edit-* ]]; then
    [[ "$(setting GAMERHQ_MEMBER_LOGIN_ENABLED)" == true ]] || fail 'the sign-in is off; run enable first'
    OURS='^GAMERHQ_MEMBER_EDIT_ENABLED='
fi
sed -E "/$OURS/d" "$WORK/before" > "$WORK/after"
[[ -z "$(tail -c1 "$WORK/after")" ]] || echo >> "$WORK/after"
[[ "$2" != edit-on ]] || echo 'GAMERHQ_MEMBER_EDIT_ENABLED=true' >> "$WORK/after"

if [[ "$2" == enable ]]; then
    [[ -t 0 ]] || fail 'run this in a terminal'
    echo "This redirect must be saved in the Discord Developer Portal (OAuth2 -> Redirects):"
    echo "  $REDIRECT"
    read -r -p 'Application ID (Client ID): ' ID
    [[ "$ID" =~ ^[0-9]{17,20}$ ]] || fail 'the application ID is a number with 17 to 20 digits; nothing changed'
    read -r -s -p 'Client Secret (stays invisible): ' SECRET
    echo
    [[ "$SECRET" =~ ^[A-Za-z0-9_-]{20,100}$ ]] || fail 'this does not look like a client secret; nothing changed'
    # The secret goes through a pipe, never through a command line.
    printf '%s\n%s\n' "$ID" "$SECRET" | python3 -I -c '
import base64, sys, urllib.error, urllib.request
ident, secret = sys.stdin.read().split()
request = urllib.request.Request(
    "https://discord.com/api/v10/oauth2/token", data=b"grant_type=client_credentials&scope=identify",
    headers={"Authorization": "Basic " + base64.b64encode(f"{ident}:{secret}".encode()).decode(),
             "Content-Type": "application/x-www-form-urlencoded",
             "User-Agent": "DiscordBot (https://gamerhq.app, 1)"})
try:
    urllib.request.urlopen(request, timeout=20).close()
except urllib.error.HTTPError as error:
    sys.exit("Discord refused this application ID and secret" if error.code in (400, 401) else f"Discord answered {error.code}")
except OSError:
    sys.exit("Discord could not be reached")
' || fail 'nothing changed'
    SESSION="$(setting SESSION_SECRET)"
    [[ "$SESSION" =~ ^[0-9a-f]{64}$ ]] || SESSION="$(python3 -c 'import secrets; print(secrets.token_hex(32))')"
    printf 'DISCORD_CLIENT_ID=%s\nDISCORD_CLIENT_SECRET=%s\nDISCORD_REDIRECT_URI=%s\nSESSION_SECRET=%s\nGAMERHQ_MEMBER_LOGIN_ENABLED=true\n' \
        "$ID" "$SECRET" "$REDIRECT" "$SESSION" >> "$WORK/after"
fi

save() { install -o root -g "$GROUP" -m "$MODE" "$WORK/$1" "$SETTINGS"; }
save after
# The bot reads the application ID from the same file and accepts sign-ins of this application only.
if ! bash "$HERE/bot-api-$TARGET.sh" enable; then
    save before
    fail 'the bot did not take the new settings; the previous settings are back'
fi
if ! "$RELEASE" "$TARGET" apply-settings; then
    save before
    bash "$HERE/bot-api-$TARGET.sh" enable || true
    "$RELEASE" "$TARGET" apply-settings || fail "the website is not healthy; run: gamerhq-web-release $TARGET status"
    fail 'the website did not start with the new settings; the previous settings are back'
fi
case "$2" in
    enable) echo "SIGN_IN_ENABLED target=$TARGET" ;;
    disable) echo "SIGN_IN_DISABLED target=$TARGET" ;;
    edit-on) echo "PROFILE_EDIT_ENABLED target=$TARGET" ;;
    edit-off) echo "PROFILE_EDIT_DISABLED target=$TARGET" ;;
esac
