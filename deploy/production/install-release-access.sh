#!/usr/bin/env bash
# One-time root installer for approved Production releases from GitHub Actions.
#
#   bash install-release-access.sh COMMIT             install or update
#   bash install-release-access.sh COMMIT --new-key   also replace the SSH key
#   bash install-release-access.sh COMMIT --uninstall remove account, key and program
#
# Creates the account gamerhq-release. Its only SSH key may run exactly one
# program (status / deploy / rollback); no shell, no files, no forwarding. The
# running bot, its data and .env are not read or changed by this installer.
# RELEASE_SSH_HOST=<public address> overrides the detected server address.
set -euo pipefail
umask 022

PROGRAM_SHA256=3e1da627c26fcdff60d2fe9c9ca15a7b0c2a364bb73afe175bea4350e51063a1
REPOSITORY=Duy-Phan96/GamerHQ
ACCOUNT=gamerhq-release
LIB=/usr/local/lib/gamerhq-release
PROGRAM=/usr/local/sbin/gamerhq-release
ENTRY=/usr/local/libexec/gamerhq-release-entry
SUDOERS=/etc/sudoers.d/gamerhq-release
STATE=/var/lib/gamerhq-release

fail() { echo "RELEASE_ACCESS_FAILED: $*" >&2; exit 1; }

[[ $# -ge 1 && $# -le 2 && "$1" =~ ^[0-9a-f]{40}$ ]] || fail 'usage: install-release-access.sh COMMIT [--new-key|--uninstall]'
COMMIT="$1"
MODE="${2:-}"
[[ -z "$MODE" || "$MODE" == --new-key || "$MODE" == --uninstall ]] || fail 'unknown option'
[[ "$(id -u)" == 0 ]] || fail 'run as root'

if [[ "$MODE" == --uninstall ]]; then
    rm -f "$SUDOERS" "$ENTRY" "$PROGRAM"
    rm -rf "$LIB"
    if id "$ACCOUNT" >/dev/null 2>&1; then userdel --remove "$ACCOUNT"; fi
    echo "RELEASE_ACCESS_REMOVED state_kept=$STATE"
    exit 0
fi

for tool in docker git runuser sudo visudo systemd-run ssh ssh-keygen sshd curl python3; do
    command -v "$tool" >/dev/null || fail "$tool missing"
done
python3 -c 'import sys; sys.exit(sys.version_info < (3, 9))' || fail 'Python 3.9+ required'
[[ -d /opt/gamerhq/app/.git ]] || fail '/opt/gamerhq/app missing'
[[ -f /etc/ssh/ssh_host_ed25519_key.pub ]] || fail 'Ed25519 SSH host key missing'

# 1. Program from the same exact commit, checksum-bound.
TMP="$(mktemp -d)"
trap 'rm -rf "$TMP"' EXIT
curl -fsSL --proto '=https' --max-redirs 0 --max-filesize 1048576 -o "$TMP/production_release.py" \
    "https://raw.githubusercontent.com/$REPOSITORY/$COMMIT/tools/production_release.py" \
    || fail 'download of the release program failed'
[[ "$(sha256sum "$TMP/production_release.py" | cut -d' ' -f1)" == "$PROGRAM_SHA256" ]] || fail 'checksum mismatch'
install -d -o root -g root -m 755 "$LIB" /usr/local/libexec
install -o root -g root -m 644 "$TMP/production_release.py" "$LIB/production_release.py"
printf '%s\n' "$COMMIT" > "$LIB/INSTALLED_COMMIT"
install -d -o root -g root -m 700 "$STATE" "$STATE/runs" "$STATE/wheels"
printf '#!/bin/bash\nexec /usr/bin/env python3 -I -B %s "$@"\n' "$LIB/production_release.py" > "$PROGRAM"
printf '#!/bin/bash\nexec sudo -n %s request "$SSH_ORIGINAL_COMMAND"\n' "$PROGRAM" > "$ENTRY"
chmod 755 "$PROGRAM" "$ENTRY"

# 2. Account without password; sudo for this one program only.
id "$ACCOUNT" >/dev/null 2>&1 || useradd --create-home --shell /bin/bash --comment 'GamerHQ release' "$ACCOUNT"
usermod --password '*' "$ACCOUNT"
printf 'Defaults:%s !requiretty\n%s ALL=(root) NOPASSWD: %s request *\n' "$ACCOUNT" "$ACCOUNT" "$PROGRAM" > "$TMP/sudoers"
visudo -cqf "$TMP/sudoers" || fail 'sudo rule rejected'
install -o root -g root -m 440 "$TMP/sudoers" "$SUDOERS"

# 3. Dedicated key, forced command; the account cannot edit its own key file.
ACCOUNT_HOME="$(getent passwd "$ACCOUNT" | cut -d: -f6)"
KEYS="$ACCOUNT_HOME/.ssh/authorized_keys"
if [[ -s "$KEYS" && "$MODE" != --new-key ]]; then
    echo "RELEASE_ACCESS_UPDATED commit=$COMMIT (existing key kept, GitHub secret unchanged)"
    exit 0
fi
(umask 077; ssh-keygen -q -t ed25519 -N '' -C gamerhq-release-github -f "$TMP/key")
install -d -o root -g root -m 755 "$ACCOUNT_HOME/.ssh"
printf 'restrict,command="%s" %s\n' "$ENTRY" "$(cat "$TMP/key.pub")" > "$TMP/authorized_keys"
install -o root -g root -m 644 "$TMP/authorized_keys" "$KEYS"
if command -v restorecon >/dev/null 2>&1; then
    restorecon -RF "$LIB" "$PROGRAM" "$ENTRY" "$SUDOERS" "$ACCOUNT_HOME" "$STATE" >/dev/null 2>&1 || true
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
printf 'gamerhq-release-host %s\n' "$HOST_KEY" > "$TMP/known_hosts"
login() {
    ssh -F /dev/null -T -p "$SERVER_PORT" -i "$TMP/key" -o BatchMode=yes -o IdentitiesOnly=yes \
        -o StrictHostKeyChecking=yes -o UserKnownHostsFile="$TMP/known_hosts" -o GlobalKnownHostsFile=/dev/null \
        -o HostKeyAlias=gamerhq-release-host -o HostKeyAlgorithms=ssh-ed25519 -o ConnectTimeout=20 \
        "$ACCOUNT@$HOST" "$1" < /dev/null
}
if login 'id' > "$TMP/denied" 2>/dev/null || ! grep -q 'REQUEST_REJECTED' "$TMP/denied"; then
    rm -f "$KEYS"
    fail "test login did not work (check AllowUsers in sshd and the firewall for port $SERVER_PORT)"
fi
STATUS="$(login "status $(date +%s)-1" 2>/dev/null)" || { echo "$STATUS"; rm -f "$KEYS"; fail 'status test failed'; }

# 6. One value for the GitHub secret. Shown once, then gone from this server.
echo "$STATUS"
echo "RELEASE_ACCESS_INSTALLED commit=$COMMIT"
echo
echo '=== COPY EVERYTHING BELOW INTO THE GITHUB SECRET (never into a chat) ==='
printf 'host %s\nport %s\nhostkey %s\n' "$HOST" "$SERVER_PORT" "$HOST_KEY"
cat "$TMP/key"
echo '=== END (do not copy this line) ==='
