#!/usr/bin/env bash
# Read-only health and optimisation report for the VPS (#446). Run as root.
# Changes no service, file or container. It prints no environment values, tokens,
# log texts or attacker addresses. "dnf" may refresh its own package list cache.
set -uo pipefail
export LC_ALL=C
[[ "$(id -u)" == 0 ]] || { echo 'Bitte als root ausfuehren.' >&2; exit 1; }

title() { printf '\n== %s\n' "$1"; }
have() { command -v "$1" >/dev/null 2>&1; }
bridge() { runuser -u gamerhq-staging-bridge -- env DOCKER_HOST=unix:///run/user/1002/docker.sock docker "$@"; }
size() { du -sh "$1" 2>/dev/null | cut -f1; }

echo "== SERVER_CHECK $(date '+%F %T %Z') $(uptime -p)"

title 'BOTS'
STATE='{{.Name}} {{.State.Status}} {{if .State.Health}}{{.State.Health.Status}}{{else}}-{{end}} Neustarts={{.RestartCount}} OOM={{.State.OOMKilled}} Autostart={{.HostConfig.RestartPolicy.Name}} seit {{slice .State.StartedAt 0 16}}'
docker inspect gamerhq-bot amazon-affiliate-bot-1 --format "$STATE"
bridge inspect gamerhq-staging-bot --format "$STATE"
echo "Production $(docker exec gamerhq-bot cat /app/VERSION 2>/dev/null), Staging $(bridge exec gamerhq-staging-bot cat /app/BUILD_COMMIT 2>/dev/null | cut -c1-12)"
gamerhq-staging-auto-deploy status 2>/dev/null | grep -E '"(state|time|failedCommit|paused|recoveryRequired)"' | tr -s ' \n' ' '; echo

title 'FEHLER 24H (nur Anzahl und Fehlerart)'
errors() {
    grep -E '^[A-Za-z_][A-Za-z0-9_.]*(Error|Exception|Forbidden|NotFound|Timeout|InvalidData|ConnectionClosed)(:|$)|ERROR|CRITICAL' \
        | grep -oE '[A-Za-z_][A-Za-z0-9_.]*(Error|Exception|Forbidden|NotFound|Timeout|InvalidData|ConnectionClosed)|ERROR|CRITICAL' \
        | sort | uniq -c | sort -rn | head -6
}
echo 'gamerhq-bot:'; docker logs --since 24h gamerhq-bot 2>&1 | errors
echo 'amazon-affiliate-bot-1:'; docker logs --since 24h amazon-affiliate-bot-1 2>&1 | errors
echo 'gamerhq-staging-bot:'; bridge logs --since 24h gamerhq-staging-bot 2>&1 | errors
echo "Kernel OOM 24h: $(journalctl -k --since '-24 h' --no-pager 2>/dev/null | grep -ciE 'out of memory|oom-kill')"
echo "Fehlgeschlagene Dienste: $(systemctl --failed --no-legend --plain | awk '{print $1}' | tr '\n' ' ')"

title 'CPU UND RAM'
echo "Kerne $(nproc), Last 1/5/15 min: $(cut -d' ' -f1-3 /proc/loadavg)"
awk '/^cpu /{t=0; for(i=2;i<=9;i++) t+=$i; printf "Seit dem Start im Schnitt: belegt %.1f%%, Warten auf Platte %.1f%%, vom Anbieter entzogen %.1f%%\n", 100*(t-$5-$6)/t, 100*$6/t, 100*$9/t}' /proc/stat
free -m | awk '/^Mem/{printf "RAM %d MB, belegt %d MB, frei nutzbar %d MB\n",$2,$3,$7} /^Swap/{printf "Swap %d MB, belegt %d MB\n",$2,$3}'
docker stats --no-stream --format '{{.Name}} CPU {{.CPUPerc}} RAM {{.MemUsage}}'
bridge stats --no-stream --format '{{.Name}} CPU {{.CPUPerc}} RAM {{.MemUsage}}'
have sar && sar -q 2>/dev/null | tail -1 || echo 'Verlauf der letzten Stunden: sysstat (sar) nicht installiert'

title 'PLATTE'
df -h --output=target,size,used,avail,pcent / | tail -1
echo "Inodes belegt: $(df --output=ipcent / | tail -1 | tr -d ' ')"
echo "Backups $(size /opt/gamerhq/backups), Production-Daten $(size /opt/gamerhq/data), Staging-Automatik $(size /var/lib/gamerhq-staging-auto-deploy), Docker $(size /var/lib/docker) + $(size /var/lib/containerd), Docker Staging $(size "$(bridge info --format '{{.DockerRootDir}}' 2>/dev/null)")"
echo 'Docker Production:'; docker system df --format '  {{.Type}}: {{.TotalCount}} gesamt, {{.Active}} aktiv, {{.Size}}, freigebbar {{.Reclaimable}}'
echo 'Docker Staging:'; bridge system df --format '  {{.Type}}: {{.TotalCount}} gesamt, {{.Active}} aktiv, {{.Size}}, freigebbar {{.Reclaimable}}'
echo "Gestoppte Container: $(docker ps -aq --filter status=exited --filter status=created | wc -l) Production, $(bridge ps -aq --filter status=exited --filter status=created | wc -l) Staging"

title 'LOGS'
for name in gamerhq-bot amazon-affiliate-bot-1; do
    file="$(docker inspect "$name" --format '{{.LogPath}}')"
    echo "$name $(docker inspect "$name" --format '{{.HostConfig.LogConfig.Type}} {{json .HostConfig.LogConfig.Config}}') $( [[ -f "$file" ]] && du -h "$file" | cut -f1)"
done
echo "gamerhq-staging-bot $(bridge inspect gamerhq-staging-bot --format '{{.HostConfig.LogConfig.Type}} {{json .HostConfig.LogConfig.Config}}')"
journalctl --disk-usage 2>/dev/null
echo "logrotate: $(systemctl is-active logrotate.timer 2>/dev/null)"

title 'BACKUPS'
systemctl show -p Result -p ExecMainExitTimestamp gamerhq-backup.service
backups() {
    local files newest
    files="$(find /opt/gamerhq/backups -maxdepth 1 -type f -name "$1" -printf '%T@ %TF %TH:%TM %s %f\n' 2>/dev/null | sort -n)"
    [[ -n "$files" ]] || { echo "$1: keine"; return; }
    newest="$(tail -1 <<< "$files")"
    awk -v name="$1" '{s+=$4} NR==1{a=$2} END{printf "%s: %d Dateien, %.0f MB, von %s bis %s %s\n",name,NR,s/1e6,a,$2,$3}' <<< "$files"
    python3 -I - "/opt/gamerhq/backups/${newest##* }" <<'PY'
import sqlite3, sys
try:
    link = sqlite3.connect("file:%s?mode=ro&immutable=1" % sys.argv[1], uri=True)
    print("  neuestes pruefen:", link.execute("pragma quick_check").fetchone()[0])
except sqlite3.Error as error:
    print("  neuestes pruefen: FEHLER", type(error).__name__)
PY
}
backups 'gamerhq-daily-*.db'
backups 'gamerhq-update-*.db'
echo "Ordner reviewed-update: $(find /opt/gamerhq -maxdepth 1 -type d -name 'reviewed-update.*' | wc -l)"
systemctl list-timers --no-pager --no-legend 2>/dev/null | grep -E 'gamerhq|logrotate|dnf' | awk '{print "Timer", $(NF-1)}'

title 'UPDATES'
updates="$(timeout 120 dnf -q check-update 2>/dev/null)"
case $? in 0|100) echo "Offene Updates: $(awk '/^Obsoleting/{exit} NF==3 && $1 ~ /\./ {n++} END{print n+0}' <<< "$updates")";; *) echo 'Offene Updates: Abfrage fehlgeschlagen';; esac
echo "Davon Sicherheit: $(timeout 120 dnf -q updateinfo list --security 2>/dev/null | awk 'NF>=3{print $NF}' | sort -u | wc -l)"
echo "Automatische Updates: $(systemctl is-enabled --quiet dnf-automatic.timer 2>/dev/null && echo ja || echo nein)"
echo "Kernel aktiv $(uname -r), neuester $(rpm -q --last kernel-core 2>/dev/null | head -1 | awk '{sub("kernel-core-","",$1); print $1}')"
if have needs-restarting; then needs-restarting -r >/dev/null 2>&1 && echo 'Neustart noetig: nein' || echo 'Neustart noetig: ja'; else echo 'needs-restarting fehlt, nur Kernelvergleich'; fi

title 'NETZ UND SICHERHEIT'
echo 'Von aussen erreichbare Ports (ohne Firewall betrachtet):'
ss -tulnpH | awk '$5 !~ /^(127\.|\[::1\]|\[::ffff:127\.)/ {p=$7; sub(/.*\(\("/,"",p); sub(/".*/,"",p); print "  " $1, $5, p}' | sort -u
echo "Firewall $(firewall-cmd --state 2>&1): Dienste $(firewall-cmd --list-services 2>/dev/null), Ports $(firewall-cmd --list-ports 2>/dev/null)"
sshd -T 2>/dev/null | grep -E '^(permitrootlogin|passwordauthentication|kbdinteractiveauthentication) ' | tr '\n' ';'; echo
if have fail2ban-client; then fail2ban-client status sshd 2>/dev/null | grep -E 'Currently|Total' | tr -d '|`' | tr -s ' \t-' ' ' | tr '\n' ';'; echo; fi
echo "Falsche SSH-Anmeldungen 24h: $(journalctl -u sshd --since '-24 h' --no-pager 2>/dev/null | grep -cE 'Failed password|Invalid user|authenticating user')"
echo 'Schluessel fuer root (nur Name):'
ssh-keygen -lf /root/.ssh/authorized_keys 2>/dev/null | awk '{$1="";$2=""; print " " $0}'
echo "Alter Server noch erlaubt: $(grep -c '74-91-132-250' /root/.ssh/authorized_keys 2>/dev/null)"
echo "SELinux $(getenforce 2>/dev/null), neue Sperren 24h: $(ausearch -m avc,user_avc -ts yesterday 2>/dev/null | grep denied | grep -cvE 'nnp_transition|bounded_transition')"
echo "Uhrzeit synchron: $(timedatectl show -p NTPSynchronized --value 2>/dev/null)"
echo "Aktive Dienste: $(systemctl list-units --type=service --state=running --no-legend --plain | awk '{sub(".service","",$1); print $1}' | tr '\n' ' ')"
printf '\n== SERVER_CHECK_ENDE\n'
