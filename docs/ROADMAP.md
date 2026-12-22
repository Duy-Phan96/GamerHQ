# GamerHQ roadmap and live status

_Last updated: 2026-12-22 · Production `1.0.0-beta.2-rc50` (release) · develop `1.0.0-beta.2-dev`_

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
| RC50 `1.0.0-beta.2-rc50` | 2026-12-21 | Team and Rank headings in the profile, Other Games under Games | Host-only on RC49; [snapshot](development/RC50_RELEASE_SNAPSHOT.md) |
| RC49 `1.0.0-beta.2-rc49` | 2026-12-21 | Longer profile dividers (one row each) | Host-only on RC48; [snapshot](development/RC49_RELEASE_SNAPSHOT.md) |
| RC48 `1.0.0-beta.2-rc48` | 2026-12-21 | Apply Template clickable for profile role colours/order | Host-only on RC47; [snapshot](development/RC48_RELEASE_SNAPSHOT.md) |
| RC47 `1.0.0-beta.2-rc47` | 2026-12-21 | Profile role groups fixed (no group colours, dividers sorted), Cleanup Roles for old LFG and archived-game roles | Host-only on RC46; [snapshot](development/RC47_RELEASE_SNAPSHOT.md) |
| RC46 `1.0.0-beta.2-rc46` | 2026-12-21 | Rules with small headings (no gap); owner: **Update Server** shortcut, Back buttons, consistent button words | Host-only on RC45; [snapshot](development/RC46_RELEASE_SNAPSHOT.md) |
| RC45 `1.0.0-beta.2-rc45` | 2026-12-21 | `#📅・event-calendar` and public events in Discord's event list; roles grouped under divider roles in the profile; Rules **Reset to Default** brings the new rules | Host-only on RC44; [snapshot](development/RC45_RELEASE_SNAPSHOT.md) |
| RC44 `1.0.0-beta.2-rc44` | 2026-12-21 | `#guide` links to SUPPORT/Marketplace channels; `#server-promotion` created; thank-you post for every boost; friendlier default rules | Host-only on RC43; [snapshot](development/RC44_RELEASE_SNAPSHOT.md) |
| RC43 `1.0.0-beta.2-rc43` | 2026-12-21 | `#guide` is one message; 💜 SUPPORT GAMERHQ (boosters, votes, donations later); boosters get 2,500 XP + VIP; all achievements in `#xp-progression`; Warhammer 40,000 grouped; recruitment confirm shows progress | Host-only on RC42; without #688; [snapshot](development/RC43_RELEASE_SNAPSHOT.md) |
| RC42 `1.0.0-beta.2-rc42` | 2026-12-21 | Same as RC41; `#faq` gets its FAQ text (the RC41 image lacked it) | Host-only fix on RC41; [snapshot](development/RC42_RELEASE_SNAPSHOT.md) |
| RC41 `1.0.0-beta.2-rc41` | 2026-12-21 | Own read-only `#faq` in START HERE, cleaner `#guide`, `#looking-for-group` retired (ask in `#gaming-chat`), Event Managers look after all events; staff: hidden game chats move to a staff-only 📁 Game Archive, Cleanup Roles preview fixed | Host-only on RC40; [snapshot](development/RC41_RELEASE_SNAPSHOT.md) |
| RC40 `1.0.0-beta.2-rc40` | 2026-12-20 | 144 PatchBot games in 🎮 Games A–D / E–L / M–R / S–Z, event co-hosts, sent announcements editable with real @mentions, event cards without ID footer, `#streamer-lounge` welcome post; staff: Cleanup Roles for hidden games and duplicate moderator roles. Includes RC39 (`#guide` cleanup, FAQ) | Host-only release on RC38 (RC39 never activated); [snapshot](development/RC40_RELEASE_SNAPSHOT.md); [announcement](../data/release_announcements/1.0.0-beta.2-rc40.md) |
| RC39 `1.0.0-beta.2-rc39` | 2026-12-20 | Tidy `#guide`: real channel links instead of `{placeholders}`, short main guide, ❓ FAQ; LFG/Create Event texts explain that Event Managers run events | Prepared, never activated; shipped in RC40; [snapshot](development/RC39_RELEASE_SNAPSHOT.md) |
| RC38 `1.0.0-beta.2-rc38` | 2026-12-20 | Events run by the team (Suggest an Event), event cards in local time with description and informative Details, Join Voice for players, reminder DMs with on/off, voice channel per event, `#event-announcements`, event copy in the game channel; Streamer area (calendar, events, cards, lounge, Apply as Streamer); Dailies; more achievements | Host-only release on RC37; [snapshot](development/RC38_RELEASE_SNAPSHOT.md); [announcement](../data/release_announcements/1.0.0-beta.2-rc38.md) |
| RC37 `1.0.0-beta.2-rc37` | 2026-12-18 | My Progression without grey buttons, complete Recent XP, `/profile member` shows the member card | Progression 0.7.0; [snapshot](development/RC37_RELEASE_SNAPSHOT.md) |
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
| Tooling | **Production release by approval** (owner 2026-12-22): one click in GitHub instead of VPS commands ([guide](PRODUCTION_RELEASE_BUTTON.md)) | this PR | Built, tested on a disposable server | Owner setup once, first use with the release after RC51 |
| Tooling | Feature self-test stage 2: active journeys for test accounts | — | Planned | After Events V2 |
| UX | **Admin UX simplification** step 2 (owner choice 2026-12-21): **Update Server** for the owner, Back on every sub-screen, consistent button words ([plan](#admin-ux-simplification), [menus](ADMIN_MENUS.md)) | this PR | In develop | Short Staging look; then status per area and dead paths |

### In develop (next release)

- **Join once for recurring events** (owner 2026-12-22): Join on a public recurring event = all sessions (Event Manager 0.1.14). Staging check, then a Skill-upgrade release.
- **XP tuning + rank steps** (owner 2026-12-22): events worth more, lower voice/chat/thanks caps, a realistic curve to Legend, anti-spam for Dailies and solo events; steps Bronze IV … Diamond I as real roles for the profile, while the member list shows only the rank. Everything is written by **Update Server → Apply Template**; the steps wait until **Cleanup Roles** freed 20 role slots. [progression.md](skills/progression.md#xp-balance-on-gamerhq-2026-12-22). **Staging check open.**

- **Role groups in the Discord profile** (owner 2026-12-21): Apply Template creates divider roles (Team, Rank, Profile, Platform, Games, Hobbies, Notifications; Team/Rank added 2026-12-21, Staging check open), sorts the roles under them (no group colours: they recoloured member names, removed again 2026-12-21); members automatically get the dividers of the groups they have roles in. [SERVER_STRUCTURE.md](SERVER_STRUCTURE.md#role-groups-in-the-member-profile-owner-2026-12-21). Next: Staging check of a profile.

- **New members + private voice** (owner choice 2026-12-21, next bigger patch): rules gate with **Accept Rules**, `#tutorial` only new members see (step-by-step first steps, **Finish Tutorial**), private temporary voice (**Make Private** / **Make Public**). [NEWCOMER_GATE.md](NEWCOMER_GATE.md). **Frozen 2026-12-21 (owner):** the tutorial is redesigned (show what members can do, not a channel list); the rules gate has no menu entry and stays off. Private voice ships normally.

- **💜 SUPPORT GAMERHQ + booster rewards** (owner 2026-12-21): new category with read-only `#server-boosters` (live count, "help us hit 14 boosts" for a custom invite link), `#server-promotion` (vote buttons) and `#donations`. Boosting gives **2,500 XP** per boost and the **VIP** role while boosting. `#xp-progression` lists all achievements in a second message and refreshes on every start. [SUPPORT_AREA.md](SUPPORT_AREA.md). Next: owner sends vote-list links; Staging test.

- **📅 Event calendar** (owner 2026-12-21): read-only `#📅・event-calendar` in EVENTS (next to `#public-events`). The bot creates it on its own and keeps one pinned message with every public event session of the next 14 days, grouped by day, times in each member's own time zone, 🏆 official / 🎥 streamer / 🔁 weekly, host, players and a **Join** link to the event card. `#streamer-calendar` stays. Public events also appear in Discord's own **Events** list (needs **Manage Events** for the bot). [LFG_EVENTS.md](LFG_EVENTS.md#event-calendar). Next: Staging check ("Do you see #event-calendar?").

- **📅 Event calendar** (owner 2026-12-21): read-only `#📅・event-calendar` in EVENTS (next to `#public-events`). The bot creates it on its own and keeps one pinned message with every public event session of the next 14 days, grouped by day, times in each member's own time zone, 🏆 official / 🎥 streamer / 🔁 weekly, host, players and a **Join** link to the event card. `#streamer-calendar` stays. Public events also appear in Discord's own **Events** list (needs **Manage Events** for the bot). [LFG_EVENTS.md](LFG_EVENTS.md#event-calendar). Next: Staging check ("Do you see #event-calendar?").

### Shipped in RC38 (2026-12-20)

Events V2, Events V2 polish, Streamer area, Dailies, more achievements, new channels as
onboarding defaults and `#support-gamerhq` retirement shipped in RC38 (Host-only on
RC37, which already brought Progression 0.7.0, Recent XP and the My Progression fix).
After activation the owner maps the Event Manager role, runs `/lfg streamer-hub-setup`,
opens Streamer applications and resets the Applications board once (see the
[RC38 snapshot](development/RC38_RELEASE_SNAPSHOT.md)). Reminder DMs are tested on
Production with a private test event (the Staging pilot blocks all bot DMs).

## Next

| Order | Feature | Issue / PR | State | Notes |
| --- | --- | --- | --- | --- |
| 1 (start 2026-12-18) | **Games library expansion**: every game PatchBot sends updates for, game channels split into four categories (**Games A–D**, **E–L**, **M–R**, **S–Z**, owner 2026-12-20: about 145 chats). No duplicates: parts of one series count as one game (e.g. Age of Empires 2 and 4 = *Age of Empires*) | — | In progress (catalog PR 2026-12-20) | Builds on [GAME_CATALOG_EXPANSION.md](GAME_CATALOG_EXPANSION.md); catalog = PatchBot PC Games (220), 144 default chats in Games A–D / E–L / M–R / S–Z |
| 2 | **XP tuning + rank steps**: balanced sources, caps and level curve; Bronze–Diamond in steps IV–I | — | In develop (2026-12-22) | [Values and reasons](skills/progression.md#xp-balance-on-gamerhq-2026-12-22). Staging check open; role cleanup must run before the steps |
| 3 | **Channel layout cleanup** (owner decision 2026-12-22): START HERE split into START HERE / SET UP YOUR PROFILE / HELP & FEEDBACK, one `#events` channel, one `#streamer-schedule`, clearer names and order | — | Part 1 of 3 in develop, Staging check open | [Target layout and rules](#channel-layout-cleanup) |
| 3 | **Private temp voice**: a temporary voice channel only invited members can see and join | — | In develop (2026-12-21) | Make Private / Make Public in the voice controls |
| 4 | **Onboarding like a game**: rules first, then step-by-step first steps (introduce yourself → main chat → games → gaming chat → marketplace) in a tutorial channel only new members see | — | In develop (2026-12-21) | Rules gate unlocks the server; later steps are guided, not locked |
| 5 | Event Membership V2: one roster, direct join/add/leave | #551, concept #608, #617 | Draft | Changes Event Manager like #651: after Events V2 |
| Later | Recurring events, compact event builder | #152/#153, #172, #208 | Planned | Partly covered by #651 (recurring suggestions) |
| Later | Events V2 E2+: Skill-level creation authority/series quotas, calendar beyond the weekly schedule | #638 | Idea | Only if real demand appears |
| 4 | **Rules confirmation** (owner 2026-12-20): members confirm the rules (button) before the rest of the server opens | — | In develop (2026-12-21) | **Accept Rules** in `#tutorial` |
| 4 | **Tutorial tool** (owner 2026-12-20): guided first steps for new members | — | In develop (2026-12-21) | Panel + existing Get Started tour |
| Later | **Donations** (owner 2026-12-21): PayPal / credit card (or another provider) as buttons in `#donations`. Channel exists and says "not open yet" | — | Planned, **ask owner first** | Owner chooses provider and account; then add URLs to `data/support/links.json` |
| Done | Version-independent Production activation for Skill changes | #528 | Done | [Production release](PRODUCTION_RELEASE_BUTTON.md) picks host or Skill overlay from `skill-upgrade.json` |

## Ideas (not scheduled)

- **"What can you do here?" showcase** (replacement idea for the frozen tutorial, owner 2026-12-21: not now): one post with feature cards (games, events, own voice room, XP and ranks, Say Thanks, deals, streamers), each with a button that does the thing directly.

- **Quests**: multi-step or weekly tasks on top of Dailies (needs a quest system).
- Leaderboard and Recent XP for members again, once Recent XP works reliably
  (removed from My Progression by #652).
- More achievements after #650, based on what members actually do.
- **Partner purchase achievements** (owner 2026-12-17): achievements for purchases
  through partner links (Instant Gaming, Amazon), only when a purchase can be
  matched to one member without doubt (e.g. a SubID per member). Check feasibility,
  partner terms and data protection first.
- Marketing dailies run in the separate marketing project, not in this repo.

## Channel layout cleanup

Owner decision 2026-12-22 ([concept](https://claude.ai/artifact/5fP8HG5AYo2WYdja5XDwAe)). Target, top to bottom:

| # | Category | Channels |
| --- | --- | --- |
| 1 | 👋 START HERE | welcome, rules, announcements, guide |
| 2 | ⚙️ SET UP YOUR PROFILE (new) | choose-your-games, choose-your-roles, xp-progression |
| 3 | 💬 COMMUNITY | general, gaming-chat, introductions, membercards, discussions, hobbies, bot-commands |
| 4 | 🏆 EVENTS | event-calendar, events, suggest-event, tournaments, giveaways |
| 5 | 🔊 VOICE | manage-voice, Chill Lounge, Create Voice, AFK |
| 6 | 🎥 STREAMERS | stream-updates, streamer-schedule, streamer-cards, streamer-lounge |
| 7 | 🎮 GAMES A–D / E–L / M–R / S–Z | unchanged |
| 8 | 🛍️ DEALS & SHOPPING (was MARKETPLACE) | the same six channels, visible to everyone |
| 9 | 💜 SUPPORT GAMERHQ | server-boosters, vote-for-gamerhq (was server-promotion), donations |
| 10 | 🆘 HELP & FEEDBACK (new) | faq, need-support, suggestions, applications |

- Rename: `create-event` → `suggest-event`, `server-promotion` → `vote-for-gamerhq`, MARKETPLACE → DEALS & SHOPPING.
- Merge: `public-events`, `event-announcements`, `community-events` → `events`; `newbies` → `introductions`;
  `streamer-calendar`, `streamer-events` → `streamer-schedule`; `streamer-guide` → pinned in `streamer-lounge`.
- Existing channels are renamed and moved, never recreated: IDs, history, pins and permissions stay.
  Merged channels are archived only after owner review, never deleted.
- Old names stay recognised as aliases; Health and Repair accept the new layout.
- Unchanged: bot-commands, membercards, manage-voice, tournaments, giveaways, donations, discussions, hobbies. No special-events channel.
- PRs: (1) renames, START HERE split, order (`services/channel_layout.py`, 2026-12-22); (2) events; (3) streamers. Staging first, Production only after owner approval with preview and confirm.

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
2. **Done in step 2 (owner choice 2026-12-21):** owner button **Update Server** on
   the `/server manage` start screen opens the full template preview (1 click
   instead of 4; partial previews stay under *Advanced Settings*). **Back** on every
   sub-screen (Server Templates, Integrations, Optional Modules). Consistent words:
   *Review* = read-only, *Preview* = planned changes, *Apply/Confirm/Delete* =
   changes Discord (*Fix Common Issues* → **Preview Fixes**, *Review Duplicate
   Messages* → **Preview Duplicate Cleanup**, *Review Setup / Repair* → **Preview
   Booster Setup**, *Review Profile Repair* → **Preview Profile Repair**, *Manage
   Skills* → **Skills**). Hints in bot messages name the new paths.
3. **Next:** one status line per area (✅ / ⚠️ from the Server Check).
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
   the single `#guide` message (`guide_text`) for every new feature ([guide](development/RELEASE_ANNOUNCEMENTS.md)).
