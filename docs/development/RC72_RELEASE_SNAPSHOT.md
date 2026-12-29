# RC72 Release Snapshot

## Decision

- **Release version:** `1.0.0-beta.2-rc72`
- **Release candidate PR:** `release/1.0.0-beta.2-rc72` → `main`
- **Prepared at:** 2026-12-28 from `develop` (`a61acaef`), which contains RC71 (`d2bb8609`).

## Integrated scope

- **Last Date** for recurring events (#152, #914): the event ends after that day. Without a date it repeats as before.
- **Join** and **Apply** wait up to 5 seconds while another event is updated, instead of answering "Event Manager is not ready" (#914).
- **Game chats in bulk** (#919): **Initialize Missing Chats** shows its progress and finishes; **Split Games by Letter** keeps the letter categories together.
- **Self-Test** with a real event runs on Staging only (#917). On Production it stays read-only.

Included, but off after the release:

- **Own invite link per streamer** (#920): `/streamer-invites` → **Turn On**. The privacy page names it since 2026-12-28.
- **Weekly team report** (#920): stays off until the first scheduled report on Staging was checked (2027-01-04).
- **Translator channel** (#886, #916): needs its own Skill and service, which are not installed on Production. A separate owner decision.

## External Skills

Event Manager 0.1.16 → 0.1.17 (public release wheel, SHA-256 in `deploy/production/skill-upgrade.json`). Progression stays 0.8.0. Skill overlay on the RC71 image.

## Data / configuration impact

- **Host database:** no schema migration.
- **Discord:** no role, channel or permission change. **Apply Template** is not needed.
- **Environment:** optional `GAMERHQ_TRANSLATOR_URL`, not needed. `compose.yaml` is unchanged.
- **Rollback:** image swap. Event Manager 0.1.16 does not know **Last Date**: remove every date that was set before rolling back.

## Activation

GitHub → Actions → **Production - Release 1.0.0-beta.2-rc72** → **Review deployments** → **production** → **Approve and deploy**. Expected at the end of the log: `RELEASE_RESULT {"state": "ACTIVE"}`.

## Manual acceptance

- [x] Staging (2026-12-28): **Last Date**, waiting event cards, game chats in bulk, invite link, weekly report settings and preview, translator channel, Self-Test (0 failed)
- [ ] Not testable on Staging: a real join through two streamer links
- [x] `RELEASE_RESULT ACTIVE` (2026-12-28 23:01 UTC)
- [x] Production (2026-12-29 08:31 UTC): Self-Test with Event Manager 0.1.17 (0 failed), invite link turned on, **My Invite Link** is in `#streamer-guide`
- [ ] Production: **Last Date** is offered

## Rollback

Remove every **Last Date** first. Then GitHub → Actions → **Production release** → **Run workflow** (branch `main`) → `rollback` → same approval. Result: `ROLLBACK_DONE`.
