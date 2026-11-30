# GamerHQ RC5 release snapshot

## Decision

- Version: `1.0.0-beta.2-rc5`
- Frozen Develop source: `614a015382e375187ba24a847e86172c946e549d` (PR #362)
- Candidate SHA: the exact head of the RC5 release PR (recorded in its body).
- Decision: **BLOCKED pending exact-candidate CI and Staging qualification.**
- Scope frozen: only concrete release-blocking corrections.

## Included scope

RC5 core member journey fixes in #362 / #134: personal game selection, default
game roles, public discovery and occurrence-bound event cards, shared EVENTS
category, Event Manager policy/recovery, temporary voice and private support.
The Develop source passed both CI workflows 46127756645 and 46127756630 at
the identical pre-merge source tree. The versioned candidate requires its own CI.

## External Skills

The candidate does not change requirements-skills.lock from the frozen Develop
source. Reviewed bundled pins:

| Skill | Version / commit |
| --- | --- |
| Recurring Posts | 1.2.3 / 7656616a3259d70bc09ac10446cb0965d9ec6a6c |
| XP & Progression | 0.2.0 / b8226977adad5ea966f77805f6a4c0f56b78be17 |
| Awin Affiliate | 0.9.3 / efdfc37256f69b1f868e6355c0d7906e0f85d078 |

Event Manager is separately installed through the reviewed Host mechanism;
verify actual installed immutable artifact and authority before Staging acceptance.
No new external pin or controller authorization is introduced here.

## Data and configuration

RC5 metadata commit changes VERSION, changelog and this snapshot only. The
integrated runtime changes require a review of the complete candidate against
the actual deployed baseline (including existing database migrations/config).
The reviewed role-only setup, event layout and public-card state require live
validation; do not assume the live baseline or permissions from CI.
Image qualification, backup, migration/rollback rehearsal and protected
authorization are outstanding. Production preflight not run.

## Required gates

- [ ] Exact candidate CI and release readiness
- [ ] Immutable archive, actual Staging baseline, installed Skill parity and authority
- [ ] Verified backup, restore/rollback rehearsal and storage/host qualification
- [ ] Protected Staging promotion; single active bot per application/guild
- [ ] Core Beta Acceptance #134 on exact candidate (including private/public event boundary)
- [ ] Restart and ID preservation; no unexpected duplicates or exposure
- [ ] Production preflight and owner acceptance/approval for exact candidate

No Production, Discord, live database, container or controller changes were
performed while preparing this source-only snapshot.

## Rollback / exclusions

Record the verified live rollback target and backup before activation.
Use existing protected deployment and rollback paths; RC4 remains frozen.
Nonblocking #329 remains open/UNVERIFIED; no automatic new audit or expansion.
