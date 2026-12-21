# RC47 Release Snapshot

## Decision

- **Release version:** `1.0.0-beta.2-rc47`
- **Release candidate PR:** `release/1.0.0-beta.2-rc47` → `main`
- **Prepared at:** 2026-12-21 from `main` RC46 (`5099f3e`) plus the code of #718 (fix release). Not included: #688/#700 (rules gate and tutorial, frozen).

## Integrated scope

- Previous active release: `1.0.0-beta.2-rc46`, image `gamerhq-bot:rc46`
- #718 Profile role groups after RC46 Production (server at 249/250 roles):
  - no group colours: Apply Template removes exactly the colours the first run set (member names had turned green/purple)
  - roles of other bots/integrations are left out of the reorder (Discord refused it); a refusal names Discord's status/code/text
  - divider step checks Discord's role limit first
  - **Cleanup Roles** also offers the retired `🔔 … LFG` ping roles and unlinked roles of archived games; role sync no longer creates LFG ping roles
- No bot post (fix release). The RC46 post *event calendar and new rules* stays in the preview until the profile groups are accepted.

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
docker image inspect gamerhq-bot:rc46 --format '{{.Id}}'
runuser -u gamerhq -- git -C /opt/gamerhq/app status --porcelain
df -h /opt/gamerhq
```

### 2. Build and activate

`bash /root/rc47.sh <approved main commit>`:

```bash
#!/bin/bash
set -euo pipefail
TARGET="$1"
BASE="$(docker image inspect gamerhq-bot:rc46 --format '{{.Id}}')"
test "$(docker inspect gamerhq-bot --format '{{.Image}}')" = "$BASE"
runuser -u gamerhq -- git -C /opt/gamerhq/app fetch origin main
test "$(runuser -u gamerhq -- git -C /opt/gamerhq/app rev-parse origin/main)" = "$TARGET"; echo MAIN_OK
BUILD="$(mktemp -d /root/rc47-build.XXXXXX)"
runuser -u gamerhq -- git -C /opt/gamerhq/app archive "$TARGET" | tar -x -C "$BUILD"
docker image tag "$BASE" gamerhq-bot:release-base
docker build --pull=false -f "$BUILD/deploy/production/Dockerfile.host-overlay" --build-arg VCS_REF="$TARGET" -t gamerhq-bot:rc47 "$BUILD"
IMAGE="$(docker image inspect gamerhq-bot:rc47 --format '{{.Id}}')"; echo "IMAGE=$IMAGE"
umask 077
runuser -u gamerhq -- git -C /opt/gamerhq/app show "$TARGET:scripts/update-reviewed-image.sh" > /root/update-reviewed-image.sh
bash /root/update-reviewed-image.sh "$TARGET" "$IMAGE"
```

Success ends with `REVIEWED_IMAGE_ACTIVE recovery=/opt/gamerhq/reviewed-update.XXXXXX`.

### 3. Discord follow-up (owner)

1. `/server manage` → **Update Server** → **Apply Template**: removes the group colours, sorts the dividers above their groups.
2. `/server manage` → **Server & Structure** → **Roles & Permissions** → **Cleanup Roles**: select the `🔔 … LFG` roles and archived-game leftovers (max. 25 per pass) → confirm; repeat until none are left.
3. Then the RC46 bot post in `server-log` → **Send** (only after the profile groups look right).

## Manual acceptance

- [ ] `REVIEWED_IMAGE_ACTIVE`, healthy, Self-Test shows `1.0.0-beta.2-rc47`
- [ ] Member names show their rank colour again; profile shows `━━ … ━━` dividers above their groups

## Rollback

```bash
cd /opt/gamerhq/app
WORK=/opt/gamerhq/reviewed-update.XXXXXX
docker compose stop gamerhq
docker image tag "$(cat "$WORK/previous-image")" gamerhq-bot:local
docker compose up -d --no-build --pull never --force-recreate --wait --wait-timeout 240 gamerhq
```
