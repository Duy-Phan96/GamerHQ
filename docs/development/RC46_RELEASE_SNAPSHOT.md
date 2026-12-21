# RC46 Release Snapshot

## Decision

- **Release version:** `1.0.0-beta.2-rc46`
- **Release candidate PR:** `release/1.0.0-beta.2-rc46` → `main`
- **Prepared at:** 2026-12-21 from `main` RC45 (`0d92b6a`) plus cherry-picks #715, #711, #714. Not included: #688/#700 (rules gate and tutorial, frozen).

## Integrated scope

- Previous active release: `1.0.0-beta.2-rc45`, image `gamerhq-bot:rc45`
- #711 Admin UX step 2: **Update Server**, Back buttons, consistent button words
- #714 rules titles as small headings
- #715 docs: no repeated announcements
- Bot post `2026-12-calendar-rules-rc46.md` (event calendar, role groups, new rules)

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
docker image inspect gamerhq-bot:rc45 --format '{{.Id}}'
runuser -u gamerhq -- git -C /opt/gamerhq/app status --porcelain
df -h /opt/gamerhq
```

### 2. Build and activate

`bash /root/rc46.sh <approved main commit>`:

```bash
#!/bin/bash
set -euo pipefail
TARGET="$1"
BASE="$(docker image inspect gamerhq-bot:rc45 --format '{{.Id}}')"
test "$(docker inspect gamerhq-bot --format '{{.Image}}')" = "$BASE"
runuser -u gamerhq -- git -C /opt/gamerhq/app fetch origin main
test "$(runuser -u gamerhq -- git -C /opt/gamerhq/app rev-parse origin/main)" = "$TARGET"; echo MAIN_OK
BUILD="$(mktemp -d /root/rc46-build.XXXXXX)"
runuser -u gamerhq -- git -C /opt/gamerhq/app archive "$TARGET" | tar -x -C "$BUILD"
docker image tag "$BASE" gamerhq-bot:release-base
docker build --pull=false -f "$BUILD/deploy/production/Dockerfile.host-overlay" --build-arg VCS_REF="$TARGET" -t gamerhq-bot:rc46 "$BUILD"
IMAGE="$(docker image inspect gamerhq-bot:rc46 --format '{{.Id}}')"; echo "IMAGE=$IMAGE"
umask 077
runuser -u gamerhq -- git -C /opt/gamerhq/app show "$TARGET:scripts/update-reviewed-image.sh" > /root/update-reviewed-image.sh
bash /root/update-reviewed-image.sh "$TARGET" "$IMAGE"
```

Success ends with `REVIEWED_IMAGE_ACTIVE recovery=/opt/gamerhq/reviewed-update.XXXXXX`.

### 3. Discord follow-up (owner)

1. `/server manage` → **Community Features** → **Managed Messages** → **Rules** → **Reset to Default** → **Confirm Reset**: rules with small headings.
2. `server-log`: bot post preview *GamerHQ update: event calendar and new rules* → **Edit** (optional) → **Send**.

## Manual acceptance

- [ ] `REVIEWED_IMAGE_ACTIVE`, healthy, Self-Test shows `1.0.0-beta.2-rc46`
- [ ] `#rules` without empty lines after the titles; `/server manage` shows **Update Server**

## Rollback

```bash
cd /opt/gamerhq/app
WORK=/opt/gamerhq/reviewed-update.XXXXXX
docker compose stop gamerhq
docker image tag "$(cat "$WORK/previous-image")" gamerhq-bot:local
docker compose up -d --no-build --pull never --force-recreate --wait --wait-timeout 240 gamerhq
```
