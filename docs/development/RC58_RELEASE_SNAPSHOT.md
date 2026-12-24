# RC58 Release Snapshot

## Decision

- **Release version:** `1.0.0-beta.2-rc58`
- **Release candidate PR:** `release/1.0.0-beta.2-rc58` → `main`
- **Prepared at:** 2026-12-24 from `main` RC57 (`52eece3`) plus only the website code of #776 and #781 from `develop`.
- **Why:** the next version of gamerhq.app (start page after sign-in, game pages, achievement gallery, game night vote) needs these answers from the bot.

## Integrated scope

- **Game night vote** (#776): `GET`/`PUT /public/v1/me/vote`. One vote per member and week, counts only. After the week the bot posts the result once in the private `#staff-suggestions`; the event team decides and creates the event.
- **Achievement collection** (#776): `GET /public/v1/me/achievements`, the same list as **My Achievements**; locked hidden achievements are only counted.
- **Game links** (#776): the profile answer names a game's channel if the member can open it.
- One message in a server script and the guide for the website (#781). They are already used on the server and are not part of the running bot.

**Not included** (stay on `develop`): private temporary voice (#688), the Staging game catalog change (#762), no daily XP limits (#791), Say Thanks on member cards (#792), languages and game on events (#793), faster CI (#797).

## External Skills

Unchanged: Event Manager 0.1.15, Progression 0.8.0. Host-only overlay on the RC57 image.

## Data / configuration impact

- **Host database:** no schema migration. The vote uses one existing settings row per server.
- **Discord:** none at the release. At most one message per week in `#staff-suggestions`, and only when members voted.
- **Environment:** none. `compose.yaml` is unchanged.
- **Rollback:** image swap. The website then shows "not available" on the vote page and the shorter achievement list.

## Activation

GitHub → Actions → **Production - Release 1.0.0-beta.2-rc58** → **Review deployments** → **production** → **Approve and deploy**. The last log line is `RELEASE_RESULT {"state": "ACTIVE"}`. No **Apply Template** needed. Then release the website to Production ([steps](../WEBSITE_SERVER.md)).

## Manual acceptance

- [x] Staging: vote counted, changed and kept after a reload; achievement collection shown (2026-12-24)
- [ ] `RELEASE_RESULT ACTIVE`
- [ ] Production, after the website release: vote and achievement gallery on gamerhq.app
- [ ] First weekly result appears once in `#staff-suggestions` (not tested on Staging, automated tests only)

## Rollback

GitHub → Actions → **Production release** → **Run workflow** (branch `main`) → `rollback` → same approval. Result: `ROLLBACK_DONE`.
