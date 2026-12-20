# GamerHQ roadmap and live status

_Last updated: 2026-12-17 (evening) · Production `1.0.0-beta.2-rc36` (release) · develop `1.0.0-beta.2-dev`_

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

## Product focus (owner 2026-12-17)

- **Events are run by the team.** Owner, admins and event managers create events.
  Members no longer create public events themselves; they are nudged to **suggest**
  an event (ideally a recurring one). No "unlock event creation by level".
- **Streamer Hub is one of GamerHQ's main marketing points.** Every partner streamer
  gets a recurring slot to play and talk with the community. Streamers do not create
  events directly: they fill in a template, admins review it, an event manager
  creates the event and the streamer then owns it. Event voice works as today: no
  voice channel while nobody is there, a temporary voice on the first join.
- **Target:** Events V2 + Streamer Hub finished and tested on Staging before
  2026-12-21; the owner starts contacting smaller streamers that week.

## In progress

| Package | Feature | Issue / PR | State | Next step |
| --- | --- | --- | --- | --- |
| XP | **Recent XP for everyone** (Progression 0.7.0): complete XP history, ten per page, Older/Newer; GamerHQ Legend also needs Server Booster (0.6.1) | #655 | In review | Staging test, then next release |
| Fix patch | **My Progression cleanup**: members only see Refresh, My Achievements and Close (no grey Leaderboard / Join Leaderboard, Recent XP hidden until it works reliably); staff view stays separate. `/profile member` shows the member card of another member | #652 (merged) | In develop | Quick Staging check, fast fix release |
| **Events V2** (high priority) | Create Event only for owner/admin/event manager; members get **Suggest an Event** (title, description, date/time, one-time or recurring) as a private request; prefilled Create Event for the event manager | #651 (merged, replaces #638), [event requests](EVENT_REQUESTS.md) | In develop | Staging test by 2026-12-20, rollback check, release before 2026-12-21; map Event Manager role in Production |
| **Streamer Hub** (high priority, marketing) | Own **STREAMERS** category: `#streamer-guide` (streamers only; **Request a Streamer Slot** → handed to an event manager, **Set up Streamer Card**), public `#streamer-calendar` and `#streamer-events`, `#streamer-cards`, `#streamer-lounge` forum (setup, tools, support each other); **Apply as Streamer** outside the category, accepted applicants get the Streamer role. Streamers never create events directly: template → admin review → event manager creates → streamer owns the slot | #651 (merged), #656, [STREAMER_HUB.md](STREAMER_HUB.md) | In review | Merge #656, Staging test, ship in the big patch on 2026-12-20 |
| **Events V2 polish** | Voice channel per event (e.g. Chill Lounge), reminder DM with Join Voice / Open Event link, local time + countdown on cards, **Announce Event** → editable preview → new `#event-announcements` | this PR | In review | Ship in the big patch on 2026-12-20 |
| Dailies | 4 daily tasks (react to a post, 10 messages, post in `#hobbies`, 30 min voice), 10 XP each + 10 XP bonus = max 50 XP/day, reset at midnight Berlin; **My Progression** and **My Dailies** buttons under the XP message | #649 (merged) | In develop | Staging test, then next release |
| Achievements | Hidden fun achievements (Night Owl / Early Bird 100×, Leet Timing 13:37 and Blaze It 4:20/16:20 on 10 days, Marathon 24 h, Hello? Anyone? 24 h alone), holidays (New Year's Eve/New Year, Christmas, Halloween, Easter; repeat yearly), **GamerHQ Legend** for all achievements incl. hidden | #650 (merged), Progression v0.6.0 released | In develop | Staging test; must be in Production **before 2026-12-31** (New Year's Eve) |
| UX | **New channels reach members**: new public channels (incl. forums) become onboarding default channels automatically; release posts link new channels; `#guide` explains **Show All Channels** | this PR | In review | Staging check with a normal member account, then next release |
| Tooling | Feature self-test stage 2: active journeys for test accounts | — | Planned | After Events V2 |
| UX | **Admin UX simplification** steps 2–4 ([plan](#admin-ux-simplification), [menus](ADMIN_MENUS.md)) | — | Step 1 live in RC35 | Status per area, "Update Server", wording |

### Big patch on Sunday 2026-12-20 (owner 2026-12-17)

The owner bundles Events V2, Streamer area, Dailies, Achievements, Recent XP and the
My Progression fix into **one release on 2026-12-20**. Until then only the most
important fixes ship. This release **needs a Skill update** (Progression 0.5.0 →
0.7.0, reviewed from→to path), it is **not** a host-only release.

Open Staging checks before that release:

- Events V2: a member without event role (e.g. second test account) sees only
  **Suggest an Event**; an account with the Event Manager role can still create
  events (expected). Owner saw Create Event on Mavik because Mavik has the event role.
- Streamer area (#656): category and channels created, guide only visible to
  streamers, Request a Streamer Slot reaches an event manager, Apply as Streamer.
- Dailies, new achievements (incl. hidden ones and GamerHQ Legend), Recent XP pages,
  My Progression only Refresh / My Achievements / Close, `/profile member`.
- Production: map the Event Manager role.

Merged into develop, waiting for the next release: posted announcements without
footer, release-tag workflow accepts `-rcNN` versions (#648).

Also in this patch (owner 2026-12-18): `#support-gamerhq` is retired. The bot no
longer creates it (legacy code only with `SUPPORT_BOARD_ENABLED=true`); the #guide
Marketplace section now explains news, deals, free games and the affiliate commission.
An existing channel is not deleted by the bot: the owner deletes it once in Discord.

Everything that was listed here until 2026-12-16 (ranks, forums, hobbies, Say Thanks,
Profile V2, XP history, self-test stage 1, admin menus step 1, texts, bot posts and
guides) shipped in RC35/RC36.

## Next

| Order | Feature | Issue / PR | State | Notes |
| --- | --- | --- | --- | --- |
| 1 (start 2026-12-18) | **Games library expansion**: every game PatchBot sends updates for, game channels split into two categories (**GAMES A–L**, **GAMES M–Z**). No duplicates: parts of one series count as one game (e.g. Age of Empires 2 and 4 = *Age of Empires*) | — | Planned | Builds on [GAME_CATALOG_EXPANSION.md](GAME_CATALOG_EXPANSION.md) |
| 2 | **XP tuning**: balance sources and daily caps with Dailies and Achievements, review level curve (Legend 100) | — | Planned | Proposals from dev, owner decides |
| 3 | **Private temp voice**: a temporary voice channel only invited members can see and join | — | Planned (next update) | Extends temporary voice |
| 4 | **Onboarding like a game**: channels unlock step by step (introduce yourself → main chat → marketplace → gaming chat) plus a tutorial channel only new members see | — | Planned | After Events V2; texts/guides change too |
| 5 | Event Membership V2: one roster, direct join/add/leave | #551, concept #608, #617 | Draft | Changes Event Manager like #651: after Events V2 |
| Later | Recurring events, compact event builder | #152/#153, #172, #208 | Planned | Partly covered by #651 (recurring suggestions) |
| Later | Events V2 E2+: Skill-level creation authority/series quotas, calendar beyond the weekly schedule | #638 | Idea | Only if real demand appears |
| Later | **Event calendar**: one calendar of all upcoming events (owner wish 2026-12-20), like `#streamer-calendar` for all events | — | Planned | Bigger patch after Events V2 |
| Open | Version-independent Production activation for Skill changes | #528 | Open | RC35 added a reviewed from→to path |

## Ideas (not scheduled)

- **Quests**: multi-step or weekly tasks on top of Dailies (needs a quest system).
- Leaderboard and Recent XP for members again, once Recent XP works reliably
  (removed from My Progression by #652).
- More achievements after #650, based on what members actually do.
- **Partner purchase achievements** (owner 2026-12-17): achievements for purchases
  through partner links (Instant Gaming, Amazon), only when a purchase can be
  matched to one member without doubt (e.g. a SubID per member). Check feasibility,
  partner terms and data protection first.
- Marketing dailies run in the separate marketing project, not in this repo.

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
