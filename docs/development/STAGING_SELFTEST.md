# Feature self-test (Staging acceptance automation)

Goal (owner request 2026-12-16): as little manual Staging testing as possible.
Most of the Staging test plan runs automatically after every deploy; the owner
only reviews one report.

## What Discord allows

- Bots cannot press buttons or run slash commands of another bot, and user
  tokens ("self-bots") are forbidden by the Discord terms. A second "tester bot"
  therefore cannot click through the UI. Never ask for or store user tokens.
- What can be automated: the bot checks its own state and runs the same services
  that its buttons call, for configured **test accounts** (Discord user IDs, not
  secrets). UI callbacks stay covered by the offline tests with Discord fakes.

## Stage 1 — read-only self-test (this change)

`services/feature_selftest.py`, owner-only under `/server dev` → **Self-Test**,
and automatically once per version + commit at startup (so after every
Staging auto-deploy). The report goes to the private Staff `server-log`; the last
result is also written to
 `selftest/last-<guild_id>.json` beside the runtime SQLite file,
including every non-PASS Server Check finding (name, state, text) for follow-up work.

| Area | Check |
| --- | --- |
| Runtime | Version and commit |
| Server | Existing Server Check (`health_service.scan`), critical vs. review items |
| Skills | `progression` and `event-manager` installed, enabled, running, health PASS; released wheel versions match `requirements-skills.lock` |
| Progression | Rank ladder present; every rank role exists and is a permissionless, manageable cosmetic role; public board linked, bot can manage it, board message exists; Say Thanks supported/enabled |
| Structure | `#xp-progression` stored, read-only for members, holds the board and the pinned XP explainer; 8 rank roles Bronze…Legend stored, permissionless, below the bot and linked to an enabled reward; `#membercards` read-only |
| Profile | Membercard storage readable |
| Guides | Every `data/guides/` guide is posted in the linked `#guide` |
| Test accounts | Each configured ID is a human member; Progression status readable (`progression.member-status.v1`, scoped to that member); the member holds exactly the rank role for their level |

Nothing is created, edited, assigned or deleted. A crashing area is reported as
FAIL and the other areas still run. Configure test accounts once in
`/server dev` → **Self-Test** → **Test Accounts** (up to 5 IDs, stored per guild
in `settings` as `selftest_members:<guild_id>`).

## Stage 2 — active journeys (next)

The bot runs the service paths behind the buttons for the test accounts and
cleans up afterwards: e.g. award test XP and verify rank change, publish and
withdraw a membercard, Say Thanks between two test accounts. Each journey must
be Staging-only, idempotent and leave no public trace.
