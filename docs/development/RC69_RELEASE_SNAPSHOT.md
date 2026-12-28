# RC69 Release Snapshot

## Decision

- **Release version:** `1.0.0-beta.2-rc69`
- **Release candidate PR:** `release/1.0.0-beta.2-rc69` → `main`
- **Prepared at:** 2026-12-28 from `develop` (`9959feb1`), which contains RC68 (`5aec6d1e`).

## Integrated scope

- **Texts in DEALS & SHOPPING** (#900): one channel with a long history no longer stops the others. The bot takes over its own pinned message; texts the owner changed stay.
- **Archived PatchBot games** (#897): **Review Compact Catalog** offers them again.
- **Achievement list** (#896, #898): Say Thanks achievements in their own group, without XP.
- **Boost goals** (#894): 7 and 14 boosts with their reason in `#server-boosters`.
- **Announcement** for RC67 to RC69 (`data/bot_posts/2026-12-deals-calendar-rc69.md`).

## External Skills

Unchanged: Event Manager 0.1.15, Progression 0.8.0. Host-only overlay on the active image.

## Data / configuration impact

- **Host database:** no schema migration.
- **Discord:** after activation **Update Server** → **Apply Template** once. Then **Community Features** → **Games** → **Review Compact Catalog** → check the preview (about 15 games, 250 roles at most) → **Confirm changes**.
- **Environment:** none. `compose.yaml` is unchanged.
- **Rollback:** image swap, see below.

## Activation

GitHub → Actions → **Production - Release 1.0.0-beta.2-rc69** → **Review deployments** → **production** → **Approve and deploy**. Expected at the end of the log: `RELEASE_RESULT {"state": "ACTIVE"}`.

## Manual acceptance

- [x] Staging: achievement list, Review Compact Catalog, texts in DEALS & SHOPPING
- [x] `RELEASE_RESULT ACTIVE` (2026-12-28 14:35 UTC)
- [x] Production (2026-12-28 14:59 UTC): texts in DEALS & SHOPPING, archived games, `#server-boosters`, `#xp-progression`, Self-Test
- [ ] Announcement: preview in `#server-log`, the owner presses **Send**

## Rollback

GitHub → Actions → **Production release** → **Run workflow** (branch `main`) → `rollback` → same approval. Result: `ROLLBACK_DONE`.

The rollback swaps the image and never restores channels. Games that came back stay visible.
