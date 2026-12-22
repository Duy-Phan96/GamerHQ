# RC52 Release Snapshot

## Decision

- **Release version:** `1.0.0-beta.2-rc52`
- **Release candidate PR:** `release/1.0.0-beta.2-rc52` → `main`
- **Prepared at:** 2026-12-22 from `main` RC51 (`4748567`) plus the code of #738, #737 + #743 (channel layout) and of the Production release by approval (branch `claude/project-thread-qo12c0`, #742). Staging check by the owner 2026-12-22 (Join once; Say Thanks button in a fixed meeting place and the event chat).

## Integrated scope

- Previous active release: `1.0.0-beta.2-rc51`, image `gamerhq-bot:rc51`
- Event Manager 0.1.14: **Join** on a public recurring event = permanent member of all sessions; **Leave** skips one session.
- Event Manager 0.1.15 + #738: Say Thanks counts voice time in Host fixed meeting places (e.g. Chill Lounge) and posts the 🙏 entry there once per session, plus once per session in the private event chat. Older Skills get no places (unchanged behaviour).
- Channel layout (#737, #743): START HERE split into START HERE / SET UP YOUR PROFILE / HELP & FEEDBACK, renames (`#suggest-event`, `#vote-for-gamerhq`, DEALS & SHOPPING, `#streamer-schedule`), one `#events` channel, fixed order, staff-only 📦 ARCHIVE step (never deletes). Staging-checked by the owner 2026-12-22.
- Production release by approval (`docs/PRODUCTION_RELEASE_BUTTON.md`): workflow, server tool and setup script. Not used until the owner finished its one-time setup.
- No bot post yet: announce after acceptance.

## External Skills

| Skill | Production now | RC52 | Source |
| --- | --- | --- | --- |
| Event Manager | 0.1.13 | **0.1.15** | private release `v0.1.15`, wheel SHA-256 `75d1f3a1…a859f` |
| Progression | 0.7.0 | 0.7.0 | unchanged |

Exact `from → to` in `deploy/production/skill-upgrade.json`.

## Data / configuration impact

- **Host database:** none. **Skill storage:** no new prefixes; the 0.1.14 Join writes the existing `members` list.
- **Environment / secrets:** none. **Permissions:** none new.
- **Rollback:** image swap. Members who joined a series stay members (0.1.13 reads the same list).

## Activation

### A. With the release button (if its one-time setup is done)

GitHub → Actions → **Production release** (the run for this `main` commit) → **Review deployments** → **production** → **Approve and deploy**. The last log line is `RELEASE_RESULT {"state": "ACTIVE"}`.

### B. By hand (root on the VPS)

`bash /root/rc52.sh <approved main commit>`:

```bash
#!/bin/bash
set -euo pipefail
TARGET="$1"
BASE="$(docker image inspect gamerhq-bot:rc51 --format '{{.Id}}')"
test "$(docker inspect gamerhq-bot --format '{{.Image}}')" = "$BASE"
runuser -u gamerhq -- git -C /opt/gamerhq/app fetch origin main
test "$(runuser -u gamerhq -- git -C /opt/gamerhq/app rev-parse origin/main)" = "$TARGET"; echo MAIN_OK
BUILD="$(mktemp -d /root/rc52-build.XXXXXX)"
runuser -u gamerhq -- git -C /opt/gamerhq/app archive "$TARGET" | tar -x -C "$BUILD"
mkdir "$BUILD/skill-wheels"
EM=gamerhq_skill_event_manager-0.1.15-py3-none-any.whl
SRC="$(find /var/lib/gamerhq-release/wheels /var/lib/gamerhq-staging-auto-deploy /opt/gamerhq-staging -name "$EM" 2>/dev/null | head -1)"
test -n "$SRC"; cp "$SRC" "$BUILD/skill-wheels/$EM"
( cd "$BUILD/skill-wheels" && echo "75d1f3a1890f3aefce4a06e0eff5e7a3783abfa6dbeef5fd5d502c2b8a5a859f  $EM" | sha256sum -c - ); echo WHEELS_OK
printf '\n!skill-wheels/\n!skill-wheels/*.whl\n' >> "$BUILD/.dockerignore"
docker image tag "$BASE" gamerhq-bot:release-base
docker build --pull=false -f "$BUILD/deploy/production/Dockerfile.skill-overlay" \
  --build-arg VCS_REF="$TARGET" -t gamerhq-bot:rc52 "$BUILD"
IMAGE="$(docker image inspect gamerhq-bot:rc52 --format '{{.Id}}')"; echo "IMAGE=$IMAGE"
umask 077
runuser -u gamerhq -- git -C /opt/gamerhq/app show "$TARGET:scripts/update-reviewed-image.sh" > /root/update-reviewed-image.sh
bash /root/update-reviewed-image.sh "$TARGET" "$IMAGE"
```

If `test -n "$SRC"` stops the script, the private wheel is not on the server: download
`gamerhq_skill_event_manager-0.1.15-py3-none-any.whl` from the private release `v0.1.15`
to `/var/lib/gamerhq-release/wheels/` and run the script again.

Success ends with `REVIEWED_IMAGE_ACTIVE recovery=/opt/gamerhq/reviewed-update.XXXXXX`.

### Discord follow-up (owner)

1. `/server manage` → **Update Server** → check the lines `Channel layout: …` → **Apply Template**. Look at the channel list. Undo: **Owner Change Log** → **Undo** → **Confirm Undo**.
2. `/server manage` → **Server & Structure** → **Server Structure** → **Review System Messages** → **Confirm System Messages** (target `#introductions`).
3. Only if the channel list is right, on the same screen: **Archive Merged Channels** → **Confirm Archive** (nothing is deleted, Undo possible).
4. `/server manage` → **Skills** → XP & Progression → **Configure** → **Say Thanks**: **On**.

## Manual acceptance

- [ ] `RELEASE_RESULT ACTIVE` or `REVIEWED_IMAGE_ACTIVE`, healthy
- [ ] `/server dev` → **Self-Test**: version `1.0.0-beta.2-rc52`, Event Manager 0.1.15
- [ ] Join on the Meet & Greet once → listed in the next sessions
- [ ] Next Meet & Greet: 🙏 Say Thanks appears in the Chill Lounge chat

## Rollback

```bash
cd /opt/gamerhq/app
WORK=/opt/gamerhq/reviewed-update.XXXXXX
docker compose stop gamerhq
docker image tag "$(cat "$WORK/previous-image")" gamerhq-bot:local
docker compose up -d --no-build --pull never --force-recreate --wait --wait-timeout 240 gamerhq
```
