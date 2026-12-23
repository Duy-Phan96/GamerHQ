# RC54 Release Snapshot

## Decision

- **Release version:** `1.0.0-beta.2-rc54`
- **Release candidate PR:** `release/1.0.0-beta.2-rc54` → `main`
- **Prepared at:** 2026-12-23 from `main` RC53 (`b941d5b`) plus only the code of #757 (`70e0214`) and #758 (`a5e3edf`) on `develop`.

## Integrated scope

- Previous active release: `1.0.0-beta.2-rc53` (release button, new server)
- Fix (#757): an Event Manager claim (`effect.v1:<event>`) left by a stopped bot process blocked that event's synchronization forever (`ManagementConflictError`) and kept Skill health at *requires attention*. Production: `effect.v1:series-1` (old event, deleted) since the server move. `services/event_claim_recovery` clears only claims older than the current process start and at least 10 minutes old. The next Skill tick (≤ 5 min) then finishes the deleted event as designed, which also retires its old event chat from 2026-12-08 (channel `1579827486391410718`) if it still exists.
- Fix (#758): `/server manage` claims its private reply first (no more expired interactions `10062`); private `#bot-log` accepts the linked GamerHQ Staff role, so change notices are delivered again. Notices held back so far may appear in the bot log with **Apply to Setup** / **Revert Change**; that is expected and not urgent.
- Owner decision 2026-12-23 (#757): no private `#my-events` channel per event owner; the **My Events** button stays. Existing bot-created `my-events` channels are removed by the 30-second loop.
- Not included, stays on `develop`: private temporary voice, the frozen rules gate and tutorial, platform overview, roadmap docs.
- No bot post: bug fix only.

## External Skills

Unchanged: Event Manager 0.1.15, Progression 0.7.0. `deploy/production/skill-upgrade.json` lists versions that are already installed, so the server builds with `Dockerfile.host-overlay`.

## Data / configuration impact

- **Host database:** no schema migration. At runtime the Host deletes only stale `effect.v1:*` claim rows of Event Manager (see above).
- **Discord:** `#my-events` removed; for the deleted event `series-1` the normal retirement of its old chat channel.
- **Environment / secrets / permissions:** none.
- **Rollback:** image swap. A cleared stale claim is not restored (it belonged to no running process).

## Activation

GitHub → Actions → [Production release](https://github.com/Duy-Phan96/GamerHQ/actions/workflows/production-release.yml) (the run for this `main` commit) → **Review deployments** → **production** → **Approve and deploy**. The last log line is `RELEASE_RESULT {"state": "ACTIVE"}`.

## Manual acceptance

- [ ] Staging: Skill health of Event Manager shows PASS; no `#my-events` channel; `/server manage` opens privately
- [ ] `RELEASE_RESULT ACTIVE`, healthy
- [ ] Production, after ~10 minutes: `/server manage` → **Skills** → **Event Manager**: Health PASS
- [ ] Production: `#my-events` is gone; **My Events** button still works; Join/Share on "Monday Chill Lounge" work
- [ ] Production log: no more `private bot-log unavailable` (otherwise it names `reason=`)

## Rollback

GitHub → Actions → **Production release** → **Run workflow** (branch `main`) → `rollback` → same approval. Result: `ROLLBACK_DONE`. The database is not restored.
