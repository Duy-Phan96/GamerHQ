# RC39 Release Snapshot

## Decision

- **Release version:** `1.0.0-beta.2-rc39` (small fix release before the Meet & Greet announcement, owner 2026-12-20)
- **Release candidate PR:** `release/1.0.0-beta.2-rc39` → `main`
- **Exact GamerHQ commit:** the squash commit on `main` (recorded in the PR after merge)
- **Target branch/tag:** `main`, tag `v1.0.0-beta.2-rc39` after owner acceptance
- **Prepared at:** 2026-12-20, `main` RC38 `fe34306` + #674 (`develop` `9b10122`)

## Integrated scope

- Previous accepted release: `1.0.0-beta.2-rc38`, `main` `fe34306`, image `gamerhq-bot:rc38`
- #674: `#guide` without raw `{placeholders}` (refresh after streamer-hub setup, first Announce Event, Server Structure), short main guide, shorter feature guides, `90-faq.md`, Event Manager texts for `#looking-for-group`, `#create-event`, `#community-events`; roadmap: rules confirmation, tutorial tool
- Release branch: VERSION, CHANGELOG, README, ROADMAP, announcement `1.0.0-beta.2-rc39.md`

## External Skills

Unchanged against RC38; the RC39 image takes all Python packages byte-identical from the RC38 image.

| Skill | Version |
| --- | --- |
| Progression | 0.7.0 |
| Event Manager | 0.1.13 |

## Data / configuration impact

- **Database:** none (only existing settings keys for guide messages)
- **Environment variables / secrets:** none
- **Image:** Host-only overlay (`deploy/production/Dockerfile.host-overlay`) on the RC38 image
- **Rollback:** image swap

## Activation (owner, root on the VPS)

### 1. Read-only pre-check

```bash
docker inspect gamerhq-bot --format '{{.Image}} {{.State.Health.Status}}'
docker image inspect gamerhq-bot:rc38 --format '{{.Id}}'
runuser -u gamerhq -- git -C /opt/gamerhq/app status --porcelain
df -h /opt/gamerhq
```

Expected: the same image ID twice, `healthy`, empty status, several GB free.

### 2. Build and activate (RC38 keeps running until phase `stop`)

`/root/rc39.sh`, run with `bash /root/rc39.sh <approved main commit>`:

```bash
#!/bin/bash
set -euo pipefail
TARGET="$1"
RC38="$(docker image inspect gamerhq-bot:rc38 --format '{{.Id}}')"
test "$(docker inspect gamerhq-bot --format '{{.Image}}')" = "$RC38"
runuser -u gamerhq -- git -C /opt/gamerhq/app fetch origin main
test "$(runuser -u gamerhq -- git -C /opt/gamerhq/app rev-parse origin/main)" = "$TARGET"; echo MAIN_OK
BUILD="$(mktemp -d /root/rc39-build.XXXXXX)"
runuser -u gamerhq -- git -C /opt/gamerhq/app archive "$TARGET" | tar -x -C "$BUILD"
docker image tag "$RC38" gamerhq-bot:release-base
docker build --pull=false -f "$BUILD/deploy/production/Dockerfile.host-overlay" \
  --build-arg VCS_REF="$TARGET" -t gamerhq-bot:rc39 "$BUILD"
IMAGE="$(docker image inspect gamerhq-bot:rc39 --format '{{.Id}}')"; echo "IMAGE=$IMAGE"
umask 077
runuser -u gamerhq -- git -C /opt/gamerhq/app show "$TARGET:scripts/update-reviewed-image.sh" > /root/update-reviewed-image.sh
bash /root/update-reviewed-image.sh "$TARGET" "$IMAGE"
```

Success ends with `REVIEWED_IMAGE_ACTIVE recovery=/opt/gamerhq/reviewed-update.XXXXXX`.
`REVIEWED_UPDATE_PAUSED phase=…` before phase `stop` means RC38 is untouched.

### 3. Discord follow-up (owner)

The feature guides and the ❓ FAQ update by themselves on start.

1. `/server manage` → **Server & Structure** → **Server Structure** → **Preview Setup** → **Apply Template** (updates the main **📘 GamerHQ Guide**, `#create-event` and `#community-events`).
2. `/server manage` → **Community Features** → **Managed Messages** → channel **looking-for-group** → **Looking for Group** → **Reset to Default** → **Confirm Reset** (only if it still shows the old text).
3. Staff `server-log`: RC39 announcement preview → **Edit** (optional) → **Send** or **Skip**.

## Manual acceptance

- [ ] `REVIEWED_IMAGE_ACTIVE`, container healthy, no traceback in the log
- [ ] `/server dev` → **Self-Test**: version `1.0.0-beta.2-rc39`
- [ ] `#guide`: no `{…}` text, short main guide, **❓ FAQ** as last message
- [ ] `#looking-for-group` and `#create-event` mention the Event Managers

## Rollback

```bash
cd /opt/gamerhq/app
WORK=/opt/gamerhq/reviewed-update.XXXXXX
docker compose stop gamerhq
docker image tag "$(cat "$WORK/previous-image")" gamerhq-bot:local
docker compose up -d --no-build --pull never --force-recreate --wait --wait-timeout 240 gamerhq
docker inspect gamerhq-bot --format '{{.Image}} {{.State.Health.Status}}'
```

## Excluded / later work

- Rules confirmation and tutorial tool (roadmap), event calendar, private temp voice, Games A–L / M–Z
