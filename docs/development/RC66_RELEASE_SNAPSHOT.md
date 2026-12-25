# RC66 Release Snapshot

## Decision

- **Release version:** `1.0.0-beta.2-rc66`
- **Release candidate PR:** `release/1.0.0-beta.2-rc66` → `main`
- **Prepared at:** 2026-12-25 from `develop` (`6780cecf`), which contains RC65 (`5e3867e1`).

## Integrated scope

- **My GamerHQ loads faster** (#868): website reads remember a confirmed sign-in for 60 seconds; changes still ask Discord each time.
- **Top 100 for the website** (#870): `GET /public/v1/me/leaderboard`, signed-in members only; who hid themselves is not listed.
- **Event hosts and players** (#871): `hosts` and `playerNames` in `GET /public/v1/me/events`, signed-in members only.
- **Donations text** (#873): what donations are used for; donations stay closed.
- **Announcement for 2026-12-25**: `data/bot_posts/2026-12-game-night-vote-rc65.md`, preview in `#server-log` for the owner.

## External Skills

Unchanged: Event Manager 0.1.15, Progression 0.8.0. Host-only overlay on the active image.

## Data / configuration impact

- **Host database:** no schema migration.
- **Discord:** the bot updates `#donations` at its start and offers the announcement preview. No **Apply Template** needed.
- **Environment:** none. `compose.yaml` is unchanged.
- **Rollback:** image swap.

## Activation

GitHub → Actions → **Production - Release 1.0.0-beta.2-rc66** → **Review deployments** → **production** → **Approve and deploy**. Expected at the end of the log: `RELEASE_RESULT {"state": "ACTIVE"}`.

## Manual acceptance

- [x] Staging: `#donations` text (`6780cecf`)
- [x] Staging website: My GamerHQ, public leaderboard, member card and achievements (`a907378b`). Automated tests only: `/me/leaderboard`, `hosts` and `playerNames`, not shown on the website yet
- [ ] `RELEASE_RESULT ACTIVE`
- [ ] Production: `#donations`, announcement preview, Self-Test

## Rollback

GitHub → Actions → **Production release** → **Run workflow** (branch `main`) → `rollback` → same approval. Result: `ROLLBACK_DONE`.
