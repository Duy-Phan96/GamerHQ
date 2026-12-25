# RC67 Release Snapshot

## Decision

- **Release version:** `1.0.0-beta.2-rc67`
- **Release candidate PR:** `release/1.0.0-beta.2-rc67` → `main`
- **Prepared at:** 2026-12-25 from `develop` (`355ad38a`), which contains RC66 (`39fb5ede`).

## Integrated scope

- **Clearer event calendar** (#872): one block per event in `#event-calendar`, **Details** opens the event card. Checked on Staging, accepted by the owner 2026-12-25.
- **Event chats accept a readable description** (#876), step 1 of 2: nothing changes in Discord yet, the next release writes the text. Checked on Staging 2026-12-25.

## External Skills

Unchanged: Event Manager 0.1.15, Progression 0.8.0. Host-only overlay on the active image.

## Data / configuration impact

- **Host database:** no schema migration.
- **Discord:** the bot rebuilds its existing message in `#event-calendar`. No **Apply Template** needed.
- **Environment:** none. `compose.yaml` is unchanged.
- **Rollback:** image swap.

## Activation

GitHub → Actions → **Production - Release 1.0.0-beta.2-rc67** → **Review deployments** → **production** → **Approve and deploy**. Expected at the end of the log: `RELEASE_RESULT {"state": "ACTIVE"}`.

## Manual acceptance

- [x] Staging: `#event-calendar`, **Details**, private event chat with **Manage**, Self-Test
- [ ] `RELEASE_RESULT ACTIVE`
- [ ] Production: `#event-calendar`, private event chat, Self-Test

## Rollback

GitHub → Actions → **Production release** → **Run workflow** (branch `main`) → `rollback` → same approval. Result: `ROLLBACK_DONE`.

RC66 does not recognise the new calendar layout and posts a second message in `#event-calendar`. After a rollback, delete the message with the **Details** buttons by hand; otherwise the next release stops at two calendar messages.
