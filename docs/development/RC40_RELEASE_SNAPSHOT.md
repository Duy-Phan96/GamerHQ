# RC40 Release Snapshot

## Decision

- **Release version:** `1.0.0-beta.2-rc40`
- **Release candidate PR:** `release/1.0.0-beta.2-rc40` → `main`
- **Exact GamerHQ commit:** the squash commit on `main` (recorded in the PR after merge)
- **Prepared at:** 2026-12-20 from `develop` `b7c91bb`
- RC39 (`main` `fdbb910`) was prepared but never activated; its content ships here.

## Integrated scope

- Previous active release: `1.0.0-beta.2-rc38`, image `gamerhq-bot:rc38`
- #674 `#guide` cleanup, FAQ, Event Manager texts (RC39)
- #675 event co-hosts, Edit Posted Message, @name links, deleted beta streamer channels forgotten
- #677 game library = PatchBot games (220 seed rows, 144 default), Split Games by Letter
- #679 event cards without `GamerHQ LFG • <id>` footer (each card is edited once)
- #680 Cleanup Roles for hidden games and duplicate moderator roles
- #681 `#streamer-lounge` welcome post
- Not included: #682 (own `#faq` channel, `#looking-for-group` retirement), next release

## External Skills

Unchanged (Progression 0.7.0, Event Manager 0.1.13); packages come byte-identical from the RC38 image.

## Data / configuration impact

- **Database schema:** none. New settings keys only (`event_cohosts:*`, `games_alpha_split:*`, `managed_category:*:games-*`, `bot_post_sent_views_v1:*`).
- **Environment / secrets:** none
- **Image:** Host-only overlay (`deploy/production/Dockerfile.host-overlay`) on the RC38 image
- **Rollback:** image swap. Discord changes made through the Games steps (categories, roles, channels) stay.

## Activation (owner, root on the VPS)

### 1. Read-only pre-check

```bash
docker inspect gamerhq-bot --format '{{.Image}} {{.State.Health.Status}}'
docker image inspect gamerhq-bot:rc38 --format '{{.Id}}'
runuser -u gamerhq -- git -C /opt/gamerhq/app status --porcelain
df -h /opt/gamerhq
```

### 2. Build and activate

`bash /root/rc40.sh <approved main commit>`:

```bash
#!/bin/bash
set -euo pipefail
TARGET="$1"
BASE="$(docker image inspect gamerhq-bot:rc38 --format '{{.Id}}')"
test "$(docker inspect gamerhq-bot --format '{{.Image}}')" = "$BASE"
runuser -u gamerhq -- git -C /opt/gamerhq/app fetch origin main
test "$(runuser -u gamerhq -- git -C /opt/gamerhq/app rev-parse origin/main)" = "$TARGET"; echo MAIN_OK
BUILD="$(mktemp -d /root/rc40-build.XXXXXX)"
runuser -u gamerhq -- git -C /opt/gamerhq/app archive "$TARGET" | tar -x -C "$BUILD"
docker image tag "$BASE" gamerhq-bot:release-base
docker build --pull=false -f "$BUILD/deploy/production/Dockerfile.host-overlay" --build-arg VCS_REF="$TARGET" -t gamerhq-bot:rc40 "$BUILD"
IMAGE="$(docker image inspect gamerhq-bot:rc40 --format '{{.Id}}')"; echo "IMAGE=$IMAGE"
umask 077
runuser -u gamerhq -- git -C /opt/gamerhq/app show "$TARGET:scripts/update-reviewed-image.sh" > /root/update-reviewed-image.sh
bash /root/update-reviewed-image.sh "$TARGET" "$IMAGE"
```

Success ends with `REVIEWED_IMAGE_ACTIVE recovery=/opt/gamerhq/reviewed-update.XXXXXX`.

### 3. Discord follow-up (owner)

1. `server-log`: RC40 preview → **Edit** (optional) → **Send**.
2. `/lfg streamer-hub-setup` (creates the `#streamer-lounge` welcome post).
3. Games, in `/server manage` → **Community Features** → **Games**:
   1. **Review Compact Catalog** → confirm (hides 12 games without PatchBot news plus AoE IV / CoD Mobile; history stays).
   2. `/server manage` → **Server & Structure** → **Roles & Permissions** → **Cleanup Roles** → select → **Continue** → **Delete Selected Roles** (frees roles of hidden games, merges duplicate moderator roles).
   3. **Split Games by Letter** → confirm (🎮 Games A–D, E–L, M–R, S–Z; existing game chats move).
   4. **Initialize Default Games** → confirm (roles for 144 games; shows role count before/after, limit 250).
   5. **Initialize Missing Chats** → repeat until nothing is missing (20 per run; at the soft-limit question choose *Confirm & exceed soft limit*).
   6. Link PatchBot to the new game channels.
4. Optional: Event Manager mapping still open from RC38 (`/applications configure` `position: Event Manager` `enabled: False` `role: <role>`).

## Manual acceptance

- [ ] `REVIEWED_IMAGE_ACTIVE`, healthy, Self-Test shows `1.0.0-beta.2-rc40`
- [ ] Event cards without footer; Edit Posted Message works on the Meet & Greet preview
- [ ] Four Games categories, game channels reachable through the game roles

## Rollback

```bash
cd /opt/gamerhq/app
WORK=/opt/gamerhq/reviewed-update.XXXXXX
docker compose stop gamerhq
docker image tag "$(cat "$WORK/previous-image")" gamerhq-bot:local
docker compose up -d --no-build --pull never --force-recreate --wait --wait-timeout 240 gamerhq
```
