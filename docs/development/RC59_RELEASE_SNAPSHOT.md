# RC59 Release Snapshot

## Decision

- **Release version:** `1.0.0-beta.2-rc59`
- **Release candidate PR:** `release/1.0.0-beta.2-rc59` → `main`
- **Prepared at:** 2026-12-24 from `main` RC58 (`fc3e4f8`) with the code of `develop` `ad1d966`, without #688.
- **Why:** owner decision 2026-12-24: several releases today, one announcement in the evening.

## Integrated scope

- **No daily XP limits** (#791): voice, chat, events and Say Thanks no longer stop at a daily maximum; event XP 40 / 50 / 75; "(no limit)" removed from `#xp-progression`.
- **Say Thanks on member cards and profiles** (#792, #800): once a day per member.
- **Languages and game on events** (#793): flags on the event card, calendar, streamer schedule and announcement.
- **🎲 MINIGAMES with `#counting`** (#796): counting to 1,000 together. Needs **Message Content Intent** in the Discord Developer Portal.
- **Top 100 Legends** (#795): list below `#xp-progression` and in My Progression.
- **RAM limit for the bot** (#794): 512 MB, set by the update script.
- No effect in Production: Staging game catalog at startup (#762), faster CI (#797), documentation.

**Not included** (stays on `develop`): private temporary voice (#688). Moderators without Administrator cannot see a private room yet.

## External Skills

Unchanged: Event Manager 0.1.15, Progression 0.8.0. Host-only overlay on the active image. Works on RC57 and RC58.

## Data / configuration impact

- **Host database:** no schema migration. New settings keys only.
- **Discord:** none at the release, except **Say Thanks** buttons that appear on existing member cards step by step. **Apply Template** creates one category with one channel and renews texts; no role change.
- **Progression configuration:** Apply Template removes the daily limits and corrects the event XP once, only over untouched values.
- **Environment:** none. `compose.yaml` is unchanged.
- **Rollback:** image swap. Removed daily limits stay removed in the stored configuration (limit 1,000,000); `#counting` stays without a bot. The RAM limit is gone until the next release.

## Activation

GitHub → Actions → **Production - Release 1.0.0-beta.2-rc59** → **Review deployments** → **production** → **Approve and deploy**. Expected in the log: `REVIEWED_MEMORY_LIMIT_SET 512m` and at the end `RELEASE_RESULT {"state": "ACTIVE"}`.

Then on the GamerHQ Discord server: `/server manage` → **Update Server** → check the preview → **Apply Template**.

## Manual acceptance

- [x] Staging: XP values and text, flags and game on events, member list and profile after Apply Template (2026-12-24)
- [x] Staging: Say Thanks answers "+5 XP for you" after #800
- [x] Staging `ad1d966`: Apply Template (0 failed), MINIGAMES below EVENTS, Counting rules, Top 100 buttons (list empty, nobody is Legend there)
- [ ] Staging: the bot counts along (checked in the evening of 2026-12-24)
- [x] `RELEASE_RESULT ACTIVE` (2026-12-24 12:20 UTC)
- [x] Production after Apply Template (0 failed): 🎲 MINIGAMES below EVENTS, other categories in the same order
- [ ] Production: `#counting` accepts `1`
- [x] Production: `#xp-progression` without "max XP/day"
- [ ] Production: **Say Thanks** on a member card answers

## Rollback

GitHub → Actions → **Production release** → **Run workflow** (branch `main`) → `rollback` → same approval. Result: `ROLLBACK_DONE`.
