#!/usr/bin/env bash
# One-time root setup of the public website on the GamerHQ server (Staging and Production).
#
#   bash install.sh COMMIT             install or update the server files
#   bash install.sh COMMIT --new-key   also replace the SSH key for GitHub
#   bash install.sh COMMIT --settings  only ask for the legal notice details
#   bash install.sh COMMIT --uninstall remove website, account, key and program
#
# Creates the account gamerhq-web-release. Its only SSH key may run exactly one
# program (status / deploy / rollback of the website, per target); no shell, no files, no
# forwarding. Nothing is public until "gamerhq-web-release production go-live".
# The bot, its data and its .env are not read or changed. SELinux stays on.
# RELEASE_SSH_HOST=<public address> overrides the detected server address.
set -euo pipefail
umask 022

REPOSITORY=Duy-Phan96/GamerHQ
ACCOUNT=gamerhq-web-release
ROOT=/opt/gamerhq-web
STAGING_ROOT=/opt/gamerhq-web-staging
BRIDGE=gamerhq-staging-bridge
PROGRAM=/usr/local/sbin/gamerhq-web-release
ENTRY=/usr/local/libexec/gamerhq-web-release-entry
SUDOERS=/etc/sudoers.d/gamerhq-web-release
SETTINGS=/etc/gamerhq-web/site.env

fail() { echo "WEB_INSTALL_FAILED: $*" >&2; exit 1; }
[[ $# -ge 1 && $# -le 2 && "$1" =~ ^[0-9a-f]{40}$ ]] || fail 'usage: install.sh COMMIT [--new-key|--settings|--uninstall]'
COMMIT="$1"
MODE="${2:-}"
[[ "$MODE" =~ ^(|--new-key|--settings|--uninstall)$ ]] || fail 'unknown option'
[[ "$(id -u)" == 0 ]] || fail 'run as root'

if [[ "$MODE" == --uninstall ]]; then
    if [[ -f "$ROOT/compose.yaml" ]]; then
        GAMERHQ_WEB_IMAGE=unused docker compose --project-directory "$ROOT" --file "$ROOT/compose.yaml" --profile public down >/dev/null
    fi
    if [[ -f "$STAGING_ROOT/compose.yaml" ]]; then
        BRIDGE_UID="$(id -u "$BRIDGE")"
        runuser -u "$BRIDGE" -- env -i PATH=/usr/local/bin:/usr/bin:/bin HOME=/var/lib/gamerhq-staging-auto-deploy \
            XDG_RUNTIME_DIR="/run/user/$BRIDGE_UID" DOCKER_HOST="unix:///run/user/$BRIDGE_UID/docker.sock" GAMERHQ_WEB_IMAGE=unused \
            docker compose --project-directory "$STAGING_ROOT" --file "$STAGING_ROOT/compose.yaml" down --rmi local >/dev/null
    fi
    docker image ls gamerhq-web --quiet | sort -u | xargs -r docker image rm --force >/dev/null
    rm -f "$SUDOERS" "$ENTRY" "$PROGRAM"
    rm -rf "$ROOT" "$STAGING_ROOT"
    if id "$ACCOUNT" >/dev/null 2>&1; then userdel --remove "$ACCOUNT"; fi
    echo 'WEB_REMOVED (settings in /etc/gamerhq-web* and the certificate volume are kept)'
    exit 0
fi

if [[ "$MODE" == --settings ]]; then
    [[ -t 0 ]] || fail 'run this in a terminal'
    echo 'These details appear publicly in the legal notice of the website.'
    ask() { local value; while :; do read -r -p "$2: " value; [[ -n "$value" ]] && break; done; printf '%s=%s\n' "$1" "$value" >> "$NEW"; }
    NEW="$(mktemp)"
    trap 'rm -f "$NEW"' EXIT
    [[ ! -f "$SETTINGS" ]] || sed '/^GAMERHQ_LEGAL_/d' "$SETTINGS" > "$NEW"
    ask GAMERHQ_LEGAL_NAME 'First and last name'
    ask GAMERHQ_LEGAL_STREET 'Street and number'
    ask GAMERHQ_LEGAL_CITY 'Postcode and city'
    ask GAMERHQ_LEGAL_COUNTRY 'Country'
    ask GAMERHQ_LEGAL_EMAIL 'Email address'
    ask GAMERHQ_LEGAL_HOSTING 'Server provider (company name and country)'
    optional() { local value; read -r -p "$2 (optional, Enter skips): " value; [[ -z "$value" ]] || printf '%s=%s\n' "$1" "$value" >> "$NEW"; }
    optional GAMERHQ_LEGAL_PHONE 'Phone number'
    optional GAMERHQ_LEGAL_VAT_ID 'VAT ID or Wirtschafts-ID'
    install -d -o root -g root -m 700 "$(dirname "$SETTINGS")"
    install -o root -g root -m 600 "$NEW" "$SETTINGS"
    echo WEB_SETTINGS_SAVED
    if [[ -s "$ROOT/current" ]]; then "$PROGRAM" production apply-settings; fi
    exit 0
fi

for tool in docker sudo visudo ssh ssh-keygen sshd curl python3 ss flock; do
    command -v "$tool" >/dev/null || fail "$tool missing"
done
docker compose version >/dev/null || fail 'docker compose missing'
docker network inspect app_default >/dev/null 2>&1 || fail 'network app_default missing: the bot must run on this server first'
id "$BRIDGE" >/dev/null 2>&1 || fail "Staging account $BRIDGE missing"
[[ -f /etc/ssh/ssh_host_ed25519_key.pub ]] || fail 'Ed25519 SSH host key missing'

# 1. Files of this exact commit.
TMP="$(mktemp -d)"
trap 'rm -rf "$TMP"' EXIT
for file in compose.yaml compose.staging.yaml Caddyfile gamerhq-web-release.sh; do
    curl -fsSL --proto '=https' --max-redirs 0 --max-filesize 1048576 -o "$TMP/$file" \
        "https://raw.githubusercontent.com/$REPOSITORY/$COMMIT/deploy/website/$file" || fail "download of $file failed"
done
bash -n "$TMP/gamerhq-web-release.sh" || fail 'release program is damaged'
install -d -o root -g root -m 755 "$ROOT" "$STAGING_ROOT" /usr/local/libexec
install -d -o root -g root -m 700 "$(dirname "$SETTINGS")"
install -o root -g root -m 644 "$TMP/compose.yaml" "$TMP/Caddyfile" "$ROOT/"
install -o root -g root -m 644 "$TMP/compose.staging.yaml" "$STAGING_ROOT/compose.yaml"
install -o root -g root -m 755 "$TMP/gamerhq-web-release.sh" "$PROGRAM"
printf '%s\n' "$COMMIT" > "$ROOT/INSTALLED_COMMIT"
printf '#!/bin/bash\nexec sudo -n %s request "$SSH_ORIGINAL_COMMAND"\n' "$PROGRAM" > "$ENTRY"
chmod 755 "$ENTRY"
GAMERHQ_WEB_IMAGE=unused docker compose --profile public --project-directory "$ROOT" --file "$ROOT/compose.yaml" pull --quiet caddy \
    || fail 'Caddy image could not be downloaded'

# 2. Account without password; sudo for this one program only.
id "$ACCOUNT" >/dev/null 2>&1 || useradd --create-home --shell /bin/bash --comment 'GamerHQ website release' "$ACCOUNT"
usermod --password '*' "$ACCOUNT"
printf 'Defaults:%s !requiretty\n%s ALL=(root) NOPASSWD: %s request *\n' "$ACCOUNT" "$ACCOUNT" "$PROGRAM" > "$TMP/sudoers"
visudo -cqf "$TMP/sudoers" || fail 'sudo rule rejected'
install -o root -g root -m 440 "$TMP/sudoers" "$SUDOERS"

# 3. Dedicated key, forced command; the account cannot edit its own key file.
ACCOUNT_HOME="$(getent passwd "$ACCOUNT" | cut -d: -f6)"
KEYS="$ACCOUNT_HOME/.ssh/authorized_keys"
if [[ -s "$KEYS" && "$MODE" != --new-key ]]; then
    echo "WEB_FILES_UPDATED commit=$COMMIT (existing key kept, GitHub secret unchanged)"
    exit 0
fi
(umask 077; ssh-keygen -q -t ed25519 -N '' -C gamerhq-web-release-github -f "$TMP/key")
install -d -o root -g root -m 755 "$ACCOUNT_HOME/.ssh"
printf 'restrict,command="%s" %s\n' "$ENTRY" "$(cat "$TMP/key.pub")" > "$TMP/authorized_keys"
install -o root -g root -m 644 "$TMP/authorized_keys" "$KEYS"
if command -v restorecon >/dev/null 2>&1; then
    restorecon -RF "$PROGRAM" "$ENTRY" "$SUDOERS" "$ACCOUNT_HOME" >/dev/null 2>&1 || true
fi

# 4. Address as seen from outside.
read -r _ _ SERVER_IP SERVER_PORT <<< "${SSH_CONNECTION:-- - - -}"
public_address() {
    python3 -c 'import ipaddress,sys; sys.exit(not ipaddress.ip_address(sys.argv[1]).is_global)' "$1" 2>/dev/null
}
HOST="${RELEASE_SSH_HOST:-}"
[[ -n "$HOST" ]] || { public_address "$SERVER_IP" && HOST="$SERVER_IP"; } || true
if [[ -z "$HOST" ]]; then
    HOST="$(ip -4 route get 1.1.1.1 2>/dev/null | sed -n 's/.* src \([0-9.]*\).*/\1/p' | head -1)"
    public_address "$HOST" || fail 'public address not found; run again with RELEASE_SSH_HOST=<address> in front'
fi
[[ "$SERVER_PORT" =~ ^[0-9]+$ ]] || SERVER_PORT="$(sshd -T | awk '$1 == "port" {print $2; exit}')"
HOST_KEY="$(cut -d' ' -f1,2 /etc/ssh/ssh_host_ed25519_key.pub)"

# 5. Real login with the new key: only the release program may answer.
printf 'gamerhq-web-host %s\n' "$HOST_KEY" > "$TMP/known_hosts"
login() {
    ssh -F /dev/null -T -p "$SERVER_PORT" -i "$TMP/key" -o BatchMode=yes -o IdentitiesOnly=yes \
        -o StrictHostKeyChecking=yes -o UserKnownHostsFile="$TMP/known_hosts" -o GlobalKnownHostsFile=/dev/null \
        -o HostKeyAlias=gamerhq-web-host -o HostKeyAlgorithms=ssh-ed25519 -o ConnectTimeout=20 \
        "$ACCOUNT@$HOST" "$1" < /dev/null 2>&1
}
if login id > "$TMP/denied" || ! grep -q 'request rejected' "$TMP/denied"; then
    rm -f "$KEYS"
    fail "test login did not work (check AllowUsers in sshd and the firewall for port $SERVER_PORT)"
fi
STATUS="$(login "staging status" && login "production status")" || { echo "$STATUS"; rm -f "$KEYS"; fail 'status test failed'; }

# 6. One value for the GitHub secret. Shown once, then gone from this server.
echo "$STATUS"
echo "WEB_INSTALLED commit=$COMMIT"
echo
echo '=== COPY EVERYTHING BELOW INTO THE GITHUB SECRET (never into a chat) ==='
printf 'host %s\nport %s\nhostkey %s\n' "$HOST" "$SERVER_PORT" "$HOST_KEY"
cat "$TMP/key"
echo '=== END (do not copy this line) ==='
