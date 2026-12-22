#!/usr/bin/env bash
# Read-only inventory of the current VPS before a migration (#446).
#
#   bash source_inventory.sh        (as root; prints a plain-text report)
#
# Starts, stops, installs, changes and writes nothing. It never reads .env
# files, database contents, container environments, commands or logs. Docker is
# queried through fixed field templates, never with a raw inspect. Cron lines
# are reduced to schedule and file paths. Public IPv4/IPv6 addresses and
# token-like strings are masked in the whole report.
set -uo pipefail
export LC_ALL=C PATH=/usr/sbin:/usr/bin:/sbin:/bin GIT_OPTIONAL_LOCKS=0

[[ "$(id -u)" == 0 ]] || { echo 'INVENTORY_ROOT_REQUIRED' >&2; exit 2; }

STAGING_USER=gamerhq-staging-bridge
STAGING_UID="$(id -u "$STAGING_USER" 2>/dev/null || true)"

head1() { printf '\n## %s\n' "$*"; }
q() { timeout 60 "$@" 2>/dev/null || echo "(nicht verfuegbar: $1)"; }

mask() {
    sed -E \
        -e 's/[A-Za-z0-9_-]{23,28}\.[A-Za-z0-9_-]{6,7}\.[A-Za-z0-9_-]{27,}/[token]/g' \
        -e 's/((token|secret|passw(or)?d|api_?key|auth)[A-Za-z0-9_-]*[=:])[^[:space:]]+/\1[maskiert]/Ig' \
        -e 's#(://)[^/@[:space:]]+@#\1[maskiert]@#g' \
        -e 's/\b(127|10|0)\.([0-9]{1,3}\.[0-9]{1,3}\.[0-9]{1,3})\b/\1_\2/g' \
        -e 's/\b192\.168\.([0-9]{1,3}\.[0-9]{1,3})\b/192_168.\1/g' \
        -e 's/\b172\.(1[6-9]|2[0-9]|3[01])\.([0-9]{1,3}\.[0-9]{1,3})\b/172_\1.\2/g' \
        -e 's/\b[0-9]{1,3}\.[0-9]{1,3}\.[0-9]{1,3}\.[0-9]{1,3}\b/[IPv4]/g' \
        -e 's/\b(127|10|0)_([0-9])/\1.\2/g; s/\b192_168\./192.168./g; s/\b172_([0-9])/172.\1/g' \
        -e 's/\b[23][0-9a-f]{3}:[0-9a-f:]*:[0-9a-f:]*/[IPv6]/Ig'
}

FIELDS='{{.Name}}
  Image: {{.Config.Image}} {{.Image}}
  Status: {{.State.Status}} Health={{if .State.Health}}{{.State.Health.Status}}{{else}}-{{end}} Restart={{.HostConfig.RestartPolicy.Name}} Start={{.State.StartedAt}}
  Limits: RAM={{.HostConfig.Memory}} NanoCPU={{.HostConfig.NanoCPUs}} PIDs={{if .HostConfig.PidsLimit}}{{.HostConfig.PidsLimit}}{{else}}-{{end}} User={{.Config.User}}
  Compose: {{index .Config.Labels "com.docker.compose.project"}} / {{index .Config.Labels "com.docker.compose.service"}} / {{index .Config.Labels "com.docker.compose.project.config_files"}}
{{range $p, $b := .HostConfig.PortBindings}}{{range $b}}  Port: {{.HostIP}}:{{.HostPort}} -> {{$p}}
{{end}}{{end}}{{range $n, $x := .NetworkSettings.Networks}}  Netz: {{$n}}
{{end}}{{range .Mounts}}  Mount: {{.Type}} {{if .Name}}{{.Name}}{{else}}{{.Source}}{{end}} -> {{.Destination}} rw={{.RW}}
{{end}}'
# Printed only after the grep below keeps the Traefik router rules (host names).
LABELS='{{range $k, $v := .Config.Labels}}{{$k}}={{$v}}
{{end}}'

docker_report() {  # arguments: docker command prefix
    local ids id
    echo "Version: $(q "$@" version --format '{{.Server.Version}}')"
    echo "Speicherort: $(q "$@" info --format '{{.DockerRootDir}} Treiber={{.Driver}} Cgroup=v{{.CgroupVersion}}')"
    ids="$(timeout 60 "$@" ps -aq 2>/dev/null)" || { echo '(Daemon nicht erreichbar)'; return; }
    echo '--- Container'
    for id in $ids; do
        q "$@" inspect --format "$FIELDS" "$id" | sed '/^$/d'
        timeout 60 "$@" inspect --format "$LABELS" "$id" 2>/dev/null \
            | grep -E '^traefik\.(http|tcp)\.routers\.[^=]+\.rule=' | sed 's/^/  Route: /'
    done
    echo '--- Aktuelle Last'
    q "$@" stats --no-stream --format '{{.Name}} CPU={{.CPUPerc}} RAM={{.MemUsage}}'
    echo '--- Volumes'
    q "$@" volume ls --format '{{.Driver}} {{.Name}}'
    echo '--- Netzwerke'
    q "$@" network ls --format '{{.Driver}} {{.Name}}'
    echo '--- Images'
    q "$@" image ls --format '{{.Repository}}:{{.Tag}} {{.ID}} {{.Size}}'
    echo '--- Speicherverbrauch'
    q "$@" system df
}

as_staging() {
    runuser -u "$STAGING_USER" -- env -i PATH=/usr/local/bin:/usr/bin:/bin \
        HOME=/nonexistent XDG_RUNTIME_DIR="/run/user/$STAGING_UID" \
        DBUS_SESSION_BUS_ADDRESS="unix:path=/run/user/$STAGING_UID/bus" "$@"
}

cron_lines() {  # keep schedule and absolute file paths, drop everything else
    awk '/^[[:space:]]*(#|$)/ || /^[[:space:]]*[A-Za-z_]+[[:space:]]*=/ {next}
         { n = ($1 ~ /^@/) ? 1 : 5; out = "  "
           for (i = 1; i <= n; i++) out = out $i " "
           for (i = n + 1; i <= NF; i++) if ($i ~ /^\/[A-Za-z0-9_.\/-]+$/) out = out $i " "
           print out }'
}

report() {
    echo "GAMERHQ_INVENTORY v1 $(date -u +%FT%TZ)"

    head1 System
    grep -E '^(PRETTY_NAME|ID|VERSION_ID)=' /etc/os-release
    echo "Kernel: $(uname -rm)  Virtualisierung: $(systemd-detect-virt 2>/dev/null)"
    echo "CPU: $(nproc) x $(lscpu | sed -n 's/^Model name:[[:space:]]*//p' | head -1)"
    echo "Laufzeit/Last: $(uptime)"
    echo "Zeitzone: $(readlink /etc/localtime)"
    echo "SELinux: $(q getenforce)  cgroup: $(stat -fc %T /sys/fs/cgroup)"
    free -m
    df -hT -x tmpfs -x devtmpfs -x overlay
    df -i / | tail -1 | awk '{print "Inodes / belegt: " $5}'

    head1 'Benutzer und Isolation'
    getent passwd | awk -F: '($3 >= 1000 && $3 < 65000) || /gamerhq/ {print $1, "uid=" $3, "gid=" $4, "home=" $6, "shell=" $7}'
    getent group docker | awk -F: '{print "Gruppe docker: " $4}'
    grep -h gamerhq /etc/subuid /etc/subgid 2>/dev/null
    echo "Linger: $(ls /var/lib/systemd/linger 2>/dev/null | tr '\n' ' ')"
    echo "Python: $(find /usr/bin /usr/local/bin -maxdepth 1 -name 'python3*' -not -name '*config*' 2>/dev/null | sort | tr '\n' ' ')"

    head1 'Docker (Production, rootful)'
    docker_report docker --host unix:///run/docker.sock

    head1 'Docker (Staging, rootless)'
    if [[ -n "$STAGING_UID" && -S "/run/user/$STAGING_UID/docker.sock" ]]; then
        docker_report docker --host "unix:///run/user/$STAGING_UID/docker.sock"
    else
        echo '(kein Staging-Konto oder kein Socket)'
    fi

    head1 'Production-Dateien'
    for path in /opt/gamerhq /opt/gamerhq/app /opt/gamerhq/.env /opt/gamerhq/data /opt/gamerhq/backups; do
        stat -c '%A %U:%G (%u:%g) %n' "$path" 2>/dev/null || echo "fehlt: $path"
    done
    if [[ -d /opt/gamerhq/app/.git ]]; then
        # Run as the checkout owner; optional locks are off, so the index stays untouched.
        g() { runuser -u "$(stat -c %U /opt/gamerhq/app)" -- env GIT_OPTIONAL_LOCKS=0 git -C /opt/gamerhq/app "$@" 2>/dev/null; }
        echo "Branch: $(g branch --show-current)  Commit: $(g rev-parse HEAD)  VERSION: $(cat /opt/gamerhq/app/VERSION 2>/dev/null)"
        echo "Lokale Aenderungen: $(g status --porcelain | wc -l)"
    fi
    echo "Backups: $(find /opt/gamerhq/backups -maxdepth 1 -name '*.db' 2>/dev/null | wc -l) Dateien, neueste:"
    find /opt/gamerhq/backups -maxdepth 1 -name '*.db' -printf '%TY-%Tm-%Td %TH:%TM %s %f\n' 2>/dev/null | sort | tail -3
    echo 'Recovery-Ordner (reviewed-update.*):'
    find /opt/gamerhq -maxdepth 1 -name 'reviewed-update.*' -printf '%TY-%Tm-%Td %TH:%TM %f\n' 2>/dev/null | sort | tail -5 \
        | while read -r day time name; do
            echo "$day $time $name main=$(head -c 40 "/opt/gamerhq/$name/approved-main" 2>/dev/null) result=$(head -c 40 "/opt/gamerhq/$name/result" 2>/dev/null)"
        done

    head1 'Staging-Dateien'
    for path in /opt/gamerhq-staging/* /etc/gamerhq-staging /etc/gamerhq-staging/* /etc/gamerhq /etc/gamerhq/* \
                /etc/gamerhq-staging-auto-deploy/* /var/lib/gamerhq-staging-*; do
        [[ -e "$path" ]] && stat -c '%A %U:%G %n' "$path"
    done
    echo "Auto-Deploy Updater-Commit: $(cat /usr/local/lib/gamerhq-staging-auto-deploy/INSTALLED_COMMIT 2>/dev/null)"
    find /var/lib/gamerhq-staging-auto-deploy/wheels /opt/gamerhq-staging/artifacts -name '*.whl' -printf 'Wheel: %f\n' 2>/dev/null | sort -u

    head1 'Groesse der Ordner'
    timeout 120 du -xsh /opt/* /var/lib/gamerhq-staging-* /var/lib/docker/volumes /srv /home /root 2>/dev/null
    echo 'Weitere Verzeichnisse mit Compose-Dateien:'
    find /opt /srv /home /root -xdev -maxdepth 4 \( -name 'compose*.y*ml' -o -name 'docker-compose*.y*ml' -o -name 'compose.json' \) 2>/dev/null \
        | grep -v '/node_modules/' | head -30

    head1 'Datenbankdateien (nur Name und Groesse)'
    find /opt /srv /home /var/lib/docker/volumes /var/lib/gamerhq-staging-auto-deploy -xdev -type f \
        \( -name '*.db' -o -name '*.sqlite' -o -name '*.sqlite3' \) \
        -not -path '*/backups/*' -not -path '*/snapshots/*' -not -path '*/rehearsal.*' \
        -printf '%s %TY-%Tm-%Td %p\n' 2>/dev/null | sort -k3 | head -60
    echo "Datenbankdienste auf dem Host: $(systemctl list-units --type=service --state=running --plain --no-legend 2>/dev/null | awk '{print $1}' | grep -Ei 'postgres|mysql|mariadb|redis|mongo' | tr '\n' ' ')"

    head1 'systemd'
    echo '--- Timer'
    q systemctl list-timers --all --no-pager --no-legend | sed 's/^/  /'
    echo '--- Eigene Units'
    find /etc/systemd/system /etc/systemd/user -maxdepth 2 -type f \( -name '*.service' -o -name '*.timer' -o -name '*.conf' \) 2>/dev/null
    echo '--- Laufende Dienste'
    q systemctl list-units --type=service --state=running --plain --no-legend --no-pager | awk '{print "  " $1}'
    echo '--- Fehlgeschlagen'
    q systemctl list-units --state=failed --plain --no-legend --no-pager | awk '{print "  " $1}'
    if [[ -n "$STAGING_UID" ]]; then
        echo '--- Timer und Dienste des Staging-Kontos'
        as_staging_units
    fi

    head1 Cronjobs
    local file
    for file in /etc/crontab /etc/cron.d/* /var/spool/cron/* /var/spool/cron/crontabs/*; do
        [[ -f "$file" ]] && { echo "$file"; cron_lines < "$file"; }
    done
    echo "cron.daily/weekly/monthly/hourly: $(ls /etc/cron.hourly /etc/cron.daily /etc/cron.weekly /etc/cron.monthly 2>/dev/null | tr '\n' ' ')"

    head1 'Firewall und Netzwerk'
    if command -v firewall-cmd >/dev/null; then
        echo "firewalld: $(firewall-cmd --state 2>&1)"
        firewall-cmd --get-active-zones 2>/dev/null
        for zone in $(firewall-cmd --get-active-zones 2>/dev/null | awk '/^[^ ]/ {print $1}'); do
            firewall-cmd --zone="$zone" --list-all 2>/dev/null
        done
    fi
    command -v ufw >/dev/null && q ufw status
    echo "nftables: $(nft list tables 2>/dev/null | tr '\n' ';')"
    echo '--- Offene Ports (ohne Prozessargumente)'
    ss -Htulnp 2>/dev/null | awk '{p = $7; sub(/.*\(\("/, "", p); sub(/".*/, "", p); print "  " $1, $5, p}' | sort -u
    echo '--- SSH'
    sshd -T 2>/dev/null | grep -E '^(port|permitrootlogin|passwordauthentication|pubkeyauthentication) '
    find /etc/ssh/sshd_config.d -type f 2>/dev/null
    echo "Caddy: $(systemctl is-active caddy 2>/dev/null)  nginx: $(systemctl is-active nginx 2>/dev/null)"

    echo
    echo 'INVENTORY_DONE changed=nothing'
}

as_staging_units() {
    as_staging timeout 60 systemctl --user list-timers --all --no-pager --no-legend
    as_staging timeout 60 systemctl --user list-units --type=service --state=running --plain --no-legend --no-pager | awk '{print $1}'
}

report 2>/dev/null | mask
