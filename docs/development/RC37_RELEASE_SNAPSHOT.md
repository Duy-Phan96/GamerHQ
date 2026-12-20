# RC37 Release Snapshot

## Decision

- **Release version:** `1.0.0-beta.2-rc37` (fix release, owner 2026-12-18)
- **Release candidate PR:** `release/1.0.0-beta.2-rc37` → `main`
- **Exact GamerHQ commit:** the squash commit on `main` (recorded in the PR after merge)
- **Target branch/tag:** `main`, tag `v1.0.0-beta.2-rc37` after owner acceptance
- **Prepared at:** 2026-12-18

## Integrated scope

- Previous accepted release: `1.0.0-beta.2-rc36`, `main` `88b5941`, image `gamerhq-bot:rc36`
- Only #652 and #655 are cherry-picked on top of RC36; Dailies (#649), more achievements Host (#650) and Events V2 / Streamer Hub (#651) stay in `develop`.
- My Progression for members: Refresh, My Achievements, Recent XP, Close; no greyed-out buttons. Leaderboard controls only for staff while the leaderboard is enabled.
- Recent XP opens the complete XP history (ten per page, Older / Newer).
- `/profile member:<name>` privately shows the member's published card from `#membercards`.

## External Skills

| Skill | Production now | RC37 | Source |
| --- | --- | --- | --- |
| Progression | 0.5.0 | **0.7.0** | public release `v0.7.0`, wheel SHA-256 `384b7797…973d` |
| Event Manager | 0.1.13 | 0.1.13 | unchanged |

0.7.0 includes 0.6.x (extended catalogue only through the Host's `catalog-setup`, not called by RC37; Legend default). Exact `from → to` in `deploy/production/skill-upgrade.json`.

## Data impact

- Host database: none. Skill storage: new keys `xp-journal.v1:<member>:<YYYYMMDD>`; existing keys unchanged.
- Rollback within the first minutes = image swap. Later, XP written by 0.7.0 stays readable for 0.5.0 (same `member.v1`, extra journal keys are ignored).

## Activation (owner, root on the VPS)

### 1. Read-only pre-check

```bash
docker inspect gamerhq-bot --format '{{.Image}} {{.State.Health.Status}}'
docker image inspect gamerhq-bot:rc36 --format '{{.Id}}'
runuser -u gamerhq -- git -C /opt/gamerhq/app status --porcelain
df -h /opt/gamerhq
```

Expected: the same image ID twice, `healthy`, empty status, several GB free.

### 2. Build and activate (RC36 keeps running until phase `stop`)

`/root/rc37.sh`, run with `bash /root/rc37.sh <approved main commit>`:

```bash
#!/bin/bash
set -euo pipefail
TARGET="$1"
RC36="$(docker image inspect gamerhq-bot:rc36 --format '{{.Id}}')"
test "$(docker inspect gamerhq-bot --format '{{.Image}}')" = "$RC36"
runuser -u gamerhq -- git -C /opt/gamerhq/app fetch origin main
test "$(runuser -u gamerhq -- git -C /opt/gamerhq/app rev-parse origin/main)" = "$TARGET"; echo MAIN_OK
BUILD="$(mktemp -d /root/rc37-build.XXXXXX)"
runuser -u gamerhq -- git -C /opt/gamerhq/app archive "$TARGET" | tar -x -C "$BUILD"
mkdir "$BUILD/skill-wheels"
W=gamerhq_skill_xp_progression-0.7.0-py3-none-any.whl
curl -fsSL -o "$BUILD/skill-wheels/$W" \
  "https://github.com/Duy-Phan96/gamerhq-skill-xp-progression/releases/download/v0.7.0/$W"
( cd "$BUILD/skill-wheels" && echo "384b7797e1b7a2871fd619b7ff23c100da1ecf77f29d8ed5bf5aacb02ced973d  $W" | sha256sum -c - ); echo WHEELS_OK
printf '\n!skill-wheels/\n!skill-wheels/*.whl\n' >> "$BUILD/.dockerignore"
docker image tag "$RC36" gamerhq-bot:release-base
docker build --pull=false -f "$BUILD/deploy/production/Dockerfile.skill-overlay" \
  --build-arg VCS_REF="$TARGET" -t gamerhq-bot:rc37 "$BUILD"
IMAGE="$(docker image inspect gamerhq-bot:rc37 --format '{{.Id}}')"; echo "IMAGE=$IMAGE"
umask 077
runuser -u gamerhq -- git -C /opt/gamerhq/app show "$TARGET:scripts/update-reviewed-image.sh" > /root/update-reviewed-image.sh
bash /root/update-reviewed-image.sh "$TARGET" "$IMAGE"
```

Success ends with `REVIEWED_IMAGE_ACTIVE recovery=/opt/gamerhq/reviewed-update.XXXXXX`.
`REVIEWED_UPDATE_PAUSED phase=…` before phase `stop` means RC36 is untouched.

### 3. Discord follow-up (owner)

Staff `server-log`: RC37 announcement preview → **Edit** (optional) → **Send**. No Apply Template needed.

## Manual acceptance

- [ ] `REVIEWED_IMAGE_ACTIVE`, container healthy
- [ ] `/server dev` → **Self-Test**: version `1.0.0-beta.2-rc37`, Progression 0.7.0 matches the lock
- [ ] `/profile` → **My Progression**: Refresh, My Achievements, Recent XP, Close; Recent XP shows XP History
- [ ] `/profile` with another member shows their member card

## Rollback

```bash
cd /opt/gamerhq/app
WORK=/opt/gamerhq/reviewed-update.XXXXXX
docker compose stop gamerhq
docker image tag "$(cat "$WORK/previous-image")" gamerhq-bot:local
docker compose up -d --no-build --pull never --force-recreate --wait --wait-timeout 240 gamerhq
docker inspect gamerhq-bot --format '{{.Image}} {{.State.Health.Status}}'
```
