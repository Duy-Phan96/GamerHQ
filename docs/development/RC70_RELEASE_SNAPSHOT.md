# RC70 Release Snapshot

## Decision

- **Release version:** `1.0.0-beta.2-rc70`
- **Release candidate PR:** `release/1.0.0-beta.2-rc70` → `main`
- **Prepared at:** 2026-12-28 from `develop` (`13e9434e`), which contains RC69 (`c6dcf828`).

## Integrated scope

- **Add Player without an invitation** (#551, #899): the host or an event manager adds a player directly. The player is in every upcoming session, sees the event chat and gets a private message that also says how to leave.
- **Status per area in `/server manage`** (#899, #904): each area shows its state and its first open points with the next step.
- **Apply as Streamer** (#907) opens its form again: one question was too long for Discord. `#streamer-schedule` shows whole entries only, streamer slots start with the right defaults, and streamer links work without `https`.
- **Self-Test** (#899, #904) also covers the feature channels and waits for the Skills after a start.

## External Skills

Event Manager 0.1.15 → 0.1.16 (public release wheel, SHA-256 in `deploy/production/skill-upgrade.json`). Progression stays 0.8.0. Skill overlay on the RC69 image.

## Data / configuration impact

- **Host database:** no schema migration.
- **Discord:** no role, channel or permission change. **Apply Template** is not needed.
- **Environment:** none. `compose.yaml` is unchanged.
- **Rollback:** image swap. Event Manager 0.1.15 runs again and Add Player sends invitations again.

## Activation

GitHub → Actions → **Production - Release 1.0.0-beta.2-rc70** → **Review deployments** → **production** → **Approve and deploy**. Expected at the end of the log: `RELEASE_RESULT {"state": "ACTIVE"}`.

## Manual acceptance

- [x] Staging (2026-12-28): add, remove and add a player again, all planned sessions, event chat access, status pages, Self-Test
- [x] Staging (2026-12-28): **Apply as Streamer** opens its form (#907)
- [ ] Not testable on Staging: private message to the added player
- [x] `RELEASE_RESULT ACTIVE` (2026-12-28 16:59 UTC)
- [x] Production (2026-12-28 17:08 UTC): Self-Test with Event Manager 0.1.16 (0 failed), status pages, **Apply as Streamer** opens
- [ ] Production: private message after **Add Player**

## Rollback

GitHub → Actions → **Production release** → **Run workflow** (branch `main`) → `rollback` → same approval. Result: `ROLLBACK_DONE`.
