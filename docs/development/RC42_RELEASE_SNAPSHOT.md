# RC42 Release Snapshot

## Decision

- **Release version:** `1.0.0-beta.2-rc42`
- **Release candidate PR:** `release/1.0.0-beta.2-rc42` → `main`
- **Exact GamerHQ commit:** the squash commit on `main` (recorded in the PR after merge)
- **Prepared at:** 2026-12-21 from `main` RC41 (`6cdfb46`) plus #691 only (develop already has #688, which is not part of this release)

## Integrated scope

- Previous active release: `1.0.0-beta.2-rc41`, image `gamerhq-bot:rc41`
- #691 ships `data/faq/` in every image; a missing FAQ text no longer breaks **Apply Template** (RC41 Production failure `FileNotFoundError: /app/data/faq/faq.md`)

## External Skills

Unchanged (Progression 0.7.0, Event Manager 0.1.13); packages come byte-identical from the RC41 image.

## Data / configuration impact

- **Database schema:** none.
- **Environment / secrets:** none
- **Image:** Host-only overlay (`deploy/production/Dockerfile.host-overlay`) on the RC41 image
- **Rollback:** image swap. Discord changes stay.

## Activation (owner, root on the VPS)

### 1. Read-only pre-check

```bash
docker inspect gamerhq-bot --format '{{.Image}} {{.State.Health.Status}}'
docker image inspect gamerhq-bot:rc41 --format '{{.Id}}'
runuser -u gamerhq -- git -C /opt/gamerhq/app status --porcelain
df -h /opt/gamerhq
```

### 2. Build and activate

`bash /root/rc42.sh <approved main commit>`:

```bash
#!/bin/bash
set -euo pipefail
TARGET="$1"
BASE="$(docker image inspect gamerhq-bot:rc41 --format '{{.Id}}')"
test "$(docker inspect gamerhq-bot --format '{{.Image}}')" = "$BASE"
runuser -u gamerhq -- git -C /opt/gamerhq/app fetch origin main
test "$(runuser -u gamerhq -- git -C /opt/gamerhq/app rev-parse origin/main)" = "$TARGET"; echo MAIN_OK
BUILD="$(mktemp -d /root/rc42-build.XXXXXX)"
runuser -u gamerhq -- git -C /opt/gamerhq/app archive "$TARGET" | tar -x -C "$BUILD"
docker image tag "$BASE" gamerhq-bot:release-base
docker build --pull=false -f "$BUILD/deploy/production/Dockerfile.host-overlay" --build-arg VCS_REF="$TARGET" -t gamerhq-bot:rc42 "$BUILD"
IMAGE="$(docker image inspect gamerhq-bot:rc42 --format '{{.Id}}')"; echo "IMAGE=$IMAGE"
umask 077
runuser -u gamerhq -- git -C /opt/gamerhq/app show "$TARGET:scripts/update-reviewed-image.sh" > /root/update-reviewed-image.sh
bash /root/update-reviewed-image.sh "$TARGET" "$IMAGE"
```

Success ends with `REVIEWED_IMAGE_ACTIVE recovery=/opt/gamerhq/reviewed-update.XXXXXX`.

### 3. Discord follow-up (owner)

1. `#faq`: `/server manage` → **Server & Structure** → **Server Structure** → **Preview Setup** → **Apply Template** again. The FAQ is also posted on start when `#faq` already exists.
2. `server-log`: **Skip** the RC41 preview, then RC42 preview → **Edit** (optional) → **Send** (same text as RC41).
3. Remaining RC41 steps if not done yet (see `RC41_RELEASE_SNAPSHOT.md`): delete `#looking-for-group`, **Split Games by Letter** → **Confirm Split**, Event Manager mapping, **Initialize Missing Chats**.

## Manual acceptance


- [ ] `REVIEWED_IMAGE_ACTIVE`, healthy, Self-Test shows `1.0.0-beta.2-rc42`
- [ ] `#faq` after `#guide`, read-only, one FAQ message; `#guide` without old duplicates

## Rollback

```bash
cd /opt/gamerhq/app
WORK=/opt/gamerhq/reviewed-update.XXXXXX
docker compose stop gamerhq
docker image tag "$(cat "$WORK/previous-image")" gamerhq-bot:local
docker compose up -d --no-build --pull never --force-recreate --wait --wait-timeout 240 gamerhq
```
