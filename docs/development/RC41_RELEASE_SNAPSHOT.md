# RC41 Release Snapshot

## Decision

- **Release version:** `1.0.0-beta.2-rc41`
- **Release candidate PR:** `release/1.0.0-beta.2-rc41` → `main`
- **Exact GamerHQ commit:** the squash commit on `main` (recorded in the PR after merge)
- **Prepared at:** 2026-12-21 from `develop` `c085f08`

## Integrated scope

- Previous active release: `1.0.0-beta.2-rc40`, image `gamerhq-bot:rc40`
- #682 own read-only `#faq` in START HERE, one-time `#guide` cleanup, main guide refreshed on start, `#looking-for-group` retired
- #685 Cleanup Roles preview under Discord's 2000-character limit
- #686 Split Games by Letter moves hidden game chats into a staff-only 📁 Game Archive
- #687 Event Manager role manages all events (official included, Assign Organizer), never Staff; clearer `/applications configure` texts

## External Skills

Unchanged (Progression 0.7.0, Event Manager 0.1.13); packages come byte-identical from the RC40 image.

## Data / configuration impact

- **Database schema:** none. New settings keys only (`managed_channel:*:faq`, `faq_message:*`, guide cleanup flag).
- **Environment / secrets:** none
- **Image:** Host-only overlay (`deploy/production/Dockerfile.host-overlay`) on the RC40 image
- **Rollback:** image swap. Discord changes from the follow-up steps (`#faq`, Game Archive, deleted `#looking-for-group`) stay.

## Activation (owner, root on the VPS)

### 1. Read-only pre-check

```bash
docker inspect gamerhq-bot --format '{{.Image}} {{.State.Health.Status}}'
docker image inspect gamerhq-bot:rc40 --format '{{.Id}}'
runuser -u gamerhq -- git -C /opt/gamerhq/app status --porcelain
df -h /opt/gamerhq
```

### 2. Build and activate

`bash /root/rc41.sh <approved main commit>`:

```bash
#!/bin/bash
set -euo pipefail
TARGET="$1"
BASE="$(docker image inspect gamerhq-bot:rc40 --format '{{.Id}}')"
test "$(docker inspect gamerhq-bot --format '{{.Image}}')" = "$BASE"
runuser -u gamerhq -- git -C /opt/gamerhq/app fetch origin main
test "$(runuser -u gamerhq -- git -C /opt/gamerhq/app rev-parse origin/main)" = "$TARGET"; echo MAIN_OK
BUILD="$(mktemp -d /root/rc41-build.XXXXXX)"
runuser -u gamerhq -- git -C /opt/gamerhq/app archive "$TARGET" | tar -x -C "$BUILD"
docker image tag "$BASE" gamerhq-bot:release-base
docker build --pull=false -f "$BUILD/deploy/production/Dockerfile.host-overlay" --build-arg VCS_REF="$TARGET" -t gamerhq-bot:rc41 "$BUILD"
IMAGE="$(docker image inspect gamerhq-bot:rc41 --format '{{.Id}}')"; echo "IMAGE=$IMAGE"
umask 077
runuser -u gamerhq -- git -C /opt/gamerhq/app show "$TARGET:scripts/update-reviewed-image.sh" > /root/update-reviewed-image.sh
bash /root/update-reviewed-image.sh "$TARGET" "$IMAGE"
```

Success ends with `REVIEWED_IMAGE_ACTIVE recovery=/opt/gamerhq/reviewed-update.XXXXXX`.

### 3. Discord follow-up (owner)

1. `#faq`: `/server manage` → **Server & Structure** → **Server Structure** → **Preview Setup** → **Apply Template** (creates `❓・faq` after `#guide`, read-only, posts the FAQ). The `#guide` cleanup runs by itself on start.
2. `#looking-for-group`: delete the channel by hand (Discord: channel → **Edit Channel** → **Delete Channel**). The bot does not recreate it.
3. Game Archive: `/server manage` → **Community Features** → **Games** → **Split Games by Letter** → **Confirm Split** (hidden game chats move to 📁 Game Archive, staff-only).
4. `server-log`: RC41 preview → **Edit** (optional) → **Send** (after step 1, so `{faq}` becomes a link).
5. Event Manager: `/applications configure` `position: Event Manager` `enabled: False` `role: <Event Manager role>` → **Confirm recruitment settings**.

## Manual acceptance

- [ ] `REVIEWED_IMAGE_ACTIVE`, healthy, Self-Test shows `1.0.0-beta.2-rc41`
- [ ] `#faq` after `#guide`, read-only, one FAQ message; `#guide` without old duplicates
- [ ] Hidden game chats in 📁 Game Archive
- [ ] An Event Manager can edit another member's event and sees no Staff channels

## Rollback

```bash
cd /opt/gamerhq/app
WORK=/opt/gamerhq/reviewed-update.XXXXXX
docker compose stop gamerhq
docker image tag "$(cat "$WORK/previous-image")" gamerhq-bot:local
docker compose up -d --no-build --pull never --force-recreate --wait --wait-timeout 240 gamerhq
```
