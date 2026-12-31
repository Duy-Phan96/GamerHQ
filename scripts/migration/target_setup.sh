#!/usr/bin/env bash
# Prepare a fresh AlmaLinux 9 server as migration target (#446). Run as root on
# the NEW server; safe to repeat. Starts no bot and copies no data.
#
# Accounts get the same UIDs/GIDs and subordinate ranges as the source server,
# so bind mounts, ACLs and the rootless Staging daemon keep working unchanged.
# SELinux and SSH settings are not changed here.
set -euo pipefail
export LC_ALL=C

fail() { echo "ZIEL_FEHLER: $*" >&2; exit 1; }
[[ "$(id -u)" == 0 ]] || fail 'als root ausfuehren'
# shellcheck source=/dev/null
. /etc/os-release
[[ "${PLATFORM_ID:-}" == platform:el9 && "$(uname -m)" == x86_64 ]] || fail "AlmaLinux 9 (x86_64) noetig, gefunden: ${PRETTY_NAME:-?}"
# Never run this on the source server.
[[ ! -e /opt/gamerhq || -d /var/lib/umzug ]] || fail 'hier liegt schon GamerHQ: das ist der alte Server'

declare -A IDS=([gamerhq]=1000 [amazonbot]=1001 [gamerhq-staging-bridge]=1002)
declare -A HOMES=([gamerhq]=/home/gamerhq [amazonbot]=/home/amazonbot [gamerhq-staging-bridge]=/var/lib/gamerhq-staging-bridge)
declare -A SUBIDS=([gamerhq]=100000 [amazonbot]=165536 [gamerhq-staging-bridge]=231072)
ACCOUNTS=(gamerhq amazonbot gamerhq-staging-bridge)

for name in "${ACCOUNTS[@]}"; do
    for database in passwd group; do
        owner="$(getent "$database" "${IDS[$name]}" | cut -d: -f1 || true)"
        # AlmaLinux cloud images ship an unused default account with UID 1000.
        [[ "$owner" != almalinux ]] || fail "Standardkonto des Images belegt ID ${IDS[$name]}; auf einem frischen Server entfernen mit: userdel -r almalinux"
        [[ -z "$owner" || "$owner" == "$name" ]] || fail "$database: ID ${IDS[$name]} gehoert schon $owner"
    done
done

echo '1/5 Updates und Pakete (dauert einige Minuten)'
dnf -y -q upgrade
dnf -y -q install dnf-plugins-core
dnf config-manager --add-repo https://download.docker.com/linux/centos/docker-ce.repo >/dev/null
dnf -y -q install docker-ce docker-ce-cli containerd.io docker-buildx-plugin docker-compose-plugin \
    docker-ce-rootless-extras slirp4netns fuse-overlayfs shadow-utils acl git rsync tar gzip \
    python3.12 firewalld dbus-broker

echo '2/5 Konten'
for name in "${ACCOUNTS[@]}"; do
    if ! id "$name" >/dev/null 2>&1; then
        groupadd --gid "${IDS[$name]}" "$name"
        options=(--create-home --shell /bin/bash)
        [[ "$name" != gamerhq-staging-bridge ]] || options=(--no-create-home --shell /bin/sh)
        useradd --uid "${IDS[$name]}" --gid "$name" --password '*' --home-dir "${HOMES[$name]}" "${options[@]}" "$name"
    fi
    [[ "$(id -u "$name")" == "${IDS[$name]}" && "$(id -g "$name")" == "${IDS[$name]}" ]] || fail "falsche UID/GID fuer $name"
    for file in /etc/subuid /etc/subgid; do
        sed -i "/^$name:/d" "$file"
        echo "$name:${SUBIDS[$name]}:65536" >> "$file"
    done
done
usermod -aG docker gamerhq
install -d -o root -g root -m 755 /var/lib/gamerhq-staging-bridge

echo '3/5 Firewall: von aussen nur SSH'
systemctl enable --now firewalld
firewall-cmd -q --permanent --add-service=ssh
firewall-cmd -q --permanent --remove-service=cockpit || true
firewall-cmd -q --reload

echo '4/5 Docker'
systemctl enable docker
systemctl restart docker
docker compose version >/dev/null || fail 'docker compose fehlt'
# The Staging user manager hides the rootful socket (InaccessiblePaths). SELinux
# denies systemd that one mount by default; allow it and keep SELinux enforcing.
if [[ "$(getenforce 2>/dev/null || echo Disabled)" != Disabled ]]; then
    policy="$(mktemp -d)"
    echo '(allow init_t container_var_run_t (sock_file (mounton)))' > "$policy/gamerhq_staging_docker_sock.cil"
    semodule -i "$policy/gamerhq_staging_docker_sock.cil" || fail 'SELinux-Regel nicht installiert'
    rm -rf -- "${policy:?}"
fi

echo '5/5 Pruefung'
[[ "$(stat -fc %T /sys/fs/cgroup)" == cgroup2fs ]] || fail 'cgroup v2 fehlt'
[[ "$(cat /proc/sys/user/max_user_namespaces)" -gt 0 ]] || fail 'User-Namespaces sind aus'
install -d -m 700 /var/lib/umzug
echo "CPU=$(nproc) RAM=$(free -m | awk '/^Mem/ {print $2}')MB frei=$(df -h --output=avail / | tail -1 | tr -d ' ')"
echo "Docker=$(docker version --format '{{.Server.Version}}') Treiber=$(docker info --format '{{.Driver}}') SELinux=$(getenforce 2>/dev/null || echo Disabled)"
echo 'ZIEL_BEREIT'
