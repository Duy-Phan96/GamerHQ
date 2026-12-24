#!/usr/bin/env bash
# Move the GamerHQ services from this server to a prepared target (#446).
# Run as root on the OLD server. The target comes from /root/.umzug/ziel.
#
#   migrate.sh check            read-only: connection, target accounts, space
#   migrate.sh status           where each service runs
#   migrate.sh copy SERVICE     copy images and files; the old service keeps running
#   migrate.sh probe SERVICE    offline test on the target; starts no bot
#   migrate.sh switch SERVICE   stop here, final copy, start on the target
#   migrate.sh back SERVICE     stop on the target, copy data back, start here
#   migrate.sh back SERVICE --ohne-ziel   target is off: start here with old data
#
# SERVICE: staging | amazon-staging | amazon | production
#
# A service never runs on both servers: each side is stopped and verified before
# the other starts. Files are deleted only on the target, and only while the
# service is not active there. If `switch` fails before the target was started,
# the old service is started again. Private files travel only over SSH between
# the two servers; their contents are never printed. n8n/Traefik are not moved.
set -euo pipefail
export LC_ALL=C
umask 077

DIR=/root/.umzug
KEY=$DIR/schluessel
BRIDGE=gamerhq-staging-bridge
BRIDGE_UID=1002

fail() { echo "UMZUG_FEHLER: $*" >&2; exit 1; }
say() { echo "[$(date -u +%H:%M:%S)] $*"; }

[[ "$(id -u)" == 0 ]] || fail 'als root ausfuehren'
[[ $# -ge 1 ]] || { sed -n '5,14p' "$0"; exit 2; }
COMMAND="$1"
SERVICE="${2:-}"
[[ -f "$DIR/ziel" && -f "$KEY" ]] || fail "$DIR/ziel oder $KEY fehlt (siehe Plan)"
TARGET="$(tr -d '[:space:]' < "$DIR/ziel")"
[[ "$TARGET" =~ ^[0-9A-Za-z.-]+$ ]] || fail "ungueltige Adresse in $DIR/ziel"
SSH=(ssh -i "$KEY" -o BatchMode=yes -o ConnectTimeout=15 -o ServerAliveInterval=15
    -o UserKnownHostsFile="$DIR/known_hosts" -o StrictHostKeyChecking=yes)
RSYNC_SSH="${SSH[*]}"

target() {  # run one command on the target with safely quoted arguments
    local line
    printf -v line '%q ' "$@"
    "${SSH[@]}" "root@$TARGET" "$line" < /dev/null
}
target_script() {  # run the script on stdin on the target
    local line
    printf -v line '%q ' bash -s -- "$@"
    "${SSH[@]}" "root@$TARGET" "$line"
}

exec 8>"$DIR/lock"
flock -n 8 || fail 'ein anderer Umzugsschritt laeuft noch'

ROOTFUL=(docker --host unix:///run/docker.sock)
ROOTLESS=(runuser -u "$BRIDGE" -- env -i PATH=/usr/local/bin:/usr/bin:/bin HOME=/var/lib/gamerhq-staging-auto-deploy
    "XDG_RUNTIME_DIR=/run/user/$BRIDGE_UID" "DOCKER_HOST=unix:///run/user/$BRIDGE_UID/docker.sock"
    DOCKER_CONFIG=/var/lib/gamerhq-staging-auto-deploy/docker-config)

select_service() {
    UNITS=() TIMERS=() PROFILE=()
    DOCKER=("${ROOTFUL[@]}")
    case "$1" in
        production)
            CONTAINER=gamerhq-bot DATA=/opt/gamerhq/data
            FILES=(/opt/gamerhq)
            UNITS=(/etc/systemd/system/gamerhq-backup.service /etc/systemd/system/gamerhq-backup.timer)
            TIMERS=(gamerhq-backup.timer) ;;
        amazon)
            CONTAINER=amazon-affiliate-bot-1 DATA=/opt/amazon-affiliate/data
            FILES=(/opt/amazon-affiliate) ;;
        amazon-staging)
            CONTAINER=amazon-affiliate-staging-bot-1 DATA=/opt/amazon-affiliate-staging/data
            FILES=(/opt/amazon-affiliate-staging) ;;
        staging)
            CONTAINER=gamerhq-staging-bot DATA=/opt/gamerhq-staging/data
            DOCKER=("${ROOTLESS[@]}" docker)
            FILES=(/opt/gamerhq-staging /etc/gamerhq-staging /etc/gamerhq-staging-auto-deploy
                /var/lib/gamerhq-staging-auto-deploy /usr/local/lib/gamerhq-staging-auto-deploy)
            UNITS=(/etc/systemd/system/gamerhq-staging-auto-deploy.service
                /etc/systemd/system/gamerhq-staging-auto-deploy.timer
                "/etc/systemd/system/user@$BRIDGE_UID.service.d/gamerhq-staging.conf"
                /usr/local/bin/gamerhq-staging-auto-deploy)
            TIMERS=(gamerhq-staging-auto-deploy.timer)
            PROFILE=(--profile live-acceptance) ;;
        *) fail 'SERVICE: staging | amazon-staging | amazon | production' ;;
    esac
    MARK="/var/lib/umzug/$1.aktiv"
}

field() { "${DOCKER[@]}" inspect "$CONTAINER" --format "$1"; }
label() { field "{{with index .Config.Labels \"com.docker.compose.$1\"}}{{.}}{{end}}"; }
target_field() { target "${DOCKER[@]}" inspect "$CONTAINER" --format "$1" 2>/dev/null; }
target_image() { target "${DOCKER[@]}" image inspect "$1" --format '{{.Id}}' 2>/dev/null || true; }

read_container() {  # identity of the container on this server, never its environment
    local item list
    IMAGE="$(field '{{.Image}}')" || fail "Container $CONTAINER fehlt hier"
    [[ "$IMAGE" =~ ^sha256:[0-9a-f]{64}$ ]] || fail 'Image-ID nicht lesbar'
    COMPOSE_SERVICE="$(label service)"
    TARGET_COMPOSE=("${DOCKER[@]}")
    # The Staging Compose file expects its image in this variable.
    [[ "$SERVICE" != staging ]] || TARGET_COMPOSE=("${ROOTLESS[@]}" "GAMERHQ_STAGING_IMAGE=$IMAGE" docker)
    TARGET_COMPOSE+=(compose --project-name "$(label project)" --project-directory "$(label project.working_dir)")
    IFS=, read -ra list <<< "$(label project.environment_file)"
    for item in "${list[@]}"; do [[ -z "$item" ]] || TARGET_COMPOSE+=(--env-file "$item"); done
    IFS=, read -ra list <<< "$(label project.config_files)"
    for item in "${list[@]}"; do [[ -z "$item" ]] || TARGET_COMPOSE+=(--file "$item"); done
    TARGET_COMPOSE+=("${PROFILE[@]}")
}

not_active_on_target() {
    local state
    state="$(target_script "$MARK" <<< 'test -e "$1" && echo aktiv || echo frei')" || fail 'neuer Server nicht erreichbar'
    [[ "$state" == frei ]] || fail "$SERVICE laeuft schon auf dem neuen Server; Kopieren wuerde neue Daten ueberschreiben"
    [[ "$(target_field '{{.State.Running}}' || true)" != true ]] || fail "$CONTAINER laeuft auf dem neuen Server"
}

push() {  # copy absolute paths to the same place on the target
    rsync -aHAR --no-implied-dirs --numeric-ids --delete -e "$RSYNC_SSH" "$@" "root@$TARGET:/"
}

MANIFEST='cd "$1" && find . -type f ! -name "*.instance.lock" -print0 | sort -z | xargs -0 -r sha256sum | sha256sum | cut -d" " -f1'
same_data() {
    local here there
    here="$(bash -c "$MANIFEST" _ "$DATA")"
    there="$(target bash -c "$MANIFEST" _ "$DATA")"
    [[ -n "$here" && "$here" == "$there" ]]
}

send_image() {  # send_image IMAGE_ID; keeps tags and the exact image ID
    local names line
    if [[ "$(target_image "$1")" == "$1" ]]; then
        say "Image schon vorhanden: ${1:7:12}"
        return
    fi
    mapfile -t names < <("${DOCKER[@]}" image inspect "$1" --format '{{range .RepoTags}}{{println .}}{{end}}' | sed '/^$/d')
    (( ${#names[@]} )) || fail 'Image hat keinen Namen; bitte melden'
    say "Image uebertragen: ${names[0]}"
    printf -v line '%q ' "${DOCKER[@]}" image load
    "${DOCKER[@]}" image save "${names[@]}" | gzip -1 | "${SSH[@]}" "root@$TARGET" "gunzip | $line" >/dev/null
    [[ "$(target_image "$1")" == "$1" ]] || fail 'Image-ID auf dem neuen Server weicht ab'
}

prepare_rootless() {  # separate unprivileged Docker daemon on the target
    say 'Staging-Docker auf dem neuen Server vorbereiten'
    # Unit files and settings only: no image storage and no SSH keys of this host.
    rsync -aHAR --no-implied-dirs --numeric-ids -e "$RSYNC_SSH" \
        --exclude=/var/lib/gamerhq-staging-bridge/.local/share/docker \
        --exclude=/var/lib/gamerhq-staging-bridge/.ssh --exclude=/var/lib/gamerhq-staging-bridge/.cache \
        /var/lib/gamerhq-staging-bridge "root@$TARGET:/"
    target_script "$BRIDGE" "$BRIDGE_UID" <<'REMOTE'
set -euo pipefail
account="$1"; uid="$2"; home="/var/lib/$account"
install -d -o "$uid" -g "$uid" -m 700 "$home/.cache" "$home/.local/share"
if command -v restorecon >/dev/null; then restorecon -RF /etc/systemd/system /usr/local "$home" >/dev/null 2>&1 || true; fi
systemctl daemon-reload
loginctl enable-linger "$account"
systemctl start "user@$uid.service"
user() {
    runuser -u "$account" -- env -i PATH=/usr/local/bin:/usr/bin:/bin "HOME=$home" "XDG_RUNTIME_DIR=/run/user/$uid" \
        "DBUS_SESSION_BUS_ADDRESS=unix:path=/run/user/$uid/bus" systemctl --user "$@"
}
user daemon-reload
# The watchdog expects the old daemon identity; `switch` updates and arms it.
user disable --now gamerhq-staging-health.timer >/dev/null 2>&1 || true
user enable --now docker.service
REMOTE
    local _
    for _ in $(seq 30); do
        ! target "${ROOTLESS[@]}" docker info --format '{{.ID}}' >/dev/null 2>&1 || return 0
        sleep 2
    done
    fail 'Staging-Docker startet auf dem neuen Server nicht'
}

arm_watchdog() {  # the daemon identity is host-specific and not a secret
    local daemon
    daemon="$(target "${ROOTLESS[@]}" docker info --format '{{.ID}}')"
    target_script "$BRIDGE" "$BRIDGE_UID" "$daemon" <<'REMOTE'
set -euo pipefail
python3 - "$3" <<'PY'
import json, pathlib, sys
path = pathlib.Path('/etc/gamerhq-staging/settings/profile.json')
value = json.loads(path.read_text())
value['dockerDaemonId'] = sys.argv[1]
path.write_text(json.dumps(value, indent=2) + '\n')
PY
runuser -u "$1" -- env -i PATH=/usr/bin:/bin "XDG_RUNTIME_DIR=/run/user/$2" \
    "DBUS_SESSION_BUS_ADDRESS=unix:path=/run/user/$2/bus" systemctl --user enable --now gamerhq-staging-health.timer
REMOTE
}

copy() {
    local rc=0 previous
    read_container
    not_active_on_target
    say 'Dateien kopieren (der Dienst laeuft hier weiter)'
    # 24: a file of the running service vanished meanwhile; `switch` copies again.
    push "${FILES[@]}" "${UNITS[@]}" || rc=$?
    [[ $rc == 0 || $rc == 24 ]] || fail "rsync $rc"
    [[ "$SERVICE" != staging ]] || prepare_rootless
    send_image "$IMAGE"
    if [[ "$SERVICE" == production ]]; then  # previous release, needed for an image rollback
        previous="$(docker image inspect gamerhq-bot:release-base --format '{{.Id}}' 2>/dev/null || true)"
        [[ -z "$previous" ]] || send_image "$previous"
    fi
    target systemctl daemon-reload
    say "KOPIERT $SERVICE"
}

probe() {
    read_container
    not_active_on_target
    [[ "$(target_image "$IMAGE")" == "$IMAGE" ]] || fail "aktuelles Image fehlt drueben: erst 'copy $SERVICE'"
    target "${TARGET_COMPOSE[@]}" config --quiet || fail 'Compose-Konfiguration auf dem neuen Server unvollstaendig'
    say 'Compose-Konfiguration vollstaendig'
    [[ "$SERVICE" != production ]] || target_script "$IMAGE" <<'REMOTE'
set -euo pipefail
image="$1"
backup="$(find /opt/gamerhq/backups -maxdepth 1 -name '*.db' -printf '%T@ %p\n' | sort -n | tail -1 | cut -d' ' -f2-)"
[[ -n "$backup" ]]
work="$(mktemp -d /var/lib/umzug/probe.XXXXXX)"
trap 'rm -rf -- "${work:?}"' EXIT
install -o 10001 -g 10001 -m 600 "$backup" "$work/work.db"
chown 10001:10001 "$work"
docker compose --file /opt/gamerhq/app/compose.yaml config --format json 2>/dev/null \
    | docker run --rm -i --pull never --network none --read-only --cap-drop ALL \
        --security-opt no-new-privileges:true --user 10001:10001 --tmpfs /tmp:rw,noexec,nosuid,size=32m \
        --entrypoint python -v "$work:/rehearsal:Z" "$image" -m tools.production_reviewed_update rehearsal >/dev/null
echo "Datenbank-Probe ohne Discord bestanden: $(basename "$backup")"
REMOTE
    say "PROBE_OK $SERVICE"
}

wait_ready() {  # wait_ready field|target_field; up to 5 minutes
    local health state stable=0 _
    for _ in $(seq 60); do
        health="$("$1" '{{if .State.Health}}{{.State.Health.Status}}{{else}}none{{end}}' || true)"
        state="$("$1" '{{.State.Running}} {{.RestartCount}}' || true)"
        [[ "$health" != healthy ]] || return 0
        # Without a health check: running for 30 seconds without a restart.
        if [[ "$health" == none && "$state" == 'true 0' ]]; then
            stable=$((stable + 1))
            (( stable < 7 )) || return 0
        else
            stable=0
        fi
        sleep 5
    done
    return 1
}

confirm() {
    local answer
    echo "$1"
    read -r -p 'Zum Fortfahren JA eingeben: ' answer < /dev/tty
    [[ "$answer" == JA ]] || fail 'abgebrochen, nichts geaendert'
}

stop_here() {
    local timer state
    # The scheduled GitHub recovery logs in as this account and could restart the
    # old Staging bot next to the new one. An expired account refuses that login.
    [[ "$SERVICE" != staging ]] || chage -E 0 "$BRIDGE"
    for timer in "${TIMERS[@]}"; do
        systemctl disable --now "$timer" 2>/dev/null
        # A run that already started must finish before the bot is stopped.
        while state="$(systemctl show -p ActiveState --value "${timer%.timer}.service")"; [[ "$state" == activ* ]]; do sleep 3; done
    done
    "${DOCKER[@]}" update --restart no "$CONTAINER" >/dev/null
    "${DOCKER[@]}" stop --time 30 "$CONTAINER" >/dev/null
    [[ "$(field '{{.State.Running}}')" == false ]] || fail "$CONTAINER ist hier nicht gestoppt"
}

start_here() {
    local timer
    [[ "$SERVICE" != staging ]] || chage -E -1 "$BRIDGE"
    "${DOCKER[@]}" update --restart "$(< "$DIR/$SERVICE.restart")" "$CONTAINER" >/dev/null
    "${DOCKER[@]}" start "$CONTAINER" >/dev/null
    for timer in "${TIMERS[@]}"; do systemctl enable --now "$timer" 2>/dev/null; done
}

PHASE=
on_exit() {
    local rc=$?
    if (( rc != 0 )) && [[ "$PHASE" == gestoppt ]]; then
        say 'Fehler vor dem Start drueben: der Dienst wird hier wieder gestartet'
        if start_here; then say "HIER_WIEDER_AKTIV $SERVICE"; else echo "ACHTUNG: $CONTAINER hier bitte pruefen" >&2; fi
    elif (( rc != 0 )) && [[ "$PHASE" == gestartet ]]; then
        echo "UMZUG_PAUSE: $SERVICE ist drueben nicht gesund. Zurueck mit: bash $0 back $SERVICE" >&2
    fi
}
trap on_exit EXIT

switch() {
    local before began timer
    [[ "$SERVICE" != production || -e "$DIR/staging.umgezogen" ]] || fail 'zuerst Staging umziehen und pruefen'
    [[ "$(field '{{.State.Running}}')" == true ]] || fail "$CONTAINER laeuft hier nicht"
    probe
    before="$IMAGE"
    confirm "$SERVICE wird jetzt hier gestoppt und auf $TARGET gestartet."
    if [[ "$SERVICE" == production ]]; then  # no backup or release at the same time
        exec 9>/opt/gamerhq/.maintenance.lock
        flock -w 300 9 || fail 'Backup oder Update laeuft noch'
    fi
    field '{{.HostConfig.RestartPolicy.Name}}' > "$DIR/$SERVICE.restart"
    began=$SECONDS
    PHASE=gestoppt
    stop_here
    say 'Hier gestoppt, letzte Daten uebertragen'
    [[ "$(field '{{.Image}}')" == "$before" ]] || fail 'Image hat sich gerade geaendert: copy wiederholen'
    push "${FILES[@]}" "${UNITS[@]}"
    same_data || fail 'Daten auf beiden Servern sind nicht gleich'
    say 'Daten sind identisch, Start auf dem neuen Server'
    # From here on the target may own newer data, so nothing restarts here by itself.
    PHASE=gestartet
    target touch "$MARK"
    target "${TARGET_COMPOSE[@]}" up -d --no-build --pull never "$COMPOSE_SERVICE" >/dev/null 2>&1 || fail 'Start drueben fehlgeschlagen'
    wait_ready target_field || fail 'drueben nicht gesund'
    say "Drueben gesund, Pause $((SECONDS - began)) Sekunden"
    [[ "$SERVICE" != staging ]] || arm_watchdog
    target systemctl daemon-reload
    for timer in "${TIMERS[@]}"; do target systemctl enable --now "$timer" 2>/dev/null; done
    PHASE=
    touch "$DIR/$SERVICE.umgezogen"
    say "UMGEZOGEN $SERVICE"
}

back() {
    local timer saved
    [[ -e "$DIR/$SERVICE.restart" ]] || fail "$SERVICE wurde nicht umgezogen"
    [[ "$(field '{{.State.Running}}')" == false ]] || fail "$CONTAINER laeuft hier schon"
    if [[ "${1:-}" == --ohne-ziel ]]; then
        confirm 'NUR wenn der neue Server aus ist, sonst laeuft der Bot doppelt. Alle Daten seit dem Umzug fehlen dann.'
    else
        target test -e "$MARK" || fail "$SERVICE ist drueben nicht aktiv oder der neue Server ist nicht erreichbar"
        [[ "$(target_field '{{.Image}}' || echo keins)" =~ ^("$(field '{{.Image}}')"|keins)$ ]] \
            || fail 'drueben laeuft inzwischen eine andere Version; nicht automatisch zurueck, bitte melden'
        confirm "$SERVICE wird auf dem neuen Server gestoppt und hier mit den aktuellen Daten gestartet."
        for timer in "${TIMERS[@]}"; do target systemctl disable --now "$timer" 2>/dev/null; done
        if target_field '{{.Id}}' >/dev/null; then
            target "${DOCKER[@]}" update --restart no "$CONTAINER" >/dev/null
            target "${DOCKER[@]}" stop --time 30 "$CONTAINER" >/dev/null
            [[ "$(target_field '{{.State.Running}}')" == false ]] || fail 'drueben nicht gestoppt'
        fi
        saved="$DIR/$SERVICE-daten-$(date -u +%Y%m%dT%H%M%SZ)"
        cp -a "$DATA" "$saved"
        rsync -aHA --numeric-ids --delete -e "$RSYNC_SSH" "root@$TARGET:$DATA/" "$DATA/"
        same_data || fail "Daten nicht gleich; der vorherige Stand liegt in $saved"
        target rm -f -- "${MARK:?}"
    fi
    start_here
    wait_ready field || fail 'hier nicht gesund'
    rm -f -- "${DIR:?}/${SERVICE:?}.umgezogen"
    say "ZURUECK $SERVICE laeuft wieder hier"
}

check() {
    local name
    target true || fail 'keine SSH-Verbindung zum neuen Server'
    target test -d /var/lib/umzug || fail 'target_setup.sh ist auf dem neuen Server noch nicht fertig'
    for name in gamerhq amazonbot "$BRIDGE"; do
        [[ "$(target id -u "$name")" == "$(id -u "$name")" ]] || fail "UID von $name ist verschieden"
        [[ "$(target grep "^$name:" /etc/subuid || true)" == "$(grep "^$name:" /etc/subuid || true)" ]] || fail "subuid von $name ist verschieden"
    done
    echo "Docker: hier $(docker version --format '{{.Server.Version}}'), drueben $(target docker version --format '{{.Server.Version}}')"
    echo "Frei drueben: $(target df -h --output=avail / | tail -1 | tr -d ' ')"
    echo CHECK_OK
}

status() {
    local name here there
    target true || fail 'keine SSH-Verbindung zum neuen Server'
    for name in staging amazon-staging amazon production; do
        select_service "$name"
        here="$(field '{{.State.Status}}' 2>/dev/null || true)"
        there="$(target_field '{{.State.Status}}' || true)"
        echo "$name: hier=${here:-fehlt} drueben=${there:-fehlt}"
    done
}

case "$COMMAND" in
    check) check ;;
    status) status ;;
    copy | probe) select_service "$SERVICE"; "$COMMAND" ;;
    switch | back)
        select_service "$SERVICE"
        # Finish even if the SSH session to this server drops; keep a log.
        trap '' HUP
        exec > >(tee -a "$DIR/log") 2>&1
        "$COMMAND" "${3:-}" ;;
    *) fail "unbekannt: $COMMAND" ;;
esac
