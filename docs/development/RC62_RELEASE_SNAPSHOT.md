# RC62 Release Snapshot

## Decision

- **Release version:** `1.0.0-beta.2-rc62`
- **Release candidate PR:** `release/1.0.0-beta.2-rc62` → `main`
- **Prepared at:** 2026-12-24 from `develop` with RC61 (`b393f67`) merged back.

## Integrated scope

- **Monster Hunt** (#824, #833): second minigame in the new channel `#monster-hunt`.
- **Private temporary voice** (#688, #804, #827, #834): **Make Private** / **Make Public** in the voice controls.
- **Members who left the server leave their events** (#828).
- **Web API** (#822): Top 100 Legends and news. Covered by automated tests only; website and app do not call it yet.
- **Website Caddy template** (#830): keeps the `Authorization` header for the app sign-in. Not part of the bot image.

## External Skills

Unchanged: Event Manager 0.1.15, Progression 0.8.0. Host-only overlay on the active image.

## Data / configuration impact

- **Host database:** no schema migration.
- **Discord:** **Apply Template** creates `#monster-hunt`, makes it a default channel, adds the XP source *Minigames* and renews the texts in `#xp-progression`, `#faq`, `#guide` and `#manage-voice`. No role, colour or order change. **Make Private** changes the permissions of a member's own temporary room only.
- **Environment:** none. `compose.yaml` is unchanged.
- **Rollback:** image swap. Rooms that are private at that moment stay private until they are empty and deleted.

## Activation

GitHub → Actions → **Production - Release 1.0.0-beta.2-rc62** → **Review deployments** → **production** → **Approve and deploy**. Expected at the end of the log: `RELEASE_RESULT {"state": "ACTIVE"}`.

Then on the GamerHQ Discord server: `/server manage` → **Update Server** → **Apply Template**.

## Manual acceptance

- [x] Staging (`6e97e64`): Apply Template without errors, `#monster-hunt` created and a default channel
- [x] Staging: Monster Hunt card, **Hit**, `/hit`, texts (a beaten monster only locally with Progression 0.8.0)
- [x] Staging: member leaves the server, event card goes from 2/5 to 1/5 within a minute
- [x] Staging: private room, invite answer, Private/Public display, moderators see private rooms
- [x] Staging 16:49 UTC: Apply Template renews the text in `#manage-voice` (0 failed)
- [ ] Staging: Event Manager healthy again after a player left (fix 837, found by the self-test)
- [ ] `RELEASE_RESULT ACTIVE`
- [ ] Production after Apply Template: `#monster-hunt` with a card, new text in `#manage-voice`

## Rollback

GitHub → Actions → **Production release** → **Run workflow** (branch `main`) → `rollback` → same approval. Result: `ROLLBACK_DONE`.
