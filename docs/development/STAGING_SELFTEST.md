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

## Stage 1 — read-only self-test

`services/feature_selftest.py`, owner-only under `/server dev` → **Self-Test**,
and automatically once per version + commit at startup (so after every
Staging auto-deploy). The report goes to the private Staff `server-log`; the last
result is also written to
 `selftest/last-<guild_id>.json` beside the runtime SQLite file,
including every non-PASS Server Check finding (name, state, text) for follow-up work.

| Area | Check |
| --- | --- |
| Runtime | Version and commit. *Button response*: the three longest pauses of the bot since the start with CPU time and code position; from 2 seconds on it is a warning, because Discord gives a button 3 seconds. A long pause with little CPU time means the server was busy, usually because the next Staging image was being built. *Button answers*: time from the click until Discord has the first answer. *Bot load*: share of time the bot stood still, its CPU share and the places that cost most, short pauses included |
| Server | Existing Server Check (`health_service.scan`), critical vs. review items |
| Skills | `progression` and `event-manager` installed, enabled, running, health PASS (otherwise the waiting event areas are named); released wheel versions match `requirements-skills.lock` |
| Progression | Rank ladder present; every rank role exists and is a permissionless, manageable cosmetic role; public board linked, bot can manage it, board message exists; Say Thanks supported/enabled |
| Features | XP guide, Counting, Monster Hunt, Coin & Dice, event calendar and stream schedule: linked channel exists, the bot can view, send and read history there, the fixed message still exists; Counting also needs the Message Content Intent. A feature that is not set up, or whose channel an admin removed, is skipped |
| Profile | Membercard storage readable |
| Website | The answers for the website can be built: events with duration and repetition, streamer cards with their next event, past events. Only numbers are reported |
| Guides | Every `data/guides/` guide is posted in the linked `#guide` |
| Test accounts | Each configured ID is a human member; Progression status readable (`progression.member-status.v1`, scoped to that member); the member holds exactly the rank role for their level |

Nothing is created, edited, assigned or deleted. A crashing area is reported as
FAIL and the other areas still run. Configure test accounts once in
`/server dev` → **Self-Test** → **Test Accounts** (up to 5 IDs, stored per guild
in `settings` as `selftest_members:<guild_id>`).

The automatic run starts after the Skills are restored. Before that every Skill
counts as not running, which used to produce a false "2 failed" at each start. If a Skill is still
unhealthy, the run is repeated once after 30 seconds, because event areas
synchronize right after a start.

## Stage 2 — active journeys (Staging only)

`services/selftest_journeys.py` runs the operations behind the buttons for the
first test account and cleans up afterwards. It runs in the same Self-Test, after
the checks above, and only if the Skills are healthy.

Safety: journeys need the protected Staging tenant binding (`bot.guild_routes`),
which refuses the Production bot and server. Production stays read-only.

| Journey | What runs |
| --- | --- |
| Event | Creates a private recurring event with a last date (no chat, voice or reminder, so nothing appears in Discord), checks host and sessions, changes the player limit, deletes it. Leftovers of an interrupted run are removed first |
| Delete Member Data | Stores XP, an event membership and rows in the bot's own tables for an invented departed member (ID `100000000000000007`), deletes them with the [real function](../MEMBER_DATA_DELETION.md) and checks that nothing is left in any table |
| Looking for Players | Starts a search for the test account in one of its games, checks the post in that game's channel (one card, sent without the ping), ends the search and checks that the post is gone. The channel shows it for a few seconds and then rests for 15 minutes; without a free channel the journey is skipped |

Not automated on purpose: awarding XP and Say Thanks cannot be taken back in
Progression, and publishing a membercard would show up for members. They stay
covered by the offline tests.
