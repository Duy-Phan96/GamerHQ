#!/usr/bin/env bash
# Owner-invoked RC14 paired Host/Skill upgrade. Never build/pull or auto-restore.
set -euo pipefail
umask 077

APP=/opt/gamerhq/app
[[ $# == 3 && "$1" =~ ^[0-9a-f]{40}$ && "$2" == sha256:1b2d097fcef2763caf5242f4310ea63aee8966a271f535c9ff49fb0ce6e14293 && "$3" == "APPROVE RC14 PRODUCTION EVENT MANAGER UPGRADE" ]] || {
    echo 'Usage: update-reviewed-event-manager-015.sh APPROVED_MAIN_COMMIT QUALIFIED_IMAGE_ID "APPROVE RC14 PRODUCTION EVENT MANAGER UPGRADE"' >&2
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
[[ "$OLD" == sha256:ff3ebb5c3e618ac01a7feef52d194dba49c877d4f8aee3bf4502694191b34999 ]]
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
    if (( rc != 0 )); then
        echo "REVIEWED_UPDATE_PAUSED phase=$PHASE recovery=$WORK" >&2
        echo 'No automatic database restore or image rollback was attempted.' >&2
    fi
}
trap cleanup EXIT
git_owner show "$TARGET:tools/production_reviewed_update.py" > "$WORK/check.py"
git_owner show "$TARGET:scripts/reviewed_event_manager_015.py" > "$WORK/upgrade.py"
SAFE=(docker run --rm --pull never --network none --read-only --cap-drop ALL
      --security-opt no-new-privileges:true --user 10001:10001
      --tmpfs /tmp:rw,noexec,nosuid,size=32m --entrypoint python)
BUILT="$("${SAFE[@]}" "$IMAGE" -c 'from pathlib import Path; print(Path("/app/BUILD_COMMIT").read_text().strip())')"
[[ "$BUILT" == f038082e234f5440a24322fc3362b1fca9838cc8 ]]
# A separately qualified candidate source is allowed only when all runtime
# build inputs are byte-identical to approved main. No moving branch build.
git_owner cat-file -e "$BUILT^{commit}"
git_owner diff --quiet "$BUILT" "$TARGET" -- Dockerfile .dockerignore requirements.txt requirements.lock requirements-skills.lock .env.example bot.py config.py release_info.py VERSION CHANGELOG.md cogs skill_runtime hosts skills services database tools data/games_seed.json data/game_catalog_expansion.json
[[ "$("${SAFE[@]}" "$IMAGE" -c 'from pathlib import Path; print(Path("/app/VERSION").read_text().strip())')" == "$(git_owner show "$TARGET:VERSION")" ]]
[[ "$(docker image inspect "$IMAGE" --format '{{json .Config.Cmd}}')" == '["python","bot.py"]' ]]
[[ "$(docker image inspect "$IMAGE" --format '{{.Config.WorkingDir}}')" == /app ]]
[[ "$(docker image inspect "$IMAGE" --format '{{json .Config.Entrypoint}}')" == null || "$(docker image inspect "$IMAGE" --format '{{json .Config.Entrypoint}}')" == '[]' ]]
"${SAFE[@]}" "$IMAGE" -m pip check
"${SAFE[@]}" "$IMAGE" -m tools.skill_image_probe \
  --skill-id event-manager --distribution gamerhq-skill-event-manager \
  --version 0.1.5 --sha256 ae384e1acb648b70517fd9d4cb40c25067a84ad0a1856a2479f50cf89fe9ca49 \
  --wheel /opt/skill-release/gamerhq_skill_event_manager-0.1.5-py3-none-any.whl
"${SAFE[@]}" -i "$IMAGE" - <<'PY'
import hashlib
from pathlib import Path
from importlib.metadata import distribution
from zipfile import ZipFile
wheel = Path("/opt/skill-release/gamerhq_skill_sdk-0.3.2-py3-none-any.whl")
assert hashlib.sha256(wheel.read_bytes()).hexdigest() == "afd992d56d81eccea2db35ea2fd3e7650842e0c13ce1b3999b2e2e2f235f2f9f"
dist = distribution("gamerhq-skill-sdk")
assert dist.version == "0.3.2"
with ZipFile(wheel) as archive:
    for name in archive.namelist():
        if not name.endswith("/") and not name.endswith(".dist-info/RECORD"):
            assert dist.locate_file(name).read_bytes() == archive.read(name)
print("EXACT_SDK_BYTES_PASS")
PY
"${SAFE[@]}" -i "$OLD" - inventory < "$WORK/check.py" > "$WORK/old-skills.json"
"${SAFE[@]}" -i "$IMAGE" - inventory < "$WORK/check.py" > "$WORK/new-skills.json"
docker inspect gamerhq-bot --format '{{json .Config.Env}}' > "$WORK/running-env.json"
compose config --format json 2>/dev/null | python3 "$WORK/upgrade.py" "$WORK/old-skills.json" "$WORK/new-skills.json" "$WORK/running-env.json"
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
printf '%s\n' 'RC14_EVENT_MANAGER_ACTIVE' > "$WORK/result"
echo "RC14_EVENT_MANAGER_ACTIVE recovery=$WORK"
echo 'Live member and Skill runtime acceptance still required.'
