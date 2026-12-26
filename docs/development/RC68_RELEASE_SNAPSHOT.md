# RC68 Release Snapshot

## Decision

- **Release version:** `1.0.0-beta.2-rc68`
- **Release candidate PR:** `release/1.0.0-beta.2-rc68` → `main`
- **Prepared at:** 2026-12-25 from `develop` (`79170f65`, plus #892 and #893), which contains RC67 (`88b0e4b0`).

## Integrated scope

- **DEALS & SHOPPING by topic** (#878, #880, #884, #889, #893): new Amazon channels, `#ai-news`, `#random-coupons`, longer electricity ticket.
- **Coin & Dice** (#882, #888): **Get Link** instead of a post, `/roll dice1`, `/roll dice2`, `/roll coin`.
- **Monster Hunt** (#883): one hit every hour.
- **Achievements** (#885, #887): visible list in the public API, number of hidden ones in `#xp-progression`, private message for a discovery.
- **Readable description in event chats** (#881), step 2 of 2.

## External Skills

Unchanged: Event Manager 0.1.15, Progression 0.8.0. Host-only overlay on the active image.

## Data / configuration impact

- **Host database:** no schema migration.
- **Discord:** **Update Server** → **Apply Template** once after activation: creates three channels, renames and sorts in DEALS & SHOPPING, sets the Amazon bot access. Event chat descriptions and the texts in `#monster-hunt`, `#coin-and-dice` and `#xp-progression` update by themselves. The bot allows itself threads in `#coin-and-dice` with the first link.
- **Environment:** none. `compose.yaml` is unchanged.
- **Rollback:** image swap, see below.

## Activation

GitHub → Actions → **Production - Release 1.0.0-beta.2-rc68** → **Review deployments** → **production** → **Approve and deploy**. Expected at the end of the log: `RELEASE_RESULT {"state": "ACTIVE"}`. Then **Apply Template**.

## Manual acceptance

- [x] Staging: event chat description and **Manage**, Monster Hunt, achievement list on the website, DEALS & SHOPPING names, order, texts and electricity ticket, **Get Link** and `/roll`, number of hidden achievements (the private message is covered by tests only, Staging cannot send it)
- [ ] Staging: Amazon bot access
- [ ] `RELEASE_RESULT ACTIVE`
- [ ] Production: **Apply Template** without errors, DEALS & SHOPPING, **Get Link**, event chat, Self-Test

## Rollback

GitHub → Actions → **Production release** → **Run workflow** (branch `main`) → `rollback` → same approval. Result: `ROLLBACK_DONE`.

The rollback swaps the image and never restores channels. Before it, use **Undo** in the Owner Change Log for the DEALS & SHOPPING names. RC67 accepts the new event chat description; RC66 and older do not.
