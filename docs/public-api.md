# Read-only API for the public website

`hosts/gamerhq/public_api.py` serves the public website (`gamerhq-web`). It is a
separate listener from the [Host Web API](web-api.md), which is administrative and can
write. The two share no port, secret or route.

```text
Browser → gamerhq-web server → private network → GamerHQ public API
```

The browser never calls this API. The website server holds the secret and caches answers.

## Configuration

Disabled by default. Restart the bot after a change.

| Variable | Meaning |
| --- | --- |
| `GAMERHQ_PUBLIC_API_ENABLED` | `true` starts the listener |
| `GAMERHQ_PUBLIC_API_HOST` | Bind address, default `127.0.0.1` |
| `GAMERHQ_PUBLIC_API_PORT` | Port, default `8081` |
| `GAMERHQ_PUBLIC_API_SECRET` | 32+ random characters, different from `GAMERHQ_WEB_API_SECRET` |
| `GAMERHQ_PUBLIC_API_CLIENT_ID` | Application ID of the website's Discord sign-in, set by `deploy/website/sign-in.sh`. Empty: `/public/v1/me` does not exist |
| `GAMERHQ_PUBLIC_API_MEMBER_WRITES` | `true` lets signed-in members change their own profile, join events and send requests, set by `sign-in.sh TARGET edit-on`. Default off: the listener only reads |

Do not publish the port to the internet. In a container, loopback is only reachable from
inside that container. The owner switches the API on with `deploy/website/bot-api-staging.sh`
or `bot-api-production.sh`, which set all values and test the private connection: [WEBSITE_SERVER.md](WEBSITE_SERVER.md).

## Routes

Every request needs `Authorization: Bearer <GAMERHQ_PUBLIC_API_SECRET>`. Only GET and
HEAD exist, except for the [member profile](#member-profile) and
[applications without membership](#applications-without-membership). All data belongs to the server in `GUILD_ID`. Answers are cached for 30 seconds.

`GET /public/v1/events`: public sessions of the next 14 days, the same list as
`#event-calendar`. `available` is `false` while the Event Manager is not running events.

```json
{
  "available": true,
  "days": 14,
  "events": [
    {
      "title": "Friday Night",
      "game": "Rocket League",
      "languages": ["en", "de"],
      "startsAt": "2027-01-08T19:00:00Z",
      "players": 5,
      "capacity": 8,
      "recurring": true,
      "official": true,
      "streamer": false,
      "minutes": 120,
      "repeat": {"weekdays": [4], "timezone": "Europe/Berlin", "lastDate": null}
    }
  ]
}
```

`game` and `capacity` can be `null`. `languages` holds at most two codes from
`services/event_languages.py`, the main language first; an empty list means none is set, so show no flag.
`minutes` is how long the session is planned. `repeat` is `null` for one-time events; otherwise `weekdays` are the days in
`timezone` (0 is Monday) and `lastDate` is the last day of the series (`YYYY-MM-DD`) or `null` when it has no end.

`GET /public/v1/past-events`: public sessions that ended in the last 60 days, newest first
(`services/website_past_events.py`). Same fields as above without `minutes` and `repeat`, one entry per session, never names or IDs.

- Only sessions with at least one person besides the host signed up. Who really came is not stored: `players` is the
  number of people signed up at the end, counted as in `/public/v1/events`.
- Cancelled sessions, private events and events someone deleted are missing. One-time events stay in the list although
  the Event Manager retires them three days after they end.
- `title`, `game` and `capacity` are those of that session; `languages`, `official` and `streamer` are the event's current ones.
- `available` is `false` while the Event Manager does not run the events.

`GET /public/v1/games`: games members can currently choose, sorted by name.

```json
{"games": [
  {"name": "Minecraft", "tags": ["Sandbox", "Survival"], "players": 17,
   "platforms": [{"name": "PC", "players": 11}], "alsoPlay": [{"name": "Overwatch 2", "players": 8}]},
  {"name": "Osu!", "tags": ["Rhythm"]}
]}
```

`players` (members who chose the game now, no bots), `platforms` (their platforms) and `alsoPlay` (up
to 5 other games they chose) exist only for games with at least 8 players. Below that all three fields
are missing, so nobody can be recognised. Platforms and other games with fewer than 3 of these players
are left out; the lists can be empty. Highest number first, no names or IDs (`services/website_games.py`).
A member can have several platforms and games, so the numbers do not add up to `players`.

`GET /public/v1/me`: the signed-in member's own progress, the same numbers as
**My Progression**. Also needs `X-Discord-Access-Token`, the token from the member's
sign-in on the website (scope `identify`). The bot asks Discord whose token it is and
refuses tokens of other applications. There is no way to ask for another member, and
the website secret alone reads nobody's progress. The numbers are not cached; a confirmed
sign-in is remembered for 60 seconds (by a hash of the token, in memory only).

```json
{
  "member": true,
  "level": 13,
  "totalXp": 9200,
  "levelXp": 200,
  "levelXpNeeded": 1300,
  "rank": {"name": "Gold III", "level": 13},
  "nextRank": {"name": "Gold II", "level": 15},
  "sources": [{"label": "🎙️ Voice", "xp": 6000}],
  "achievements": [{"name": "First Steps", "times": 1}]
}
```

`{"member": false}` means the person is not in the server. `levelXpNeeded` is `null` at
the maximum level, `rank` and `nextRank` can be `null`.

`GET /public/v1/leaderboard`: the 100 members with the most XP among those who chose **My Progression →
Show Me on the Website** and confirmed, whatever their rank (`services/website_leaderboard.py`, owner
2026-12-25). Only current members, no bots. Nobody else is listed, also not without a name.

```json
{"entries": [{"place": 1, "name": "Example", "level": 13, "rank": "Gold III", "totalXp": 9200}]}
```

`place` counts only the listed members; equal XP shares a place. `rank` can be `null`.

`GET /public/v1/streamers`: streamer cards, sorted by name. Only current members with the
Streamer role who pressed **Card on Website** in `#streamer-guide` and confirmed.

```json
{"streamers": [{"name": "Example", "link": "https://twitch.tv/example", "games": "Rocket League", "when": "Wed, 8 PM CET", "about": "Relaxed ranked games.", "languages": ["en"],
  "links": [{"platform": "twitch", "name": "Twitch", "url": "https://twitch.tv/example"}], "gameList": ["Rocket League"],
  "liveTimes": [{"days": [2], "start": "20:00", "end": null}], "timeZone": "Europe/Berlin",
  "nextStreams": [{"startsAt": "2026-12-30T19:00:00Z", "endsAt": null, "title": null}],
  "events": [{"title": "Friday Night", "startsAt": "2027-01-08T19:00:00Z"}]}]}
```

The second part (since 2026-12-29) is the structured form of the first: `days` 0 is Monday, `start` and `end` are in
`timeZone`, which is `null` without live times. `nextStreams` holds at most five.
`events` are the public GamerHQ events of the next 14 days with this streamer as host or co-host, title and time as in
`/public/v1/events`. Empty without one, and while the Event Manager is not running events. Private events never appear.

`GET /public/v1/news`: the last 20 announcements, newest first (`services/website_news.py`). Only
posts the owner sent through the bot to `#announcements`; the bot reads them from Discord, so an
edit or a deletion there counts here too. Posts written by hand and the staff-only technical part
are not included.

```json
{"news": [{"id": "release-1.0.0-beta.2-rc59", "title": "🎮 GamerHQ update", "text": "**New:** read #guide.", "publishedAt": "2026-12-24T19:00:00Z", "editedAt": null}]}
```

`text` is Markdown (bold, lists, links). Channel and role mentions are names, members are always
"a member", times are UTC. A leftover `{channel-name}` in an old post becomes the name of today's channel. `id` stays the same after an edit.

`GET /public/v1/achievements`: all visible achievements, and the hidden ones found so far, the most common first (`services/website_achievements.py`).
No names of members, IDs or dates (owner 2026-12-24).

```json
{"total": 60, "hidden": 24, "discovered": 1, "discoveries": [{"name": "Test Find", "xp": 25, "percent": 2.5}], "achievements": [{"name": "Chatterbox", "description": "Earn chat XP 1,000 times.", "category": "Community", "xp": 150, "percent": 12.0}]}
```

`percent` has at most one decimal and is the share of everyone on the server now, without bots, also counting people who
never earned XP. `total` counts all achievements, `hidden` the hidden ones among them, `discovered` those a current member
has. The other hidden ones are only counted, and the answer never says how to get one. `achievements` holds the enabled ones
that are not hidden, GamerHQ Legend included, in the order of the catalogue; hidden ones never appear there, found or not.
`name`, `description` and `category` are the same texts as in [`/public/v1/me/achievements`](#member-achievements).

`GET /public/v1/pulse`: community totals of the last 7 days (`services/website_pulse.py`). Numbers
only, never names or IDs; bots do not count.

```json
{"days": 7, "voiceHours": 36, "achievements": 14, "events": 2, "games": [{"name": "Minecraft", "players": 17}]}
```

| Field | Counts |
| --- | --- |
| `voiceHours` | Full hours of all members together, from the same windows as Voice XP (10 minutes by default): time with at least one other person, not in the AFK channel and not deafened. Time alone and unfinished windows are not stored, so the real time is a little higher. `null` while Voice XP is off or Progression does not run |
| `achievements` | Achievements members unlocked for the first time, hidden ones included as a number. Repeats are not counted |
| `events` | Public event sessions that ended, with at least one person besides the host signed up. Who really came is not stored. `null` while the Event Manager does not run the events |
| `games` | Up to 5 games of the library, by members who chose them now; empty when nobody has chosen one |

Members online are not included: the bot has no Discord presence permission, and Discord's own count includes bots.

`GET /public/v1/deals`: running deals staff posted with `/deals`, newest first, at most 50 (`services/website_deals.py`).
Not included: giveaways, Amazon deals (left out for now) and posts of other bots, which the bot does not store.

```json
{"deals": [{"id": "0f3a…", "title": "Mouse", "category": "Mouse & Keyboard", "partner": "Instant Gaming", "price": 10.0, "regularPrice": 40.0, "currency": "EUR", "discount": 75, "note": null, "url": "https://…", "image": null, "postedAt": "2027-01-15T08:00:00Z", "endsAt": "2027-01-31T23:00:00Z"}]}
```

`category` is one of `Games`, `Anime`, `Headsets`, `Mouse & Keyboard`, `Controllers`, `Monitors`, `PC Parts`. `price` is the
price when the deal was posted and `null` for imported links; `discount` is in percent. A deal disappears after `endsAt`,
without an end 14 days after `postedAt`, and when its post is deleted in Discord while the bot is running.
Deals staff marked 18+ (`adults_only`), and deals posted before that mark existed, are never in the answer (owner 2026-12-31: the app is rated 12).
There is no field or parameter for them, so nothing has to be filtered. They stay visible in Discord.
**Every place that shows `url` must label it** with `Anzeige · Ad` and the sentence about the commission ([PARTNERS.md](PARTNERS.md)).

### Member profile

Only with `GAMERHQ_PUBLIC_API_MEMBER_WRITES` (`hosts/gamerhq/member_api.py`). Every request
also needs `X-Discord-Access-Token`, like `/public/v1/me`, and changes only the member that
token belongs to. No route accepts a member ID. The bot uses the services behind the Discord
buttons, so roles, member card and game chats follow as usual. Members who have not
accepted the server rules, or are timed out, are refused as in Discord. At most 20 changes
per member and minute.

Reads use a sign-in Discord confirmed within the last 60 seconds and the bot's live member list.
Every change asks Discord again for both, and so do the member's reads in the 10 seconds after it,
so a reload right after saving shows the new choice.

| Route | Body | Same as in Discord |
| --- | --- | --- |
| `GET /public/v1/me/profile` | | Current choices: `games` (with `url`, the game's own channel if the member can open it, otherwise `null`), `groups` (platforms, hobbies, notifications, content, age, gender), `texts`, `leaderboard` |
| `PUT /public/v1/me/games` | `{"add": ["12"], "remove": []}` | Choose Your Games |
| `PUT /public/v1/me/options` | `{"add": ["pc"], "remove": ["hobby-music"]}` | Profile Settings; a new age or gender replaces the previous one |
| `PUT /public/v1/me/texts` | `{"about": "", "interests": "", "lookingFor": ""}` | Update Profile, then the member card is refreshed |
| `PUT /public/v1/me/leaderboard` | `{"visible": true}` | Show Me on the Website: the own name, rank, level and total XP on the public leaderboard. The website must say first that everyone on the internet can see it and that under 16 a parent has to agree |

Success is `{"saved": true}`. Extra error codes: `400 invalid`, `400 too_long`,
`403 not_a_member`, `403 rules_first`, `403 timed_out`, `409 changed` (reload the profile),
`429 too_many`. A `503` during a change means Discord did not confirm it: read the
profile again before repeating.

### Private messages of the bot

`GET /public/v1/me/messages`: the switches this server offers right now, each with the member's own choice.
A topic that is off on the server is missing; the list can be empty. **DM Reminder** stays in
[`me/events`](#member-events).

```json
{"messages": [{"key": "new-events", "on": false}, {"key": "giveaways", "on": true}]}
```

`PUT /public/v1/me/messages` with `{"key": "new-events", "on": true}` answers `{"saved": true}`.

| `key` | Meaning | Until the member chooses |
| --- | --- | --- |
| `new-events`, `giveaways`, `gaming-news`, `gaming-deals` | The bot writes privately about this topic ([details](MEMBER_MESSAGES.md)). `false` deletes the choice | off |
| `say-hi` | **Say Hi** on the member card. Frozen since 2026-12-30, never in the list | on |
| `let-follow` | **Let Members Follow Me**, only listed for streamers; `false` removes all followers | off |

An unknown key answers `400 invalid`, a switch the server does not offer `409 changed`. The website must say
that gaming deals are advertising before the member switches them on.

### Member events

Same switch, sign-in and limits as the profile (`hosts/gamerhq/member_events.py`). The Event
Manager decides; then chat, access and event card follow as after a button in Discord.

`GET /public/v1/me/events`: open sessions of the next 28 days: all public ones, plus private ones
only of events the member belongs to or takes part in.

`url` is the event card in Discord, the same for every session of an event. It is `null` while there is no
card: private and paused events, or a card the bot is still posting. The public `/public/v1/events` does not have it.

`hosts` and `playerNames` are server display names, so the website can filter by them. They exist only
here for signed-in members, never in the public `/public/v1/events`. `hosts` has the organizer first,
then the co-hosts, as on the event card in Discord. `playerNames` holds only players with a card in
[Member cards](#member-cards), sorted by name; whoever hides that card disappears here at once.
`players` stays the full number, so it can be higher than the number of names. Both lists can be empty,
and there are no member IDs. Two members can have the same name.

```json
{
  "available": true,
  "reminders": true,
  "invitations": [{"event": "9f…", "revision": 4, "title": "Raid", "needsApplication": false}],
  "sessions": [{
    "event": "1c…", "start": 1798398000, "startsAt": "2026-12-27T19:00:00Z", "minutes": 120,
    "url": "https://discord.com/channels/1/2/3",
    "title": "Friday Raid", "game": "Destiny 2", "languages": ["en"], "description": "", "players": 3, "capacity": 6,
    "playerNames": ["Luna", "Nova"], "hosts": ["Example"],
    "recurring": true, "official": false, "streamer": false, "public": true, "paused": false,
    "host": false, "member": false, "joined": false, "needsApplication": false
  }]
}
```

| Route | Body | Same as in Discord |
| --- | --- | --- |
| `PUT /public/v1/me/events` | `{"event", "start", "action"}` | `join`: **Join** on the card (a public weekly event registers for all sessions). `leave`: **Leave** (skips one session of a weekly event, ends a one-time event for this member). `leave-event`: **Leave Event Permanently** |
| `PUT /public/v1/me/invitations` | `{"event", "revision", "accept"}` | Event Invitations |
| `PUT /public/v1/me/reminders` | `{"on": false}` | **DM Reminder** |

Success is `{"saved": true}`. `"pending": true` in it is the normal answer: the choice is saved and
`GET /public/v1/me/events` already shows it; event chat, access and event card follow within seconds.
Show it as done, not as a warning. Extra error codes, all `409`: `full`, `paused`, `application` (apply in Discord),
`host` (a host leaves in Discord, because the event is handed over or removed), `events_off`, `changed`.

### Member requests

Same switch, sign-in and limits (`hosts/gamerhq/member_requests.py`).

`GET /public/v1/me/requests`: the member's last 20 tickets (type, subject, status, link to the
private chat while the member can open it) and suggestions (title, status), the team positions
that are open (`applications`), whether event ideas are possible (`eventRequests`), and
`streamer`: `{"open", "joined"}`, whether members can join as a streamer and whether this member already is one.

`PUT /public/v1/me/requests` with `{"kind", "fields"}`, every field as text:

| `kind` | `fields` | Same as in Discord |
| --- | --- | --- |
| `support` | `subject`, `text` | Create Support Ticket, with the text as its first message |
| `event` | `title`, `game`, `schedule`, `rhythm`, `description` | Create an Event |
| `application` | `position`, `motivation`, `contribution` | Apply as … |
| `suggestion` | `title`, `idea`, `reason` (can be empty) | Submit Suggestion |
| `game` | `name` | Suggest Game |
| `streamer` | `link` | Join as a Streamer: gives the Streamer role at once |

Tickets answer `{"saved": true, "existing": false, "url": "https://discord.com/channels/…"}`.
`existing: true` means the member already has such an open ticket and the new text was **not**
sent. Extra error codes: `409 game_exists`, `409 closed` (position), `409 not_ready` (staff has to
finish the setup), `429 wait` (one event idea per day, three per week).

`streamer` (owner 2026-12-31) needs no team decision. `existing: true` means the member already was a streamer, `url`
leads to `#streamer-setup`. Codes: `400 invalid_link` (only Twitch, YouTube, Kick and TikTok), `409 closed`,
`409 removed` (the team took the role away), `409 not_ready`. Visitors who are not on the server join it first: Discord
only gives roles to members. The position `STREAMER_APPLICATION` in `application` still works as an application with a
team decision until the website uses `streamer`; do not offer both.

### Applications without membership

Part of the member switch (`hosts/gamerhq/open_applications.py`), but off until the owner confirms
`/applications website`. Until then both routes answer `404 off`: show only the way through Discord.
Members keep using `me/requests` and get their private chat.

`GET /public/v1/applications`: `{"applications": [{"position", "label", "question"}], "streamer": {"open"}}`. `streamer.open`
says whether members can join as a streamer (after sign-in, through `me/requests`). `applications` has open positions only,
the same form as in `me/requests`.

`PUT /public/v1/applications` with `{"position", "motivation", "contribution", "email"}`, all text; `email`
can be `null`. The contact is the address, the account behind `X-Discord-Access-Token`, or both. That
account does not have to be on the server. At most 250 characters per answer and 254 for the address.

Success is `{"saved": true}`. Error codes: `400 contact_missing` (no sign-in and no usable address, or a
mistyped one), `400 invalid`, `400 too_long`, `403 sign_in_required` (a token was sent, but Discord does not
confirm it), `409 closed`, `409 not_ready`, `429 too_many`, `503 unavailable` (not saved for certain).

`too_many` means the same contact applied for the same position within a day, or the whole server got 10
applications in an hour or 30 in a day. The bot cannot tell visitors apart, so **the website has to limit
requests per visitor**; otherwise one script can use up the limit for everyone.

The address is not confirmed and the bot never writes to it. The application exists only as one message
in a private staff channel. It is deleted there by hand or after the number of days the owner set.

### Member achievements

`GET /public/v1/me/achievements`: the member's own collection, the same as **My Achievements** in
Discord (`hosts/gamerhq/member_achievements.py`): `{"total", "earned", "hidden", "achievements":
[{"name", "description", "kind", "category", "unlocked", "times", "percent", "progress", "unlockedAt"}]}`.
`hidden` only counts the undiscovered hidden ones; their names are never sent. `progress` is
`{"current", "target"}` for a locked achievement with a counter, otherwise `null`. `percent` is the
share of current members without bots who have it, or `null` if it is not known; it can be a minute old. `unlockedAt` is the
UTC time of the first unlock, or `null` when it is locked or older than the stored dates.

### Dailies and XP history

The member's own numbers, the same as **My Dailies** and **Recent XP** in Discord
(`hosts/gamerhq/member_progress.py`). Never cached.

| Route | Answer |
| --- | --- |
| `GET /public/v1/me/dailies` | `{"resetAt", "tasks": [{"key", "label", "value", "goal", "unit", "done", "xp"}], "bonus": {"xp", "done"}}`; only `{"tasks": []}` while Dailies are off. `unit` is `""` or `"min"` |
| `GET /public/v1/me/xp-history?page=0` | `{"page", "more", "entries": [{"at", "source", "xp"}]}`, newest first, up to ten awards per page. `source` is the same label as in `sources` of `/public/v1/me`. A page that is not a number answers `400 invalid` |

### Friend links

The member's own invite link and its numbers ([rules](FRIEND_LINKS.md), `hosts/gamerhq/member_invite.py`). Never cached.

`GET /public/v1/me/invite`:

```json
{"available": true, "url": null, "joined": 0, "stayed": 0, "open": 0}
```

`available` is `false` while the server has friend links switched off; hide the area then. `url` is `null` until the member
asks for a link, and again if the link was deleted in Discord. `joined` counts everyone who came through the link, `stayed`
those still here after 7 days, `open` those in their first 7 days. People who left make up the rest, together with joins the bot missed.

`PUT /public/v1/me/invite` with `{}` creates the link and gives the same answer; asking again changes nothing.

| Answer | Meaning |
| --- | --- |
| `400 invalid` | The body is not `{}` |
| `409 not_open` | Friend links are switched off |
| `409 links_full` | The server has no room for another link; existing links keep working |
| `503 unavailable` | Discord did not create the link; try again later |

### Month in review

`GET /public/v1/me/month?month=2026-12` (`services/website_month.py`): the member's own calendar month in Berlin
time. Never cached. The running month gives the numbers so far. A missing, malformed or future month answers `400 invalid`.

```json
{"month": "2026-12", "voiceMinutes": 1240, "events": 3, "xp": 4200}
```

| Field | Counts |
| --- | --- |
| `voiceMinutes` | Time in voice with at least one other member, outside the AFK channel, in full windows of 10 minutes as for voice XP. A shorter rest is not counted |
| `events` | Sessions, public or private, that took place with the member and at least one other person signed up, by their start. The bot does not check who really came |
| `xp` | All XP of the month, the same awards as in the XP history |

`0` means the member did nothing that month. `null` means the bot cannot prove the number; show nothing then, not a zero.

**How far back:** to the month in which the server began to count; every month before it is `null`. Nothing is deleted
after some time. On GamerHQ, XP and voice time began on 2026-12-17, so December 2026 is the first month and covers only
its second half. Events begin with the first session the Event Manager has stored. After **Delete Member Data** the
member starts again at `0`.

Further reasons for `null`: voice XP or events are switched off on the server; the length of a voice window was changed
(`voiceMinutes`); more than 600 XP awards on one day, or XP from before the daily XP record (Progression 0.7.0) that may
belong to another month (`xp`).

### Monster Hunt

For the app (`hosts/gamerhq/member_hunt.py`): the monster of `#monster-hunt`, only for members who can open that channel.
Same switch, sign-in and limits as the profile, and the same rules as in Discord, because the button, `/hit` and
the app share one function. All times are Unix seconds.

`GET /public/v1/me/hunt`:

```json
{
  "monster": {
    "key": "lag-snail", "name": "Lag Snail", "rank": "F", "line": "It moved. Three seconds ago.",
    "health": 9, "maxHealth": 15, "reward": 10, "hunters": 2,
    "lastHits": [{"name": "Nova", "damage": 4, "isMe": false}], "leavesAt": 1798405200
  },
  "nextAt": null, "readyAt": 1798401600, "hitsPerHour": 1, "awayUntil": null,
  "url": "https://discord.com/channels/…"
}
```

A beaten monster stays with `health` 0 until `nextAt`. `monster` is `null` for up to a minute between two monsters.
`readyAt` is the member's next hit, `null` when they can hit now. `hitsPerHour` is 1, or 2 from the rank Gold: after a
first hit `readyAt` can still be `null`, so always follow `readyAt` and never count an hour yourself. `awayUntil` is set while their hunter is on an adventure;
adventures, knives and nets are used in Discord only. `name` is `null` for members who hid their card or left. The picture
is `data/monsters/<key>.webp` in this repository.

`PUT /public/v1/me/hunt-hit` with `{}` hits once: `{"hunt": <as above>, "damage": 4, "xp": 2, "defeated": false}`. `xp` is for the
hit itself; `reward` comes on top for everyone when the monster falls. Extra error codes, all `409`: `resting`, `no_monster`,
`away`, `hunt_off` (also for the read). After a lost answer repeat the request: a hit that already counted answers `resting`.
The report of a finished adventure is not part of the answer and stays for the next hit, **Adventure** or **Bag** in Discord.

### Top 100 Legends

`GET /public/v1/me/legends`: the same list as **Top 100 Legends** in Discord
(`hosts/gamerhq/member_legends.py`), only for signed-in members of the server. No XP and no member
IDs. The list is kept for 30 seconds.

```json
{
  "rank": {"name": "Legend", "level": 100},
  "level": 100,
  "place": 2,
  "entries": [
    {"place": 1, "name": "Example", "level": 104, "isMe": false},
    {"place": 2, "name": "Me", "level": 100, "isMe": true}
  ]
}
```

`rank` is the rank to reach (`null` while no ranks are set up), `level` and `place` are the
member's own; `place` is `null` outside the list. `entries` has at most 100 rows, is empty until
someone reaches the rank, and equal XP shares a place. `name` is `null` for a member who hid their
card on the website; their place and level stay, and they still see their own name.

### Leaderboard for members

`GET /public/v1/me/leaderboard`: the 100 members with the most XP, only for signed-in members of the
server. No XP and no member IDs. The XP behind both leaderboards is read once and kept for 30 seconds.

```json
{
  "visible": true,
  "place": 2,
  "entries": [
    {"place": 1, "name": "Example", "rank": "Gold III", "level": 13, "isMe": false},
    {"place": 2, "name": "Me", "rank": "Bronze I", "level": 4, "isMe": true}
  ]
}
```

Members who hid themselves with `PUT /public/v1/me/card` are not listed; this works at once and also
without a member card. For them `visible` is `false` and `place` is `null`. `place` counts only the
listed members, is also given outside the top 100, and is `null` without XP.

### Own streamer card

For members with the Streamer role, the same card as **Set up Streamer Card** and the same choice as
**Card on Website** in `#streamer-guide` (`hosts/gamerhq/member_streamer.py`).

| Route | Answer or body |
| --- | --- |
| `GET /public/v1/me/streamer-card` | `{"streamer": true, "visible", "ready", "card": {"link", "games", "when", "about", "languages", "url", "links", "gameList", "liveTimes", "timeZone", "nextStreams"}, "limits", "languages": [{"code", "name"}]}`. `card` is `null` before the first save, `url` is the card in Discord, `ready` is `false` until staff has set up the channel. Without the role only `{"streamer": false, "visible"}` |
| `PUT /public/v1/me/streamer-card` | `{"link", "games", "when", "about", "languages": ["en", "de"]}`, all fields, main language first, at most two. Posts or edits the card in `#streamer-cards` and answers `{"saved": true, "url"}`. The structured fields are set in Discord only and stay; a changed `link` replaces the main stream, a changed `when` replaces the live times |
| `PUT /public/v1/me/streamer-card-visible` | `{"visible": true}` shows the card to everyone on the internet, `false` hides it. Saving a card never changes this. The website has to say so before it sends `true` |

Extra error codes: `403 not_streamer`, `400 missing` (empty field), `400 too_long`, `400 link` (not
Twitch, YouTube, Kick or TikTok), `409 not_ready`.

### Member cards

Same switch and sign-in (`hosts/gamerhq/member_cards.py`), so only signed-in members of the
server see them (owner 2026-12-23). They show what the card in `#membercards` shows, plus rank,
level and achievements. Members without a posted card, or who hid theirs, are missing.

| Route | Answer or body |
| --- | --- |
| `GET /public/v1/me/members` | `{"visible", "own", "games", "steam", "looking", "alerts", "cards": [{"id", "name", "rank", "games", "platforms", "lookingFor", "now"}]}`; `own` is the ID of the member's own card or `null`, `games` the own games with ID (`{"id", "name", "discord"}`, `discord` says whether the bot can post in that game's channel), `steam` is `{"discord"}` and says whether [games from Steam](#games-from-steam) can be shown in `#gaming-chat` (missing in versions that do not take Steam games), `looking` the member's own running search or `null` (`{"id", "game", "until", "discord"}`, `discord` says whether the card in the game's channel names them right now, up to a minute after the start), `alerts` is `true` while [messages on the phone](#messages-on-the-phone) are switched on (missing in older versions), `now` is `{"game", "until"}` while that member is looking for players; `looking` and `now` also have `url` (the Steam page) for a game from Steam |
| `GET /public/v1/me/members/{id}` | One card, also with `about`, `interests`, `since`, `level`, `achievements` and `url` (the card in Discord). `404 gone` if it is no longer there |
| `PUT /public/v1/me/card` | `{"visible": false}` hides the own card on the website, takes the member off the leaderboard for members and hides their name in the Top 100 Legends, at once. The card in Discord stays |
| `PUT /public/v1/me/looking` | `{"game": "12", "hours": 2}` lists the member as looking for players in one of their own games for 1, 2 or 4 hours; `{"game": null, "hours": null}` ends it. Optional `"discord": true` also shows the search in the game's channel, [see below](#looking-for-players-in-discord). Optional `"informed": true` also tells the phones of others with this game, [see below](#messages-on-the-phone); it needs a visible member card, otherwise `409 no_card` |
| `GET /public/v1/me/steam-games?search=shift` | `{"games": [{"id": "steam:3722330", "name", "url"}]}`, [see below](#games-from-steam) |
| `PUT /public/v1/me/looking-alerts` | `{"token": "…", "on": true, "language": "de", "platform": "android"}` registers one phone of the member for these messages, `"on": false` removes it. `409 not_offered` while the server has no key |

A card is named by its Discord message, never by the member's ID. The list is cached for 30 seconds.

#### Looking for players in Discord

Owner 2026-12-30 (`services/looking_posts.py`). With `"discord": true` the member also appears in the
channel of the game, where everyone with that game can read it. **The website sends the field only if
it said so before the member started the search**; without it nothing is posted. If `discord` of the
game is `false` in `me/members`, there is no usable channel and the hint should not be shown.

- One card per channel names everyone who is looking and until when. It pings the game role, which
  is everyone who can read the channel, at most once an hour per channel; other cards are silent.
  The hint on the website has to mention the ping.
- The ping works only if the role allows **Allow anyone to @mention this role** or the bot has
  *Mention @everyone, @here, and All Roles*. The bot changes neither. Otherwise the card appears
  without a ping, and **Self-Test** names the games.
  The right for the bot is the better choice: members still cannot ping the role. No other message of the
  bot pings a role or everyone unless its code names the role (default in `bot.py`).
- It appears within a minute and disappears within a minute after the last search ends, also when the
  member leaves, gives up the game or is timed out.
- A new member moves the post to the bottom at most every 15 minutes; in between it is only edited.
  After a post was removed, the next one waits for the same 15 minutes.
- One member causes at most three new posts an hour. The search on the website is not affected.
- If staff delete the post, only somebody new brings one back.
- **`/looking-for` in Discord** (owner 2027-01-01, `cogs/looking_for.py`) starts the same search without the
  website, for one's own games, with an optional note of 100 characters (no links). Such a search also shows in
  `me/members` like one from the website.
- **Games without their own role** come from Steam's public store search (`services/steam_games.py`; only the
  typed name is sent). They share one card in `#gaming-chat` with a link to each game, and ping the hand-made role
  *Other Games* at most once an hour. Titles for adults only are refused. Starting a search on the website replaces one
  from Discord and the other way round.

#### Games from Steam

Owner 2027-01-01: every game on Steam can be searched for, not only ours.

- `GET me/steam-games?search=…` needs at least 3 characters, otherwise `games` is empty. Ask only after the
  member stopped typing for a moment. Games of our own library are left out; members pick those as before.
  The typed text goes to Steam from the bot's server, without anything about the member.
- Send the `id` as `game` to `PUT me/looking`. The member needs no role. `"discord": true` puts the search into
  the shared card in `#gaming-chat`, which pings *Other Games*; the hint has to say so. `"informed": true` is
  refused with `400`, because no role tells who plays the game.
- `409 no_game`: no game, for adults only or one of ours. `503 steam_unavailable`: Steam did not answer.
- `looking.id` is then `steam:…` and is not in `games`.

#### Messages on the phone

For the app (`services/looking_alerts.py`). `"informed": true` may only be sent after the member read who
gets a message. The bot then writes straight through Google (Firebase Cloud Messaging, HTTP v1) to every
registered phone of other members with the game. The message names the game and holds the ID of the member
card, never a name.

- **Off by default.** It needs the server setting `GAMERHQ_FCM_SERVICE_ACCOUNT` (see `.env.example`). Without
  it `alerts` in `me/members` is `false`, no phone can be registered and nothing is sent. The privacy text has
  to name Google before it is set on Production.
- One round per member and game in 4 hours; per receiver one message in 30 minutes and five a day. A start
  within these limits is saved as usual, it only tells nobody. The counters start again after a bot restart.
- `token` is the phone's FCM registration token. A phone belongs to the member who sent its token last. At
  most 10 phones per member. `platform` is `android`; anything else is refused.
- Everything is in `data`, all as text: `channelId` (`player-searches`), `title`, `message` (the text below
  the title) and `body`, a JSON string with `{"type": "player-search", "card": "<card ID>"}`. This is the
  format `expo-notifications` shows by itself. The message ends with the search.
- Unknown languages get English. The texts are the same as in the app.
- Stored are member ID, token, language and the time of the last call. They are deleted when the member turns
  the messages off, leaves the server or asks for deletion, when Google reports the phone as gone, and after
  60 days without a call.

Errors use `{"code", "message"}`: `401 unauthorized` (website secret),
`403 sign_in_required` (member token), `503 unavailable`.

## Privacy rule

Add a field only if every visitor of the website may see it. Member IDs,
Discord channel, message and event IDs, private events and the names of participants or
hosts stay out. The routes under `/public/v1/me` are the exception: they answer only the member
they are about, and member cards, the Top 100 Legends, the full leaderboard and the hosts and players of events only to signed-in members.

For everyone on the internet, member names appear only on the leaderboard and on streamer cards, and only with the
member's own consent for the website (owner 2026-12-22). Under 16, a parent has to agree first;
the bot and the website say so before the choice. Each of the two is a separate
choice, and both are separate from what is visible inside Discord. Consent is stored in the
settings `website_consent:leaderboard:<guild>` and `website_consent:streamer:<guild>` as
member ID and join time, so it ends when the member leaves, also after a rejoin.

The **Card on Website** button appears in `#streamer-guide` once it is refreshed with
**Apply Template** while the public API is on.
