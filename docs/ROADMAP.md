# GamerHQ roadmap and live status

_Last updated: 2026-12-17 · Production `1.0.0-beta.2-rc36` (release) · develop `1.0.0-beta.2-dev`_

**Read this first.** This is the short, current view of the project: what is live,
what is being built and what comes next. Detailed history, evidence and the launch
register live in the [product roadmap](development/GAMERHQ_PRODUCT_ROADMAP.md);
individual work lives in GitHub issues and PRs. When this file and GitHub disagree,
GitHub (code, PRs, tags) wins: fix this file.

**Keep it current** (rule in [AGENTS.md](../AGENTS.md#documentation-and-release-communication)):
update this file in the same PR that starts, finishes, merges, releases or drops a
feature, and on every Production release. Change only the affected rows; move
released items to *Live*.

## Live in Production

| Release | Date | What members got | Notes |
| --- | --- | --- | --- |
| RC36 `1.0.0-beta.2-rc36` | 2026-12-17 | Member cards without footer, other bots grouped as 🛠️ Server Bots, one Moderator role, `#gaming-chat` reminder post, `#suggestions` in START HERE, distinct channel emojis; staff: Edit before Send for post previews (technical part staff-only), Progression board in private `#leaderboard` | Host-only release on RC35; [snapshot](development/RC36_RELEASE_SNAPSHOT.md); [announcement](../data/release_announcements/1.0.0-beta.2-rc36.md) (includes RC35 text) |
| RC35 `1.0.0-beta.2-rc35` | 2026-12-17 | XP for voice/chat/events, ranks Bronze … Legend for everyone, `#xp-progression`, My Progression (rank, XP by source, recent XP, achievements), Say Thanks, automatic member cards, hobby roles, forums `discussions`/`hobbies`, `#gaming-chat` with daily find-teammates post, grouped member list, clearer rules/welcome/guide texts | Progression 0.5.0, Event Manager 0.1.13 via reviewed Skill upgrade; [snapshot](development/RC35_RELEASE_SNAPSHOT.md); [announcement](../data/release_announcements/1.0.0-beta.2-rc35.md) |
| RC34 `1.0.0-beta.2-rc34` | 2026-12-16 | Event deletion without 10003 error, Unicode game initials, clear invitation DM feedback, Server Health dashboard, Awin connect fix | Host-only release on RC33; [snapshot](development/RC34_RELEASE_SNAPSHOT.md); [announcement](../data/release_announcements/1.0.0-beta.2-rc34.md) |
| RC33 `1.0.0-beta.2-rc33` | 2026-12-13 | Event Voice join and lifecycle, private profile, game range navigation, Manage Voice guidance | Event Manager 0.1.12 |

Also live: games and role selector, per-game channels, LFG/events with Event Manager
Skill, temporary voice, onboarding, support tickets, marketplace, Applications,
Official Events, Rules board, XP & Progression Skill 0.3.0 (enabled; XP for voice
with others, events/LFG, first game, boosting).

## In progress

| Package | Feature | Issue / PR | State | Next step |
| --- | --- | --- | --- | --- |
| Events V2 + Streamer Hub (**high priority**, owner 2026-12-17) | Event team creates events; members and streamers use **Suggest an Event** (weekly recommended, no level gate); **Create Event** from the request chat; streamer slots handed over with **Assign Organizer**; public `#stream-schedule`. Streamer slots are a core GamerHQ promise for streamer outreach | [event requests](EVENT_REQUESTS.md), [Streamer Hub](STREAMER_HUB.md), #638 | In development | Staging test by 2026-12-20, rollback check (A2), then release; map Event Manager role in Production |
| Progression | **Dailies**: 4 daily tasks (react, 10 messages, post in `#hobbies`, 30 min voice), 10 XP each + 10 bonus, buttons My Progression / My Dailies under the `#xp-progression` guide | this PR | In review | Staging test, then next release |
| Tooling | Feature self-test stage 2: active journeys for test accounts | — | Planned | After RC35 |
| XP | **More achievements** (owner wish 2026-12-17): 7 new standard goals, hidden fun achievements (Night Owl, Early Bird, Leet Timing 13:37, Blaze It 4:20, Marathon, Hello? Anyone?), holidays (New Year, Christmas, Halloween, Easter), **GamerHQ Legend** for collecting everything. Hidden unlocks are celebrated in `#xp-progression` without the requirement | Progression 0.6.1 (xp-progression #39, #40) + Host #650 | In development | Skill release 0.6.0, Staging test, live before New Year's Eve |
| UX | **Admin UX simplification** steps 2–4 ([plan](#admin-ux-simplification), [menus](ADMIN_MENUS.md)) | — | Step 1 live in RC35 | Status per area, "Update Server", wording |

Everything that was listed here until 2026-12-16 (ranks, forums, hobbies, Say Thanks,
Profile V2, XP history, self-test stage 1, admin menus step 1, texts, bot posts and
guides) shipped together in RC35.

## Next

| Package | Feature | Issue | Depends on |
| --- | --- | --- | --- |
| RC39 | Event Membership V2: one roster, direct join/add/leave | #551, concept #608 | RC37 (both change Event Manager) |
| Later | Recurring events, compact event builder | #152/#153, #172, #208 | #551 |
| Later | Events V2 E2+: Skill-level creation authority/series quotas, calendar beyond the weekly schedule | #638 | Only if real demand appears |
| Open | Version-independent Production activation for Skill changes (RC35 added a reviewed from→to path) | #528 | — |

## Admin UX simplification

Owner feedback 2026-12-16: `/server manage` (15 buttons, several with the same or
overlapping meaning) and `/server dev` (10 buttons, some opening the same screen)
are hard to follow. Goal: every admin and owner finds the right action in at most
two clicks, with one clear name per action. Current state: [ADMIN_MENUS.md](ADMIN_MENUS.md).

Plan (owner OK 2026-12-16 "ja mach"; built step by step, existing preview/confirm
services stay unchanged):

1. **Done in step 1:** `/server manage` start screen with 5 areas, **Server &
   Structure**, **Members**, **Community Features**, **Logs**, **Help** (the old
   *Features* text became a "what do I click for …" Help screen).
   `/server dev` keeps only technical tools: Self-Test, Health, Configuration
   Preview, Reconcile, Repair, Duplicate Scan, Legacy Game Migration, Production
   Doctor (*Raw Diagnostics* and *Resource Mappings* were duplicates).
2. **Next:** one status line per area (✅ / ⚠️ from the Server Check); one clear
   *Update Server* entry for the owner (template preview → apply) with partial
   previews (*Preview Missing Channels* …) only under *Advanced*. Builds on #622
   (template follow-up, merged).
3. **Consistent wording**: *Review* = read-only, *Preview* = planned changes,
   *Apply/Confirm* = changes Discord; *Back* on every sub-screen; owner-only
   buttons marked.
4. **Remove dead paths**: the unreachable *Repair / Setup* panel
   (`ServerSetupView`) and remaining duplicate buttons; same owner vs admin
   screen for *Server Structure* where possible.

`tests/test_admin_menus_doc.py` keeps [ADMIN_MENUS.md](ADMIN_MENUS.md) in sync with the code.

## Later / separate tracks

AI server builder (#387), VPS migration (#446, #449), web API for gamerhq-web (#166),
Awin (#151, #157), license decision (#136), TikTok growth, website and app. Not
scheduled in the packages above.

## How to use this file (for people and AI agents)

1. Find the package/row for your task. If none exists, add one under *In progress*.
2. Work on a branch from `develop`, PR to `develop`, update the row in the same PR.
3. On a Production release: move the rows to *Live*, update the header line, the
   README status table, add `data/release_announcements/<VERSION>.md` and a guide in
   `data/guides/` for every new feature ([guide](development/RELEASE_ANNOUNCEMENTS.md)).
