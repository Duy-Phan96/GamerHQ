# RC76 Release Snapshot

## Decision

- **Release version:** `1.0.0-beta.2-rc76`
- **Release candidate PR:** `release/1.0.0-beta.2-rc76` → `main`
- **Prepared at:** 2027-01-01 from `develop` (`df367eac`), which contains RC75 (`411d171c`), without #990.

## Integrated scope

- **Ranks with perks**, **Create Event** form, start buttons, **Join as a Streamer** texts (#982).
- **Monster Hunt:** trips of 1 to 12 hours, throwing knives, **Bag**, 8 more monsters (#968), **History** (#977).
- **Hobbies** and `#pets`, `#food`, `#memes-and-clips` (#978).
- **Translate** under `#guide` and `#rules`, German (#980, #986).
- **Dailies:** 2 messages (#974). **Leaderboards frozen** (#966).
- **No own role per streamer** (#970, #973), Say Hi and Follow frozen on normal member cards (#975, #983), follows end when a member leaves (#965).
- **Website and app:** event length, repetition and streamer events (#964), month in review and event link (#988), players looking for a group (#976), 18+ mark for deals (#985).
- **Safe default for pings** (#979).

Included, but off after the release:

- **Friend links** (#989, #991), **Follow Streamers** (#970), phone messages for the app (#979), translator (#969, #972).

Left out: **Welcome post as a card** (#990). The owner asked for an own design and text on 2027-01-01. **Join as a Streamer gives the role at once** (#987) is not merged.

## External Skills

Unchanged: Progression 0.8.1, Event Manager 0.1.17, Translator 0.1.0 (disabled). Host overlay on the RC75 image.

## Data / configuration impact

- **Host database:** no schema migration. Stored Monster Hunt potions become throwing knives.
- **Discord:** needs **Update Server** → **Apply Template** once: creates `#pets`, `#food`, `#memes-and-clips`, three hobby roles and their tags in `#hobbies`, deletes the follower roles `🔴 Streamer • Name` (the preview names each one), updates the streamer texts.
- **Bot right:** mentioning all roles only after this release, for the ping of #976.
- **Environment:** new optional `GAMERHQ_FCM_SERVICE_ACCOUNT`, not set. `compose.yaml` is unchanged.
- **Rollback:** image swap. Created channels and roles stay, deleted follower roles do not come back.

## Activation

GitHub → Actions → **Production - Release 1.0.0-beta.2-rc76** → **Review deployments** → **production** → **Approve and deploy**. Expected at the end of the log: `RELEASE_RESULT {"state": "ACTIVE"}`.

## Manual acceptance

- [x] Staging (2026-12-30 to 2027-01-01): rank perks, event form, start buttons and texts, Monster Hunt, hobbies with **Apply Template**, Translate, Dailies, frozen leaderboards, follower roles, Follow switch, friend links switch, month in review in Self-Test, player search card, 18+ option of `/deals create`
- [ ] Only tested automatically: handing an event to another member as host, a real join through a friend link, private messages to followers, the ping of the player search, the new website routes over the network
- [ ] `RELEASE_RESULT ACTIVE`
- [ ] Production: **Apply Template**, Self-Test (also the line *Month in review*), new channels, **Translate** under `#guide` and `#rules`, switches stay off

## Rollback

GitHub → Actions → **Production release** → **Run workflow** (branch `main`) → `rollback` → same approval. Result: `ROLLBACK_DONE`.
