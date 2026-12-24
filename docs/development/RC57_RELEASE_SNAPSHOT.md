# RC57 Release Snapshot

## Decision

- **Release version:** `1.0.0-beta.2-rc57`
- **Release candidate PR:** `release/1.0.0-beta.2-rc57` → `main`
- **Prepared at:** 2026-12-24 from `main` RC56 (`4c3a2cf`) plus only the code of #780, #782, #784, #785 and #786 from `develop`.
- **Why:** the owner accepted these changes on Staging on 2026-12-24.

## Integrated scope

- **Welcome post** (#780, #782, #784): when someone joins, the bot can post one short welcome with a link to `#guide`. Off until it is turned on under `/server manage` → **Members** → **Welcome Post**.
- **No level cap** (#785, Progression 0.8.0): levels go on after 100 with the same XP curve; Legend is *Level 100+*. Active after **Apply Template**.
- **Buttons in the pinned posts** of `#discussions` and `#hobbies` (#786). Active after **Apply Template**.
- **Rules gate cleanup** (#782): **Apply Template** removes the dropped roles and `#tutorial` where the bot stored them. The gate was never released, so nothing is expected in Production.

**Not included** (stay on `develop`, no owner Staging acceptance recorded): private temporary voice (#688), game night vote and achievement collection for the website (#773, #776), the Staging game catalog change (#762).

## External Skills

Progression 0.7.0 → 0.8.0 (public release wheel, SHA-256 in `deploy/production/skill-upgrade.json`). Event Manager stays 0.1.15. Skill overlay on the RC56 image.

## Data / configuration impact

- **Host database:** no schema migration. New settings keys only.
- **Progression configuration:** Apply Template sets `levelCurve.unlimited` once where the shipped maximum of 100 is still in place.
- **Discord:** none at the release. Apply Template edits the two pinned forum posts and `#xp-progression`; no new role, channel or permission.
- **Environment:** none.
- **Rollback:** image swap. Progression 0.7.0 applies the stored maximum of 100 again, XP is kept.

## Activation

GitHub → Actions → **Production - Release 1.0.0-beta.2-rc57** waits for the environment `production`. The last log line is `RELEASE_RESULT {"state": "ACTIVE"}`.

Then in the GamerHQ Discord server:

1. `/server manage` → **Update Server** → check the preview → **Apply Template**.
2. `/server manage` → **Members** → **Welcome Post** → **Turn On**.

## Manual acceptance

- [x] Staging: welcome post, rules gate cleanup, `#xp-progression` without a limit, forum buttons (owner, 2026-12-24)
- [x] `RELEASE_RESULT ACTIVE` (2026-12-24 08:51 UTC, recovery `/opt/gamerhq/reviewed-update.mL0oYq`)
- [x] Production: `#xp-progression` says "no limit" (owner, 2026-12-24; the wording goes in the next patch)
- [ ] Production: buttons in the pinned posts of `#discussions` and `#hobbies` answer
- [ ] Production: welcome post is on

## Rollback

GitHub → Actions → **Production release** → **Run workflow** (branch `main`) → `rollback` → same approval. Result: `ROLLBACK_DONE`.
