# RC65 Release Snapshot

## Decision

- **Release version:** `1.0.0-beta.2-rc65`
- **Release candidate PR:** `release/1.0.0-beta.2-rc65` → `main`
- **Prepared at:** 2026-12-24 from `develop` (`230a6e24`), which contains RC64 (`6fe5bc15`). Staging checks ran on `230a6e24` on 2026-12-25.

## Integrated scope

- **Game Night Vote** (#857, #866): own post and button in `#discussions`; `#guide` links the forum. The website routes `GET`/`PUT /public/v1/me/vote` are removed.
- **Follow us** (#856): buttons for Twitch, TikTok, YouTube and Reddit in `#vote-for-gamerhq`; **Get Featured** opens in `#streamer-guide`.
- **What each chat is for** (#859): `#guide`, `#faq`, the Get Started tour and the daily post in `#gaming-chat`.
- **Monsters get away** (#862): every monster stays 2 to 3 hours with a countdown.
- **Minigame achievements** (#863): 15 for Counting and Monster Hunt, 12 hidden; `GET /public/v1/achievements` with shares only.
- **Streamer guide text** (#864): event voice, event chat and community.
- **Player numbers per game** (#855): more totals in `GET /public/v1/games`, only for games with at least 8 players.
- **Fix** (#860): the Apply Template preview lists the streamer voice channels.

## External Skills

Unchanged: Event Manager 0.1.15, Progression 0.8.0. Host-only overlay on the active image.

## Data / configuration impact

- **Host database:** no schema migration.
- **Discord:** **Apply Template** creates the post *Game Night Vote*, adds 15 achievements to the Progression configuration and updates the guide, streamer and support texts. No new role, colour or channel.
- **Environment:** none. `compose.yaml` is unchanged.
- **Rollback:** image swap. The vote post then stays without working buttons and the added achievements stay in the configuration, but count nothing.

## Activation

GitHub → Actions → **Production - Release 1.0.0-beta.2-rc65** → **Review deployments** → **production** → **Approve and deploy**. Expected at the end of the log: `RELEASE_RESULT {"state": "ACTIVE"}`.

Then on the GamerHQ Discord server: `/server manage` → **Update Server** → **Apply Template**.

## Manual acceptance

- [x] Staging: Follow us buttons, guide line, Get Featured request, Apply Template without errors (develop `d82bfe67`)
- [x] Staging: Game Night Vote post, vote, search, change and remove; links in `#guide` and `#faq` (winner post: automated tests only)
- [x] Staging: texts in `#guide`, `#faq` and the tour (daily `#gaming-chat` post: automated tests only)
- [x] Staging: monster countdown, a monster that gets away, the next one
- [x] Staging: Apply Template adds the achievements, `#xp-progression`, a right number counts 1 / 100 (unlocking: automated tests only)
- [x] Staging: streamer guide text
- [ ] `RELEASE_RESULT ACTIVE`
- [ ] Production after Apply Template: vote post, support buttons, texts

## Rollback

GitHub → Actions → **Production release** → **Run workflow** (branch `main`) → `rollback` → same approval. Result: `ROLLBACK_DONE`.
