# RC63 Release Snapshot

## Decision

- **Release version:** `1.0.0-beta.2-rc63`
- **Release candidate PR:** `release/1.0.0-beta.2-rc63` → `main`
- **Prepared at:** 2026-12-24 from `develop` (`bbc8fc42`) with RC62 (`bdb53c8`) merged back.

## Integrated scope

- **Coin & Dice** (#836, #840, #844): third minigame in the new read-only channel `#coin-and-dice`; results are private, **Share Result** posts them with date and time.
- **Own streamer card for the website** (#831): Web API, checked on Staging by the website project.
- **News API** (#843): old channel placeholders become channel names. Automated tests only.

## External Skills

Unchanged: Event Manager 0.1.15, Progression 0.8.0. Host-only overlay on the active image.

## Data / configuration impact

- **Host database:** no schema migration.
- **Discord:** **Apply Template** creates `#coin-and-dice` in 🎲 MINIGAMES and makes it a default channel. No role, colour or order change, no XP.
- **Environment:** none. `compose.yaml` is unchanged.
- **Rollback:** image swap. `#coin-and-dice` then stays without working buttons; delete the channel if the rollback is permanent.

## Activation

GitHub → Actions → **Production - Release 1.0.0-beta.2-rc63** → **Review deployments** → **production** → **Approve and deploy**. Expected at the end of the log: `RELEASE_RESULT {"state": "ACTIVE"}`.

Then on the GamerHQ Discord server: `/server manage` → **Update Server** → **Apply Template**.

## Manual acceptance

- [x] Staging: Apply Template without errors, all three buttons, pictures, channel symbol 🎲
- [ ] Staging after #844: read-only channel, private result, **Share Result** once with date and time
- [x] Staging: own streamer card (save, wrong link refused, card in Discord, show and hide), checked by the website project
- [ ] `RELEASE_RESULT ACTIVE`
- [ ] Production after Apply Template: `#coin-and-dice` with rules and buttons

## Rollback

GitHub → Actions → **Production release** → **Run workflow** (branch `main`) → `rollback` → same approval. Result: `ROLLBACK_DONE`.
