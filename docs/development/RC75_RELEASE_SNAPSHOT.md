# RC75 Release Snapshot

## Decision

- **Release version:** `1.0.0-beta.2-rc75`
- **Release candidate PR:** `release/1.0.0-beta.2-rc75` → `main`
- **Prepared at:** 2026-12-30 from `develop` (`29f64221`), which contains RC74 (`95a982e4`).

## Integrated scope

- **Streamer Card** with `#streamer-setup` and `#streamer-clips` (#949, #953, #956).
- **Event voice** visible for everyone at public events, entry only for players and staff (#959, #961).
- **Delete Member Data** and backups for 14 days (#952).
- **`Anzeige · Ad`** at the top of posts with partner links (#947).
- **Hidden achievements** only on the server (#950, Progression 0.8.1).
- **First Game** also for games picked earlier (#954).
- **Monster Hunt:** way home as long as the hunter was gone, at most 30 minutes (#944).
- **Website and app:** past events (#957), monster and deals, `/deals create` with category and last day (#951).
- **Staging updater** (#958, #960): server tool, no effect on Production.

Included, but off after the release:

- **Private messages by topic** (#948): turn topics on only after the website has published its page and the privacy text.

## External Skills

Progression 0.8.0 → 0.8.1 (public release wheel, SHA-256 in `deploy/production/skill-upgrade.json`). Unchanged: Event Manager 0.1.17, Translator 0.1.0 (disabled). Skill overlay on the RC74 image.

## Data / configuration impact

- **Host database:** no schema migration.
- **Backups:** the daily job deletes snapshots older than 14 days for good, including those made before updates. The release removes database copies of earlier update rehearsals. Recovery images and the fresh backup of this release stay.
- **Discord:** needs **Update Server** → **Apply Template** once: creates `#streamer-setup` and `#streamer-clips`, the Streamer role may write in `#streamer-clips`, updates the pinned deal texts. Optional new bot right: **Set Voice Channel Status**.
- **Private Achievements:** right after the update, once per server: `/server dev` → **Private Achievements**. Until then no hidden achievement can be found and **Self-Test** warns.
- **Environment:** new optional `GAMERHQ_WEBSITE_URL`, not needed. `compose.yaml` is unchanged.
- **Rollback:** image swap. Created channels stay. Deleted backups and deleted member data do not come back.

## Activation

GitHub → Actions → **Production - Release 1.0.0-beta.2-rc75** → **Review deployments** → **production** → **Approve and deploy**. Expected at the end of the log: `RELEASE_RESULT {"state": "ACTIVE"}`.

## Manual acceptance

- [x] Staging (2026-12-29): Streamer Card with **Apply Template** (accepted by the owner), event voice, Delete Member Data, ad labels, Private Achievements with Self-Test, First Game, way home, past events, `/deals create`, switches and preview of private messages
- [ ] Only tested automatically: a real player joining the event voice and an attempt with a second account, a hidden find with the new rules, the app interfaces against a live bot, delivery of private messages (Staging blocks bot DMs)
- [x] `RELEASE_RESULT ACTIVE` (2026-12-31, 08:32 UTC, run 52925028723; the first run on 2026-12-30 was cancelled because of a GitHub outage)
- [x] Production (2026-12-31): **Private Achievements** stored, Self-Test 20 passed and 0 failed, **Apply Template** without failures, `#streamer-setup` and `#streamer-clips`, ad labels in the Amazon channels, `#ai-news` and `#random-coupons`, private messages are off
- [ ] Production: first published Streamer Card in `#streamer-cards`; the pin in `#gaming-deals` still shows its older text without the ad label

## Rollback

GitHub → Actions → **Production release** → **Run workflow** (branch `main`) → `rollback` → same approval. Result: `ROLLBACK_DONE`.
