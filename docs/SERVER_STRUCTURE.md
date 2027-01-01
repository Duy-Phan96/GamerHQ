# Server structure and resource identity

Read with [permissions](PERMISSIONS.md) for structural changes. The [README layout](../README.md#discord-server-structure) is the canonical human-readable layout; do not copy live Discord IDs into documentation.

## Server templates

**Gaming Community V1** includes onboarding, profile and game discovery, LFG, community entry points, Host-managed Events and voice destinations, moderation, and support. The Core preview lists protected Skill bindings and optional resources separately from Core blockers. Event Manager and other Skills retain control of their own resources and permissions.

Use **Optional Modules** in Server Templates to preview Marketplace or private Affiliate Stats independently. Publisher assignments and posting permissions stay in Integrations. Streamer features retain their existing management controls. Personal and creator sections such as KAMEX remain customer-managed. Existing reference channels, mappings, messages, and permissions are preserved.

Server owners can open `/server setup`, choose **GamerHQ Gaming Community**, and review one plan before selecting **Apply Template**. The downloadable preview lists safe creations, verified reuse, protected exceptions, and managed entry points. A verified existing resource is linked in place, preserving its identity and permissions. Existing managed messages are preserved.

Use **Resume Setup** to review live state after an interruption. An unconfirmed creation with no verified result is held for review in **Advanced Settings**, which also contains the individual setup and repair tools. Private areas require verified Staff access and trusted integration identities. Game catalog imports and Skill installations have their own setup controls. Since 2026-12-17 `🎮・gaming-chat` is a core channel in COMMUNITY after `#general`: **Apply Template** creates it (and moves an older copy out of GAMES once) and, when Recurring Posts is enabled, adds one daily "Find teammates" post at 18:00 Europe/Berlin (`services/gaming_chat_post.py`, created once; edits, pauses or deletion in Recurring Posts are kept).

## Permanent conventions

Server Templates create the public Gaming News and Gaming Deals feeds with read-only member access and Host posting. Install or verify publishers separately and use the integration's reviewed connection and repair flow to grant posting. Affiliate Stats is private and retains its verified Instant Gaming prerequisite. Default feed boards use their existing managed-message identities. Review channel-specific Host Pin Messages permissions in the template Full Report.

The same blueprint applies to Production and Staging, with guild-specific mappings and credentials. Event Testing and Event Voice are outside the template. Where a deployment still binds Event Manager to either category, inventory the Skill's resources and review a rebind before considering cleanup.

Future Gaming, Streamer, and Music templates can share the same setup engine and use versioned definitions with separate guild bindings. A future website editor can author those definitions through the same preview and confirmation flow.

The GamerHQ template offers to create or link **GamerHQ Staff** as a server-specific access role with zero guild permissions. Review the role and its current holders before confirming reuse. Once the role is linked, open a fresh template preview to review private areas. The template assigns no members, preserves existing private overwrites, and keeps privileged bot commands under their existing authorization. Affiliate Stats still requires a verified Instant Gaming identity.

[server_setup_service.py](../services/server_setup_service.py) defines SERVER_BLUEPRINT. [server_operations.py](../services/server_operations.py) separates confirmed creation, ID reconciliation and known-resource repair using existing policies and mapping keys. The older combined repair helper remains internal compatibility code; slash commands use the [production operations workflow](PRODUCTION_OPERATIONS.md).

- START HERE: welcome, rules, announcements, guide.
- SET UP YOUR PROFILE: game and role selection and the read-only `🏆・xp-progression` (pinned XP explainer and public Progression board, kept by setup/repair; rank roles Bronze … Legend are created and linked to Progression in the same step, see `services/progression_structure.py`; rank roles are hoisted so the member list groups members by rank, next to hoisted Staff, Moderator and bot groups); Server Structure moves an existing COMMUNITY copy there. With Progression 0.6.0+ the same step adds the extended achievement catalogue once, and the bot celebrates GamerHQ Legend in this channel (no pings); hidden finds are told only to the member by direct message, and the list says how many hidden ones there are, never which.
- HELP & FEEDBACK: faq, need-support, suggestions, applications.
- COMMUNITY: general conversation, gaming chat, introductions, member cards, forums, `🐾・pets`, `🍕・food`, `😂・memes-and-clips` (writable for members, `services/hobby_channels.py`) and bot commands. `#newbies` was merged into `#introductions` (2026-12-22): never created again, an existing one stays at the end until the owner archives it. The optional `💎・booster-lounge` is created only through explicit Server Boosters management and uses Discord's native Server Booster role as its access source of truth.
- DEALS & SHOPPING (until 2026-12-22 MARKETPLACE; logical key `partners-benefits`): public read-only boards in managed order: Gaming News, Gaming Deals, Free Games, Anime Deals, Headset Deals, Mouse & Keyboard Deals, Controller Deals, Monitor Deals, PC Parts Deals, AI News, Random Coupons. Since 2026-12-25 there is no `#amazon`: Amazon offers go into topic channels. `#headset-deals`, `#ai-news` and `#random-coupons` are the renamed `#amazon`, `#ai-tools` and `#electricity` and keep those logical keys; `#mouse-keyboard-deals` keeps `setup-deals`, `#pc-parts-deals` keeps `tech-deals` (`services/deals_area.py`, once per server in **Apply Template**). The former support-gamerhq overview is retired (2026-12-18): new servers no longer get it, and the #guide section points members to DEALS & SHOPPING; the former direct-support channel is retained for separate owner review.
- STAFF: private staff conversation, suggestion inbox, ticket/bot/mod logs, `📜・server-log` operational notices and commands. Server Log uses the existing managed-channel key; only reviewed setup creates it.
- AFFILIATE STATS: private purchases/buyer-ranking using existing IG channel IDs and explicit Instant Gaming access.
- SUPPORT TICKETS: private ticket channels created on demand, and `website-applications` (staff only) once the owner confirms `/applications website`.
- EVENTS: event-calendar → events (all event cards and announcements; key `public-events`) → suggest-event → tournaments → giveaways. `#community-events` and `#event-announcements` were merged into `#events` (2026-12-22): never created again, existing ones stay at the end until the owner archives them. Reconciliation links existing Community Events; setup creates it only if genuinely missing; repair fixes known permissions/pins. Existing specialized layout sync retains its ordering policy. Full tournament/giveaway engines are not implemented.
- MINIGAMES (2026-12-24, below EVENTS): `🔢・counting` and `🐲・monster-hunt`, writable for members, and `🎲・coin-and-dice`, read-only with buttons. [Minigames](MINIGAMES.md).
- VOICE CHANNELS: common voice rooms and a generator. STREAMERS has its separate feature lifecycle.
- 🎮 GAMING: one shared category, optional role-gated text channels sorted alphabetically. No new per-game categories/LFG/create-voice channels.
- STAFF also contains private 🎮・games-log for threshold candidates and game administration.

Text channels commonly use emoji + ・ + kebab-case; category labels commonly use emoji + uppercase words. Voice names vary by feature. Reuse each service's normalizer/aliases instead of imposing a new global naming rule. Existing STAFF aliases are in cogs/suggestions.py.

## Configurable and dynamic resources

| Resource | Identity / owner |
| --- | --- |
| Guild and legacy selector/intro channels | config.py and environment bootstrap; see .env.example |
| External bot identities | bot_member:<guild>:<name> settings via Setup/Manage; legacy/environment fallback |
| Core channels/categories | settings keys managed_channel:<guild>:<name> and managed_category:<guild>:<name>, plus existing onboarding/legacy keys |
| Base profile roles | services/role_service.py; managed_roles stores kind/key/group and role ID |
| Server Booster lounge | services/server_booster_service.py; Discord native premium subscriber role owns membership, GamerHQ stores only the managed lounge channel ID |
| Game roles and optional channels | games.role_id / games.channel_id; legacy fields are migration hints; [Game system](GAME_SYSTEM.md) |
| Temporary game/common voice | temp_voice_channels; cogs/voice.py and temp_voice_service.py |
| LFG private text/voice/cards | lfg_events and related tables; [LFG](LFG_EVENTS.md) |
| Streamer Hub (hidden beta), retained legacy areas | managed channel/role settings; twitch_connections/twitch_live_deliveries; legacy streamer_profiles/streamer_channels retained. [Beta policy](STREAMER_HUB.md). |
| Tickets and suggestions | support_tickets/ticket_audit and suggestions; feature services |
| Fixed messages | existing feature setting keys; [Managed messages](MANAGED_MESSAGES.md) |

## Repair contract

### Explicit channel adoption

Desired state is GamerHQ's configured defaults plus persisted overrides; actual state is
Discord. `/server health` compares only. Explicit `/server sync-support`,
`/server instant-gaming` apply desired state within their existing scopes. `/server repair` fixes linked resources; `/server reconcile` only links IDs. There is no standalone `/server sync` command.

`/server adopt channel:<channel> aspect:<name|category|position|all>` runs in the opposite
direction: Discord → GamerHQ, after preview and **Confirm Adoption**. `all` is the
default. It does not edit Discord, messages, permissions or channel IDs. Cancel or
expiry writes nothing. Owner or Administrator access is required and checked again
at confirmation; only the preview author may confirm. A changed Discord snapshot,
mapping or saved override invalidates the preview.

Initial eligibility is deliberately limited to recorded IDs for `support-gamerhq`,
`gaming-news`, `gaming-deals`, `free-games`, `amazon`, `anime-deals`, `tech-deals`, `setup-deals`, `controller-deals`, `monitor-deals`, `ai-tools` and `electricity`. Names include
emoji/prefixes. Category adoption accepts existing public START HERE, SET UP YOUR PROFILE,
HELP & FEEDBACK, COMMUNITY or DEALS & SHOPPING only. Position means zero-based order among text channels in the
category, not Discord's raw position number. To adopt both a moved parent and position,
use `all` or adopt the category first. Name-only adoption leaves other desired fields
unchanged. Unknown channels, private feeds, roles and arbitrary overwrites are not
imported. This command does not import permissions; the event approval workflow below
supports one explicitly managed public posting setting.

Overrides use JSON in the existing `settings` table under
`managed_channel_state:<guild>:<logical-name>`, bound to the existing channel ID.
No new schema or channel registry is introduced. Missing/replaced IDs or protected
adopted categories require review; overrides are not silently transferred to another
channel. Setup, startup, sync and health never capture Discord as desired state.
Explicitly adopted names, parents and positions override the defaults, including the
default partner order. The default support channel is `💜・support-gamerhq`; its pinned
message content is independent of the channel emoji.

### Detected changes and approval

The first event-driven scope is the seven public boards above plus `ig-purchases` and
`ig-buyer-ranking`. Only their recorded managed IDs are monitored. Other core boards,
roles, voice channels, game areas, LFG and events are outside this first release.
`on_guild_channel_update` and `on_guild_channel_delete` detect name, parent, order,
managed-overwrite and deletion drift. Creation is not an import trigger. Discord events
do not identify the actor; changes by other integrations are treated as unapproved drift.

GamerHQ marks expected mutations before editing: per guild/channel/field, exact expected
value, consumed on a matching event, with a 90-second lifetime. Bulk ordering and category
permission propagation are covered. Unexpected fields remain reviewable; a known unsafe
private/bot permission change is repaired even if it matches an expected marker.
Non-critical updates coalesce for four seconds. Privacy/bot-access repair bypasses debounce.

Low risk (layout) and medium risk (public managed permission drift) create one private
bot-log notification with **Apply to Setup / Revert Change / Ignore**. Each action rechecks
owner/admin authorization, record revision, current Discord state and desired configuration.
Apply reuses persisted layout overrides for the seven public boards; it can additionally
adopt only `@everyone Send Messages` there. Unknown overwrites are never imported.
Private feed layout/permission adoption remains unavailable; Revert/Ignore are supported.
If no desired position was previously configured, position drift can be adopted or ignored,
but Revert refuses to invent a former desired order. Ignore does not change desired state;
Health still reports drift.

High risk means private exposure (including non-staff role/member grants) or lost required
bot access. GamerHQ immediately reapplies the existing known-safe permission helper and
notifies staff without an unsafe-approval button. A failed repair is recorded as critical
and retried by maintenance. This requires Discord permissions to edit the channel; it
cannot undo Administrator bypass or role changes outside the monitored scope.

Deletion does not immediately recreate a channel. **Restore Channel** reuses desired
layout, permission helpers and managed-message refresh, saving the new ID. Discord history
cannot be recovered. Ambiguous creation failures block blind retries to prevent duplicates.
**Remove from Setup** records `managed_channel_removed:<guild>:<key>`, clears only relevant
active channel/message/adoption mappings and retires editor state; future setup/sync honors
the removal. It does not delete another Discord resource. Re-enabling such a removal is a
deliberate configuration-maintenance action, not automatic name discovery.

Latest change records use existing settings keys `managed_change:<guild>:<channel-id>`.
Records and buttons survive restart; unresolved approvals expire after seven days without
adopting/reverting. The short debounce buffer and expected markers are in memory; events
missed during downtime are not replayed, so Health remains the read-only reconciliation tool.
The existing private bot-log is reused; no log channel is created and there is no public
fallback. Missing/unsafe logs retain records for retry and produce a Health warning. Pending
notification delivery is retried every minute; deleted approval messages can be recovered.
Health also lists pending, ignored, expired, failed and auto-repaired changes without writes.

Reuse persisted IDs first where supported. A rename does not prove that a resource disappeared. Feature resolvers differ: community/IG prefer mappings, partner resolution rejects conflicting names/IDs, and older game inspection still uses names in its plan. Inspect the relevant resolver; there is no universal resolver or ownership registry.

Fallback adoption must be unambiguous and scoped to the feature. Missing mapped channels can be recreated only by a feature's authorized repair path; not every feature auto-recreates. Persist replacement IDs, avoid repurposing unknown/private resources, and preserve history. See feature tests for exact retry policy.

onboarding_service preserves migrated welcome/newbies identity. Community repair adds guide/suggestions and reuses core boards. Partner migration journals known old resources; legacy_finance_service allows carefully verified retirement only during explicit owner repair. Startup and health never invoke that deletion.

For new managed channels: extend the existing owning service and inventory, persist identity, define initial visibility at creation, hook authorized repair and read-only health, register its fixed message if needed, and test repeat execution/deletion/ambiguity. Do not create channels solely in a one-off command callback.


## Role groups in the member profile (owner 2026-12-21)

Discord shows a member's roles by hierarchy position. **Apply Template** creates five
permissionless, non-hoisted divider roles (`services/role_dividers.py`, IDs in settings
`role_divider:<guild>:<key>`) and sorts the grouped roles under them, at the bottom of the
hierarchy. Staff, ranks, VIP and every other role keep their relative order above.

| Divider (shown as a full-width heading) | Roles below it |
| --- | --- |
| `🛡️ Team` | Staff and the reviewed team roles (Moderator, Event Manager, Commentator, Streamer); the roles stay where they are, only the divider sits directly above the highest one |
| `🏅 Rank` | XP rank roles Bronze–Legend plus the steps IV–I up to Diamond (28 roles; only the eight ranks are hoisted); they stay hoisted under Staff, the divider sits directly above them (XP ordering keeps it there) |
| `👤 Profile` | Gender, age group |
| `🖥️ Platform` | PC, PlayStation, Xbox, Nintendo, Mobile |
| `🎮 Games` | Game roles from the Game Library (A–Z), then a hand-made `Other Games` role |
| `🎨 Hobbies` | Hobby roles |
| `🔔 Notifications` | Community/Public Events, Giveaways, Gaming News/Deals |

- A divider only shows in a profile when the member holds it. The bot gives each member
  exactly the dividers of the groups they have roles in and removes them when the group is
  empty: once in the background after Apply Template, then on every role change
  (`cogs/role_dividers.py`). Nothing happens before Apply Template created the dividers.
- **No group colours** (owner 2026-12-21, RC46 Production): the first version coloured the
  grouped roles, and Discord colours a member's name by the highest coloured role, so many
  names turned green or purple. Apply Template now removes exactly those group colours
  (`0x9B59B6`, `0x3498DB`, `0x2ECC71`, `0xE91E8C`, `0xE67E22` on grouped roles);
  owner-chosen colours, ranks, Staff and VIP keep theirs.
- Per-game LFG ping roles (`🔔 … LFG`) are retired: the LFG system was removed in RC41,
  role sync no longer creates them and **Apply Template** deletes the old ones automatically (owner 2026-12-21; **Cleanup Roles** still offers them, together with
  unlinked roles named like an archived game).
- Follower roles per streamer (`🔴 Streamer • Name`) are retired (owner 2026-12-30): nothing creates them, and **Apply Template**
  deletes the old ones (`services/streamer_follower_roles.py`). A role with permissions is reported, not deleted.
- **Full-width headings** (owner 2026-12-21, Staging check pending): the old `━━ Games ━━` pills flowed inline between the role pills. Divider names now carry longer `━` lines on both sides (`━━━━━━ 🎮 Games ━━━━…`), so each divider fills a profile row and starts a new line. Apply Template renames the old dividers.
- Role icons need Boost level 2, so emojis stay in the role names.
- Member cards read an allowlist, so dividers never appear there.

## Server Booster experience

The Server Booster experience is optional and is not part of automatic core
server setup.

Use:

`/server manage → Server Boosters`

GamerHQ never creates a duplicate booster role. Discord's native Server Booster
role is authoritative.

Confirmed setup creates or adopts `💎・booster-lounge` under COMMUNITY and
applies a private allowlist for:

- current Discord Server Boosters;
- staff roles;
- GamerHQ bot.

Unknown/custom grants are removed during confirmed repair so a private booster
channel cannot remain accidentally exposed.

If Discord's native booster role is unavailable, setup fails closed and no
replacement role is created.

Future Progression/Achievement Skills may consume booster status for cosmetic
badges or milestones, but must not become the source of truth for booster
membership.

### Community forums

The Gaming Community template includes native `discussions` and `hobbies` forums under COMMUNITY. Existing matching forums can be linked through the reviewed setup; incompatible channel types, conflicting names and stale identities are held for review, not converted. New forums receive topic tags, posting guidance, list layout, a seven-day archive default and a required-tag flag. Existing posts and tag IDs are preserved. See [forum acceptance](development/COMMUNITY_FORUMS.md) for gates. No scheduled posts are activated by template setup.

**Channel emojis (2026-12-17):** neighbouring COMMUNITY channels have distinct emojis: `🌱・newbies`, `👋・introductions`, `💬・general`, `🎮・gaming-chat`, `📇・membercards` (🪪 showed as an empty box on some clients). **Apply Template** renames a channel only while it still has the exact old default name (`services/channel_labels.py`); names chosen by hand stay.

## Channel layout step (owner 2026-12-22)

`SERVER_BLUEPRINT` is the target layout, top to bottom. New servers are built that
way. For an existing server **Apply Template** runs `services/channel_layout.py`
**once** per layout version (`channel_layout_version:<guild>`):

1. The template creates the missing categories SET UP YOUR PROFILE and HELP & FEEDBACK.
2. Rename: `public-events` → `events`, `create-event` → `suggest-event`, `streamer-calendar` → `streamer-schedule`, `server-promotion` → `vote-for-gamerhq`,
   MARKETPLACE → DEALS & SHOPPING. Only while the old default name is still in place;
   names chosen by hand stay.
3. Move the profile channels and the help channels out of START HERE. Channel IDs,
   history, pins and permission overwrites stay; categories never sync permissions.
4. Sort channels and categories. Categories GamerHQ does not know keep their side:
   above the first known one they stay on top, all others (STAFF, tickets) follow
   after the last known one.

The **Update Server** preview lists every rename and move first. The result is one
entry *Channel layout updated* in the Owner Change Log; **Undo** → **Confirm Undo**
restores names, places and order (the two new categories stay, empty). Afterwards
changes the owner makes in Discord win again, the step does not run a second time.

Internal keys did not change (`managed_channel:<guild>:create-event`, …).
`onboarding_service.RENAMED` maps new names to them, so old and new names mean the
same resource in setup, health, repair and `{channel}` placeholders.

## 💜 SUPPORT GAMERHQ (owner 2026-12-21)

Part of the server template (blueprint). **Apply Template** creates the category
`💜 SUPPORT GAMERHQ` (logical key `support-area`, stored as
`managed_category:<guild>:support-area`, so it never mixes with the retired
`#support-gamerhq` board settings) and three public, read-only channels. Details:
[SUPPORT_AREA.md](SUPPORT_AREA.md).

| Channel | Content (one bot message, `services/support_area.py`) |
| --- | --- |
| `💎・server-boosters` | Boost goals (7 = Level 2, game icons on game roles; 14 = Level 3, custom invite link), live boost count, rewards: 2,500 XP per boost, VIP role while boosting, achievement |
| `🗳️・vote-for-gamerhq` (key `server-promotion`) | Vote for GamerHQ on server lists; link buttons from `data/support/links.json` (`promotion`). **Follow us** from `data/support/gamerhq_channels.json`, hidden while empty |
| `💝・donations` | Donation buttons from `data/support/links.json` (`donations`); says "not open yet" while empty |

**VIP role:** Apply Template adopts a unique permissionless `VIP` role or creates
one (stored `managed_role:<guild>:vip`). Members get it when they start boosting
and lose it when the boost ends (listener + start-up sync). Only VIP grants made by
the bot are taken back; a VIP role staff gave by hand stays. The bot role must be
above VIP.

## Feature and channel text

Owner rule 2026-12-21 ([AGENTS.md](../AGENTS.md#documentation-and-release-communication)):
change the channel text in the same PR as the feature. Where each text lives:

| Channel | Text source | Refreshed |
| --- | --- | --- |
| `#xp-progression` | `services/progression_structure.py` (`info_text`, `achievements_text`), rendered from the live Progression config | Every start + Server Structure / Apply Template |
| `#guide` | `services/community_structure_service.guide_text` (one message) | Every start |
| `#faq` | `data/faq/faq.md` | Every start |
| `#rules` | `services/managed_rules.py` | Apply Template / Rules editor |
| `#welcome` | `services/onboarding_service.py` | Apply Template |
| Welcome post on join (`#introductions`) | `services/welcome_post.py`, own text under **Members** → **Welcome Post** | On every join while turned on |
| `#choose-your-roles` | `services/role_panel_service.py` (`ROLE_GROUPS` in `services/role_service.py`) | Apply Template |
| `#applications` | `services/team_recruitment_board.py` | `/applications configure` |
| `#event-calendar` | `services/event_calendar.py` (`render`), from the live Event Manager list | Every 30 s when events change; channel created on first sync |
| Pinned welcome posts in `#discussions` and `#hobbies` | `services/community_forums.py` (`WELCOME`), buttons and topic ideas in `services/forum_buttons.py` | Apply Template |
| `#pets`, `#food`, `#memes-and-clips` (topic and pinned text) | `services/hobby_channels.py` (`CHANNELS`) | Apply Template |
| Post *Game Night Vote* in `#discussions` | `services/game_vote_post.py` (`text`) | Every vote, new week, Apply Template |
| `#streamer-setup` | `services/streamer_setup.py` | Streamer setup, Apply Template |
| `#streamer-clips`, `#streamer-cards` pinned text | `services/streamer_area.py` | Streamer setup, Apply Template |
| `#streamer-guide`, pinned `#streamer-lounge` post and STREAMERS | `services/streamer_area.py` | Streamer setup, Apply Template |
| `#counting` | `services/counting.py` (`intro_text`) | Every start, Apply Template |
| `#monster-hunt` | `services/monster_hunt.py` (`intro_text`) | Every start, Apply Template |
| `#coin-and-dice` | `services/coin_and_dice.py` (`intro_text`) | Every start, Apply Template |
| Translator channel (chosen by the owner, default `#world-chat`) | `services/translator.py` (`intro_text`) | Every start, **Repair Channel** in the Skill settings |
| `#server-boosters`, `#vote-for-gamerhq`, `#donations` | `services/support_area.py`, `data/support/links.json`, `data/support/gamerhq_channels.json` | Every start, on boost changes, Apply Template |
