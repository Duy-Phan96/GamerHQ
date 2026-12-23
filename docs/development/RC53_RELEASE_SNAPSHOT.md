# RC53 Release Snapshot

## Decision

- **Release version:** `1.0.0-beta.2-rc53`
- **Release candidate PR:** `release/1.0.0-beta.2-rc53` → `main`
- **Prepared at:** 2026-12-23 from `main` RC52 (`ee23aff`) plus only the code of #752 (`5b066ab` on `develop`). First release on the new server and first use of the release button.

## Integrated scope

- Previous active release: `1.0.0-beta.2-rc52`, image `gamerhq-bot:rc52`
- Fix (#752): channel checks skip Discord channel types that discord.py 2.7.1 does not know (hidden type 20, "server-hub"). Expected to repair **Review System Messages** and the My Events synchronization.
- Event cards (#752): a failing Join, Leave, Share, Details or Join Voice shows and logs the real reason.
- Not included, stays on `develop`: private temporary voice, the frozen rules gate and tutorial, platform overview.
- No bot post: bug fix only.

## External Skills

Unchanged: Event Manager 0.1.15, Progression 0.7.0. `deploy/production/skill-upgrade.json` lists versions that are already installed, so the server builds with `Dockerfile.host-overlay`.

## Data / configuration impact

- **Host database:** none, no migration. **Skill storage:** none.
- **Environment / secrets / permissions:** none.
- **Rollback:** image swap.

## Activation

GitHub → Actions → [Production release](https://github.com/Duy-Phan96/GamerHQ/actions/workflows/production-release.yml) (the run for this `main` commit) → **Review deployments** → **production** → **Approve and deploy**. The last log line is `RELEASE_RESULT {"state": "ACTIVE"}`.

The running image has 313 layers; the server flattens it before the build. Do not use a manual build script for this release.

## Manual acceptance

Staging can only show that nothing broke: the hidden channel exists on Production only.

- [ ] Staging: Join and Share on a public event card; **Review System Messages** opens without an error
- [ ] `RELEASE_RESULT ACTIVE`, healthy
- [ ] `/server dev` → **Self-Test**: version `1.0.0-beta.2-rc53`
- [ ] Production: `/server manage` → **Server & Structure** → **Server Structure** → **Review System Messages** opens without an error
- [ ] Production: Join and Share on "Monday Chill Lounge" work or show a specific reason

## Rollback

GitHub → Actions → **Production release** → **Run workflow** (branch `main`) → `rollback` → same approval. Result: `ROLLBACK_DONE`. The database is not restored.
