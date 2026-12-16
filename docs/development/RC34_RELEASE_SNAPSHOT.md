# RC34 Release Snapshot

## Decision

- **Release version:** `1.0.0-beta.2-rc34`
- **Release candidate PR:** release/1.0.0-beta.2-rc34 → `main`
- **Exact GamerHQ commit:** the squash commit on `main` (recorded in the PR after merge)
- **Target branch/tag:** `main`, tag `v1.0.0-beta.2-rc34` after owner acceptance
- **Decision:** `READY FOR MANUAL ACCEPTANCE` once release CI passes
- **Prepared at:** 2026-12-16

## Integrated scope

- Previous accepted release: `1.0.0-beta.2-rc33`, `main` `241486318365de48ff105b4789d7bf86d43be34e`, image `sha256:3631517490007141a87da56a1d7fa9521952c3f33bb157178244b6b646d78424`
- Included range: `develop` `23ef8dd9a5ad0039f9617ac570831ddf9416080b` plus release metadata
- Included PRs:
  - #591 Event deletion 10003 notice fix (#503) and Unicode game initials (#564/#565)
  - #595 Actionable read-only Server Health dashboard (#482/#164) and member journey test (#567)
  - #592 / #593 develop reset and release workflow documentation
  - Release branch: `deploy/production/Dockerfile.host-overlay` and its test

## External Skills

Unchanged against RC33; the RC34 image takes all Python packages byte-identical
from the RC33 image.

| Skill/distribution | Version | Impact |
| --- | --- | --- |
| Event Manager | 0.1.12 | none |
| Progression | 0.3.0 | none |
| Skill SDK | 0.3.3 | none |
| AWIN Affiliate | 0.9.3 | none |
| Recurring Posts | 1.2.3 | none |

## Data / configuration impact

- **Database schema migration:** None (no change under `database/`)
- **Data migration:** None
- **Environment variables:** None
- **Secrets:** None
- **Discord resource migration/repair:** None
- **Image rebuild required:** Yes, Host-only overlay on the RC33 image
- **compose.yaml / requirements locks:** unchanged

## Automated evidence

- `release_preflight --expect-channel main`: PASS (local)
- `release_readiness --expect-channel main`: PASS (local)
- Overlay rehearsal (local Docker, synthetic base): overlay `/app` tree byte-identical to a fresh build of the same commit; a file deleted in the candidate does not survive; `CMD`, `WorkingDir`, `Entrypoint`, `VERSION`, `BUILD_COMMIT` as `update-reviewed-image.sh` requires.
- Release PR CI: see PR

## Activation path

`scripts/update-reviewed-image.sh` (owner-run, root). It refuses any Skill
inventory change, checks build inputs against `main`, takes an online backup and
rehearsal before downtime, then a quiesced backup and rehearsal, and switches the
image once. This is its first Production use; every check before `compose stop`
leaves RC33 running unchanged.

### 1. Read-only pre-check

```bash
docker inspect gamerhq-bot --format '{{.Image}} {{.State.Health.Status}}'
docker image inspect gamerhq-bot:local --format '{{.Id}}'
runuser -u gamerhq -- git -C /opt/gamerhq/app rev-parse HEAD
runuser -u gamerhq -- git -C /opt/gamerhq/app status --porcelain
df -h /opt/gamerhq
```

Expected: RC33 image ID twice, `healthy`, `2414863…`, empty status, several GB free.

### 2. Build the RC34 image (RC33 keeps running)

```bash
TARGET=<approved main commit>
runuser -u gamerhq -- git -C /opt/gamerhq/app fetch origin main
test "$(runuser -u gamerhq -- git -C /opt/gamerhq/app rev-parse origin/main)" = "$TARGET" && echo MAIN_OK
BUILD="$(mktemp -d /root/rc34-build.XXXXXX)"
runuser -u gamerhq -- git -C /opt/gamerhq/app archive "$TARGET" | tar -x -C "$BUILD"
docker image tag sha256:3631517490007141a87da56a1d7fa9521952c3f33bb157178244b6b646d78424 gamerhq-bot:release-base
docker build --pull=false -f "$BUILD/deploy/production/Dockerfile.host-overlay" \
  --build-arg VCS_REF="$TARGET" -t gamerhq-bot:rc34 "$BUILD"
IMAGE="$(docker image inspect gamerhq-bot:rc34 --format '{{.Id}}')"; echo "$IMAGE"
```

### 3. Activate

```bash
umask 077
runuser -u gamerhq -- git -C /opt/gamerhq/app show "$TARGET:scripts/update-reviewed-image.sh" > /root/update-reviewed-image.sh
bash /root/update-reviewed-image.sh "$TARGET" "$IMAGE"
```

Success ends with `REVIEWED_IMAGE_ACTIVE recovery=/opt/gamerhq/reviewed-update.XXXXXX`.
A failure prints `REVIEWED_UPDATE_PAUSED phase=…`; before phase `stop` RC33 is untouched.

## Manual acceptance required

- [ ] `REVIEWED_IMAGE_ACTIVE`, container healthy, no traceback in the server log
- [ ] Event: create a test event, delete it from its own event chat → no error, chat retired
- [ ] Game selector: Other (#) section opens
- [ ] `/server health` dashboard shows verdicts and actions
- [ ] Events, event voice, game roles and tickets still work (RC33 baseline)

## Rollback

RC34 has no schema or data migration, so returning to RC33 only needs the image.
`WORK` is the recovery folder printed by the script.

```bash
cd /opt/gamerhq/app
WORK=/opt/gamerhq/reviewed-update.XXXXXX
docker compose stop gamerhq
docker image tag "$(cat "$WORK/previous-image")" gamerhq-bot:local
docker compose up -d --no-build --pull never --force-recreate --wait --wait-timeout 240 gamerhq
docker inspect gamerhq-bot --format '{{.Image}} {{.State.Health.Status}}'
```

The checkout may stay on the RC34 `main` commit. The quiesced backup path is in
`$WORK/backup-path`; a database restore is only needed after a confirmed data fault
(see ROLLBACK.md). RC24 image and RC33 stop backup stay retained.

## Excluded / later work

- #594 XP ranks (RC35), #596 community forums (RC36), #599 AWIN connect dialog
- Version-independent activation for Skill changes (#528)
