# Progression & Achievements Skill

## Purpose

The Progression Skill provides configurable XP, levels, achievements and rewards
without coupling portable Skill code to GamerHQ internals or discord.py.

V1 deliberately separates **progression rules** from **activity adapters**.

The Skill currently owns:

- level curve configuration;
- XP source configuration;
- achievement definitions;
- reward rules;
- deterministic level previews;
- namespaced Skill storage.

Voice, chat, LFG and event listeners are separate integration slices.

## XP balance on GamerHQ (2026-12-22, no daily limits since 2026-12-24)

These values apply on the server; the Skill defaults further below only matter for a
fresh configuration. **Update Server → Apply Template** writes them once
(`progression_structure.SOURCE_BALANCE`, `SHIPPED_LIMITS`, `planned_balance`) and only
where the stored value is still one GamerHQ shipped before, so a value the owner tuned
stays. Host-only: no Skill release is needed.

**No daily limits** (owner 2026-12-24): voice, chat, events and Say Thanks have no "max
XP/day". If someone exploits this, fix that case. The time windows (XP per 10 minutes) and
the anti-spam rules below stay.

- **Apply Template** lifts the limits GamerHQ shipped, and a limit equal to one award: the
  Skill fills that in when a configuration has none. Such event sources (25/25, 40/40, 50/50)
  also kept their old XP until now, because only the exact old pair was replaced.
- "No limit" is stored as `dailyCap` 1,000,000, the highest value every Progression version
  accepts, so a rollback still reads the configuration. Texts never show that number.
- To set a limit again: **XP Sources** → source → *Daily XP limit* (empty = no limit). Apply
  Template keeps it, unless it equals a limit GamerHQ shipped or the XP of one award.
- Dailies keep their technical limit; every task counts once per day anyway.

| Source | Before | Now | Why |
| --- | --- | --- | --- |
| Voice | 5 XP / 10 min, max 180/day | 5 XP / 10 min | unchanged amount |
| Chat | 2 XP / 10 min, max 40/day | **3** XP / 10 min | normal chatting counts more |
| Event joined | 25 XP, max 125/day | **50** XP | events are what we want most; same for every event (2026-12-24, before 40) |
| Event hosted (on top) | 40 XP, max 120/day | **50** XP | hosting is more work than joining |
| Official event | 50 XP, max 100/day | same as every event | owner 2026-12-24: an event is an event (before 75). The Skill's `communityEvent` source stays stored but is not used |
| Say Thanks (giver) | 5 XP, max 100/day | 5 XP | unchanged amount |
| Dailies | 10 XP each + 10 bonus | unchanged | owner decision 2026-12-17 |
| Server boost | 2,500 XP | unchanged | owner decision 2026-12-21; lifts a new member to Level 12 |

**Level curve:** `75 + 25L` instead of `100 + 20L + 2L²`: Level 2 needs 100 XP, every
further level 25 XP more. It is below the old curve at every level, so nobody loses a
level. Estimated time without achievements and boosts (calculated with the daily limits of
2026-12-22; very active members are faster now):

| Reach | Total XP (before) | Casual (~200 XP/week) | Regular (~620) | Very active (~1,640) |
| --- | ---: | ---: | ---: | ---: |
| Silver · 5 | 550 (660) | 3 weeks | 1 week | 3 days |
| Gold · 10 | 1,800 (2,370) | 9 weeks | 3 weeks | 1 week |
| Platinum · 20 | 6,175 (10,640) | 7 months | 10 weeks | 4 weeks |
| Diamond · 35 | 17,425 (42,670) | 1.7 years | 6 months | 11 weeks |
| Master · 50 | 34,300 (110,250) | 3.3 years | 1 year | 5 months |
| Grandmaster · 75 | 74,925 (338,550) | 7 years | 2.3 years | 11 months |
| Legend · 100 | 131,175 (765,600) | 13 years | 4 years | 1.5 years |

**No level cap** (owner 2026-12-23, Progression 0.8.0): levels go on after 100 with the
same curve; Legend stays the top rank from Level 100. **Apply Template** sets
`levelCurve.unlimited` once where the shipped maximum of 100 is still in place. To set a
cap again: **Level Curve** → *Maximum level* (empty = no limit); that choice is kept.

Before, Legend took a very active member about 10 years. Assumed activity: *Casual*
3 days with 1 h voice, 2 Dailies, an event every other week; *Regular* 5 days with 2 h
voice, 3 Dailies, 2 events; *Very active* daily 4 h voice, all Dailies, 4 events, 1 hosted.

**Anti-spam** (Host):

- Dailies "Write 2 messages": messages within 15 seconds count as one. The bot has no
  message content intent, so length or repeated text cannot be checked.
- An event confirmed with fewer than two attendees gives no XP; the receipt is final.
- Unchanged: chat cooldown, voice only with 2+ people who are not AFK or deafened,
  one award per event and member.

## Say Thanks on member cards

`services/profile_thanks.py` (owner 2026-12-24): the **Say Thanks** button on every card in
`#membercards` and in `/profile` of another member, while Say Thanks is turned on.

- Once per Berlin calendar day for each member you thank. Not for yourself, bots or former members.
- No shared event needed. The Host sends Progression the same receipt as for event thanks, with
  `profile-<day>` in place of the event, so XP, limits and achievements follow the same rules.
- The day's thanks are kept in the setting `profile_thanks:<guild>`; a retry sends the same receipt
  and never counts twice.
- **My Achievements** takes its thanks numbers from Event Manager and Progression, whichever is
  higher, because Event Manager only knows event thanks.

## Skill default level curve

The default XP required to advance from level `L` is:

```text
100 + 20L + 2L²
```

This keeps early levels fast enough to feel responsive while making high levels
meaningful long-term community milestones.

Examples:

| Current level | XP to next |
| ---: | ---: |
| 1 | 122 |
| 2 | 148 |
| 5 | 250 |
| 10 | 500 |
| 20 | 1,300 |
| 30 | 2,500 |
| 50 | 6,100 |

The curve and max level are server configuration rather than hard-coded product
policy.

## Skill default XP sources

Initial defaults are intentionally conservative and anti-farming oriented:

| Source | Default |
| --- | ---: |
| Voice | 5 XP / 10 active minutes |
| Voice daily cap | 180 XP |
| Chat | 3 XP / 5-minute active window |
| Chat daily cap | 120 XP |
| LFG participation | 25 XP |
| Event host | 40 XP |
| Community event | 50 XP |
| Tournament participation | 75 XP |
| Tournament win | 100 XP |

Voice defaults also require another human participant and exclude AFK behavior.
These rules are configuration only in the foundation slice; enforcement arrives
with the activity adapter.

## Achievements

Achievements are explicit definitions with stable IDs.

The default booster achievement is named exactly:

```text
💎 Server Booster
```

and awards 250 XP once.

Other initial definitions include First Game, First Mate, Event Regular,
Community Host and voice-time milestones.

## Rewards

Rewards are configuration-driven.

Supported rule triggers:

- reach a level;
- earn an achievement;
- reach a total XP milestone.

Supported grant types in the model:

- Discord role;
- profile badge;
- profile title;
- channel access;
- announcement;
- XP bonus.

A reward may contain multiple grants.

Example:

```text
Level 25
→ Veteran badge
→ Veteran role
→ profile title
→ channel access
```

The foundation validates these rules but does not execute Discord mutations yet.
Reward execution will use explicit host capabilities and managed-resource
ownership so the Skill never removes a role or access grant it did not own.

## Planned admin UX

The intended owner-facing flow is:

```text
/server manage
→ Skills
→ Progression & Achievements
→ Configure

Status
XP Sources
Level Curve
Achievements
Rewards
Leaderboards
Settings
```

Reward creation should use a guided flow:

```text
Trigger
→ Requirement
→ Reward Type(s)
→ Review
→ Confirm
```

Persistent or destructive changes must keep GamerHQ's existing
Review/Confirm and stale-state safety conventions.

## Portability

The Skill uses only public Skill Runtime contracts and namespaced Skill storage.
It does not import:

- GamerHQ database modules;
- GamerHQ services or cogs;
- discord.py;
- another Skill's private implementation.

This keeps the Skill suitable for later extraction into its own repository.


## Activity XP adapter V1

GamerHQ's host adapter samples voice presence once per minute. A member is
eligible only while:

- the channel is not Discord's AFK channel;
- at least two non-bot humans are present.

Eligible minutes accumulate in memory until the configured Voice window is
reached. The default 10-minute window then records one `voice` activity unit
through the versioned Progression management contract.

The portable Skill, not the Discord adapter, applies XP values, daily caps,
member totals and level calculation. A bot restart may discard an incomplete
voice window, but cannot duplicate completed XP windows.

The XP ledger is stored only inside the Progression Skill namespace. Member
state tracks total XP, per-source XP, daily cap accounting and activity metrics.
No GamerHQ core progression table is introduced.


## Announcements and web-ready configuration

Progression announcement rules are part of the same structured Skill
configuration used by the Discord management surface. They are not embedded in
Discord UI code.

Configuration includes:

- enabled / disabled;
- destination channel ID;
- level-up announcements;
- achievement announcements;
- reward announcements;
- editable message template.

Supported template values currently include:

`{member}`, `{member_id}`, `{level}`, `{xp}`, `{total_xp}`,
`{achievement_name}`, `{achievement_emoji}` and `{reward_name}`.

This is intentionally suitable for a future web control panel. A website can
render XP sources as checkboxes/toggles and numeric inputs, and can edit
achievements, rewards and announcements through the same versioned management
contracts used by Discord.

The product rule is:

```text
Progression configuration model
        ↑
Discord admin UI     Web admin UI
```

Neither UI becomes the source of truth.

## Reward execution V1

The portable Skill now executes reward grants that need only namespaced Skill
state:

- profile badge;
- profile title;
- XP bonus;
- announcement trigger.

Discord role and channel-access grants remain valid configuration types, but
are not marked claimed until the host exposes safe owned-grant capabilities.
This prevents a future host upgrade from losing rewards that were configured
before role/channel execution became available.

Member status reads are side-effect free and never emit announcements.


## Owned role rewards

GamerHQ now exposes a narrow `discord.roles.manage` Skill capability for reward
roles.

The host accepts only roles that are:

- not `@everyone`;
- not Discord-managed;
- below the GamerHQ bot's top role;
- manageable by the bot;
- completely permissionless.

This deliberately prevents a portable Skill from granting administrator,
moderation or other permission-bearing roles.

Progression records ownership only when it actually adds the reward role. If a
member already had the configured role before the reward fired, the reward may
be considered satisfied, but that role is **not** recorded as
Progression-owned.

Channel-access rewards use a configured permissionless reward role. The channel
itself remains normal server configuration: staff can grant that role access to
the desired lounge/category. Progression does not create per-member permission
overrides.

This ownership boundary is what allows future revoke/reset behavior to remove
only grants Progression itself created.


## Extraction readiness

Progression is still registered as a built-in GamerHQ Skill today, but its
portable implementation is now treated as an extraction candidate.

The frozen boundary, storage compatibility rules, public Management API IDs,
capability set, host-adapter ownership and post-readiness extraction sequence are
documented in
[Progression extraction readiness](progression-extraction-readiness.md).

The important boundary is:

```text
GamerHQ Discord/event activity adapters
        ↓
versioned public Management APIs
        ↓
portable Progression Skill
```

The later standalone package must preserve Skill ID `progression`,
`config.v1`, `member.v1:<member-id>` and the documented versioned API IDs.
Extraction itself must not become a data migration.


## Community Ranks (Host, #511 R1)

Ranks reuse the existing level-role rewards; no new Skill API or storage.

- Every **enabled** reward with a `level` trigger and exactly one `role` grant
  is a rank. Rewards for the same role or the same level are ignored as
  ambiguous.
- The Skill grants rank roles additively. When a member receives a rank role,
  the Host (`services/progression_ranks.py`, `on_member_update`) removes the
  lower rank roles that member holds. Only ladder roles that still pass
  `require_cosmetic_role` are removed; other roles, XP and Skill state stay
  unchanged. Bots and other guilds are ignored.
- Members whose XP already qualifies receive missing rank rewards with their
  next XP award (Skill behaviour); the lower ones are then removed.
- Members without new XP would otherwise wait forever (for example everyone at
  level 1 and Bronze). The Host backfill (`ProgressionActivity.backfill_ranks`,
  every 10 minutes, at most 25 members per server) reads each member's level
  with the read-only `progression.member-status.v1` and adds the matching rank
  role when the member holds neither it nor a higher rank.
- My Progression shows the current rank, the next rank and all ranks.

### My Progression buttons (owner fix 2026-12-17)

- Members: **Refresh**, **My Achievements**, **Close**, and **Top 100 Legends** unless [frozen](#leaderboards-frozen). No greyed-out buttons.
- With Progression 0.7.0+ every member also sees **Recent XP** (complete,
  paged history). With older packages it stays staff-only (latest 10).
- Staff (Manage Server) additionally: **Leaderboard** / **Join Leaderboard**,
  only while the leaderboard is enabled.
- While the public website API is on, every member also sees **Show Me on the Website** /
  **Hide Me from the Website**: consent for the public leaderboard, off by default.
  Without it nobody is listed there; under 16 a parent has to agree ([public-api.md](../public-api.md)).

### Rank perks

Owner 2026-12-31. Every rank keeps the perks below it. No new roles; the bot reads the stored rank roles. The event team confirms every event.

| Rank | Perk |
| --- | --- |
| Silver | host 1 event at a time ([event requests](../EVENT_REQUESTS.md)) |
| Gold | host 2 events, 2 monster hits per hour |
| Platinum | host 3 events, [call a boss](../MINIGAMES.md#call-boss) once a week |
| Diamond | [own monster](../MINIGAMES.md#own-monster) in the game, without the member's name |
| Master | own colour and one of 20 titles on the member card (**Rank Perks** → **Card Style**) |

Grandmaster and Legend are still open. A double vote at game night was turned down by the owner. Code: `services/rank_perks.py`, `services/rank_perks_ui.py`, `services/card_style.py`; the choice is stored as `member_card_style:<guild>:<member>` and deleted with **Delete Member Data**.

### Rank steps IV–I (owner 2026-12-22)

Bronze to Diamond climb in four steps like in games. Every step is a real role next to
the rank role: a member at Level 13 holds *Gold* and *Gold III*. Only the rank role is
hoisted, so the **member list keeps showing Bronze, Silver, …** and the step appears in
the **profile**. Master, Grandmaster and Legend have no steps (28 roles in total, 20 new).

| Rank | IV | III | II | I |
| --- | ---: | ---: | ---: | ---: |
| Bronze | 1 | 2 | 3 | 4 |
| Silver | 5 | 6 | 7 | 8 |
| Gold | 10 | 12 | 15 | 17 |
| Platinum | 20 | 23 | 27 | 31 |
| Diamond | 35 | 38 | 42 | 46 |

- **Apply Template** keeps the eight rank roles, creates the missing steps (not hoisted),
  sorts them directly below their rank and links them to their level.
- A member keeps the highest rank and the highest step of that rank; everything lower is removed.
- **Role limit first:** Discord allows 250 roles. Without enough free slots Apply creates
  no step at all, keeps the eight ranks and says how many slots are missing. Then run
  **Cleanup Roles** and Apply Template again.
- Members get rank and step with the next XP award or the backfill (25 members per 10 minutes).
- Texts show one row per rank (*Bronze IV–I · Level 1–4*); My Progression shows the exact step.

Owner setup per server: create one permissionless, non-hoisted role per rank
below the GamerHQ role, then `/server manage` → Skills → Progression →
Rewards → New Level Role for each rank, review and enable.

## Leaderboards frozen

Owner 2026-12-30: no leaderboards in the bot until more members are here. Frozen is the default;
the setting `progression_leaderboards_open:<guild>` = `1` turns them on (`is_open` / `set_open` in
`services/progression_legends.py`). Admins switch it under `/server manage` → **Community
Features** → **Skills** → *Progression & Achievements* → **Configure** → **Leaderboards: Frozen** → **Turn On Leaderboards**.

While frozen:

- **Top 100 Legends** is missing in `#xp-progression` (text and button), in My Progression (button and
  own place) and in `#faq`. A button on an older message answers that the leaderboards are paused.
- **Show Me on the Website** asks nobody new. Whoever agreed keeps **Hide Me from the Website**.
- Staff see no **Leaderboard** / **Join Leaderboard**, and the board in `#leaderboard` (STAFF) lists nobody after its next refresh.
- XP, levels, ranks and consents stay stored. The interface for website and app answers as before;
  both decide themselves what they show.

The texts change with the switch and at every bot start. **Self-Test** compares the posted
XP guide with the switch (*Features* → *Leaderboards*).

## Top 100 Legends

`services/progression_legends.py` (owner 2026-12-24): the 100 members with the most XP among
those who reached the top rank (Legend, Level 100+). Opens privately from the button under
`#xp-progression` or in My Progression.

- Calculated on every open from `progression.member-status.v1`; nothing is stored, no extra role.
- Only current members with the Legend role are looked up, and their level is checked too. A new
  Legend without the role yet appears after the rank backfill.
- Shows place, server name and level, 25 per page. Exact XP stays private. Equal XP shares a place.
- Every Legend is listed; this is separate from the opt-in leaderboard and the website consent.
- A Legend in the list also sees their place in My Progression.
- `#xp-progression` mentions the list as soon as ranks are set up. The bot renews text and buttons
  at the next start or with **Apply Template**.

## Public Progression board (Host)

`/server manage` → Skills → Progression → **Public Board**: choose a text
channel, preview, then **Publish Board**. One pinned bot message
(`progression_board_message_id`) shows enabled XP sources, the rank ladder and
the top 10 of the opt-in leaderboard. The leaderboard contract is called with
the confirming admin as actor; only opted-in current members appear, without
IDs or mentions. **Refresh Board** re-renders in place. The board stays in its
channel; **Clear Board Link** forgets the mapping without deleting the message.
Needs View, Send, Read History and Manage Messages (pin) in that channel.

## Recent XP (Progression 0.5.0)

My Progression → **Recent XP** lists the member's own latest 10 XP awards with
source, XP and relative time, read through the actor-bound
`progression.xp-history.v1` (empty payload, no member selector). The Skill
journals awards from 0.5.0 on; earlier XP stays in the total but is not
back-filled. The button is hidden when the installed package does not expose
the contract. Before 0.7.0 it is shown to staff (Manage Server) only.

From Progression 0.7.0 the button opens **XP History**: every recorded award,
ten per page, newest first, with date and time (`{"page": n}` on the same
contract). **Older** / **Newer** appear only when there is such a page.
Awards from before 0.5.0 are not listed; they stay in the total.

## Dailies (Host, 2026-12-17)

Four simple tasks per member and day, no quest system. Day = Europe/Berlin date.

| Task | Counts when |
| --- | --- |
| React to a post | a reaction on someone else's message |
| Write 2 messages | normal messages or replies (no bots/webhooks; 10 until 2026-12-30) |
| Hit the monster twice | two hits in `#monster-hunt` (since 2026-12-29; before that a post in `#hobbies`) |
| 30 minutes in voice | each minute the member is eligible for Voice XP (2+ humans, not AFK, not deafened if configured) |

- Rapid messages: at least 15 seconds between two counted messages (anti-spam 2026-12-22).
- XP source `dailies` (`{"enabled": true, "xp": 10, "dailyCap": 100}`), added once by Server Structure → Apply Template (`progression_structure.planned_policy`). The cap is twice the 50 XP per day because the Skill counts its cap per UTC day.
- When a task completes, the Host records one unit (`dedupeKey dailies:<guild>:<member>:<day>:<task>`); after all four, one more unit as bonus (`…:bonus`). Failed deliveries are retried each minute.
- State: `member_daily_tasks` (`services/progression_dailies.py`, `database/dailies.py`), pruned after 7 days. Disable by setting `xpSources.dailies.enabled` to false.
- Members see their Dailies under **My Dailies** in `#xp-progression`. Recent XP shows Dailies as "Other" until the Skill lists the `dailies` history category.
