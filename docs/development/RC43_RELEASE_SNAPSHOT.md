# RC43 Release Snapshot

## Decision

- **Release version:** `1.0.0-beta.2-rc43`
- **Release candidate PR:** `release/1.0.0-beta.2-rc43` → `main`
- **Exact GamerHQ commit:** the squash commit on `main` (recorded in the PR after merge)
- **Prepared at:** 2026-12-21 from `main` RC42 (`383b3e8`) plus cherry-picks #694, #696, #695, #697. Not included: #688 (rules gate, tutorial, private voice; Staging test open). The guide line "also **Make Private**" was removed for that reason.

## Integrated scope

- Previous active release: `1.0.0-beta.2-rc42`, image `gamerhq-bot:rc42`
- #694 **Confirm recruitment settings** shows *⏳ Saving…* at once and ends with *✅ … saved*
- #696 `#guide` is one bot message, edited on every start; old guide posts are deleted once, the main guide is reset to the default once (it was marked customized)
- #695 Warhammer 40,000 in **Group Game Franchises**
- #697 💜 SUPPORT GAMERHQ (`#server-boosters`, `#server-promotion`, `#donations`), boosters 2,500 XP + VIP role, all achievements in `#xp-progression`

## External Skills

Unchanged (Progression 0.7.0, Event Manager 0.1.13); packages come byte-identical from the RC42 image.

## Data / configuration impact

- **Database schema:** none (Host settings only).
- **Environment / secrets:** none
- **Image:** Host-only overlay (`deploy/production/Dockerfile.host-overlay`) on the RC42 image; ships `data/support/`
- **Announcement:** none in this release (owner rule 2026-12-21: acceptance first, then a targeted post via `data/bot_posts/`).
- **Rollback:** image swap. Discord changes stay.

## Activation (owner, root on the VPS)


### 1. Read-only pre-check

```bash
docker inspect gamerhq-bot --format '{{.Image}} {{.State.Health.Status}}'
docker image inspect gamerhq-bot:rc42 --format '{{.Id}}'
runuser -u gamerhq -- git -C /opt/gamerhq/app status --porcelain
df -h /opt/gamerhq
```

### 2. Build and activate

`bash /root/rc43.sh <approved main commit>`:

```bash
#!/bin/bash
set -euo pipefail
TARGET="$1"
BASE="$(docker image inspect gamerhq-bot:rc42 --format '{{.Id}}')"
test "$(docker inspect gamerhq-bot --format '{{.Image}}')" = "$BASE"
runuser -u gamerhq -- git -C /opt/gamerhq/app fetch origin main
test "$(runuser -u gamerhq -- git -C /opt/gamerhq/app rev-parse origin/main)" = "$TARGET"; echo MAIN_OK
BUILD="$(mktemp -d /root/rc43-build.XXXXXX)"
runuser -u gamerhq -- git -C /opt/gamerhq/app archive "$TARGET" | tar -x -C "$BUILD"
docker image tag "$BASE" gamerhq-bot:release-base
docker build --pull=false -f "$BUILD/deploy/production/Dockerfile.host-overlay" --build-arg VCS_REF="$TARGET" -t gamerhq-bot:rc43 "$BUILD"
IMAGE="$(docker image inspect gamerhq-bot:rc43 --format '{{.Id}}')"; echo "IMAGE=$IMAGE"
umask 077
runuser -u gamerhq -- git -C /opt/gamerhq/app show "$TARGET:scripts/update-reviewed-image.sh" > /root/update-reviewed-image.sh
bash /root/update-reviewed-image.sh "$TARGET" "$IMAGE"
```

Success ends with `REVIEWED_IMAGE_ACTIVE recovery=/opt/gamerhq/reviewed-update.XXXXXX`.

### 3. Discord follow-up (owner)

1. `#guide`: after the start there is exactly one **📘 GamerHQ Guide** message.
2. `/server manage` → **Server & Structure** → **Server Structure** → **Preview Setup** → **Apply Template**: creates 💜 SUPPORT GAMERHQ, the VIP role, booster XP 2,500, the achievement list in `#xp-progression`.
3. Server Settings → Roles: drag the GamerHQ bot role above **VIP**.
4. Game Management → **Group Game Franchises** → **Confirm Grouping** for Warhammer 40,000 (after **Review Compact Catalog** hid Darktide and Space Marine 2).
5. `/applications configure` → Event Manager → **Confirm recruitment settings** shows ⏳ then ✅.
6. Any release preview in `server-log`: **Skip** until acceptance.

## Manual acceptance

- [ ] `REVIEWED_IMAGE_ACTIVE`, healthy, Self-Test shows `1.0.0-beta.2-rc43`
- [ ] `#guide` one message; SUPPORT GAMERHQ visible; VIP given to boosters; `#xp-progression` lists achievements

## Rollback

```bash
cd /opt/gamerhq/app
WORK=/opt/gamerhq/reviewed-update.XXXXXX
docker compose stop gamerhq
docker image tag "$(cat "$WORK/previous-image")" gamerhq-bot:local
docker compose up -d --no-build --pull never --force-recreate --wait --wait-timeout 240 gamerhq
```
