# Platform overview for website and app projects

_State: 2026-12-22, Production `1.0.0-beta.2-rc51`. Checked against the code; items that exist only in `develop` are marked._

**Read this first if you build something around GamerHQ** (website, iOS/Android app,
dashboard) and do not know the Discord bot. It explains what GamerHQ is, what it can
do, where the data lives, which interface exists today and what is still missing.
Bot internals: [ARCHITECTURE.md](ARCHITECTURE.md). Live status: [ROADMAP.md](ROADMAP.md).

## What GamerHQ is

GamerHQ is a gaming community on Discord. The promise to members is
**"Find Games. Find Mates. Play Together."** Members choose their games, meet others,
join events, talk in voice rooms and collect XP and ranks. Smaller streamers get a
fixed, recurring slot to play with the community; this is a main marketing point.
Income comes from partner links in the deals channels.

- Community language: **English**. Server time zone: **Europe/Berlin**; events store
  their own IANA time zone and show in each member's local time.
- Technically: one Python bot (`discord.py`), SQLite, Docker on one VPS. This
  repository holds no website or mobile backend, but it serves the website's
  [public API](public-api.md).
- A website and an app are **separate projects with their own repositories and
  releases** ([ownership rules](development/REPOSITORY_OWNERSHIP_AND_HANDOFFS.md)).
  `Duy-Phan96/gamerhq-web` (private) holds the community website (since 2026-12-22, on
  Staging, guide: `docs/WEBSITE.md` there) and a frozen admin dashboard for Skills.

## What members can do today

| Area | What it does | Source of truth | Details |
| --- | --- | --- | --- |
| Games | Choose games from a library of 220 (about 144 have their own chat, visible with the game role) | `games` table; membership = Discord role | [GAME_SYSTEM.md](GAME_SYSTEM.md) |
| Profile and member card | Optional gender/age, platforms, hobbies, notifications; about me, interests, looking for. Every member has a card in `#membercards` | Discord roles + `member_profile_cards` | [MEMBER_PROFILE.md](MEMBER_PROFILE.md) |
| Events | Join, leave, reminders, event voice, 14-day calendar, copy in Discord's event list. The event team creates events, members suggest them | Event Manager Skill | [LFG_EVENTS.md](LFG_EVENTS.md), [EVENT_REQUESTS.md](EVENT_REQUESTS.md) |
| XP, ranks, achievements | XP for voice, chat, events, Dailies, thanks and boosts; levels without a cap; private progress and XP history | Progression Skill | [progression.md](skills/progression.md) |
| Hobbies | Hobby roles with matching tags in the `#hobbies` forum; quick pictures in `#pets`, `#food` and `#memes-and-clips` | Discord roles and channels | [COMMUNITY_FORUMS.md](development/COMMUNITY_FORUMS.md) |
| Voice rooms | Own temporary room: rename, limit, lock, invite, block. Private rooms: `develop` only | `temp_voice_channels` + Discord | [PERMISSIONS.md](PERMISSIONS.md) |
| Streamers | Join as a Streamer, streamer cards, streamer calendar and events | Settings + Event Manager; Twitch live notices are a disabled beta | [STREAMER_HUB.md](STREAMER_HUB.md) |
| Deals | Gaming news, gaming deals, free games, topic channels with Amazon offers (anime, PC gear, tech, setup), AI news, random coupons incl. electricity (Germany only) | Discord channels; `curated_deals` for deals posted through the bot | [DEALS.md](DEALS.md), [PARTNERS.md](PARTNERS.md) |
| Support | Private tickets, suggestions, applications | `support_tickets`, `suggestions` | [COMMANDS.md](COMMANDS.md) |
| Minigames | Count up together in `#counting`; beat monsters for XP in `#monster-hunt` and send your hunter on adventures; flip a coin or roll dice privately in `#coin-and-dice` or with `/roll` and share the result by link | Host | [MINIGAMES.md](MINIGAMES.md) |
| Translator channel | Write with `/say` in any language, read with **Translate** in your own. `develop` only, off by default | Translator Skill + own translation service | [TRANSLATOR.md](TRANSLATOR.md) |
| Support GamerHQ | Boost rewards (2,500 XP + VIP), vote links; donations are not open | Discord boosts, `data/support/links.json` | [SUPPORT_AREA.md](SUPPORT_AREA.md) |

### Ranks

| Rank | From level | Steps IV–I at levels |
| --- | ---: | --- |
| 🥉 Bronze | 1 | 1, 2, 3, 4 |
| 🥈 Silver | 5 | 5, 6, 7, 8 |
| 🥇 Gold | 10 | 10, 12, 15, 17 |
| 💠 Platinum | 20 | 20, 23, 27, 31 |
| 💎 Diamond | 35 | 35, 38, 42, 46 |
| 🔥 Master | 50 | — |
| ⚔️ Grandmaster | 75 | — |
| 👑 Legend | 100 | — |

Going from level `L` to the next costs `75 + 25L` XP on GamerHQ. The live values are
configuration: read them with `progression.get-config.v1`, do not hard-code them.
Dailies: react to a post, write 10 messages, hit the monster in `#monster-hunt` twice, 30 minutes in voice
(10 XP each, 10 bonus for all four).

## How the pieces fit together

```text
Discord  <-->  GamerHQ bot (Host)
                 cogs/       buttons, commands, listeners
                 services/   feature rules, Discord changes
                 hosts/      Skill Runtime adapter, Host Web API
                   |-- Event Manager Skill   (events; private repository)
                   |-- XP & Progression Skill (XP, levels, achievements)
                   |-- Recurring Posts, Awin Affiliate
                 SQLite (one file per Discord server)
```

- The **Host** owns the Discord connection, permissions, games, profiles, voice and tickets.
- **Skills** are separately versioned packages. They own their rules and data and are
  reached only through versioned contracts such as `event-manager.list.v1`.
- Discord roles and channels are real state, not only a view. "Which games does this
  member play" is answered by Discord roles, not by a table.

## Data model

SQLite. Schema: [`database/db.py`](../database/db.py), `database/dailies.py`. Every
member is identified by the **Discord user ID**, every server by the **guild ID**.
Send both as **strings** in JSON: they do not fit into a JavaScript number.

| Data | Where | Useful for a website or app | Sensitivity |
| --- | --- | --- | --- |
| Game library: name, emoji, group, tags, aliases, visibility, role and channel ID | `games`; seed in `data/games_seed.json` | Public games page, game picker | Public (names) |
| Member card: about, interests, looking for, publish state | `member_profile_cards` | Profile page and editing | Personal; visible inside Discord only |
| Dailies per member and day | `member_daily_tasks` | Dailies view | Personal |
| XP, level, achievements, metrics | `skill_storage`, skill `progression`, `member.v1:<member>` | Progress screen | Personal |
| XP history per day | `skill_storage`, `xp-journal.v1:<member>:<YYYYMMDD>` | History screen | Personal |
| Progression configuration | `skill_storage`, `config.v1` | XP values, ranks, achievements | Admin |
| Event definition / sessions / reminders | `skill_storage`, skill `event-manager`, `event.v2:<id>`, `occurrence.v2:<id>:<start>`, `reminder.v2:…` | Event list, details, join, calendar | Public events shareable; private events and rosters are not |
| Older events | `lfg_events`, `lfg_event_*` | None; do not build on them | Legacy |
| Tickets, suggestions | `support_tickets`, `ticket_audit`, `suggestions` | None for a first version | Private |
| Curated deals | `curated_deals` (`data_json`) | Deals page (`GET /public/v1/deals`); feeds posted by other bots are **not** stored | Public content |
| Streamers | Channel and card IDs in `settings`; `streamer_profiles` is legacy; `twitch_connections` holds tokens | Streamer page needs a new read interface | Tokens are secret |
| Skill state, jobs, Discord IDs | `skill_guild_state`, `skill_jobs`, `skill_managed_resources`, `managed_roles`, `settings` | Admin dashboard, only through the Host API | Internal |
| Skill secrets | `skill_secrets` (encrypted) | Never | Secret |

Rules:

- **Never open the SQLite file from a website or app**, and never copy the Production
  database. The bot is the only writer.
- Skill storage keys are listed for understanding. They are private to the Skill and
  can change; use the contracts.

## Interfaces that exist today

### Public API for the website and its members

Only in `develop`, off by default: [public-api.md](public-api.md). A separate listener with
its own secret. It serves public events and games, announcements, deals, community totals of the week, the opt-in leaderboard and
streamer cards and, for a member who signed in with Discord, own progress, profile, events,
requests, the Top 100 Legends and Monster Hunt. This is the interface for member features. New needs are added here.

### Host Web API V1 (administration)

Full contract: [web-api.md](web-api.md). In short:

- Internal HTTP API inside the bot process, **off by default** and not enabled in the
  Production Compose file. The isolated Staging setup enables it for its web container.
- Only a trusted server (backend for frontend, BFF) may call it, with a shared secret.
  **No browser and no app may ever hold that secret.** There is no CORS and no user token.
- The BFF signs the user in with Discord OAuth and passes the allowed servers and the
  signed-in user in trusted headers.
- It covers: servers, channels, roles, Skills (list, install, enable, configuration
  schema) and calling Skill contracts.

### What a signed-in member (not an admin) can use through the Host Web API

Only these five event contracts accept an ordinary member. Everything else, including
XP and achievements, requires a manager of the server:

`event-manager.my-events.v1`, `event-manager.attendance-plan.v1`,
`event-manager.attendance-save.v1`, `event-manager.invitations.v1`,
`event-manager.invite-response.v1`

Joining event voice, reminders, applications, official events, event completion and
Say Thanks are blocked on purpose and stay in Discord.

### What is missing for a member website or app

Each point needs a reviewed Host change in this repository. Website plans and their order:
[ROADMAP.md](ROADMAP.md#website).

| Missing | Needed for |
| --- | --- |
| Member cards of others, players per game | Browse members, find teammates (next) |
| Dailies and XP history of the signed-in member | Progress screen. The Skill contracts exist (`progression.xp-history.v1`) |
| Community numbers | Landing page |
| Editing the own streamer card | Streamer pages |
| Push notifications (device tokens, delivery) | App reminders; today only Discord DMs |

## Recommended shape for the new projects

Recommendation, not a decision; the owner decides per project.

```text
Website (browser) --\
                     >-- GamerHQ backend (BFF: Discord login, sessions, caching,
iOS / Android app --/     push)  -- private network -->  Host Web API  --> bot
```

1. **One backend for both.** Website and app need the same login and data. The app
   must not talk to the bot directly.
2. **Sign in with Discord** (OAuth2; the Discord user ID is the account). For the app
   use the authorization code flow with PKCE and keep client secrets on the backend.
3. **Start without live data.** Landing page, features, games list (from
   `data/games_seed.json`), rules, FAQ (`data/faq/faq.md`), ranks and a join button need
   no Host change.
4. **Then read-only live data** (public events, own progress), then actions (join, edit
   profile), then push.
5. Keep the bot authoritative. Do not copy XP, events or membership into a second
   database; short caching is fine.

### Things to respect

- Private stays private: age, gender, private events, rosters, tickets, moderation and
  XP of other members are not shown publicly. The public leaderboard is opt-in.
- Member cards were made for the Discord server. Publishing them on the open web is a
  new purpose and needs the member's consent and an owner decision.
- Website and app need their own privacy policy, legal notice (Impressum) where required, account
  deletion and affiliate disclosure. An app also has to follow the App Store and
  Google Play rules, for example for accounts, user content and deletion.
- Bot uptime is not guaranteed: show a friendly state when the Host is unreachable.
- Never put tokens, `.env` values, live member data or the Host secret into a
  repository, a prompt or an app build.

## Where to read next

| Question | File |
| --- | --- |
| What is live, what comes next | [ROADMAP.md](ROADMAP.md) |
| Website: API for members, server setup | [public-api.md](public-api.md), [WEBSITE_SERVER.md](WEBSITE_SERVER.md) |
| Exact Web API contract | [web-api.md](web-api.md), [web-host-api-v1.md](skills/web-host-api-v1.md) |
| Admin configuration forms | [management-ui-schema.md](skills/management-ui-schema.md) |
| Web container on Staging | [staging-web-deployment.md](skills/staging-web-deployment.md) |
| Channels and roles | [SERVER_STRUCTURE.md](SERVER_STRUCTURE.md) |
| Security boundaries | [SECURITY_MODEL.md](SECURITY_MODEL.md) |
| How releases work | [RELEASE_WORKFLOW.md](../RELEASE_WORKFLOW.md) |
