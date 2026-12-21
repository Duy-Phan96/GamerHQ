# RC44 Release Snapshot

## Decision

- **Release version:** `1.0.0-beta.2-rc44`
- **Release candidate PR:** `release/1.0.0-beta.2-rc44` → `main`
- **Prepared at:** 2026-12-21 from `main` RC43 (`b1d6894`) plus cherry-picks #703, #702, #704. Not included: #688/#700 (rules gate and tutorial, frozen), #705 (event calendar).

## Integrated scope

- Previous active release: `1.0.0-beta.2-rc43`, image `gamerhq-bot:rc43`
- #703 `#guide` links channels outside START HERE/COMMUNITY (SUPPORT GAMERHQ, Marketplace), **💡 More** list, refresh after Apply Template
- #702 Apply Template creates a missing `#server-promotion`; every boost posts a thank-you in `#server-boosters`
- #704 friendlier default Rules (same 8 topics)

## External Skills

Unchanged (Progression 0.7.0, Event Manager 0.1.13).

## Data / configuration impact

- **Database schema:** none. **Environment / secrets:** none.
- **Image:** Host-only overlay on the RC43 image. **Announcement:** none (acceptance first).
- **Rollback:** image swap. Discord changes stay.

## Activation (owner, root on the VPS)



### 1. Read-only pre-check

```bash
docker inspect gamerhq-bot --format '{{.Image}} {{.State.Health.Status}}'
docker image inspect gamerhq-bot:rc43 --format '{{.Id}}'
runuser -u gamerhq -- git -C /opt/gamerhq/app status --porcelain
df -h /opt/gamerhq
```

### 2. Build and activate

`bash /root/rc44.sh <approved main commit>`:

```bash
#!/bin/bash
set -euo pipefail
TARGET="$1"
BASE="$(docker image inspect gamerhq-bot:rc43 --format '{{.Id}}')"
test "$(docker inspect gamerhq-bot --format '{{.Image}}')" = "$BASE"
runuser -u gamerhq -- git -C /opt/gamerhq/app fetch origin main
test "$(runuser -u gamerhq -- git -C /opt/gamerhq/app rev-parse origin/main)" = "$TARGET"; echo MAIN_OK
BUILD="$(mktemp -d /root/rc44-build.XXXXXX)"
runuser -u gamerhq -- git -C /opt/gamerhq/app archive "$TARGET" | tar -x -C "$BUILD"
docker image tag "$BASE" gamerhq-bot:release-base
docker build --pull=false -f "$BUILD/deploy/production/Dockerfile.host-overlay" --build-arg VCS_REF="$TARGET" -t gamerhq-bot:rc44 "$BUILD"
IMAGE="$(docker image inspect gamerhq-bot:rc44 --format '{{.Id}}')"; echo "IMAGE=$IMAGE"
umask 077
runuser -u gamerhq -- git -C /opt/gamerhq/app show "$TARGET:scripts/update-reviewed-image.sh" > /root/update-reviewed-image.sh
bash /root/update-reviewed-image.sh "$TARGET" "$IMAGE"
```

Success ends with `REVIEWED_IMAGE_ACTIVE recovery=/opt/gamerhq/reviewed-update.XXXXXX`.

### 3. Discord follow-up (owner)

1. `/server manage` → **Server & Structure** → **Server Structure** → **Preview Setup** → **Apply Template**: creates `#server-promotion`, refreshes `#guide`.
2. `/server manage` → **Community Features** → **Managed Messages** → **Rules** → **Reset to Default** → **Confirm Reset**: new rules text.
3. `#guide`: support and marketplace channels are links; ends with **💡 More**.

## Manual acceptance

- [ ] `REVIEWED_IMAGE_ACTIVE`, healthy, Self-Test shows `1.0.0-beta.2-rc44`
- [ ] `#server-promotion` exists with vote buttons; `#guide` links work; `#rules` shows the new text

## Rollback

```bash
cd /opt/gamerhq/app
WORK=/opt/gamerhq/reviewed-update.XXXXXX
docker compose stop gamerhq
docker image tag "$(cat "$WORK/previous-image")" gamerhq-bot:local
docker compose up -d --no-build --pull never --force-recreate --wait --wait-timeout 240 gamerhq
```
