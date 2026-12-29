#!/usr/bin/env bash
# Owner-invoked reviewed update (Host-only, or Skill versions exactly as in
# deploy/production/skill-upgrade.json); exact prequalified local image; never build/pull.
set -euo pipefail
umask 077
# Name the failing check; most of them are silent tests.
trap 'echo "REVIEWED_UPDATE_CHECK_FAILED line=$LINENO" >&2' ERR

APP=/opt/gamerhq/app
[[ $# == 2 && "$1" =~ ^[0-9a-f]{40}$ && "$2" =~ ^sha256:[0-9a-f]{64}$ ]] || {
    echo 'Usage: update-reviewed-image.sh APPROVED_MAIN_COMMIT QUALIFIED_IMAGE_ID' >&2
    exit 2
}
TARGET="$1"
IMAGE="$2"
cd "$APP"
[[ "$(id -u)" == 0 ]] || { echo 'Run as the authorized root VPS operator.' >&2; exit 1; }
git_owner() { runuser -u gamerhq -- git -C "$APP" "$@"; }
exec 9>/opt/gamerhq/.maintenance.lock
flock -n 9
[[ "$(git_owner branch --show-current)" == main && -z "$(git_owner status --porcelain)" ]]
[[ "$(git_owner remote get-url origin)" == https://github.com/Duy-Phan96/GamerHQ.git ]]
[[ -f ../.env && ! -L ../.env && "$(stat -c %a ../.env)" == 600 ]]
[[ -d ../data && -d ../backups && ! -L ../data && ! -L ../backups ]]
# No arbitrary Compose overlays in this deliberately narrow path.
[[ -z "${COMPOSE_FILE:-}" && -z "${COMPOSE_ENV_FILES:-}" ]]
[[ ! -e compose.override.yaml && ! -e compose.override.yml && ! -e docker-compose.override.yml && ! -e docker-compose.override.yaml ]]
compose() { docker compose --file "$APP/compose.yaml" "$@"; }

git_owner fetch origin main
[[ "$(git_owner rev-parse origin/main)" == "$TARGET" ]]
OLD_COMMIT="$(git_owner rev-parse HEAD)"
git_owner merge-base --is-ancestor "$OLD_COMMIT" "$TARGET"
git_owner diff --quiet "$OLD_COMMIT" "$TARGET" -- compose.yaml
OLD="$(docker inspect gamerhq-bot --format '{{.Image}}')"
[[ "$OLD" =~ ^sha256:[0-9a-f]{64}$ ]]
[[ "$(docker inspect gamerhq-bot --format '{{.State.Health.Status}}')" == healthy ]]
[[ "$(docker image inspect "$IMAGE" --format '{{.Id}}')" == "$IMAGE" ]]
[[ "$(docker image inspect gamerhq-bot:local --format '{{.Id}}')" == "$OLD" ]]
[[ "$OLD" != "$IMAGE" ]]

STAMP="$(date -u +%Y%m%dT%H%M%SZ)"
WORK="$(mktemp -d /opt/gamerhq/reviewed-update.XXXXXX)"
PHASE=preflight
cleanup() {
    local rc=$?
    # This file contains private environment values; never publish or retain it.
    rm -f -- "$WORK/running-env.json"
    # Rehearsals run on full copies of member data; only the dated snapshots in
    # backups/ are kept, for 14 days (docs/MEMBER_DATA_DELETION.md).
    rm -rf -- "$WORK"/rehearsal.*
    if (( rc != 0 )); then
        echo "REVIEWED_UPDATE_PAUSED phase=$PHASE recovery=$WORK" >&2
        echo 'No automatic database restore or image rollback was attempted.' >&2
    fi
}
trap cleanup EXIT
git_owner show "$TARGET:tools/production_reviewed_update.py" > "$WORK/check.py"
SAFE=(docker run --rm --pull never --network none --read-only --cap-drop ALL
      --security-opt no-new-privileges:true --user 10001:10001
      --tmpfs /tmp:rw,noexec,nosuid,size=32m --entrypoint python)
BUILT="$("${SAFE[@]}" "$IMAGE" -c 'from pathlib import Path; print(Path("/app/BUILD_COMMIT").read_text().strip())')"
[[ "$BUILT" =~ ^[0-9a-f]{40}$ ]]
# A separately qualified candidate source is allowed only when all runtime
# build inputs are byte-identical to approved main. No moving branch build.
git_owner cat-file -e "$BUILT^{commit}"
git_owner diff --quiet "$BUILT" "$TARGET" -- Dockerfile .dockerignore requirements.txt requirements.lock requirements-skills.lock .env.example bot.py config.py release_info.py VERSION CHANGELOG.md cogs skill_runtime hosts skills services database tools data/games_seed.json data/game_catalog_expansion.json data/release_announcements data/bot_posts data/guides
[[ "$("${SAFE[@]}" "$IMAGE" -c 'from pathlib import Path; print(Path("/app/VERSION").read_text().strip())')" == "$(git_owner show "$TARGET:VERSION")" ]]
[[ "$(docker image inspect "$IMAGE" --format '{{json .Config.Cmd}}')" == '["python","bot.py"]' ]]
[[ "$(docker image inspect "$IMAGE" --format '{{.Config.WorkingDir}}')" == /app ]]
[[ "$(docker image inspect "$IMAGE" --format '{{json .Config.Entrypoint}}')" == null || "$(docker image inspect "$IMAGE" --format '{{json .Config.Entrypoint}}')" == '[]' ]]
"${SAFE[@]}" "$IMAGE" -m pip check
"${SAFE[@]}" -i "$OLD" - inventory < "$WORK/check.py" > "$WORK/old-skills.json"
"${SAFE[@]}" -i "$IMAGE" - inventory < "$WORK/check.py" > "$WORK/new-skills.json"
docker inspect gamerhq-bot --format '{{json .Config.Env}}' > "$WORK/running-env.json"
# A Skill version change is allowed only as listed in the approved main commit.
UPGRADE=()
if git_owner cat-file -e "$TARGET:deploy/production/skill-upgrade.json" 2>/dev/null; then
    git_owner show "$TARGET:deploy/production/skill-upgrade.json" > "$WORK/skill-upgrade.json"
    UPGRADE=("$WORK/skill-upgrade.json")
fi
compose config --format json 2>/dev/null | python3 "$WORK/check.py" compare "$WORK/old-skills.json" "$WORK/new-skills.json" "$WORK/running-env.json" "${UPGRADE[@]}"
ENV_HASH="$(sha256sum ../.env | cut -d' ' -f1)"
COMPOSE_HASH="$(compose config --format json 2>/dev/null | sha256sum | cut -d' ' -f1)"
rm -f -- "$WORK/running-env.json"

# Rehearse on an online snapshot first, before the downtime window.
backup() {
    "${SAFE[@]}" -v /opt/gamerhq/data:/app/runtime/data:ro,z \
        -v /opt/gamerhq/backups:/app/backups:z "$OLD" -m tools.backup_database \
        --source /app/runtime/data/gamerhq.db "/app/backups/$1"
}
rehearse() {
    local folder
    folder="$(mktemp -d "$WORK/rehearsal.XXXXXX")"
    install -o 10001 -g 10001 -m 600 "/opt/gamerhq/backups/$1" "$folder/work.db"
    chown 10001:10001 "$folder"
    compose config --format json 2>/dev/null | "${SAFE[@]}" -i \
        -v "$folder:/rehearsal:Z" "$IMAGE" -m tools.production_reviewed_update rehearsal
}
backup "gamerhq-update-preview-$STAMP.db"
rehearse "gamerhq-update-preview-$STAMP.db"
[[ "$(sha256sum ../.env | cut -d' ' -f1)" == "$ENV_HASH" ]]
[[ "$(compose config --format json 2>/dev/null | sha256sum | cut -d' ' -f1)" == "$COMPOSE_HASH" ]]
[[ "$(docker inspect gamerhq-bot --format '{{.Image}}')" == "$OLD" ]]
[[ "$(docker inspect gamerhq-bot --format '{{.State.Health.Status}}')" == healthy ]]
[[ "$(git_owner rev-parse HEAD)" == "$OLD_COMMIT" && -z "$(git_owner status --porcelain)" ]]
# Keep a unique recovery tag and receipt; never overwrite an old snapshot.
ROLLBACK="gamerhq-bot:reviewed-rollback-$STAMP"
docker image tag "$OLD" "$ROLLBACK"
printf '%s\n' "$OLD_COMMIT" > "$WORK/previous-commit"
printf '%s\n' "$OLD" > "$WORK/previous-image"
printf '%s\n' "$TARGET" > "$WORK/approved-main"
printf '%s\n' "$IMAGE" > "$WORK/approved-image"

PHASE=stop
compose stop gamerhq
[[ "$(docker inspect gamerhq-bot --format '{{.State.Running}}')" == false ]]
PHASE=quiesced_backup
BACKUP="gamerhq-update-cutover-$STAMP.db"
backup "$BACKUP"
printf '%s\n' "/opt/gamerhq/backups/$BACKUP" > "$WORK/backup-path"
PHASE=quiesced_rehearsal
rehearse "$BACKUP"
[[ "$(sha256sum ../.env | cut -d' ' -f1)" == "$ENV_HASH" ]]
[[ "$(compose config --format json 2>/dev/null | sha256sum | cut -d' ' -f1)" == "$COMPOSE_HASH" ]]
PHASE=source
git_owner merge --ff-only "$TARGET"
[[ "$(git_owner rev-parse HEAD)" == "$TARGET" && -z "$(git_owner status --porcelain)" ]]
compose config --quiet 2>/dev/null
[[ "$(compose config --format json 2>/dev/null | sha256sum | cut -d' ' -f1)" == "$COMPOSE_HASH" ]]
PHASE=activate
docker image tag "$IMAGE" gamerhq-bot:local
compose up -d --no-build --pull never --force-recreate --wait --wait-timeout 240 gamerhq
PHASE=verify
[[ "$(docker inspect gamerhq-bot --format '{{.Image}}')" == "$IMAGE" ]]
[[ "$(docker inspect gamerhq-bot --format '{{.State.Health.Status}}')" == healthy ]]
docker exec gamerhq-bot python -m tools.container_health
docker exec gamerhq-bot python -m tools.production_reviewed_update inventory > "$WORK/active-skills.json"
cmp -s "$WORK/new-skills.json" "$WORK/active-skills.json"
# RAM limit, no swap (Staging has the same 512 MB). Set here because a changed
# compose.yaml stops approved releases (BASE_CHANGED_MANUAL_RELEASE). It survives
# restarts, not a re-created container. A healthy bot is never rolled back for it.
if docker update --memory 512m --memory-swap 512m gamerhq-bot >/dev/null \
        && [[ "$(docker inspect gamerhq-bot --format '{{.HostConfig.Memory}}')" == 536870912 ]]; then
    echo 'REVIEWED_MEMORY_LIMIT_SET 512m'
else
    echo 'REVIEWED_MEMORY_LIMIT_NOT_SET the bot runs without a RAM limit' >&2
fi
printf '%s\n' 'REVIEWED_IMAGE_ACTIVE' > "$WORK/result"
# Copies left by releases before this cleanup existed.
rm -rf -- /opt/gamerhq/reviewed-update.*/rehearsal.*
echo "REVIEWED_IMAGE_ACTIVE recovery=$WORK"
echo 'Live member and Skill runtime acceptance still required.'
