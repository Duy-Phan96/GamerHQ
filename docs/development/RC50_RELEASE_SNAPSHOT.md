# RC50 Release Snapshot

## Decision

- **Release version:** `1.0.0-beta.2-rc50`
- **Release candidate PR:** `release/1.0.0-beta.2-rc50` → `main`
- **Prepared at:** 2026-12-21 from `main` RC49 (`763437b`) plus the code of #727. Staging check by the owner done (team member profile, 2026-12-21).

## Integrated scope

- Previous active release: `1.0.0-beta.2-rc49`, image `gamerhq-bot:rc49`
- #727 profile headings `🛡️ Team` (above Staff/Moderator/Event Manager/Commentator/Streamer) and `🏅 Rank` (above Bronze–Legend); those roles are not moved, only the divider. `Other Games` joins the end of the Games group. XP rank ordering keeps the Rank divider above Legend.
- No bot post (fix release).

## External Skills

Unchanged (Progression 0.7.0, Event Manager 0.1.13).

## Data / configuration impact

- **Database schema:** none. **Environment / secrets:** none. **Permissions:** none new.
- **Image:** Host-only overlay on the RC49 image.
- **Rollback:** image swap. Discord changes stay.

## Activation (owner, root on the VPS)

### 1. Read-only pre-check

```bash
docker inspect gamerhq-bot --format '{{.Image}} {{.State.Health.Status}}'
docker image inspect gamerhq-bot:rc49 --format '{{.Id}}'
runuser -u gamerhq -- git -C /opt/gamerhq/app status --porcelain
df -h /opt/gamerhq
```

### 2. Build and activate

`bash /root/rc50.sh <approved main commit>`:

```bash
#!/bin/bash
set -euo pipefail
TARGET="$1"
BASE="$(docker image inspect gamerhq-bot:rc49 --format '{{.Id}}')"
test "$(docker inspect gamerhq-bot --format '{{.Image}}')" = "$BASE"
runuser -u gamerhq -- git -C /opt/gamerhq/app fetch origin main
test "$(runuser -u gamerhq -- git -C /opt/gamerhq/app rev-parse origin/main)" = "$TARGET"; echo MAIN_OK
BUILD="$(mktemp -d /root/rc50-build.XXXXXX)"
runuser -u gamerhq -- git -C /opt/gamerhq/app archive "$TARGET" | tar -x -C "$BUILD"
docker image tag "$BASE" gamerhq-bot:release-base
docker build --pull=false -f "$BUILD/deploy/production/Dockerfile.host-overlay" --build-arg VCS_REF="$TARGET" -t gamerhq-bot:rc50 "$BUILD"
IMAGE="$(docker image inspect gamerhq-bot:rc50 --format '{{.Id}}')"; echo "IMAGE=$IMAGE"
umask 077
runuser -u gamerhq -- git -C /opt/gamerhq/app show "$TARGET:scripts/update-reviewed-image.sh" > /root/update-reviewed-image.sh
bash /root/update-reviewed-image.sh "$TARGET" "$IMAGE"
```

Success ends with `REVIEWED_IMAGE_ACTIVE recovery=/opt/gamerhq/reviewed-update.XXXXXX`.

### 3. Discord follow-up (owner)

1. `/server manage` → **Update Server** (preview shows "group roles under 2 divider role(s)") → **Apply Template**.

## Manual acceptance

- [ ] `REVIEWED_IMAGE_ACTIVE`, healthy
- [ ] A team member profile shows `🛡️ Team` above the team roles and `🏅 Rank` above the rank

## Rollback

```bash
cd /opt/gamerhq/app
WORK=/opt/gamerhq/reviewed-update.XXXXXX
docker compose stop gamerhq
docker image tag "$(cat "$WORK/previous-image")" gamerhq-bot:local
docker compose up -d --no-build --pull never --force-recreate --wait --wait-timeout 240 gamerhq
```
