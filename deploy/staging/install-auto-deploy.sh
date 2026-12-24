#!/usr/bin/env bash
# One-time root installer for automatic Staging updates (tools/staging_auto_deploy.py).
#
#   bash install-auto-deploy.sh COMMIT              install or update, then start the timer
#   bash install-auto-deploy.sh COMMIT --uninstall  stop and remove timer/service/wrapper
#
# COMMIT is the exact GamerHQ commit this script was downloaded from. The updater
# is fetched from the same commit and must match UPDATER_SHA256 below (CI keeps
# the value in sync). Production (/opt/gamerhq, its Docker daemon and data) is
# not read or changed: the updater runs as gamerhq-staging-bridge against the
# rootless Staging daemon only.
set -euo pipefail
umask 022

UPDATER_SHA256=924703e9e8758fd78f61306a1d027fa909f78fada424dd143c3b159118b3aa9d
REPOSITORY=Duy-Phan96/GamerHQ
ACCOUNT=gamerhq-staging-bridge
CONTAINER=gamerhq-staging-bot
LIB=/usr/local/lib/gamerhq-staging-auto-deploy
WRAPPER=/usr/local/bin/gamerhq-staging-auto-deploy
CONFIG=/etc/gamerhq-staging-auto-deploy/config.json
STATE=/var/lib/gamerhq-staging-auto-deploy
UNIT=gamerhq-staging-auto-deploy

fail() { echo "AUTO_DEPLOY_INSTALL_FAILED: $*" >&2; exit 1; }

[[ $# -ge 1 && "$1" =~ ^[0-9a-f]{40}$ ]] || fail 'usage: install-auto-deploy.sh COMMIT [--uninstall]'
COMMIT="$1"
[[ "$(id -u)" == 0 ]] || fail 'run as root'

if [[ "${2:-}" == --uninstall ]]; then
    systemctl disable --now "$UNIT.timer" 2>/dev/null || true
    rm -f "/etc/systemd/system/$UNIT.service" "/etc/systemd/system/$UNIT.timer" "$WRAPPER"
    rm -rf "$LIB"
    systemctl daemon-reload
    echo "AUTO_DEPLOY_UNINSTALLED state_kept=$STATE config_kept=$CONFIG"
    exit 0
fi

# 1. Existing Staging account, rootless daemon and healthy bot.
id "$ACCOUNT" >/dev/null 2>&1 || fail "account $ACCOUNT missing"
UID_NUM="$(id -u "$ACCOUNT")"
GID_NUM="$(id -g "$ACCOUNT")"
SOCKET="/run/user/$UID_NUM/docker.sock"
[[ -S "$SOCKET" ]] || fail "rootless Docker socket $SOCKET missing"
as_bridge() {
    runuser -u "$ACCOUNT" -- env -i PATH=/usr/local/bin:/usr/bin:/bin HOME="$STATE" \
        XDG_RUNTIME_DIR="/run/user/$UID_NUM" DOCKER_HOST="unix://$SOCKET" \
        DOCKER_CONFIG="$STATE/docker-config" "$@"
}
mkdir -p "$STATE"
chown "$UID_NUM:$GID_NUM" "$STATE"
chmod 700 "$STATE"
install -d -o "$UID_NUM" -g "$GID_NUM" -m 700 "$STATE/docker-config" "$STATE/wheels"
HEALTH="$(as_bridge docker inspect "$CONTAINER" --format '{{.State.Health.Status}}')" \
    || fail "container $CONTAINER not visible in the Staging daemon"
[[ "$HEALTH" == healthy ]] || fail "container $CONTAINER is $HEALTH, not healthy"
as_bridge docker compose version >/dev/null || fail 'docker compose plugin missing for the Staging account'
FILES="$(as_bridge docker inspect "$CONTAINER" --format '{{index .Config.Labels "com.docker.compose.project.config_files"}}')"
[[ -n "$FILES" ]] || fail 'container has no Compose file label'
case ",$FILES," in *,/opt/gamerhq/*|*,/etc/gamerhq/*) fail 'Compose files point into Production paths';; esac

# 2. Interpreter (3.9+, standard library only).
PYTHON=/opt/gamerhq-staging/deployment-worker/.venv/bin/python
[[ -x "$PYTHON" ]] || PYTHON="$(command -v python3.12 || command -v python3)"
"$PYTHON" -c 'import sys; sys.exit(sys.version_info < (3, 9))' || fail "Python 3.9+ required ($PYTHON)"

# 3. Updater from the same exact commit, checksum-bound.
TMP="$(mktemp -d)"
trap 'rm -rf "$TMP"' EXIT
curl -fsSL --proto '=https' --max-redirs 0 --max-filesize 1048576 \
    -o "$TMP/staging_auto_deploy.py" \
    "https://raw.githubusercontent.com/$REPOSITORY/$COMMIT/tools/staging_auto_deploy.py" \
    || fail 'download of the updater failed'
[[ "$(sha256sum "$TMP/staging_auto_deploy.py" | cut -d' ' -f1)" == "$UPDATER_SHA256" ]] \
    || fail 'updater checksum mismatch'
install -d -o root -g root -m 755 "$LIB"
install -o root -g root -m 644 "$TMP/staging_auto_deploy.py" "$LIB/staging_auto_deploy.py"
printf '%s\n' "$COMMIT" > "$LIB/INSTALLED_COMMIT"

# 4. Configuration (kept on re-install; root-owned, readable by the account).
install -d -o root -g "$GID_NUM" -m 750 "$(dirname "$CONFIG")"
if [[ ! -f "$CONFIG" ]]; then
    cat > "$CONFIG" <<EOF
{
  "repository": "$REPOSITORY",
  "branch": "develop",
  "requiredChecks": ["staging-web", "staging-access", "staging-rhel", "test (3.12)", "test (3.14)"],
  "container": "$CONTAINER",
  "stateDir": "$STATE",
  "wheelDirs": ["$STATE/wheels", "/opt/gamerhq-staging/artifacts"],
  "tokenFile": "/etc/gamerhq-staging-auto-deploy/github-token",
  "healthTimeout": 300
}
EOF
fi
chown root:"$GID_NUM" "$CONFIG"
chmod 640 "$CONFIG"

# 5. Wrapper for the owner: always runs as the Staging account.
cat > "$WRAPPER" <<EOF
#!/usr/bin/env bash
# gamerhq-staging-auto-deploy {status|run|retry|pause|resume|clear-recovery}
set -euo pipefail
[[ "\$(id -u)" == 0 ]] || { echo 'run as root' >&2; exit 1; }
exec runuser -u $ACCOUNT -- env -i PATH=/usr/local/bin:/usr/bin:/bin HOME=$STATE \\
    XDG_RUNTIME_DIR=/run/user/$UID_NUM DOCKER_HOST=unix://$SOCKET DOCKER_CONFIG=$STATE/docker-config \\
    $PYTHON -I -B $LIB/staging_auto_deploy.py "\$@"
EOF
chmod 755 "$WRAPPER"

# 6. systemd service + timer (every 3 minutes; public GitHub API allows 60 requests/hour,
#    one run needs at most two before a deployment).
cat > "/etc/systemd/system/$UNIT.service" <<EOF
[Unit]
Description=GamerHQ Staging automatic update from develop
After=network-online.target user@$UID_NUM.service
Wants=network-online.target

[Service]
Type=oneshot
User=$ACCOUNT
Group=$GID_NUM
Environment=PATH=/usr/local/bin:/usr/bin:/bin HOME=$STATE XDG_RUNTIME_DIR=/run/user/$UID_NUM
Environment=DOCKER_HOST=unix://$SOCKET DOCKER_CONFIG=$STATE/docker-config
ExecStart=$PYTHON -I -B $LIB/staging_auto_deploy.py run
TimeoutStartSec=3600
NoNewPrivileges=yes
PrivateTmp=yes
ProtectSystem=strict
ReadWritePaths=$STATE
InaccessiblePaths=-/opt/gamerhq -/root -/var/lib/docker
RestrictSUIDSGID=yes
EOF
cat > "/etc/systemd/system/$UNIT.timer" <<EOF
[Unit]
Description=GamerHQ Staging automatic update every 3 minutes

[Timer]
OnBootSec=5min
OnUnitActiveSec=3min
AccuracySec=10s
Persistent=true

[Install]
WantedBy=timers.target
EOF
if command -v restorecon >/dev/null 2>&1; then
    restorecon -RF "$LIB" "$WRAPPER" "$CONFIG" "/etc/systemd/system/$UNIT.service" \
        "/etc/systemd/system/$UNIT.timer" "$STATE" >/dev/null 2>&1 || true
fi
systemctl daemon-reload

# 7. Read-only self-check as the account, then arm the timer and start one run.
"$WRAPPER" status >/dev/null || fail 'updater self-check failed'
systemctl enable "$UNIT.timer" >/dev/null
# restart (not only start) so a re-install picks up a changed interval.
systemctl restart "$UNIT.timer"
systemctl start --no-block "$UNIT.service"
echo "AUTO_DEPLOY_INSTALLED commit=$COMMIT branch=develop interval=3min"
echo "Progress: journalctl -u $UNIT -f    Status: $WRAPPER status"
