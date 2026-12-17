# RC35 Release Snapshot

## Decision

- **Release version:** `1.0.0-beta.2-rc35`
- **Release candidate PR:** `release/1.0.0-beta.2-rc35` → `main`
- **Exact GamerHQ commit:** the squash commit on `main` (recorded in the PR after merge)
- **Target branch/tag:** `main`, tag `v1.0.0-beta.2-rc35` after owner acceptance
- **Decision:** `READY FOR OWNER ACTIVATION` once release CI passes
- **Prepared at:** 2026-12-17

## Integrated scope

- Previous accepted release: `1.0.0-beta.2-rc34`, `main` `9ebe25d`, active image = `docker inspect gamerhq-bot --format '{{.Image}}'`
- Included range: `develop` at the release cut plus release metadata
- Member-facing: XP for voice, chat, events/LFG, achievements, boosting; ranks Bronze … Legend for every member (rank backfill); `#xp-progression` in START HERE; My Progression (rank, XP by source, recent XP, achievements); Say Thanks; automatic member cards in `#membercards`; hobby roles; forums `discussions` and `hobbies`; `#gaming-chat` with a daily find-teammates Recurring Post; grouped and coloured member list; clearer Rules, Welcome, `#guide`, tour texts; guides `10-xp-and-ranks`, `20-hobbies`, `20-member-cards`, `30-gaming-chat`.
- Admin: `/server manage` in 5 areas, Server Structure runs the XP/forum/gaming-chat follow-up, `/server dev` → Self-Test.
- Main PRs: #594, #596, #602, #607, #610, #611, #614–#634.

## External Skills

| Skill/distribution | Production now | RC35 | Source |
| --- | --- | --- | --- |
| Event Manager | 0.1.12 | **0.1.13** | private release `v0.1.13`, wheel SHA-256 `60c2645f…7bad` |
| Progression | 0.3.0 | **0.5.0** | public release `v0.5.0`, wheel SHA-256 `a8ad8f6a…070e` |
| Skill SDK | 0.3.3 | 0.3.3 | unchanged |
| AWIN Affiliate | 0.9.3 | 0.9.3 | unchanged |
| Recurring Posts | 1.2.3 | 1.2.3 | unchanged |

Both upgrades run on Staging since 2026-12-16 (self-test: enabled and healthy).
The exact `from → to` versions are in `deploy/production/skill-upgrade.json`;
`update-reviewed-image.sh` accepts no other inventory change.

## Data / configuration impact

- **Database schema:** additive only (member profile tables in `database/member_profiles.py`, new settings keys). Created at start; rehearsed on the online and the quiesced backup before the switch.
- **Skill data:** Progression 0.5.0 reads 0.3.0 configuration and member state (defaults for new fields). Event Manager 0.1.13 adds Say Thanks contracts.
- **Environment variables / secrets / compose.yaml:** unchanged
- **Discord changes after activation:** only through the owner's Server Structure → Apply Template (preview first).

## Activation (owner, root on the VPS)

`scripts/update-reviewed-image.sh` stops nothing before every check passed: RC34
keeps running until phase `stop`.

### 1. Read-only pre-check

```bash
docker inspect gamerhq-bot --format '{{.Image}} {{.State.Health.Status}}'
docker image inspect gamerhq-bot:local --format '{{.Id}}'
runuser -u gamerhq -- git -C /opt/gamerhq/app rev-parse HEAD
runuser -u gamerhq -- git -C /opt/gamerhq/app status --porcelain
docker exec gamerhq-bot python -m tools.production_reviewed_update inventory
df -h /opt/gamerhq
```

Expected: the same image ID twice, `healthy`, `9ebe25d…`, empty status,
`gamerhq-skill-event-manager` `0.1.12` and `gamerhq-skill-xp-progression` `0.3.0`,
several GB free.

### 2. Build the RC35 image (RC34 keeps running)

```bash
TARGET=<approved main commit>
runuser -u gamerhq -- git -C /opt/gamerhq/app fetch origin main
test "$(runuser -u gamerhq -- git -C /opt/gamerhq/app rev-parse origin/main)" = "$TARGET" && echo MAIN_OK
BUILD="$(mktemp -d /root/rc35-build.XXXXXX)"
runuser -u gamerhq -- git -C /opt/gamerhq/app archive "$TARGET" | tar -x -C "$BUILD"
mkdir "$BUILD/skill-wheels"
curl -fsSL -o "$BUILD/skill-wheels/gamerhq_skill_xp_progression-0.5.0-py3-none-any.whl" \
  https://github.com/Duy-Phan96/gamerhq-skill-xp-progression/releases/download/v0.5.0/gamerhq_skill_xp_progression-0.5.0-py3-none-any.whl
EM=gamerhq_skill_event_manager-0.1.13-py3-none-any.whl
cp "$(ls /var/lib/gamerhq-staging-auto-deploy/wheels/$EM /opt/gamerhq-staging/artifacts/$EM 2>/dev/null | head -1)" "$BUILD/skill-wheels/$EM"
( cd "$BUILD/skill-wheels" && printf '%s  %s\n' \
  60c2645f6b001893bec25f92bd0282cd064ff346c72c6a3be5c23de558b07bad "$EM" \
  a8ad8f6a5a0804b6a11c40b2397c9bd61f25cb1550d988ade6885b555ece070e gamerhq_skill_xp_progression-0.5.0-py3-none-any.whl \
  | sha256sum -c - ) && echo WHEELS_OK
printf '\n!skill-wheels/\n!skill-wheels/*.whl\n' >> "$BUILD/.dockerignore"
docker image tag "$(docker inspect gamerhq-bot --format '{{.Image}}')" gamerhq-bot:release-base
docker build --pull=false -f "$BUILD/deploy/production/Dockerfile.skill-overlay" \
  --build-arg VCS_REF="$TARGET" -t gamerhq-bot:rc35 "$BUILD"
IMAGE="$(docker image inspect gamerhq-bot:rc35 --format '{{.Id}}')"; echo "$IMAGE"
```

If the Event Manager wheel is not on the VPS, download
`gamerhq_skill_event_manager-0.1.13-py3-none-any.whl` from the private release
`v0.1.13` and copy it to `$BUILD/skill-wheels/`; `WHEELS_OK` must still appear.

### 3. Activate

```bash
umask 077
runuser -u gamerhq -- git -C /opt/gamerhq/app show "$TARGET:scripts/update-reviewed-image.sh" > /root/update-reviewed-image.sh
bash /root/update-reviewed-image.sh "$TARGET" "$IMAGE"
```

Success ends with `REVIEWED_IMAGE_ACTIVE recovery=/opt/gamerhq/reviewed-update.XXXXXX`.
`REVIEWED_UPDATE_PAUSED phase=…` before phase `stop` means RC34 is untouched.

### 4. Discord follow-up (owner)

0. `/server manage` → **Server & Structure** → **Host Permission Check** → **Review Discord Authorization** → **Authorize** (adds Manage Threads for the forum welcome pins).
1. `/server manage` → **Server & Structure** → **Server Structure** → **Use Template** / **Resume Setup** / **Preview Setup** → **Apply Template** (creates `#xp-progression`, rank roles, `#gaming-chat` in COMMUNITY after `#general` and its Recurring Post, forum posts, member list groups).
2. `/server manage` → **Community Features** → **Managed Messages** → rules channel → **Reset to Default** → **Confirm Reset** (new rules text).
3. `/server manage` → **Community Features** → **Skills** → Progression → **Configure** → **Say Thanks** (switch on) and **Public Board** (publish, if not already done by step 1).
4. Staff `server-log`: release announcement preview → **Send**.

## Manual acceptance

- [ ] `REVIEWED_IMAGE_ACTIVE`, container healthy, no traceback in the log
- [ ] `/server dev` → **Self-Test**: version `1.0.0-beta.2-rc35`, Skills 0.5.0 / 0.1.13 healthy, Ranks PASS
- [ ] A member without XP gets Bronze within ~10 minutes (rank backfill)
- [ ] `#xp-progression` under START HERE, `#gaming-chat` with the daily post, forums visible
- [ ] Events, event voice, game roles and tickets still work (RC34 baseline)

## Rollback

`WORK` is the recovery folder printed by the script. Running RC34 (Progression
0.3.0, Event Manager 0.1.12) on data already written by 0.5.0 / 0.1.13 is not
tested. Swap only the image within the first minutes; after real activity, restore
the quiesced backup from `$WORK/backup-path` together with the image (see ROLLBACK.md).
XP earned after activation is then lost.

```bash
cd /opt/gamerhq/app
WORK=/opt/gamerhq/reviewed-update.XXXXXX
docker compose stop gamerhq
docker image tag "$(cat "$WORK/previous-image")" gamerhq-bot:local
docker compose up -d --no-build --pull never --force-recreate --wait --wait-timeout 240 gamerhq
docker inspect gamerhq-bot --format '{{.Image}} {{.State.Health.Status}}'
```

## Excluded / later work

- Event Manager ideas (limits, streamer events, descriptions), Event Membership V2 (#551)
- Self-test stage 2, Admin UX steps 2–4
