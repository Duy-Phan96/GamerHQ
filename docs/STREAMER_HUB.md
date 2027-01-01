# Streamer Hub

## Streamer slots — a core GamerHQ promise (owner decision 2026-12-17)

**Why this matters:** a fixed, recurring slot in which a streamer plays *with* the
GamerHQ community is one of the main reasons streamers and members join GamerHQ.
Smaller streamers are approached with exactly this offer. Keep it working, simple
and visible; treat regressions here like launch blockers.

### The Streamer area (owner direction 2026-12-17, one release)

`/lfg streamer-hub-setup` (Manage Server) creates or repairs everything; it is
idempotent and reuses stored IDs (`services/streamer_area.py`):

| Resource | Who sees it | Purpose |
| --- | --- | --- |
| 🎥 **Streamer** role | — | Permissionless, below the bot. Also the reviewed role of **Join as a Streamer**. |
| 🎥 STREAMERS category | everyone | Holds the boards below. |
| `📅・streamer-schedule` (key `streamer-calendar`) | everyone (read-only) | Pinned weekly plan of all streamer slots with Join links. |
| `🎙️・streamer-cards` | everyone (read-only) | One [card](#streamer-card) per streamer with picture, links, games, live times, next planned lives and the next GamerHQ event. |
| `🎬・streamer-clips` | everyone reads, streamers and staff post | Clips from our streamers. GamerHQ posts only from streamers who turned on **Allow Clips** (*Edit Settings*). |
| `🛠️・streamer-setup` | streamers + staff (read-only) | One button per step of the own [Streamer Card](#streamer-card). |
| `📖・streamer-guide` | streamers + staff (read-only) | What streamers get, how to start, and the buttons **Set up Streamer Card**, **Request a Streamer Slot**, **Find Collab Partners** and [**Get Featured**](#get-featured). While the public website API is on also **Card on Website**: the streamer's own consent to show the card on the website, off by default ([public-api.md](public-api.md)). |
| `💬・streamer-lounge` (forum) | streamers + staff | Exchange about setup, tools, growth, collabs (tags). Pinned post with **Find Collab Partners** ([search cards](#collab-search-cards)) and one post *New Streamers* ([welcome](#welcome-for-new-streamers)). |
| 🔊 Streamer Lounge (voice) | streamers + staff | Fixed voice room. |
| ➕ Create Streamer Voice | streamers + staff | Joining opens an own temporary room that only streamers and staff can see. Same controls as every Create Voice room; deleted when empty. Code: `services/streamer_voice.py`, `cogs/voice.py`. |

`#streamer-events` was merged into `#events` on 2026-12-22 and is never created again; an existing one stays until the
owner uses **Archive Merged Channels**. `#streamer-guide` was part of that merge and is its own channel again since
2026-12-24 (owner): an existing channel is reused, an archived one stays archived and a new one is created.

A channel with the same name outside the category, or several of them, is reported
and never moved or duplicated. Once the area exists, the Twitch beta no longer
manages `#streamer-guide`.

### Flow

1. **Join as a Streamer** (owner 2026-12-31) in `#choose-your-roles` or `#applications`, or on the website: the member
   adds the link to their Twitch, YouTube, Kick or TikTok channel and gets the Streamer role at once, without a
   review. The link is already filled in on their Streamer Card. The team gets a message in `#staff-suggestions`
   with **Remove Role**; after that the member cannot join again until the team presses **Allow Again**. Setup binds
   the role automatically; `/applications configure` (Streamer) can change it and pauses joining. Applications sent
   before this change are still decided in their ticket. When the member leaves the server, the bot deletes the link,
   the draft, the note about a removed role, the team message, the Streamer Card and the collab search card; departures
   missed while the bot was offline are caught up within an hour. Code: `services/streamer_join.py`, `cogs/streamer_join.py`.
2. The streamer fills in the [Streamer Card](#streamer-card) in `#streamer-setup` (or with **Set up
   Streamer Card** in `#streamer-guide`) and presses **Request a Streamer Slot** (same form as Create an
   Event, titled *Request a Streamer Slot*: game, title, day/time/timezone, how
   often, description). A private request chat with the event team opens. See
   [event requests](EVENT_REQUESTS.md).
3. An Event Manager or admin presses **Create Event** in that chat. The builder
   opens prefilled (requester as member, *Official Event* type, public; a weekly request that names
   a day repeats on it). The team checks day and time, shown above the builder, and creates it.
4. The streamer becomes the host as soon as the event is created (since 2026-12-31; if that fails, the team
   uses **Assign Organizer**). Streamer role holders are eligible official organizers
   (`hosts/gamerhq/management_actor_authority.py`); the streamer then manages the
   event under **My Events → Official Events**. Streamers cannot create events
   directly.
5. Every 30 s the Host updates `#streamer-schedule` (`services/streamer_schedule.py`)
   and keeps the slot's public card in `#events`, like every other event card
   (`services/public_event_cards.py`). Mentions are suppressed.
   Flags show the languages from the streamer card (*Stream languages, main one first
   (max. 2)*) unless the event has its own choice under **Game & Language**.
6. Every slot has its own event chat and event voice (both on by default). There is no voice
   channel while nobody is there; the first join creates it, at any time and not only during a
   session. `#streamer-guide` promises this under *What you get*, so keep it true.

Not yet: running this setup from **Apply Template** (template follow-up) and a
`#guide` entry; both come with the release of the whole Streamer area.

Twitch live notices below remain a separate, optional beta.

### Streamer Card

Owner 2026-12-29. Code: `services/streamer_profile.py` (content, design), `services/streamer_setup.py` (pages),
`services/streamer_area.py` (posting), `cogs/streamer_setup.py` (buttons, renewal).

| Step | What it holds |
| --- | --- |
| **Edit Links** | Choose platforms in the list, then press **Edit Links** below it. Up to 12 platforms. A name is enough; only addresses of that platform are accepted. One of Twitch, YouTube, Kick or TikTok is required, one of them is the main stream |
| **Edit Games** | Up to 6, from the game library (pages, **Search Game**) or typed with **Other Game** |
| **Edit Live Times** | Weekdays with from/until. The time zone is under **Edit Settings** |
| **Edit Next Lives** | Single dates with a title for the next 25 days; **Cancel streams** also takes out one weekly date. The card shows the next 2 within the weekly times of 14 days, in the reader's time zone |
| **Edit Language** | Main and second language, the same list as for events |
| **Edit Bio** | Up to 300 characters |
| **Edit Settings** | Time zone, **Let Members Follow Me** (see below) and **Allow Clips**: GamerHQ may share clips of the streamer in `#streamer-clips` and on its own channels like YouTube and TikTok, as *Streamers on GamerHQ* (owner 2026-12-29). Off by default. A streamer who does not like a clip tells the team, and it is taken down. The card does not show this setting. The bot posts no clips itself |

- Until **Publish Card** everything is a private draft (`streamer_card_draft:*`). It needs a stream link, a game and a bio.
  Afterwards each change is on the card at once.
- **Next GamerHQ event:** the next public event the streamer runs as organizer or co-host, with **Open Event** to its card in
  `#events`. The event sync remembers it (`streamer_next_events:*`), the renewal below puts it on the card. Private events never appear.
- **Follow on GamerHQ** (owner 2026-12-30, replaces the follower roles): the button is on the card while the streamer has
  **Let Members Follow Me** on (**Edit Settings**, off by default) and the server-wide switch **Follow Streamers** is on. Followers
  get one private message per public event the streamer hosts, co-hosts or joins.
  Only streamers can be followed (`services/member_follows.py`). It does not announce Twitch streams.
- One button per link. **Follow on …** opens the profile; no platform lets a bot follow for a member.
- Every 10 minutes posted cards are compared with their content: past streams leave, a new name or picture appears.
  Unchanged cards cost no Discord call. A card deleted by the team comes back only when the streamer saves again.
- The plain fields `link`, `games`, `when` and `about` are derived from the steps for the website, collab cards and Get
  Featured. Saving on the website changes only what differs there. A new `when` text replaces the live times.

### Collab search cards

Owner 2026-12-23/24: streamers of similar size find each other for joint projects. The card offers 1 to 4 weeks, longer or flexible (longer since 2026-12-31).
Code: `services/streamer_collab.py`.

1. A streamer with a Streamer Card presses **Find Collab Partners** in `#streamer-guide` or the pinned `#streamer-lounge` post and
   fills in team size (2, 3, 4, 5 or more), length, the stream language of the project (one or two, suggested
   from the Streamer Card), games and the idea with times and usual viewers. The link comes from the Streamer Card.
2. The bot posts the card in `#streamer-lounge` with the tag *Collab*. Filter the forum by that tag to see all
   cards. Only streamers and staff see them; they are not in the website API.
3. Other streamers press **I'm Interested** (again to withdraw). The searching streamer is pinged once per
   person, and everyone plans in the post.
4. **Find Collab Partners** again edits the own open card in place (one per streamer). **Close Search** (searching
   streamer or staff, asks first) ends it; the post stays so the team can keep talking. If the searching streamer
   left or lost the role, the next **I'm Interested** closes the card.

No expiry date and no project channel. State is in `settings` (`streamer_collab:*`, `streamer_collab_post:*`).
After the release: **Apply Template**, which updates the pinned post.

### Welcome for new streamers

Owner 2026-12-24. Code: `services/streamer_welcome.py`, `cogs/streamer_welcome.py`.

When a member gets the Streamer role (accepted application or given by hand), the bot welcomes them in the post
*New Streamers* in `#streamer-lounge` and points to `#streamer-guide`. Once per member; only the new streamer is pinged.
Streamers who already have the role get no late welcome. **Apply Template** creates the post; if it is deleted, the next
welcome creates it again. A role given while the bot is offline gets no welcome.

### Invite link per streamer

Owner 2026-12-28. Code: `services/streamer_invites.py`, `cogs/streamer_invites.py`. **Off by default.**

- An administrator opens `/streamer-invites` and presses **Turn On**. The streamer guide then has the button **My Invite
  Link**: every streamer gets one own link that never expires. **Turn Off** hides the button; the links keep working.
- `/streamer-invites` shows the team (Staff roles) how many new members came through each link, how many are still here after 7 days,
  how many left and how many are in their first 7 days. Numbers only, never who joined. Streamers do not see the numbers.
- Discord does not tell a bot which link was used, so GamerHQ compares the use counters after each join. Members who return
  and bots do not count. Joins while the bot was offline count as *not followed up*. If two people join through different links in the same second, the totals are right,
  but the 7-day result may go to the other link.
- **Stored:** totals per week (Berlin time) in `settings`, and the member ID until the member leaves, at most 7 days. **Turn Off** deletes
  the open IDs. No database migration.
- **Permissions:** Manage Server (to read the counters) and Create Invite, both part of the Core install. The link leads to the rules channel.
- Members have their own, separate [friend links](FRIEND_LINKS.md).

### Get Featured

Owner 2026-12-24. Code: `services/streamer_reach.py`.

- Streamers never have to mention GamerHQ on stream. Who wants more reach presses **Get Featured** and chooses what
  GamerHQ may do: show the stream on the GamerHQ Twitch, post clips on GamerHQ TikTok and YouTube, or both.
- A private chat with the event team opens, so the consent is in writing. It needs a Streamer Card (for the link) and the
  mapped Event Manager role. One open request per streamer, one per day, three per week, separate from slot requests.
- The bot itself streams and posts nothing.
- **Active since the owner gave the links (2026-12-24):** they are in `data/support/gamerhq_channels.json`. Without a Twitch
  link that choice is missing; without any link the button and its text are hidden. Then **Apply Template**.
  The guide only names the platforms; the links are in `#vote-for-gamerhq` under [Follow us](SUPPORT_AREA.md) (owner 2026-12-24).
- Later, separate topic: how the team shows or joins a stream technically (OBS).

---

## Twitch live notices — hidden beta

The beta connects an approved Discord streamer to a verified Twitch account and
posts a fixed live notice in the persisted `stream-updates` channel. It is disabled
by default. No public profiles, choose-streamers directory, follower/ping roles,
custom message, target selector, analytics or other platforms are active.
Follower roles were removed on 2026-12-30
([details](SERVER_STRUCTURE.md)). Legacy profile/area data is retained. Existing area/channel/voice commands remain
staff-only, including when the Twitch beta is disabled. Legacy
profile creation/following is disabled; setup/profile entry points open the beta.

## Flags and authorization

```dotenv
STREAMER_HUB_ENABLED=false
STREAMER_ROLE_SELECTION_ENABLED=false
TWITCH_CLIENT_ID=
```

The first flag gates OAuth, controls, workers and public notifications server-side.
The second independently permits future Streamer self-selection in Optional
Settings. Leave both false in production. Existing platform/profile choices are
unchanged. No Twitch credentials are required when disabled; enabled startup
requires a client ID. Staff may manually assign the existing **🎥 Streamer** role.
Owner repair reuses/persists a safe role ID and refuses ambiguous or privileged
role candidates. The bot must be above this zero-permission role.

Every connection/confirmation and live post rechecks current Discord membership:
the configured guild, approved Streamer role or staff/owner access. An unauthorized
attempt receives: “This feature is currently available to approved GamerHQ
streamers.” Hidden controls are not the authorization boundary.

## OAuth and private storage

Use a Twitch Developer **Public** client with the official
[Device Code Grant](https://dev.twitch.tv/docs/authentication/getting-tokens-oauth/#device-code-grant-flow).
Discord is the input interface; GamerHQ has no public web UI/callback. This flow
lets an approved member authorize in a browser without adding a public endpoint.
Only `TWITCH_CLIENT_ID` is used; no client secret or redirect environment variable
is needed for this public-client flow. No Twitch scopes are requested: online and
offline EventSub subscriptions use a user token without additional permissions.

Click **🟣 Connect Twitch** in the managed guide. The private Discord response
contains Twitch's activation link. Never share it. GamerHQ polls only this short
OAuth transaction at Twitch's interval (minimum five seconds, slow-down honored,
maximum ten minutes). Once authorized, it validates client/account identity and
asks the same Discord member to confirm the displayed Twitch account. Confirmation
is single-use, expires after three minutes and is tied to the current random
attempt, guild and Discord user. Roles are checked again. Old/replaced attempts
and confirmations from other users fail. No callback is exposed, so browser
callback CSRF state is inapplicable; the device transaction and Discord-bound
confirmation provide the binding. A restart cancels uncompleted authorization.

`twitch_connections` stores guild/Discord/Twitch IDs, login/display name,
connection/update time, notification flag, live state, subscription IDs and the
access/refresh tokens required for EventSub recovery. It uses the existing private
SQLite volume, **not source files**. Tokens are not encrypted by this application;
protect the runtime directory and backups as secrets (existing VPS mode 700,
private .env mode 600). Never upload a runtime DB or log OAuth responses/links.
A Twitch account cannot be silently linked to another Discord account; uniqueness
constraints reject duplicates/replacement. Disconnect the prior connection first.

Token identity is validated on startup and at least every hour (55-minute interval).
Tokens refresh before expiry and rotated refresh tokens are persisted immediately.
Public-client refresh tokens are single-use and expire after 30 days of inactivity;
long downtime or revoked authorization may require reconnection. A crash between token rotation and its SQLite save also requires reconnection. Permanent auth
failure disables notifications and is reported by health. Connection recovery uses
[validation](https://dev.twitch.tv/docs/authentication/validate-tokens/) and
[refresh](https://dev.twitch.tv/docs/authentication/refresh-tokens/) endpoints.

## EventSub and delivery

[EventSub WebSockets](https://dev.twitch.tv/docs/eventsub/handling-websocket-events/)
fit the existing outbound-only Docker service. Each connected user has a dedicated
socket and two subscriptions: `stream.online` and `stream.offline`. Subscription
IDs are persisted for inspection; desired subscriptions are reconstructed from
persisted connections after process restart. A Twitch reconnect URL is restricted
to its secure EventSub host; subscriptions transfer without being created again.
Keepalive loss/network failures reconnect with bounded exponential backoff.
No aggressive stream polling or new dependency is added (existing aiohttp is used).

A current stream lookup happens on online events and connection/reconnection
recovery. This compensates for Twitch's lack of missed-event replay while a
session is still live. Streams entirely within downtime are not replayed. Stale
online session IDs and offline timestamps are ignored. Offline updates only the
private state; existing Discord notices remain.

The fixed notice is:

```text
# 🔴 {streamer} is live!

**{title}**

🎮 {game}

[ 🟣 Watch on Twitch ]
```

Missing title/category lines are omitted. Mentions are disabled and text escaped.
The button URL is built from the verified Twitch login, never a user-entered URL.
No channel selection, custom templates or pings exist. The only target is
`managed_channel:<guild>:stream-updates`; absent mapping means no post.

`twitch_live_deliveries` has a unique Twitch user/session key, stores channel,
start time, status and Discord notification ID. An atomic claim is written before
sending. Concurrent events, restarts and disconnect/reconnect cannot send twice
for a claimed session. As with deal replies, this is **at most once**, not guaranteed
delivery: a crash/timeout after reservation may omit a notice. An uncertain claim
is retained, never automatically retried. Do not clear claims to force a replay.

**Disconnect Twitch → Confirm Disconnect** cancels pending OAuth/listeners, removes
the account and tokens locally and attempts Twitch token revocation. Closing the
socket removes its session subscriptions. Local disconnection remains effective
if remote revocation is unavailable. Delivery claims and old notices remain;
Discord roles and legacy profiles are not removed.

## Managed resources and rollout

Explicit `/server reconcile`, then `/server repair` (preview and confirm) applies the hidden/enabled policy. Startup does
not create streamer channels. When disabled, confidently managed guide/commands,
updates and choose-streamers are staff-only, and the guide has no Connect controls.
When enabled, stream-updates is public read-only; guide/commands are available to
approved Streamers and staff; choose-streamers remains staff-only/inactive.
Existing IDs/history/pins are preserved. No replacement choose-streamers is created.

Legacy guide/directory/command channels reuse their stored channel ID where available,
or are adopted through their stored bot-owned managed-message reference and known heading. The old generated updates
channel can be migrated within that verified guide's category if unambiguous and
not explicitly private. Unknown/ambiguous candidates are preserved and reported
for ownership review, never overwritten or duplicated. Unrelated category children
and custom channels are untouched. A managed guide message updates in place using
the existing pinned-message helper; repeat repair does not duplicate the pin.

Health is read-only: disabled beta yields one informational entry. Enabled checks
cover role, fixed channel mapping, client configuration, service initialization and
readable persistence; revoked connections warn. Health does not prove Twitch/Discord
live delivery. Live acceptance remains a separate Dev-server step.

## Future Dev-server acceptance (not production activation)

1. Register a separate Public Twitch Developer application; record its client ID
   only in the private Dev environment. If the registration console requires a
   redirect placeholder, it is unused by Device OAuth; no callback server is run.
2. Use a separate Discord bot/guild and SQLite volume. Set its existing `GUILD_ID`;
   set `STREAMER_HUB_ENABLED=true`, keep `STREAMER_ROLE_SELECTION_ENABLED=false`.
3. Restart the Dev bot; run `/server reconcile`, then `/server repair` (preview and confirm), then `/server health`.
   Resolve any ownership review before continuing. Manually assign 🎥 Streamer.
4. Connect through streamer-guide and confirm the correct account. An ordinary
   member and a second user's confirmation must be denied.
5. Go live: one stream-updates notice, correct title/category/button, no ping.
   Restart while live: no duplicate. Go offline: no new public post. Start a new
   session: one new notice. Disconnect: no subsequent notices.
6. Keep production flags false until a separate owner-approved release/activation.

The [VPS deployment](../DEPLOY.md) stays unchanged: one bot instance, persistent
SQLite volume, outbound HTTPS/WSS 443, no additional listening port or reverse proxy.
Offline tests mock Twitch/Discord; no live OAuth or stream delivery is claimed.
