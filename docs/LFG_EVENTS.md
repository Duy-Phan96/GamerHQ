# LFG events and active lobbies

## Event ideas

The Events V2 E1 pilot adds private event requests through **Need Support**. See
[Event Membership and requests](EVENT_REQUESTS.md). Existing event creation,
attendance and lifecycle remain unchanged.

## Code ownership

When the independently installed Event Manager is available, `cogs/event_manager.py`
routes to `cogs/event_editor.py`. This Discord adapter reuses the compact V1
builder controls from `cogs/lfg.py`, but never calls their V1 persistence, recurrence
engine or resource creation handlers. Validation, recurrence, participants,
persistence and lifecycle remain exclusively in the installed Skill's public APIs.

Creation and editing share date, time, player limit and One-time / Recurring
dropdowns; Title & Details (title, game, description and an optional voice channel), AM/PM, voice reminder,
public/private and Preview buttons. Choosing Recurring again opens the seven
weekday controls with the current selection. Apply updates the draft. Cancel
keeps the previous draft. **Last Date** on the same page ends a recurring event
after that day (Event Manager 0.1.17, #152); empty means no end. The event closes
72 hours after its last session. Preview validates all pending changes and Save Changes
or Create Event persists them with the original revision or request ID.
The Host starts new drafts with **GamerHQ Event**. Members with Manage Server
can set a guild default with `/lfg default-title`.

Use a managed event's **Manage** button or `/lfg manage` inside its channel.
Elsewhere, choose from **My Events** or **All Events** with management permissions.
**Manage Players** edits permanent members and invitations through Discord user
selectors. Members register automatically for future sessions. Invitations grant
an opportunity to join without reserving capacity. A session opt-out affects
that session only. Leave stays available during pause and Join resumes with the event.
Private chat access is determined by the configured visibility and membership.
Event management permissions do not add Discord channel overwrites.

With Skill 0.1.1, a recurring event's first date can be outside its repeating
weekdays. Existing schedules keep their prior interpretation until explicitly
edited. Imported schedules require the separate administrator-only
`/lfg convert-schedule` flow. The Skill owns timezone and DST validation.
**Cancel Session** keeps the series. **Delete Event** ends the series, stops future
sessions and retains chat and history. Turning Event Chat off makes a bound chat
read-only for members while preserving its channel and messages. Temporary voice
is configured separately from reminder preferences.

**Voice channel per event (2026-12-20).** Title & Details can bind an existing voice
channel (for example Chill Lounge). The binding is Host-only
(`event_voice_place:<guild>:<event>`); the Skill event is unchanged. The public card
shows it with a **Join Voice** link, **Join Event Voice** moves or links members there
instead of creating a temporary voice, and reminder DMs carry **Join Voice**. On the public card **Join Voice** only works for players of the session; others are told to press **Join** first. **Details** on the card shows the event (description, host, schedule, voice, players); players get **My Options** for their own actions. When the **Game** text matches a library game (name or alias, unambiguous), a copy of the card is posted in that game's channel; the editor shows which channel. Members switch personal reminder DMs with **DM Reminder: On/Off**; the Staging pilot router blocks bot DMs by design. Such a
channel is not private; that is intended. Without a binding a temporary event voice opens
(next paragraph). Reminder DMs for public events without a private chat link the public
card (**Open Event**). Cards show the start as `<t:…:F>` plus a countdown, which Discord
renders in each member's own time zone.

**Temporary event voice (owner 2026-12-29).** Without a fixed channel the room opens under
**➕ Create Voice** when the first player uses **Join Event Voice**, and disappears when it is
empty. The room of a *public* event is visible to everyone, but only its players (**Join** on
the card), staff and the bot can connect; a player who joins the event while the room is open
can enter after at most about 30 seconds. The room of a *private* event stays hidden, because
its name would give the event away. Discord has no password for voice channels, shows no custom
message on a locked one and does not tell the bot about the attempt. The bot therefore sets the
channel status `🔒 Join the event first in #events` (the real name of the events board) when the room opens and once more for
the first player; it needs the optional **Set Voice Channel Status**, without it only the hint
is missing. If Create Voice is not set up or the bot has no rights there, the room opens in
EVENTS. Code: `services/event_voice_access.py`, used by `hosts/gamerhq/skill_resources.py`.

**Game link (2026-12-28).** The *Game* field on the card, on its copy in the game channel
and under **Details** links to the official website of the game. The list is `WEBSITES` in
`services/game_websites.py`; aliases come from `data/games_seed.json`. Only an exact name or
alias counts, everything else stays plain text. Add the website there when a game joins the library.

**Announce Event (2026-12-20).** For active public events the event team (owner,
admins, Event Managers) finds **Announce Event** under **Organizer & Team**. The bot
prepares the text (description, time, voice channel, host, link to the card) as a
private preview in the Staff `server-log`; the server owner presses **Edit**, **Send**
or **Skip** exactly like release announcements (`services/bot_posts.py`). Send posts to
`#events`, next to the event card (since 2026-12-22; before that `#event-announcements`, which is no longer created). One preview per event session.

### Event calendar

**Event calendar (2026-12-21).** `services/event_calendar.py` keeps one pinned message in
the read-only `#📅・event-calendar` (EVENTS, first channel, directly above `#events`). On its first
sync with a running Event Manager the bot creates the channel in the mapped EVENTS
category, or adopts one of that name there (stored as `managed_channel:<guild>:event-calendar`;
two channels or one outside EVENTS stop with a manual-review reason, nothing is created).
The message lists every scheduled/active session of active public events for the next
14 days, grouped by day in server time. Since 2026-12-25 it is a layout message (Discord
Components V2): each event shows its title, then start as `<t:…:t>` (member's own time zone),
game and language flags, and in small print host, players, 🏆 official / 🎥 streamer / 🔁 weekly.
A **Details** button next to it opens the public card, where members join. At least nine events
fit (40 components per message); the rest becomes "…and N more in #events". The old text
message is edited in place. It syncs in the 30-second card loop and only edits the
message when the content changed (digest `event_calendar_digest:<guild>`). Mentions never ping.
`#streamer-schedule` stays the weekly streamer view.

**Discord server events (2026-12-21).** `services/discord_scheduled_events.py` mirrors every
active public event into Discord's own event list (guild-only scheduled event) at its next
session, in the same 30-second loop. Voice place set → voice entity in that channel; otherwise
an external event whose location is the public card link. The description carries game,
description and the card link. Sessions in progress or starting within 60 s are left alone;
afterwards the entry is edited to the next session (deleted and recreated if Discord refuses).
Ended, paused, private or deleted events lose their entry. Only IDs stored in
`discord_scheduled_event:<guild>:<token>` are edited or deleted; at most 5 writes per cycle.
Requires the optional **Manage Events** permission; without it nothing happens.

**Members who leave the server** are taken out of their events by the 30-second
event loop (`services/event_departures.py`), including departures missed while the
bot was offline. Only Discord's *Unknown Member* answer counts. Past attendance is
kept, and a host is never removed: staff decide what happens to the event.

See the [staging handoff](skills/event-manager-v2.md) for release dependencies
and manual acceptance. The sections below describe the retained V1 flow.

With Skill 0.1.2, **My Attendance** shows two weeks of scheduled sessions, with an
option for four weeks. Select a session to see its roster. **Save Attendance**
applies the whole draft. **Leave Event Permanently** confirms loss of private
chat access and keeps past attendance. **Switch Event** opens your owned and
joined events. Administrators can open **All Server Events**.

**Add Player** (since Event Manager 0.1.16, #551) makes the selected players event
members as soon as the event is saved: they are in every upcoming session, see the
event chat and get one best-effort private message that names the way out. The Skill
allows this only for the host or an authorized event manager and checks the player
limit. Pending invitations stay valid; adding an invited player turns the invitation
into membership. Invitations are still used with an older Event Manager, for imported
events and where players have to apply:

**Add Player** then creates a pending invitation. A best-effort DM points the
recipient to `/lfg invitations`, which also works when DMs are disabled.
With the direct-invitation contract, the notice links to the verified event
chat only after access and the current invitation generation are checked.
The organizer gets private aggregate results: Discord accepted (confirmed),
DM blocked by Discord (50007), other definitive rejection, not attempted
(e.g. unsynchronized access, stale identity or the existing 25-recipient
limit), or unconfirmed (e.g. response/receipt loss). Confirmed does not mean
the recipient read the message. Code 50007 does not prove a specific user
setting. The invitation remains saved regardless of DM outcome; never
resend an invitation solely because a DM is unconfirmed. The Host does not
retry an uncertain durable attempt or fall back to a public message.

**Staging acceptance (#597):** use fresh test invitations to a same-guild
non-admin member who permits DMs and a member who blocks them. Confirm the
organizer sees the private aggregate, the allowed recipient receives the
DM (direct link only if verified), a rejected DM is reported, and both can
use their authorized inbox/chat. Reopen or retry the already-saved event
without creating duplicate invites or DMs. Check skipped vs rejected if
access synchronization is pending; verify no public notification. Record
actual Discord outcomes, not member IDs or content. Offline tests alone
cannot confirm the live reason for the earlier missing DM.
**Remove Player** removes membership or revokes a pending invitation.
`/lfg default-reminder` sets a guild default for new drafts, initially 15 minutes.
Existing event settings and temporary voice-channel controls are separate.

- cogs/lfg.py: creation/preview/join/share UI, Discord role assignment, private text/voice, notifications, persistent views and scheduler.
- services/lfg_service.py: game eligibility, lookups, rendering and Europe/Berlin date parsing; ambiguous/nonexistent DST times are rejected.
- services/lobby_service.py: transactional host/member rules. BEGIN IMMEDIATE serializes final capacity/state checks.
- services/lobby_dashboard.py: event locks, canonical cards, reconciliation and ended-event cleanup.
- cogs/lobby_management.py: host management, participant actions and time proposals.
- database/db.py: lfg_events, lfg_event_members, lfg_event_messages, lfg_voice_notifications and lfg_time_proposals.

Discord cards display state; they are not membership/capacity authority.

## Lifecycle

New event creation exposes exactly **One-time Event** or **Recurring Event**.
Recurring creation opens seven independent Monday–Sunday buttons, requires at
least one weekday, and returns to the same draft before final preview/confirmation.
The first selected date must match a selected weekday; persistence rechecks this
before writing. Back discards weekday changes. Only the draft owner can edit it.
Daily/weekly/weekend/custom primary modes and new finite-end modal settings are
removed. Existing stored V1 frequencies and end conditions remain readable.

This is an interim creation UX improvement. It does not implement V2 persistent
event areas, full series editing or the legacy data cutover. See
[Event Manager V2 status](skills/event-manager-v2.md); V1 live acceptance remains
incomplete, and its materialization horizon limit is still an extraction blocker.

1. `/lfg create`, the managed Looking for Group button and the managed Community Events button all open the same event builder. Validate a future start, optional game, title, capacity and voice reminder; confirm before publishing.
2. Public events appear in the community/per-game flow. Private events use participant-restricted text and a share token/code. Public sharing links to Discord; private sharing can combine a server invite with an event access code.
3. Invitations and joins are distinct persisted states. Final join rechecks active status, private authorization, exclusions and capacity transactionally. Discord access and any required game-role assignment accompany the feature flow.
4. Hosts manage title/note/time/capacity/invites and remove participants through /lfg manage. Joined members can propose a new time; only the host decides. The host cannot simply leave their own active lobby.
5. The 30-second scheduler reconciles cards, creates/claims event voice near the configured lead time and records notifications. Rescheduling resets due-notification state; rescheduling after voice has opened is blocked.
6. Closing/completing and cancellation preserve a final card before cleanup. Cancellation keeps its existing admin override and notifies participants. Occupied voice is retained until empty; terminal cards/private resources are eligible for cleanup after 24 hours. The scheduler also handles overdue sessions.

Keep private tokens, invite codes, participant data and notification state in runtime storage; never log them as debugging context. Role/Discord delivery can fail after a DB transition; preserve retry/reconciliation state rather than recreating an event.

### Description of the private event chats

A private event chat is created with the internal marker `skill-resource:…` as
its channel description. As soon as its channel ID is stored, the bot replaces
the marker with *Private chat for this event. Plan, talk and meet up here.*;
existing chats get the text at their next refresh.

Ownership of a finished chat is its stored channel ID; the marker stays in the
database for the buttons and to find a chat whose creation was interrupted.
RC67 and later accept both descriptions. **A rollback to RC66 or older would
refuse these chats.** Code:
`services/event_chat_topic.py`.

## Validation

[test_lobby_management.py](../tests/test_lobby_management.py) and [test_stability.py](../tests/test_stability.py) cover transactional rules, concurrency and lifecycle behavior. For changes, exercise capacity races, unauthorized/stale actions, private joins, exclusions, rescheduling, missing cards, restart recovery and occupied-voice cancellation as relevant. Live multi-user/permission checks remain in [RELEASE_CHECKLIST.md](../RELEASE_CHECKLIST.md). The Community Events board is an additional entrypoint into this same event lifecycle; Tournaments and Giveaways remain separate informational boards until their own reviewed feature slices.


Public creation may mention the selected game's independent LFG opt-in role once; private events and dashboard refreshes never role-ping. Global Competitive/Casual and LFG Pings roles are not event dependencies. See [role preferences](ROLE_SETTINGS.md).


### Event discovery and participant access (owner clarification, 2026-12-04)

Public visibility controls discoverability and join eligibility, not permission to read the individual event conversation. The Host-owned Public Events board shows public event cards; the Event Manager's managed text area must deny `@everyone` access even for public events. Participants get explicit access; membership reconciliation removes the Host-managed grant on departure. Existing owned event channels are corrected in place by reconciliation, never recreated by name. Verify effective access for non-administrator nonparticipants and departed members, including any independently granted role/member overwrites; owner/admin Discord bypass is not proof of public exposure. Voice areas remain participant-only; since 2026-12-29 the room of a public event is visible to everyone, connecting is not. Private events do not publish public cards. The current patch does not change the generic public-area contract for other Skills or their permissions. Live acceptance is required.

### RC successor candidate: full departure and owner overview (pending release)

With the companion Event Manager departure candidate, **Leave Event** for a one-time event removes membership and future participation. For recurring events **Skip Session** only opts out of that occurrence; **Leave Event Permanently** removes membership and is available to the host too. The earliest remaining confirmed participant succeeds the host; pending invitations never become owners. Empty events are removed immediately, finished one-time events after 72 hours (five-minute scheduler cadence). History is retained internally. The trusted resource adapter retires only verified native event areas; imported/ambiguous areas require separate review. Exception (2026-12-23): when the area of a chat-off (for example deleted) event has lost its channel, verified by the channel list and its marker, the Host closes the area without creating or deleting anything. This behavior requires the compatible reviewed Skill and Host, not merely this documentation.

**Turned off (owner decision 2026-12-23):** one channel per owner is too many; the **My Events** button is enough. The loop now only retires existing bot-created `my-events` channels and creates none (`services/my_event_channels.CHANNELS_ENABLED`). Previous behaviour: a read-only private **my-events** channel appears under the mapped EVENTS category for each current owner of open events. One channel per owner lists all their own open events (up to 25 in the overview, all via /lfg manage). A future paused event counts as open. The existing 30-second projection loop creates, updates and retires channels, including after host transfer or restart. Only the owner and Host bot receive explicit access; Discord administrators inherently bypass channel permission restrictions. If no own open event remains, the verified managed channel is deleted. Ordinary participants alone do not get a channel. Uncertain creation or changed ownership fails closed, not by guessing a channel name. No new scheduler or independent event database.

**Languages and game (2026-12-24).** An event has a main language and optionally a second one, shown as flags. The host sets them under **Preview** → **Game & Language** (game, main language, second language), also when editing. The game list has pages (**Previous Games**, **Next Games**) and **Search Game** (name or alias); **Other Games** and **Party & Chill** are plain-text choices without a game role or game channel. The builder always shows both lines and says *Not set* while one is missing. Members see them on the card, in **Details**, in `#event-calendar`, `#streamer-schedule`, Discord's event list and in **Announce Event**. Host-only setting `event_languages:<guild>:<event>` (`services/event_languages.py`, the shared language list); the Event Manager Skill is unchanged. An official event without its own choice uses the languages of its organizer's streamer card; choosing *No language* hides the flag. The copy of a card in a game channel shows the state of the moment it was posted.

**Co-hosts and editing announcements (2026-12-20).** Title & Details has *Co-hosts (optional)* (up to three members). They appear with the organizer on the card, in Details and in Announce Event; they get no extra rights. After **Send**, the preview in `server-log` keeps **Edit Posted Message**, which edits the posted announcement in place. In the Edit form `@name` becomes a member link when the name is unique.
