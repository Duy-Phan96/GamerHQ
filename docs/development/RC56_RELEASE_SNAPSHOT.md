# RC56 Release Snapshot

## Decision

- **Release version:** `1.0.0-beta.2-rc56`
- **Release candidate PR:** `release/1.0.0-beta.2-rc56` → `main`
- **Prepared at:** 2026-12-23 from `main` RC55 (`0a064ff`) plus only the website code from `develop`.
- **Why:** owner decision 2026-12-23: open gamerhq.app to the public, connected to the Production bot.

## Integrated scope

- Public API for the website (`hosts/gamerhq/public_api.py` and `member_*.py`): events, games, opt-in leaderboard and streamer cards; for members who signed in with Discord also progress, profile, events, requests, member cards and *looking for players now*.
- Opt-in buttons **Show Me on the Website** (My Progression) and **Card on Website** (`#streamer-lounge`). They appear only while the API is on.
- More than two game or profile choices saved together go to Discord as one change. This also applies to the game selection in Discord, and is the one part that is active right after the release.
- Server scripts in `deploy/website/`.

**Not included** (stay on `develop`): rules gate and tutorial (frozen by the owner), private temporary voice, the Staging game catalog change.

## External Skills

Unchanged: Event Manager 0.1.15, Progression 0.7.0. Host-only overlay on the RC55 image.

## Data / configuration impact

- **Host database:** no schema migration. Website consent and *looking for players* use existing settings.
- **Discord:** none at the release.
- **Environment:** new optional `GAMERHQ_PUBLIC_API_*` settings, off by default. `bot-api-production.sh` and `sign-in.sh` write them after the release; `compose.yaml` is unchanged and no port is published.
- **Rollback:** image swap. If the API is already on, run `bot-api-production.sh disable` first or leave it: older versions ignore the settings and the website shows its fallback.

## Activation

Before merging: the owner tested the same features on Staging.

GitHub → Actions → **Production - Release 1.0.0-beta.2-rc56** → **Review deployments** → **production** → **Approve and deploy**. The last log line is `RELEASE_RESULT {"state": "ACTIVE"}`. Then follow [Production](../WEBSITE_SERVER.md#production).

## Manual acceptance

- [ ] Staging: events, requests, member cards, looking for players, saving a profile
- [ ] `RELEASE_RESULT ACTIVE`
- [ ] Production: choosing three or more games in Discord sets all roles
- [ ] After `bot-api-production.sh enable`: `BOT_API_ENABLED`

## Rollback

GitHub → Actions → **Production release** → **Run workflow** (branch `main`) → `rollback` → same approval. Result: `ROLLBACK_DONE`.
