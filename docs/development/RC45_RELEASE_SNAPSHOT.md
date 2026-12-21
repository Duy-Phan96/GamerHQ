# RC45 Release Snapshot

## Decision

- **Release version:** `1.0.0-beta.2-rc45`
- **Release candidate PR:** `release/1.0.0-beta.2-rc45` → `main`
- **Prepared at:** 2026-12-21 from `main` RC44 (`026e7e1`) plus cherry-picks #705, #707, #709, #710. Not included: #688/#700 (rules gate and tutorial, frozen).

## Integrated scope

- Previous active release: `1.0.0-beta.2-rc44`, image `gamerhq-bot:rc44`
- #705 `#📅・event-calendar` in EVENTS and public events in Discord's own event list (optional permission Manage Events)
- #707 divider roles group the roles in the member profile (Apply Template)
- #709 Rules **Reset to Default** brings the current rules (adopted boards stored their old text)
- #710 bot post for the accepted RC41–RC44 features (preview in `server-log`, owner Send)

## External Skills

Unchanged (Progression 0.7.0, Event Manager 0.1.13).

## Data / configuration impact

- **Database schema:** none (Host settings only). **Environment / secrets:** none.
- **Permissions:** optional Manage Events (already granted on Production).
- **Image:** Host-only overlay on the RC44 image. **Announcement:** bot post `2026-12-server-update-rc44.md`, no release announcement file.
- **Rollback:** image swap. Discord changes stay.

## Activation (owner, root on the VPS)




### 1. Read-only pre-check

```bash
docker inspect gamerhq-bot --format '{{.Image}} {{.State.Health.Status}}'
docker image inspect gamerhq-bot:rc44 --format '{{.Id}}'
runuser -u gamerhq -- git -C /opt/gamerhq/app status --porcelain
df -h /opt/gamerhq
```

### 2. Build and activate

`bash /root/rc45.sh <approved main commit>`:

```bash
#!/bin/bash
set -euo pipefail
TARGET="$1"
BASE="$(docker image inspect gamerhq-bot:rc44 --format '{{.Id}}')"
test "$(docker inspect gamerhq-bot --format '{{.Image}}')" = "$BASE"
runuser -u gamerhq -- git -C /opt/gamerhq/app fetch origin main
test "$(runuser -u gamerhq -- git -C /opt/gamerhq/app rev-parse origin/main)" = "$TARGET"; echo MAIN_OK
BUILD="$(mktemp -d /root/rc45-build.XXXXXX)"
runuser -u gamerhq -- git -C /opt/gamerhq/app archive "$TARGET" | tar -x -C "$BUILD"
docker image tag "$BASE" gamerhq-bot:release-base
docker build --pull=false -f "$BUILD/deploy/production/Dockerfile.host-overlay" --build-arg VCS_REF="$TARGET" -t gamerhq-bot:rc45 "$BUILD"
IMAGE="$(docker image inspect gamerhq-bot:rc45 --format '{{.Id}}')"; echo "IMAGE=$IMAGE"
umask 077
runuser -u gamerhq -- git -C /opt/gamerhq/app show "$TARGET:scripts/update-reviewed-image.sh" > /root/update-reviewed-image.sh
bash /root/update-reviewed-image.sh "$TARGET" "$IMAGE"
```

Success ends with `REVIEWED_IMAGE_ACTIVE recovery=/opt/gamerhq/reviewed-update.XXXXXX`.

### 3. Discord follow-up (owner)

1. `/server manage` → **Server & Structure** → **Server Structure** → **Preview Setup** → **Apply Template**: creates `#event-calendar` and the divider roles.
2. `/server manage` → **Community Features** → **Managed Messages** → **Rules** → **Reset to Default** → **Confirm Reset**.
3. `server-log`: bot post preview *GamerHQ update: easier to find your way* → **Edit** (optional) → **Send**.

## Manual acceptance

- [ ] `REVIEWED_IMAGE_ACTIVE`, healthy, Self-Test shows `1.0.0-beta.2-rc45`
- [ ] `#rules` shows the 8 new rules; `#event-calendar` exists; roles grouped in the profile

## Rollback

```bash
cd /opt/gamerhq/app
WORK=/opt/gamerhq/reviewed-update.XXXXXX
docker compose stop gamerhq
docker image tag "$(cat "$WORK/previous-image")" gamerhq-bot:local
docker compose up -d --no-build --pull never --force-recreate --wait --wait-timeout 240 gamerhq
```
