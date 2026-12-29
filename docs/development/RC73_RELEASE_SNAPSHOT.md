# RC73 Release Snapshot

## Decision

- **Release version:** `1.0.0-beta.2-rc73`
- **Release candidate PR:** `release/1.0.0-beta.2-rc73` → `main`
- **Prepared at:** 2026-12-29 from `develop` (`3e36942c`), which contains RC72 (`6f99e746`).

## Integrated scope

- **Monster Hunt adventures, potions and nets** (#925), 2 XP per hit, the bot joins `#counting` after 8 to 18 numbers, new daily.
- **Gaming-specific deal channels** (#930): three renamed, `#controller-deals` and `#monitor-deals` new.
- **Message** on member cards (#934) opens the Discord profile.
- **Game name on event cards** links to the official website (#927, #929).
- **Website:** profile and game library answer faster, same content (#928).
- **Announcement for RC70 to RC73** as a reviewed bot post.

Included, but off after the release:

- **Say Hi** and **Follow** (#934, #935, #937): `/server manage` → **Members** → **Member Cards** → **Turn On**, only after the website has published the privacy sentence and the owner confirmed it.
- **Translator** (#936): `/say` is visible and answers privately that the translator is off.

## External Skills

New: Translator 0.1.0 (public release wheel, SHA-256 in `deploy/production/skill-upgrade.json`), not enabled. Event Manager stays 0.1.17, Progression 0.8.0. Skill overlay on the RC72 image. First release that adds a Skill through the reviewed file.

## Data / configuration impact

- **Host database:** no schema migration.
- **Discord:** needs **Update Server** → **Apply Template** once: 3 channels renamed, 2 created, sorted. No role change.
- **Environment:** none. `compose.yaml` is unchanged.
- **Rollback:** image swap. Renamed channels stay; use **Undo** in the Owner Change Log first if the old names are wanted. Settings of the translator stay stored.

## Activation

GitHub → Actions → **Production - Release 1.0.0-beta.2-rc73** → **Review deployments** → **production** → **Approve and deploy**. Expected at the end of the log: `RELEASE_RESULT {"state": "ACTIVE"}`.

## Manual acceptance

- [x] Staging (2026-12-29): adventure, call back and return, bot in `#counting`, daily, deal channels with **Apply Template**, game links, **Message** (desktop and Android), switch for Say Hi and Follow, translator Skill as a bundled package, Self-Test (0 failed)
- [ ] Only tested automatically: using a potion or net, following with a second account, delivery of Say Hi and Follow messages (Staging blocks bot DMs)
- [x] `RELEASE_RESULT ACTIVE` (2026-12-29 12:06 UTC)
- [x] Production (2026-12-29 12:13 UTC): Self-Test (0 failed), **Apply Template** (0 failed), deal channels, **Message** on a member card, translator is disabled, Say Hi and Follow are off
- Found: the pinned rules in `#counting` kept their old text. Fixed with RC74 (#942)

## Rollback

GitHub → Actions → **Production release** → **Run workflow** (branch `main`) → `rollback` → same approval. Result: `ROLLBACK_DONE`.
