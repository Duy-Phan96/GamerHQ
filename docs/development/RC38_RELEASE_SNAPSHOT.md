# RC38 Release Snapshot

## Decision

- **Release version:** `1.0.0-beta.2-rc38` (big patch, owner 2026-12-17/20)
- **Release candidate PR:** `release/1.0.0-beta.2-rc38` → `main`
- **Exact GamerHQ commit:** the squash commit on `main` (recorded in the PR after merge)
- **Target branch/tag:** `main`, tag `v1.0.0-beta.2-rc38` after owner acceptance
- **Prepared at:** 2026-12-20, from `develop` `4f08e94` (Staging accepted by the owner 2026-12-20)

## Integrated scope

- Previous accepted release: `1.0.0-beta.2-rc37`, `main` `30a5041`, image `gamerhq-bot:rc37`
- Events V2 (#651) and polish (#664, #666, #667, #668): team-run events, Suggest an Event, voice channel per event, reminder DMs with link and per-member toggle, local time, informative Details, Announce Event → `#event-announcements`, card copy in the game channel
- Streamer area (#656, #668, #670): STREAMERS category, `#streamer-guide`, `#streamer-calendar`, `#streamer-events`, `#streamer-cards`, `#streamer-lounge`, Apply as Streamer
- Dailies (#649), extended achievements (#650), new channels as onboarding defaults (#669), posts without footer and rc tag regex (#648), `#gaming-chat` text (#662), `#support-gamerhq` retired (#663), staging tooling (#665)
- Release branch: guides `45-events.md`, `50-streamers.md`, announcement `1.0.0-beta.2-rc38.md`

## External Skills

Unchanged against RC37; the RC38 image takes all Python packages byte-identical from the RC37 image.

| Skill | Version |
| --- | --- |
| Progression | 0.7.0 |
| Event Manager | 0.1.13 |

`deploy/production/skill-upgrade.json` still lists 0.5.0 → 0.7.0; a package already at its target stays as it is, so it is harmless here.

## Data / configuration impact

- **Database:** new table `member_daily_tasks` (Dailies), created on first use with `CREATE TABLE IF NOT EXISTS`; new Host settings keys (event voice place, DM toggle, game link, streamer channels). Nothing existing is changed.
- **Environment variables / secrets:** none
- **Image:** Host-only overlay (`deploy/production/Dockerfile.host-overlay`) on the RC37 image
- **Rollback:** image swap; new tables/keys stay unused by RC37.

## Activation (owner, root on the VPS)

### 1. Read-only pre-check

```bash
docker inspect gamerhq-bot --format '{{.Image}} {{.State.Health.Status}}'
docker image inspect gamerhq-bot:rc37 --format '{{.Id}}'
runuser -u gamerhq -- git -C /opt/gamerhq/app status --porcelain
df -h /opt/gamerhq
```

Expected: the same image ID twice, `healthy`, empty status, several GB free.

### 2. Build and activate (RC37 keeps running until phase `stop`)

`/root/rc38.sh`, run with `bash /root/rc38.sh <approved main commit>`:

```bash
#!/bin/bash
set -euo pipefail
TARGET="$1"
RC37="$(docker image inspect gamerhq-bot:rc37 --format '{{.Id}}')"
test "$(docker inspect gamerhq-bot --format '{{.Image}}')" = "$RC37"
runuser -u gamerhq -- git -C /opt/gamerhq/app fetch origin main
test "$(runuser -u gamerhq -- git -C /opt/gamerhq/app rev-parse origin/main)" = "$TARGET"; echo MAIN_OK
BUILD="$(mktemp -d /root/rc38-build.XXXXXX)"
runuser -u gamerhq -- git -C /opt/gamerhq/app archive "$TARGET" | tar -x -C "$BUILD"
docker image tag "$RC37" gamerhq-bot:release-base
docker build --pull=false -f "$BUILD/deploy/production/Dockerfile.host-overlay" \
  --build-arg VCS_REF="$TARGET" -t gamerhq-bot:rc38 "$BUILD"
IMAGE="$(docker image inspect gamerhq-bot:rc38 --format '{{.Id}}')"; echo "IMAGE=$IMAGE"
umask 077
runuser -u gamerhq -- git -C /opt/gamerhq/app show "$TARGET:scripts/update-reviewed-image.sh" > /root/update-reviewed-image.sh
bash /root/update-reviewed-image.sh "$TARGET" "$IMAGE"
```

Success ends with `REVIEWED_IMAGE_ACTIVE recovery=/opt/gamerhq/reviewed-update.XXXXXX`.
`REVIEWED_UPDATE_PAUSED phase=…` before phase `stop` means RC37 is untouched.

### 3. Discord follow-up (owner, in this order)

1. `/server manage` → **Server & Structure** → **Server Structure** → **Preview Setup** (or **Resume Setup**) → **Apply Template**.
2. `/lfg streamer-hub-setup` (creates 🎥 STREAMERS, the Streamer role and binds it to Streamer applications).
3. Event Manager role: `/applications configure` `position: Event Manager` `enabled: False` `role: <Event Manager role>` (the role must have no permissions). Without it members can neither create nor suggest events.
4. Open Streamer applications: `/applications configure` `position: Streamer` `enabled: True`.
5. `/server manage` → **Community Features** → **Managed Messages** → channel **applications** → **Applications** → **Reset to Default** → **Confirm Reset** (adds **Apply as Streamer**, see #670).
6. Staff `server-log`: RC38 announcement preview → **Edit** (optional) → **Send**.

## Manual acceptance

- [ ] `REVIEWED_IMAGE_ACTIVE`, container healthy, no traceback in the log
- [ ] `/server dev` → **Self-Test**: version `1.0.0-beta.2-rc38`, lock pins 0.7.0 / 0.1.13 match
- [ ] Normal member sees **Suggest an Event**, staff/Event Manager can create events
- [ ] STREAMERS category, `#applications` with **Apply as Streamer**, `#guide` with the event and streamer guides
- [ ] Private test event: join, reminder DM arrives with link, **DM Reminder** off works (Staging blocks DMs)
- [ ] Announcement posted without the technical part

## Rollback

```bash
cd /opt/gamerhq/app
WORK=/opt/gamerhq/reviewed-update.XXXXXX
docker compose stop gamerhq
docker image tag "$(cat "$WORK/previous-image")" gamerhq-bot:local
docker compose up -d --no-build --pull never --force-recreate --wait --wait-timeout 240 gamerhq
docker inspect gamerhq-bot --format '{{.Image}} {{.State.Health.Status}}'
```

Discord changes (STREAMERS, `#event-announcements`, mapped roles) stay; undo by hand if needed.

## Excluded / later work

- Event calendar for all events, private temp voice, Games library A–L / M–Z, onboarding as a game, Event Membership V2 (#551)
