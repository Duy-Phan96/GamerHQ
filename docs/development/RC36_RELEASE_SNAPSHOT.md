# RC36 Release Snapshot

## Decision

- **Release version:** `1.0.0-beta.2-rc36`
- **Release candidate PR:** release/1.0.0-beta.2-rc36 → `main`
- **Exact GamerHQ commit:** the squash commit on `main` (recorded in the PR after merge)
- **Target branch/tag:** `main`, tag `v1.0.0-beta.2-rc36` after owner acceptance
- **Prepared at:** 2026-12-17

## Integrated scope

- Previous release: `1.0.0-beta.2-rc35`, `main` `205d0a57ab3497be96d1bb7898a4d10464df246e`, image `sha256:967660b972a3b93a01e5dbe829a1d599e33fd5d8de9954d9c6b0a81b5c407dee`
- Included PRs: #639 (main back into develop), #640 (Skill overlay ships the lock), #641 (member cards without footer, 🛠️ Server Bots), #642 (Edit before Send, staff-only technical part, one Moderator role, gaming-chat reminder post), #643 (Progression board in private `#leaderboard`), #644 (`#suggestions` in START HERE, distinct channel emojis), #645 (repair keeps `#suggestions` in START HERE, gaming-chat guide)
- Release branch: Host overlay also copies `requirements-skills.lock` (self-test reference), 📇 member-card emoji, announcement `1.0.0-beta.2-rc36.md` (contains the never-sent RC35 text)
- Staging: develop with #641–#644 applied 2026-12-17, Apply Template OK, one Moderator role (owner "funktioniert")

## External Skills

Unchanged against RC35; the RC36 image takes all Python packages byte-identical from the RC35 image.

| Skill/distribution | Version |
| --- | --- |
| Event Manager | 0.1.13 |
| Progression | 0.5.0 |
| Skill SDK | 0.3.3 |
| AWIN Affiliate | 0.9.3 |
| Recurring Posts | 1.2.3 |

## Data / configuration impact

- **Database schema / data migration:** none
- **Environment variables / secrets:** none
- **Image:** Host-only overlay (`deploy/production/Dockerfile.host-overlay`) on the RC35 image
- **Discord changes (only after the owner presses Apply Template):** duplicate moderator roles merged into the mapped Moderator role, 🛠️ Server Bots role created and assigned, Progression board moved to `🏅・leaderboard` in STAFF, channels with the exact old default names renamed (`🌱・newbies`, `🎮・gaming-chat`, `📇・membercards`), gaming-chat post text refreshed while unedited

## Activation (owner, root on the VPS)

### 1. Read-only pre-check

```bash
docker inspect gamerhq-bot --format '{{.Image}} {{.State.Health.Status}}'
runuser -u gamerhq -- git -C /opt/gamerhq/app rev-parse HEAD
runuser -u gamerhq -- git -C /opt/gamerhq/app status --porcelain
df -h /opt/gamerhq
```

Expected: `sha256:967660b9…` `healthy`, `205d0a5…`, empty status, several GB free.

### 2. Build and activate (RC35 keeps running until phase `stop`)

`/root/rc36.sh`, run with `bash /root/rc36.sh <approved main commit>`:

```bash
#!/bin/bash
set -euo pipefail
TARGET="$1"
RC35=sha256:967660b972a3b93a01e5dbe829a1d599e33fd5d8de9954d9c6b0a81b5c407dee
test "$(docker inspect gamerhq-bot --format '{{.Image}}')" = "$RC35"
runuser -u gamerhq -- git -C /opt/gamerhq/app fetch origin main
test "$(runuser -u gamerhq -- git -C /opt/gamerhq/app rev-parse origin/main)" = "$TARGET"; echo MAIN_OK
BUILD="$(mktemp -d /root/rc36-build.XXXXXX)"
runuser -u gamerhq -- git -C /opt/gamerhq/app archive "$TARGET" | tar -x -C "$BUILD"
docker image tag "$RC35" gamerhq-bot:release-base
docker build --pull=false -f "$BUILD/deploy/production/Dockerfile.host-overlay" \
  --build-arg VCS_REF="$TARGET" -t gamerhq-bot:rc36 "$BUILD"
IMAGE="$(docker image inspect gamerhq-bot:rc36 --format '{{.Id}}')"; echo "IMAGE=$IMAGE"
umask 077
runuser -u gamerhq -- git -C /opt/gamerhq/app show "$TARGET:scripts/update-reviewed-image.sh" > /root/update-reviewed-image.sh
bash /root/update-reviewed-image.sh "$TARGET" "$IMAGE"
```

Success ends with `REVIEWED_IMAGE_ACTIVE recovery=/opt/gamerhq/reviewed-update.XXXXXX`.
`REVIEWED_UPDATE_PAUSED phase=…` before phase `stop` means RC35 is untouched.

### 3. Discord follow-up (owner)

1. `/server manage` → **Server & Structure** → **Server Structure** → **Preview Setup** → **Apply Template**.
2. Staff `server-log`: old RC35 announcement preview → **Skip**. New RC36 preview → **Edit** (optional) → **Send**.

## Manual acceptance

- [ ] `REVIEWED_IMAGE_ACTIVE`, container healthy, no traceback in the log
- [ ] `/server dev` → **Self-Test**: version `1.0.0-beta.2-rc36`, lock pins 0.5.0 / 0.1.13 match
- [ ] One Moderator role, 🛠️ Server Bots group, `#leaderboard` in STAFF, new channel emojis, `#suggestions` in START HERE
- [ ] Member cards without footer; announcement posted without the technical part

## Rollback

No schema or data migration: swap the image back to RC35.

```bash
cd /opt/gamerhq/app
WORK=/opt/gamerhq/reviewed-update.XXXXXX
docker compose stop gamerhq
docker image tag "$(cat "$WORK/previous-image")" gamerhq-bot:local
docker compose up -d --no-build --pull never --force-recreate --wait --wait-timeout 240 gamerhq
docker inspect gamerhq-bot --format '{{.Image}} {{.State.Health.Status}}'
```

Discord changes made by Apply Template (merged moderator role, renamed channels) stay; undo by hand if needed.

## Excluded / later work

- Event requests instead of free event creation, private temp voice, Games library A–L / M–Z with all PatchBot games, onboarding as a game
