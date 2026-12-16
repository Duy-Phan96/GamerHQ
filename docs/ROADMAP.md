# GamerHQ roadmap and live status

_Last updated: 2026-12-16 · Production `1.0.0-beta.2-rc34` · develop `1.0.0-beta.2-dev`_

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
| RC34 `1.0.0-beta.2-rc34` | 2026-12-16 | Event deletion without 10003 error, Unicode game initials, clear invitation DM feedback, Server Health dashboard, Awin connect fix | Host-only release on RC33; [snapshot](development/RC34_RELEASE_SNAPSHOT.md); [announcement](../data/release_announcements/1.0.0-beta.2-rc34.md) |
| RC33 `1.0.0-beta.2-rc33` | 2026-12-13 | Event Voice join and lifecycle, private profile, game range navigation, Manage Voice guidance | Event Manager 0.1.12 |

Also live: games and role selector, per-game channels, LFG/events with Event Manager
Skill, temporary voice, onboarding, support tickets, marketplace, Applications,
Official Events, Rules board, XP & Progression Skill 0.3.0 (enabled; XP for voice
with others, events/LFG, first game, boosting).

## In progress

| Package | Feature | Issue / PR | State | Next step |
| --- | --- | --- | --- | --- |
| RC35 | Community Ranks Bronze 1 … Legend 100, rank in My Progression, public Progression board, XP by source | #511, #594 | Merged to `develop` | Staging acceptance, then `release/…-rc35` |
| RC35 | `#xp-progression` channel, rank roles Bronze … Legend created and linked by setup/repair, `#guide` pointer | #511 | In progress | Staging: run repair once, check channel and roles |
| RC36 | Opt-in hobby roles in #choose-your-roles next to the `hobbies` forum (owner choice 2026-12-16) | — | In progress | Staging: run repair once, pick a hobby |
| RC36 | Community forums `discussions` and `hobbies`, `/community post`, `/community poll` | #454, #596 | Merged to `develop` | Staging/Servertest acceptance; Discord Community must be enabled |
| RC37 | Say Thanks and My Achievements (Progression 0.4.0, Event Manager 0.1.13) | #511, #602 | Merged to `develop` | Staging acceptance |
| RC38 | Profile V2: member cards in own `#membercards` channel; Update Profile opens About Me, Show on member card posts/updates/removes | #502, #607, this PR | Simplified after first Staging test | Short Staging check |
| — | XP history: recent XP in My Progression (Progression 0.5.0) | xp-progression #38, #611 | Merged to `develop` | Staging acceptance |
| Tooling | Automatic Staging updates from green `develop` | #609 | Merged to `develop` | One-time owner command on the VPS |
| Tooling | Feature self-test after every Staging deploy and in `/server dev` → Self-Test, incl. test accounts ([doc](development/STAGING_SELFTEST.md)) | this PR | In review | Stage 2: active journeys for test accounts |
| Tooling | Release announcements, bot posts with owner Send/Skip, feature guides synced to #guide, README/roadmap rule | #610 | Merged to `develop` | Staging check: XP guide in #guide, post preview |

Release packaging of the merged work (one or several RCs) is decided at the next release cut.

## Next

| Package | Feature | Issue | Depends on |
| --- | --- | --- | --- |
| RC39 | Event Membership V2: one roster, direct join/add/leave | #551, concept #608 | RC37 (both change Event Manager) |
| Later | Recurring events, compact event builder | #152/#153, #172, #208 | #551 |
| Open | Version-independent Production activation for Skill changes | #528 | — |
| Later | **Admin UX simplification** for `/server manage` and `/server dev` (owner request 2026-12-16), [proposal below](#admin-ux-simplification) | — | Current menus documented in [ADMIN_MENUS.md](ADMIN_MENUS.md) |

## Admin UX simplification

Owner feedback 2026-12-16: `/server manage` (15 buttons, several with the same or
overlapping meaning) and `/server dev` (10 buttons, some opening the same screen)
are hard to follow. Goal: every admin and owner finds the right action in at most
two clicks, with one clear name per action. Current state: [ADMIN_MENUS.md](ADMIN_MENUS.md).

Proposed structure (to be confirmed by the owner before building, step by step,
keeping the existing preview/confirm services):

1. **`/server manage` start screen with 5 areas** and a one-line status each
   (✅ / ⚠️ from the Server Check):
   - **Server & Structure**: one button *Update Server* (template preview → apply,
     includes missing channels, roles, XP channel, forums, pins), *Server Check*,
     *Roles & Permissions*. All partial previews (*Preview Missing Channels* …) move
     behind *Advanced*.
   - **Members**: Member Onboarding, Server Boosters, Support & Requests.
   - **Community features**: Games, Skills (XP & Progression, Events), Managed
     Messages, Lobby Admin, Integrations.
   - **Logs**: Server Log, Owner Change Log.
   - **Help**: short "what do I click for …" list linking to guides.
2. **`/server dev` reduced to technical tools only**: Self-Test, Health (Technical
   Report), Configuration Preview, Resource Mappings, Duplicate Scan, Production
   Doctor. Merge *Health* and *Raw Diagnostics*; *Reconcile*/*Repair* only stay as
   advanced entries of *Server & Structure*.
3. **Consistent wording**: one verb per kind of action (*Review* = read-only,
   *Preview* = shows planned changes, *Apply/Confirm* = changes Discord), *Back*
   on every sub-screen, owner-only buttons marked.
4. **Remove dead paths**: the unreachable *Repair / Setup* panel
   (`ServerSetupView`) and duplicate buttons; same owner vs admin screen for
   *Server Structure* where possible.
5. **Guard**: `tests/test_admin_menus_doc.py` keeps ADMIN_MENUS.md in sync; extend it
   to the new structure.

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
