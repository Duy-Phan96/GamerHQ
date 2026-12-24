# RC55 Release Snapshot

## Decision

- **Release version:** `1.0.0-beta.2-rc55`
- **Release candidate PR:** `release/1.0.0-beta.2-rc55` → `main`
- **Prepared at:** 2026-12-23 from `main` RC54 (`80d507c`) plus only the code of #767 (`c6c35ad` on `develop`).

## Integrated scope

- Previous active release: `1.0.0-beta.2-rc54` (release button, 2026-12-23 16:14 Berlin). RC54 cleared the stale claim `effect.v1:series-1` (log: *Cleared interrupted Event Manager claim*), and `#my-events` is gone.
- Fix (#767): Event Manager health still said *requires attention*. The deleted, imported event `event:series-1` refreshes its retained area every 5 minutes, but its channel `1579827486391410718` no longer exists in Discord, so every refresh failed with *The previously bound event channel is missing; Host review required*. `/lfg cleanup` lists no imported events (owner screenshot: *No retained native event chats require cleanup*). For an area with chat off (deleted events always pass chat off), the Host now checks the authoritative channel list; if neither the bound channel nor one with its marker exists, it marks the area retired. Nothing is created or deleted in Discord.
- No bot post: bug fix only.

## External Skills

Unchanged: Event Manager 0.1.15, Progression 0.7.0. Host-only overlay on the RC54 image.

## Data / configuration impact

- **Host database:** no schema migration. At runtime, one `skill_managed_resources` row (`event:series-1`) changes to retired.
- **Discord:** none.
- **Environment / secrets / permissions:** none.
- **Rollback:** image swap. The retired row stays retired, which is correct because its channel no longer exists.

## Activation

GitHub → Actions → **Production - Release 1.0.0-beta.2-rc55** → **Review deployments** → **production** → **Approve and deploy**. The last log line is `RELEASE_RESULT {"state": "ACTIVE"}`.

## Manual acceptance

- [ ] Staging: Event Manager health still *ready* (no change expected there)
- [ ] `RELEASE_RESULT ACTIVE`
- [ ] Production, after ~5 minutes: `/server manage` → **Skills** → **Event Manager**: Health *Domain storage, scheduling and Host managed-resource policy ready.*
- [ ] Production log: `Closed event area whose channel no longer exists … key=event:series-1` once

## Rollback

GitHub → Actions → **Production release** → **Run workflow** (branch `main`) → `rollback` → same approval. Result: `ROLLBACK_DONE`.
