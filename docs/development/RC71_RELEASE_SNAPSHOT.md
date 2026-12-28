# RC71 Release Snapshot

## Decision

- **Release version:** `1.0.0-beta.2-rc71`
- **Release candidate PR:** `release/1.0.0-beta.2-rc71` → `main`
- **Prepared at:** 2026-12-28 from `develop` (`112b18d7`), which contains RC70 (`168db6f2`).
- **Not included:** translator channel (#886) and the event action fix (#914). Their Staging checks are open.

## Integrated scope

- **New applications ping the owner** (#913): the entry in `#ticket-logs` mentions the server owner once, with the ticket link and without the answers.
- **Website applications without membership** (#913) are built but stay **off** until the owner switches them on with `/applications website`.
- **Move Conversation** (#658, #912): moderators copy up to 25 messages to another public channel or topic by right-click. The originals are deleted only after all copies are checked.
- **Event applications** (#905, #909) are sent directly with **Submit Application**; **Assign Organizer** names the reason when a player cannot be chosen.
- **Streamer schedule** (#910) names the repeat day of a slot.

## External Skills

Unchanged: Event Manager 0.1.16, Progression 0.8.0. Host overlay on the RC70 image.

## Data / configuration impact

- **Host database:** no schema migration.
- **Discord:** no role, channel or permission change. **Apply Template** is not needed. The bot adds the message command **Move Conversation** and `/applications website`.
- **Environment:** none. `compose.yaml` is unchanged.
- **Rollback:** image swap.

## Activation

GitHub → Actions → **Production - Release 1.0.0-beta.2-rc71** → **Review deployments** → **production** → **Approve and deploy**. Expected at the end of the log: `RELEASE_RESULT {"state": "ACTIVE"}`.

## Manual acceptance

- [x] Staging (2026-12-28): owner ping, website application, Move Conversation to a channel and a new topic, event application, **Assign Organizer**, weekday in the schedule
- [ ] Only tested automatically: **Assign Organizer** for a member without the needed role, and a website applicant who is signed in but not on the server
- [x] `RELEASE_RESULT ACTIVE` (2026-12-28 21:22 UTC)
- [x] Production (2026-12-28 21:23 UTC): Self-Test (0 failed), **Move Conversation** is offered to staff
- [ ] Production: owner ping for a new application

## Rollback

GitHub → Actions → **Production release** → **Run workflow** (branch `main`) → `rollback` → same approval. Result: `ROLLBACK_DONE`.
