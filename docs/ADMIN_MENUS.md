# Admin menus: `/server manage` and `/server dev`

_Verified against code on 2026-12-28 (Admin UX steps 3 and 4)._

**Binding reference for every person and AI agent.** Before you send the owner a
click-by-click guide, check the button names here **and** in the code listed below.
Never invent a button. If a label is not in this file or in the code, it does not
exist. Discord shows the labels in English exactly as written here.

When a PR adds, renames, moves or removes a button in these menus, update this file
in the same PR. `tests/test_admin_menus_doc.py` fails when a button of `/server manage` (incl. its
areas), `/server dev` or *Advanced Server Structure* is missing here.

Source of truth in code:

| Menu | Class | File |
| --- | --- | --- |
| `/server manage` | `ManagementView`, areas `MANAGE_AREAS` / `ManageAreaView` | `cogs/server_management.py` |
| Server Structure (owner) | `ServerTemplatesView` | `cogs/server_management.py` |
| Advanced Server Structure | `StructureView` | `cogs/server_management.py` |
| `/server dev` | `DeveloperView` | `cogs/server_management.py` |
| Operation previews (Setup, Repair, Reconcile) | `open_operation`, `OperationsView` | `cogs/server.py`, `services/server_operations.py` |

## Known pitfalls

- **There is no "Update/Repair" button** (the owner shortcut is called **Update Server**). The old
  *Repair / Setup* panel was removed on 2026-12-28; no command had opened it for a while.
  **Apply Template** runs the same follow-up (XP channel, rank roles, forum starter posts, #622).
  Owner path to create or repair structure: `/server manage` → **Update Server** →
  **Apply Template**.
- *Server Structure* looks different for owner and admins: the owner gets the
  template screen, admins get the *Server Structure* review screen.
- `/server repair` and `/server reconcile` are separate slash commands that open the
  same previews as **Repair** and **Reconcile** in `/server dev`.
- **Button wording (since 2026-12-21):** *Review …* = read-only look, *Preview …* = shows
  planned changes, nothing changed yet, *Apply …* / *Confirm …* / *Delete …* = changes
  Discord. Sub-screens have **Back** or **Back to Management**.
- Every change is a preview first. Nothing changes until a confirm button
  (for example **Apply Template**, **Confirm …**) is pressed.

## `/server manage`

Owner or admin. Opens *GamerHQ Server Management*. The owner sees **Update Server**
first, then **five area buttons** (grouped since 2026-12-16, see *Admin UX
simplification* in the roadmap). Each area opens a sub-menu with **Back to Management**.

**Status per area** (since 2026-12-28): a moment after opening, every area line shows the result of
the read-only Server Check: ✅ nothing to do, 💡 recommendation, ⚠️ needs a look, ❌ critical, plus
the number of open points. The area's sub-menu names the first three with the next step. "•" means
there is no recent result. The menu works while the check runs; results are kept for 15 minutes
(in memory only) and every **Server Check** renews them. The menu itself never changes anything.

Fastest owner path to create or repair everything: `/server manage` → **Update Server**
→ check the preview → **Apply Template**. (Longer path, same result: **Server &
Structure** → **Server Structure** → **Use Template** / **Resume Setup** / **Preview Setup**.)

| Start button | Who | What it does |
| --- | --- | --- |
| **Update Server** | owner only | Opens the full template preview directly (same as **Use Template** / **Resume Setup** / **Preview Setup**). Nothing changes until **Apply Template**. Lines starting with *Channel layout:* are the one-time move to the 2026-12-22 layout (renames, moves, order) or the one-time placing of a new category such as 🎲 MINIGAMES; its **Undo** is in the Owner Change Log. |

| Area button | Buttons inside |
| --- | --- |
| **Server & Structure** | **Server Check**, **Server Structure**, **Roles & Permissions**, **Host Permission Check** (owner) |
| **Members** | **Member Onboarding**, **Welcome Post**, **Follow Streamers**, **Private Messages**, **Friend Links**, **Server Boosters**, **Support & Requests** (owner), **Delete Member Data** (owner) |
| **Community Features** | **Games**, **Skills**, **Managed Messages**, **Lobby Admin**, **Integrations**, **Electricity Offer**, **Partner Pictures** |
| **Logs** | **Server Log**, **Weekly Report**, **Owner Change Log** (owner) |
| **Help** | Text only: "what do I click for …" list, Streamer Hub status. No actions. |

What each button does:

| Button | Who | What it does |
| --- | --- | --- |
| **Server Check** | owner/admin | Read-only health check (stored mappings, structure, access). Buttons: **Overview**, **Refresh**, **Technical Report**. |
| **Server Structure** | owner/admin | Owner: *Server Templates* screen (see below). Admin: *Server Structure* review (= *Advanced Server Structure* without owner-only buttons). |
| **Roles & Permissions** | owner/admin | **Sync Roles**, **Cleanup Roles**, **View Roles**, **Cancel**. Same as `/server roles`. **Cleanup Roles** lists safe candidates (old GamerHQ duplicates, roles of hidden games, duplicate moderator roles); select in the dropdown → **Continue** → **Delete Selected Roles**. Moderator duplicates are merged into the Moderator role first. |
| **Host Permission Check** | owner only | Read-only check of the bot's server-level permissions. **Review Discord Authorization** (only if missing), **Refresh Permissions**, **Back**. |
| **Member Onboarding** | owner/admin | **Manage Questions**, **Preview Questions**, **Preview Profile Repair**, **Discord Setup Guide**, **Preview Native Setup**, **Back to Management**. |
| **Welcome Post** | owner/admin | Welcome card when someone joins: status and channel. **Turn On** / **Turn Off**, **Show Card** (only for you), **Edit Text** (empty text = default), **Back to Management**. |
| **Follow Streamers** | owner/admin | Server-wide switch for **Follow** on Streamer Cards, off by default: **Turn On** / **Turn Off**, **Back to Management**. |
| **Private Messages** | owner/admin | Topics members can switch on for private messages of the bot (New Events, Giveaways, Gaming News, Gaming Deals), all off by default. Menus *Turn a topic on or off* and *Preview a message* (only you see it), **Back to Management**. [Details](MEMBER_MESSAGES.md) |
| **Friend Links** | owner/admin | Server-wide switch for the [own invite link of every member](FRIEND_LINKS.md), off by default: **Turn On** / **Turn Off**, totals, **Back to Management**. |
| **Server Boosters** | owner/admin | **Preview Booster Setup** (booster role and perks), **Back to Management**. |
| **Support & Requests** | owner only | Checks and repairs the Support entry (tickets). |
| **Delete Member Data** | owner only | [Deletes everything stored about one person](MEMBER_DATA_DELETION.md): asks for the Discord user ID, shows a preview, then **Delete Permanently** / **Cancel**. Cannot be undone. |
| **Games** | owner/admin | *Game Management*: **Manage Visible Games**, **Set up Games Channels**, **Game System Migration**, **Game Library**, **Game Channels**, **Channel Candidates**, **Create Game Channel**, **Migrate Legacy Game Chats**, **Remove Game Channel**, **Suggested Games**, **Back**. Owner also: **Initialize Default Games**, **Initialize Missing Chats**, **Review Compact Catalog**, **Compact Games Layout**, **Split Games by Letter**, **Group Game Franchises**. |
| **Skills** | owner/admin | Dropdown *Choose a Skill*, then Skill details: **Review Enable** / **Review Disable**, **Configure**, **Review Public Events** (Event Manager), **Back to Skills**. Translator: see [below](#skills--translator--configure). |
| **Managed Messages** | owner/admin | Editor for GamerHQ pinned messages and buttons (same as `/server pinned-messages`). |
| **Lobby Admin** | owner/admin | Lobby / temporary voice administration. |
| **Integrations** | owner/admin | One button per external bot type (for example Music Bots); select the bot, then **Confirm Bot**; **Back to Management**. |
| **Electricity Offer** | owner/admin | [Weekly electricity card in `#random-coupons`](PARTNERS.md): weekday, **Preview**, **Post Now**, **Turn On** / **Turn Off**. **Apply Template** turns it on once. |
| **Partner Pictures** | owner/admin | [Official partner pictures in four deal channels](PARTNERS.md#partner-pictures), off by default: **Preview** (only for you), **Turn On** (posts the first pictures right away) / **Turn Off** (removes them), **Back to Management**. |
| **Server Log** | owner/admin | Shows the private STAFF log channel; opens the *Server Structure* review if it needs attention. |
| **Weekly Report** | owner/admin | [Weekly numbers for the team](WEEKLY_REPORT.md): channel, weekday, **Preview**, **Turn On** / **Turn Off**. Off by default. |
| **Owner Change Log** | owner only | Owner change log management. |

### Skills → XP & Progression → Configure

**XP Sources**, **Level Curve**, **Achievements**, **Rewards**, **Announcements**,
**Leaderboards: Frozen** / **Leaderboards: On**, **Leaderboard** (only when available and
not frozen), **Public Board**, **Say Thanks**, **Back to Skill**. Every change shows a
confirm screen before saving.

**Leaderboards: Frozen** opens **Turn On Leaderboards** / **Cancel**, **Leaderboards: On** opens
**Freeze Leaderboards** / **Cancel**. Frozen is the default
([details](skills/progression.md#leaderboards-frozen)).

### Skills → Translator → Configure

Shown while the Translator Skill is enabled. The screen names the channel, the limits and whether the translation service runs.

| Control | What it does |
| --- | --- |
| Dropdown *Choose the translator channel* | Uses an existing text channel. Channels of other GamerHQ features are refused. |
| **Create Channel** | Only without a channel: creates `#🌍・world-chat` in COMMUNITY and adds it to Discord's default channels for new members. |
| **Repair Channel** | Only with a channel: sets it to read-only again, refreshes the pinned message and adds the channel to the default channels if it is missing there. |
| **Edit Limits** | Characters per message, pause between two messages, days until original texts are deleted. |
| **Edit Blocked Words** | Own blocked words, one per line; `word*` also blocks longer words. |
| **Back to Skills** | Back to the Skill list. |

Choosing or creating a channel shows a preview first: **Confirm Channel** or **Cancel**.

### Server Structure (owner) = *Server Templates*

| Button | What it does |
| --- | --- |
| **Use Template** / **Resume Setup** / **Preview Setup** | One button, label depends on progress (not started / partly applied / complete). Builds a preview of the *GamerHQ Gaming Community* template: categories, channels, roles, boards and pins; after apply it also runs the follow-up for `#xp-progression`, rank roles, forum starter posts (#622) and the profile role groups (divider roles, sorting, colours). Then **Apply Template** (confirm), **Full Report**, **Copy Report**, **Review Pin Permissions**, **Cancel**. After apply: **Back to Templates**. |
| **Advanced Settings** | Opens *Advanced Server Structure* (table below). |
| **Optional Modules** | **Preview Marketplace**, **Preview Affiliate Stats**, **Back**. |
| **Skills** | Same as **Skills** in `/server manage`. |
| **Host Permission Check** | Same as in `/server manage`. |
| **Review System Messages** | Recommended Discord system message channel; **Confirm System Messages**, **Back**. |
| **Archive Merged Channels** | Lists channels merged on 2026-12-22 (`newbies`, `community-events`, `event-announcements`, `streamer-events`) and what still blocks them; **Confirm Archive** moves the ready ones into the staff-only 📦 ARCHIVE (no deletion, Undo in the Owner Change Log), **Back**. |
| **Back to Management** | Back to `/server manage`. |

### Advanced Server Structure / admin *Server Structure*

| Button | Who | What it does |
| --- | --- | --- |
| **Setup All Missing** | owner | Preview creating every missing managed resource. |
| **Review Structure** | owner/admin | Reconcile preview: link existing channels/roles, no create or delete. |
| **Preview Fixes** | owner/admin | Repair preview for already linked resources. |
| **Preview Missing Categories & Roles** | owner | Setup preview, foundations only. |
| **Preview Missing Channels** | owner | Setup preview, channels only. |
| **Preview Reused Channel Placement** | owner | Repair preview, channel placement only. |
| **Preview Missing Managed Messages** | owner | Setup preview, managed messages only. |
| **Review Existing Managed Messages** | owner | Reconcile preview for managed messages. |
| **Removed Resources** | owner | Restore preview for intentionally removed channels. |
| **Setup Wizard** | owner | Step-by-step guide (**Open Section**, **Next**, **Back**, **Finish Setup**). |
| **Preview Duplicate Cleanup** | owner/admin | Scan for duplicate managed messages, cleanup after confirm. |
| **Back to Management** | owner/admin | Back to `/server manage`. |

## `/server dev`

Server owner only. Opens *GamerHQ Developer Tools*.

| Button | What it does |
| --- | --- |
| **Self-Test** | Read-only feature self-test; **Run Again**, **Test Accounts**. See [Staging self-test](development/STAGING_SELFTEST.md). |
| **Health** | Full health scan (same view as Server Check, use **Technical Report** for raw findings). |
| **Configuration Preview** | Read-only preview of the server configuration (**Previous**, **Next**). |
| **Reconcile** | Technical reconcile preview incl. stored resource mappings (same as `/server reconcile`). |
| **Repair** | Technical repair preview (same as `/server repair`). |
| **Duplicate Scan** | Duplicate managed message scan with technical details. |
| **Legacy Game Migration** | List of legacy game chats to migrate. |
| **Production Doctor** | Shows the VPS command `python -m tools.production_doctor --help`. No Discord change. |
| **Private Achievements** | Form for the code with the hidden achievements and their rules; stores them for this server and never shows names. See [Hidden achievements stay private](MINIGAMES.md#hidden-achievements-stay-private). |

Removed 2026-12-16 as duplicates: *Raw Diagnostics* (= Health) and *Resource Mappings* (= Reconcile).

## Other `/server` commands

`/server setup` (owner, first-time wizard = *Server Templates*), `/server health`,
`/server repair`, `/server reconcile`, `/server roles`, `/server adopt`,
`/server sync-support`, `/server pinned-messages`, `/server message-duplicates`,
`/server instant-gaming`, `/server music-bots-role`, `/server cleanup-game-areas`.
Full list: [COMMANDS.md](COMMANDS.md).

## Simplification

All four steps of *Admin UX simplification* in [ROADMAP.md](ROADMAP.md) are built.
**Skills** and **Host Permission Check** stay on the *Server Templates* screen as well, because
`/server setup` opens that screen directly and first-time owners need both there.
