# RC51 Release Snapshot

## Decision

- **Release version:** `1.0.0-beta.2-rc51`
- **Release candidate PR:** `release/1.0.0-beta.2-rc51` → `main`
- **Prepared at:** 2026-12-22 from `main` RC50 (`5243391`) plus the code of #732, #731, #734 and #733. Staging check by the owner done (rank steps visible, Bronze IV shown, 2026-12-22).

## Integrated scope

- Previous active release: `1.0.0-beta.2-rc50`, image `gamerhq-bot:rc50`
- #732 XP tuning (voice, chat, events, hosts, official events, Say Thanks, level curve; written once by Apply Template, only over unchanged old values) and rank steps IV–I for Bronze to Diamond.
- #733 rank steps as non-hoisted profile roles, hoisted rank role for the member list; rank sorting fix.
- #731 profile role groups sort on the first Apply (fresh role list from Discord); Apply deletes the retired 🔔 LFG ping roles before creating rank roles.
- #734 positions are capped below the GamerHQ role (fixed 400/50013 Missing Permissions).
- No bot post yet: announce after acceptance.

## External Skills

Unchanged (Progression 0.7.0, Event Manager 0.1.13).

## Data / configuration impact

- **Database schema:** none. **Environment / secrets:** none. **Permissions:** none new.
- **Image:** Host-only overlay on the RC50 image.
- **Rollback:** image swap. Discord changes stay.

## Activation (owner, root on the VPS)

### 1. Read-only pre-check

```bash
docker inspect gamerhq-bot --format '{{.Image}} {{.State.Health.Status}}'
docker image inspect gamerhq-bot:rc50 --format '{{.Id}}'
runuser -u gamerhq -- git -C /opt/gamerhq/app status --porcelain
df -h /opt/gamerhq
```

### 2. Build and activate

`bash /root/rc51.sh <approved main commit>`:

```bash
#!/bin/bash
set -euo pipefail
TARGET="$1"
BASE="$(docker image inspect gamerhq-bot:rc50 --format '{{.Id}}')"
test "$(docker inspect gamerhq-bot --format '{{.Image}}')" = "$BASE"
runuser -u gamerhq -- git -C /opt/gamerhq/app fetch origin main
test "$(runuser -u gamerhq -- git -C /opt/gamerhq/app rev-parse origin/main)" = "$TARGET"; echo MAIN_OK
BUILD="$(mktemp -d /root/rc51-build.XXXXXX)"
runuser -u gamerhq -- git -C /opt/gamerhq/app archive "$TARGET" | tar -x -C "$BUILD"
docker image tag "$BASE" gamerhq-bot:release-base
docker build --pull=false -f "$BUILD/deploy/production/Dockerfile.host-overlay" --build-arg VCS_REF="$TARGET" -t gamerhq-bot:rc51 "$BUILD"
IMAGE="$(docker image inspect gamerhq-bot:rc51 --format '{{.Id}}')"; echo "IMAGE=$IMAGE"
umask 077
runuser -u gamerhq -- git -C /opt/gamerhq/app show "$TARGET:scripts/update-reviewed-image.sh" > /root/update-reviewed-image.sh
bash /root/update-reviewed-image.sh "$TARGET" "$IMAGE"
```

Success ends with `REVIEWED_IMAGE_ACTIVE recovery=/opt/gamerhq/reviewed-update.XXXXXX`.

### 3. Discord follow-up (owner)

1. `/server manage` → **Update Server** → **Apply Template**. Expected lines: `[ROLES] Deleted N retired LFG ping role(s)` (if any are left), new rank roles, `[ROLES] Sorted roles into profile groups`, no 50013. Apply also writes the new XP values and level curve once. It needs 20 free role slots; the LFG deletion runs first. If slots are still missing, the eight ranks stay and **Needs Review** names the missing count.
2. Step roles (e.g. Bronze IV) arrive gradually: 25 members every 10 minutes, or at a member's next XP.

## Manual acceptance

- [ ] `REVIEWED_IMAGE_ACTIVE`, healthy
- [ ] Member list: ranks Bronze … Legend as groups; a profile shows the step role (e.g. Bronze IV) under `🏅 Rank`
- [ ] `#xp-progression` explains the new values and steps

## Rollback

```bash
cd /opt/gamerhq/app
WORK=/opt/gamerhq/reviewed-update.XXXXXX
docker compose stop gamerhq
docker image tag "$(cat "$WORK/previous-image")" gamerhq-bot:local
docker compose up -d --no-build --pull never --force-recreate --wait --wait-timeout 240 gamerhq
```
