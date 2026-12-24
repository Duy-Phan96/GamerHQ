# RC61 Release Snapshot

## Decision

- **Release version:** `1.0.0-beta.2-rc61`
- **Release candidate PR:** `release/1.0.0-beta.2-rc61` → `main`
- **Prepared at:** 2026-12-24 from `main` RC60 (`0a0955b`) with the code of `develop` up to #818, without #688.

## Integrated scope

- **Same XP for every event** (#815): taking part 50 XP, hosting 50 XP on top. The earlier draft with extra XP for time in the event voice (#806) is reverted and never went live.
- **Hidden achievements stay private** (#821): no post in `#xp-progression`; members see theirs in My Achievements.
- **Collab search cards for streamers** (#807, #814) in `#streamer-lounge`.
- **Default channels for new members** (#812, #818, #825): a hidden default channel or a deleted role in the onboarding answers no longer blocks the update.
- **Web API** (#801, #819): languages of events and streamer cards; own Dailies and XP history for signed-in members.

**Not included** (stays on `develop`): private temporary voice (#688, #804). Its Staging check with a moderator account is open.

## External Skills

Unchanged: Event Manager 0.1.15, Progression 0.8.0. Host-only overlay on the active image.

## Data / configuration impact

- **Host database:** no schema migration.
- **Discord:** **Apply Template** sets the event value once, renews `#xp-progression` and the pinned post in `#streamer-lounge`, adds `#counting` to the default channels, and removes a deleted role from the onboarding answers. No role, colour or permission change.
- **Environment:** none. `compose.yaml` is unchanged.
- **Rollback:** image swap.

## Activation

GitHub → Actions → **Production - Release 1.0.0-beta.2-rc61** → **Review deployments** → **production** → **Approve and deploy**. Expected at the end of the log: `RELEASE_RESULT {"state": "ACTIVE"}`.

Then on the GamerHQ Discord server: `/server manage` → **Update Server** → **Apply Template**.

## Manual acceptance

- [x] Staging: collab search cards (`ce85e34`, one account; a second account only in automated tests)
- [x] Staging: same XP for every event (`0f7a0ae`)
- [x] Staging (`7567fb7`, `6e97e64`): Apply Template without an onboarding error; streamer guide line in the result; new text in `#xp-progression`
- [ ] `RELEASE_RESULT ACTIVE`
- [ ] Production after Apply Template: `#counting` is a default channel, 50 XP in `#xp-progression`

## Rollback

GitHub → Actions → **Production release** → **Run workflow** (branch `main`) → `rollback` → same approval. Result: `ROLLBACK_DONE`.
