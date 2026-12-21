# RC49 Release Snapshot

## Decision

- **Release version:** `1.0.0-beta.2-rc49`
- **Release candidate PR:** `release/1.0.0-beta.2-rc49` → `main`
- **Prepared at:** 2026-12-21 from `main` RC48 (`936a82d`) plus the code of #724. Owner 2026-12-21: this once directly in Production to look at it; next time Staging first.

## Integrated scope

- Previous active release: `1.0.0-beta.2-rc48`, image `gamerhq-bot:rc48`
- #724 profile dividers get longer `━` lines on both sides (`━━━━━━ 🎮 Games ━━━━…`) so each fills a profile row like a heading; Apply Template renames the old dividers, the preview lists them.
- No bot post (fix release).

## External Skills

Unchanged (Progression 0.7.0, Event Manager 0.1.13).

## Data / configuration impact

- **Database schema:** none. **Environment / secrets:** none. **Permissions:** none new.
- **Image:** Host-only overlay on the RC45 image.
- **Rollback:** image swap. Discord changes stay.

## Activation (owner, root on the VPS)





### 1. Read-only pre-check

```bash
docker inspect gamerhq-bot --format '{{.Image}} {{.State.Health.Status}}'
docker image inspect gamerhq-bot:rc48 --format '{{.Id}}'
runuser -u gamerhq -- git -C /opt/gamerhq/app status --porcelain
df -h /opt/gamerhq
```

### 2. Build and activate

`bash /root/rc49.sh <approved main commit>`:

```bash
#!/bin/bash
set -euo pipefail
TARGET="$1"
BASE="$(docker image inspect gamerhq-bot:rc48 --format '{{.Id}}')"
test "$(docker inspect gamerhq-bot --format '{{.Image}}')" = "$BASE"
runuser -u gamerhq -- git -C /opt/gamerhq/app fetch origin main
test "$(runuser -u gamerhq -- git -C /opt/gamerhq/app rev-parse origin/main)" = "$TARGET"; echo MAIN_OK
BUILD="$(mktemp -d /root/rc49-build.XXXXXX)"
runuser -u gamerhq -- git -C /opt/gamerhq/app archive "$TARGET" | tar -x -C "$BUILD"
docker image tag "$BASE" gamerhq-bot:release-base
docker build --pull=false -f "$BUILD/deploy/production/Dockerfile.host-overlay" --build-arg VCS_REF="$TARGET" -t gamerhq-bot:rc49 "$BUILD"
IMAGE="$(docker image inspect gamerhq-bot:rc49 --format '{{.Id}}')"; echo "IMAGE=$IMAGE"
umask 077
runuser -u gamerhq -- git -C /opt/gamerhq/app show "$TARGET:scripts/update-reviewed-image.sh" > /root/update-reviewed-image.sh
bash /root/update-reviewed-image.sh "$TARGET" "$IMAGE"
```

Success ends with `REVIEWED_IMAGE_ACTIVE recovery=/opt/gamerhq/reviewed-update.XXXXXX`.

### 3. Discord follow-up (owner)

1. `/server manage` → **Update Server** (preview shows "give 5 divider role(s) the longer heading style") → **Apply Template**.

## Manual acceptance

- [ ] `REVIEWED_IMAGE_ACTIVE`, healthy
- [ ] A member profile shows each divider on its own row

## Rollback

```bash
cd /opt/gamerhq/app
WORK=/opt/gamerhq/reviewed-update.XXXXXX
docker compose stop gamerhq
docker image tag "$(cat "$WORK/previous-image")" gamerhq-bot:local
docker compose up -d --no-build --pull never --force-recreate --wait --wait-timeout 240 gamerhq
```
