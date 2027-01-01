# Commands

Reviewed against the command definitions in `cogs/` on 2026-12-22, without bot login or command synchronization. Runtime `/server health` Details shows the deployed inventory.

## Member commands

- `/game select` — Add or remove one of your game roles.
- `/game suggest` — Suggest a game that GamerHQ should add.
- `/lfg create` — Event team (owner, admins, Event Managers): create a scheduled event. Other members choose a kind of event and fill in the form (private request to the event team; from Silver they host the event).
- `/lfg join`, `/lfg leave` — Join the next session; leave a one-time event or skip the next session of a recurring one.
- `/lfg attendance` — Plan attendance for upcoming sessions.
- `/lfg invitations` — Review your pending event invitations.
- `/lfg join-code` — Join a migrated private session using its existing invite code.
- `/lfg manage`, `/lfg edit`, `/lfg participants`, `/lfg active` — Open, edit, staff, pause or resume an event you may manage (Event Managers: all events).
- `/hit` — Hit the current monster in `#monster-hunt`, once every hour, twice from Gold. See [Minigames](MINIGAMES.md).
- `/roll dice1`, `/roll dice2`, `/roll coin` — Roll one die or two dice, or flip a coin, in any channel. Only you see the result; **Get Link** gives you a link to it.
- `/say` — Write in your own language in the translator channel; the bot posts it in English. Only with the Translator Skill. See [Translator](TRANSLATOR.md).
- `/looking-for` — Show others what you want to play for 1, 2 or 4 hours, with an optional note. Games with their own role: a card in the game's channel. Every other game on Steam: a card in `#gaming-chat` with a link to Steam. Also ends a running search.
- `/profile [member]` — Privately show a member profile; your own opens **My Progression**.
- `/voice manage` — Manage your own Create Voice room; staff may select a room.

## Moderator / Staff actions

- Right-click a message → *Apps* → **Move Conversation** (phone: hold the message → *Apps*) — Moderators: move up to 25 messages to another public channel, an open topic or a new forum topic.
  - Pick the messages, the destination and, for a forum, **Topic Title** and tags. Nothing happens before **Move … Messages**.
  - The copies are posts by GamerHQ with the writer's name, picture and time. Reactions are lost and members cannot edit the copies. Nobody is pinged and nobody gets XP for them.
  - The originals are deleted only after all copies are checked. A short link stays in the old channel, and `#server-log` gets an entry without the text.
  - Not movable: bot posts, pinned messages, polls, stickers, voice or forwarded messages, starts of threads, minigame channels, private channels. Files: 25 MB together.
  - Needs Manage Messages for the moderator and the bot in the old channel, Embed Links and Attach Files for the bot in the new one.

Staff review suggestions and take/mark waiting/close support tickets via private persistent buttons. `/tickets overview` opens an ephemeral staff dashboard with paginated active and closed tickets, assignments, and links to their original private chats. Ticket creators can close their own tickets without deleting history. Staff can permanently delete a verified closed chat and its saved record only after explicit confirmation; operational audit metadata and existing backups may remain. `/voice manage` permits room owners and Staff to manage temporary rooms. Global rooms inherit normal category access; Invite sends a private link without granting permissions. Confirm Block disconnects an ordinary member and prevents rejoining until Unblock restores the prior permission. Lock/Unlock remain optional; Close Voice requires confirmation. Other actions remain scoped to the creator/host or current command authorization.

## Admin / Owner commands

Start with `/server manage` for everyday administration. `/server setup` is the
owner's first-time wizard (with advanced rerun after completion); `/server dev`
contains owner-only technical tools. Legacy technical commands below remain for
compatibility. See [operations](PRODUCTION_OPERATIONS.md).

- `/server manage` — Owner/admin: five areas, Server & Structure, Members, Community Features, Logs and Help. Exact buttons: [ADMIN_MENUS.md](ADMIN_MENUS.md).
- `/lfg creation-policy` — Manage Server: who creates events, *Event team only* (default, members send a request) or *Everyone*.
- `/streamer-invites` — Staff: how many members joined through each streamer's own link and stayed for 7 days; administrators turn it on or off. See [Streamer Hub](STREAMER_HUB.md#invite-link-per-streamer).
- `/lfg streamer-hub-setup` — Manage Server: create or repair the Streamer area (🎥 Streamer role, STREAMERS category with guide, calendar, events, cards and the streamer lounge forum). See [Streamer Hub](STREAMER_HUB.md).
- `/lfg default-title`, `/lfg default-reminder` — Server defaults for new events.
- `/lfg cleanup`, `/lfg convert-schedule` — Administrator: review retained chats of deleted events; review an imported recurring schedule.
- `/applications configure` — Owner: open or pause team recruitment.
- `/applications website` — Owner: accept website applications from people who are not on the server, and set after how many days they are deleted.
- `/server dev` — Owner only: Self-Test, Health, Configuration Preview, Reconcile, Repair, Duplicate Scan, Legacy Game Migration, Production Doctor CLI guidance and Private Achievements.
- `/deals import-gocdkeys` — Owner/admin: choose promotion_type AUTO (default), DEAL or GIVEAWAY; paste 1–10 partner links into the modal, review paginated results, optionally Edit Titles/notes, then Post New Promotions or Cancel. URL duplicates and existing delivery claims are skipped. See [manual import](GOCDKEYS.md#manual-batch-import).

- `/deals create` — Owner/admin: select Amazon, Instant Gaming, GoCDKeys or Other; enter prices and a verified product/affiliate URL; Preview → Post Deal / Edit / Cancel. Optional image URL; promotion_type DEAL (default) targets the channel of its `category` (default Games → gaming-deals) and takes an optional last day in `ends` (YYYY-MM-DD), `adults_only` (18+) keeps a deal out of the app, GIVEAWAY targets giveaways and offers optional prize/end date/note instead of prices. See [curated deals](DEALS.md).

- `/deals backfill` — Owner/admin: currently unavailable; automatic GoCDKeys access is unsupported (HTTP 403). No history processing or posts. Use verified manual links via `/deals create`.

- `/area manage` — Legacy inspection and confirmed cleanup; new multi-channel creation is disabled.
- `/game-admin add-area` — Deprecated; use Server Management → Games → Create Game Channel. Old confirmations cannot create an area.
- `/game-admin create` — Admin: create a new Game Library entry and its game role.
- `/game-admin database` — Admin: show the runtime GamerHQ database path and Game Library counts.
- `/game-admin delete` — Admin: permanently delete a library game and role after its area is safely removed.
- `/game-admin overview` — Admin: create or refresh the GamerHQ Choose Your Games overview.
- `/game-admin recover-existing` — Admin: reconnect an orphaned Discord game role/area to the Game Library.
- `/game-admin remove-area` — Admin: remove only a game's dedicated Discord area.
- `/game-admin rename` — Admin: safely rename an existing GamerHQ game.
- `/game-admin set-visible` — Admin: show/hide a library game in Choose Your Games without changing its area.
- `/game-admin setup` — Legacy area inspection; new area creation is disabled. Use Games for optional single channels.
- `/game-admin status` — Admin: inspect one game's DB state and linked Discord resources.
- `/server adopt channel:<managed channel> aspect:<name|category|position|all>` — Owner/admin: compare current Discord layout with desired state, then explicitly confirm selected properties. Initial scope: Support GamerHQ and the six public Marketplace channels. Permissions are not imported. See [desired state and adoption](SERVER_STRUCTURE.md#explicit-channel-adoption).
- `/server cleanup-game-areas` — Owner/admin: preview unused managed game areas before confirming cleanup.
- `/server health` — Owner/admin: read-only diagnostics and acceptance-test details.
- `/server instant-gaming` — Admin: sync public gaming-news/gaming-deals and private Affiliate Stats purchases/buyer-ranking. Reports channels, permissions, pins and bot access using INSTANT_GAMING_BOT_ID.
- `/server music-bots-role` — Admin: configure the existing dedicated Music Bots role.
- `/server pinned-messages` — Owner/admin: edit GamerHQ-managed pinned messages and buttons. Select channel → select message (automatic for one pin) → edit content/buttons → Preview → Save Changes. Multiple pins, persistent customization and confirmed Reset to Default are supported. See [managed message editing](MANAGED_MESSAGES.md).
- `/server roles` — Admin: sync, review and safely clean up GamerHQ-managed roles.
- `/server sync-support` — Admin: reconcile existing Support/partner names, parents and order with desired state, and synchronize their pinned messages; overview bullets use managed channel mentions.
- `/server setup` — Owner only: first-time setup wizard; completed servers redirect to management with an advanced rerun option.
- `/server reconcile` — Owner/admin: review existing candidates and confirm persisted ID mappings only.
- `/server repair` — Owner/admin: preview and confirm fixes to linked resources; no creation/deletion.

See [production operations](PRODUCTION_OPERATIONS.md) for the preferred workflow.

`/server setup` is owner-only. Health, cleanup and the pinned-message editor check owner/admin access; other administrative commands retain their Administrator checks. Moderator permissions alone do not grant message-editor access. Destructive Game Area/library actions require their existing previews/confirmations. General member commands never grant server administration.

Persistent components include game/role selectors, LFG cards/invites/proposals, suggestions and support ticket entry/actions. Temporary Voice panels can be reopened after restart. Community Events, Tournaments and Giveaways have separate boards; LFG event commands are active. XP has no slash command of its own: open **My Progression** from `/profile` or `#xp-progression`.

If a partner mapping/channel is missing, `/server sync-support` omits that destination from the overview and reports incomplete setup. `/server health` identifies missing mappings; `/server reconcile` links them; owner setup creates only genuinely missing resources. Sync does not create replacement channels.

Electricity uses the persistent `ELECTRICITY_REQUEST` button and existing private ticket actions, not a new slash command. Old energy/course/finance entry actions are retired. The optional external Instant Gaming bot has its own `/config`; it is not a GamerHQ command.

For existing resources, use reconciliation followed by repair; setup creates missing blueprint resources. Existing specialized partner/Instant Gaming sync retains its ordering policy. Health reports optional bot identities and unsafe access without changing state.

`/server health` checks DealGecko/Gaming Bots paid-channel access and comparison configuration. `/server reconcile`, then `/server repair` (preview and confirm) restores scoped feed permissions; it does not configure the external DealGecko dashboard.

## Streamer Hub (hidden beta)

Connect/disconnect Twitch through the private buttons in streamer-guide; no new
slash commands are needed. Both feature flags default false. Legacy `/streamer setup` and `/streamer profile` open the enabled beta; `/streamer audience` is
inactive. Existing `/streamer area`, `/streamer channels` and `/streamer voice`
remain staff-only legacy tools with server-side authorization, including when Twitch is disabled.
Public profiles and choose-streamers are inactive. See [Streamer Hub](STREAMER_HUB.md).

## Profile controls

Welcome **Get Started** and choose-your-roles **Update Profile** use Gender → Age →
Review → Save Profile. Only Save changes personal roles; current values are preselected
and Back/Cancel are safe. Gaming Setup and Interests & Notifications have independent
quick toggles. Empty playstyle sections are hidden. Suggest Role is the last board.
Games remain exclusively in choose-your-games. GamerHQ is English, with no language
selection. Main controls survive restart; unfinished drafts do not. See
[profile settings](ROLE_SETTINGS.md) for explicit Repair and legacy-role retention.

For maintainers, [authorization and recovery boundaries](SECURITY_MODEL.md) classify all command groups and their component actions.

`/server message-duplicates` — owner/admin-only global audit of registered canonical boards; optional `managed_key:<key>` restricts it to one board. Review candidates and the mapping/fingerprint recommendation, then explicitly Keep A / Remove B, Keep B / Remove A, Skip or Cancel. Every removal revalidates identity, authorization and runtime references. Keys and limitations: [database reconciliation](DATABASE_MIGRATION.md).

## Personal games and channel decisions

Choose Your Games → Select Games opens a private panel: Popular Top 25 (current
cached role-member counts, alphabetical ties), all selectable games under A–Z,
and direct green ✅ / neutral ➕ game buttons. Changes apply immediately and keep
the current page open. Browse A–Z uses letter ranges plus 0–9 / Other; each game
page holds up to 20 buttons. There is no Save step and no LFG Notifications
button on that board. `/game select` retains its quick single-game confirmation;
`/game suggest` and separate notification preferences remain available.

Server Management → Games → Create Game Channel works below the member threshold.
Review the destination/access before confirmation; at the soft limit choose
**Create Anyway** explicitly. Removal has its own preview and confirmation and
preserves the game, role and selection. Games-log candidates offer Create Channel
or Ignore. Ignored/created candidates are not posted repeatedly.

Owner Server Dev → Legacy Game Migration previews reusing the recorded chat ID.
Old LFG/create-voice channels and categories remain for separate reviewed cleanup.

- `/community post` — Owner or moderator: compose, preview and confirm a message in the current public text/news channel or open public thread. No destination argument.
- `/community poll [multiple]` — same current chat; create a native Discord poll with 2–10 distinct answers, duration 1–168 hours (default 24), single choice by default. Requires Create Polls permission for the bot; no custom voting or scheduler.
- `/community forum-post forum:<forum>` — create a new topic with title and selected tags in a linked discussions/hobbies forum. Discord's top-level forum is not a normal chat, so this is the only explicit destination selection.
- All three use private preview, one-time confirmation and audit; private destinations excluded, no new managed pins or recurring jobs.
