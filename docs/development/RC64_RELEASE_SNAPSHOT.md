# RC64 Release Snapshot

## Decision

- **Release version:** `1.0.0-beta.2-rc64`
- **Release candidate PR:** `release/1.0.0-beta.2-rc64` → `main`
- **Prepared at:** 2026-12-24 from the second bundle for `develop` (#853) with RC63 (`fd54f7a5`) merged back.

## Integrated scope

- **Event game selection** (#845): every library game over several pages, **Search Game**, **Other Games**, **Party & Chill**.
- **Streamer guide, welcome and voice** (#846): own `#streamer-guide`, one welcome per new streamer, 🔊 Streamer Lounge and ➕ Create Streamer Voice. **Get Featured** stays hidden until GamerHQ's own channel links are entered.
- **Faster event changes** (#852, #858): Join, Leave and invitation answers right after saving; Discord follows. A second change waits for the running update instead of being refused.
- **Event lock after a restart** (#852): released at the first check instead of after 10 minutes.
- **News API** (#849): archived channels show their replacement.
- **Community numbers** (#850): `GET /public/v1/pulse`, read-only. Automated tests only; the website does not call it yet.

## External Skills

Unchanged: Event Manager 0.1.15, Progression 0.8.0. Host-only overlay on the active image.

## Data / configuration impact

- **Host database:** no schema migration.
- **Discord:** **Apply Template** creates `#streamer-guide`, the two streamer voice channels and the post *New Streamers*, and updates the streamer texts. No new role, colour or XP.
- **Environment:** none. `compose.yaml` is unchanged.
- **Rollback:** image swap. The new channels then stay without working buttons; delete them if the rollback is permanent.

## Activation

GitHub → Actions → **Production - Release 1.0.0-beta.2-rc64** → **Review deployments** → **production** → **Approve and deploy**. Expected at the end of the log: `RELEASE_RESULT {"state": "ACTIVE"}`.

Then on the GamerHQ Discord server: `/server manage` → **Update Server** → **Apply Template**.

## Manual acceptance

- [x] Staging: pages, search, Path of Exile 2, Party & Chill and Other Games saved and shown on the event card
- [ ] Staging: Apply Template without errors, streamer channels hidden from members, welcome, streamer voice
- [ ] Staging: Join and Leave answer at once, also seconds after each other; Event Manager healthy after a restart
- [ ] `RELEASE_RESULT ACTIVE`
- [ ] Production after Apply Template: streamer channels and texts

## Rollback

GitHub → Actions → **Production release** → **Run workflow** (branch `main`) → `rollback` → same approval. Result: `ROLLBACK_DONE`.
