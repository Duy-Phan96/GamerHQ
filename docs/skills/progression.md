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

## Default level curve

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

## Default XP sources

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

- Members: **Refresh**, **My Achievements**, **Close**. No greyed-out buttons.
- With Progression 0.7.0+ every member also sees **Recent XP** (complete,
  paged history). With older packages it stays staff-only (latest 10).
- Staff (Manage Server) additionally: **Leaderboard** / **Join Leaderboard**,
  only while the leaderboard is enabled.

Owner setup per server: create one permissionless, non-hoisted role per rank
below the GamerHQ role, then `/server manage` → Skills → Progression →
Rewards → New Level Role for each rank, review and enable.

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
<<<<<<< HEAD
the contract. For now it is shown to staff (Manage Server) only, until the
history is reliable enough for members.
=======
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
| Write 10 messages | normal messages or replies (no bots/webhooks) |
| Post in #hobbies | a new post or reply in the managed `hobbies` forum |
| 30 minutes in voice | each minute the member is eligible for Voice XP (2+ humans, not AFK, not deafened if configured) |

- XP source `dailies` (`{"enabled": true, "xp": 10, "dailyCap": 100}`), added once by Server Structure → Apply Template (`progression_structure.planned_policy`). The cap is twice the 50 XP per day because the Skill counts its cap per UTC day.
- When a task completes, the Host records one unit (`dedupeKey dailies:<guild>:<member>:<day>:<task>`); after all four, one more unit as bonus (`…:bonus`). Failed deliveries are retried each minute.
- State: `member_daily_tasks` (`services/progression_dailies.py`, `database/dailies.py`), pruned after 7 days. Disable by setting `xpSources.dailies.enabled` to false.
- Members see their Dailies under **My Dailies** in `#xp-progression`. Recent XP shows Dailies as "Other" until the Skill lists the `dailies` history category.
>>>>>>> fa4331e (Recent XP für alle: komplette XP-Historie mit Seiten (Progression 0.7.0) (#655))
