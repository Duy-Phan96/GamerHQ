# Permission contracts

**Staff/private channels must never become visible to normal members through repair, sync, migration or fallback logic.**

Use `services.discord_permissions` for capability checks and the Core install request. Each feature retains its own overwrite and ownership policy.

## Discord install and capability matrix

The v1 Core install baseline is `CORE_INSTALL` in `services.discord_permissions`.
The invite generator, setup and pilot checks use that same list, derived from `CORE_FEATURE_PERMISSIONS`. Owner **Host Permission Check** in `/server manage` and `/server setup` reads the current role/member inventory and shows missing permissions grouped by core feature. An authorization link targets the current guild and bot; only Discord and the owner can grant rights. The check never edits roles. Skill manifests
declare additional guild permissions when needed, and the Host checks them
before enablement and restore. Destination and hierarchy checks remain with
the feature that owns the affected resource.

| Scope | Discord permissions and checks |
| --- | --- |
| Core install and managed entry points | View Channel, Read Message History, Send Messages, Embed Links, Attach Files and **Pin Messages**. Setup checks the destination's effective view/history/send/pin permissions before publishing. Reports and feature previews remain read-only. |
| Private member profile | Existing requester-only interaction response; long game-list export uses the existing Attach Files permission and interaction upload size limit. If either precondition fails, retain the bounded private preview without the attachment; never grant permissions or retry publicly. |
| Core structure, onboarding and role selection | Manage Channels for structure, Manage Roles for role assignment and channel overwrites, and Manage Server for native Community Onboarding. Managed roles must be editable and below the Host's top role. Staff access roles carry zero guild-wide permission bits. Validate the actual parent category and private overwrite policy before creation. |
| Core board overwrite policy | Add Reactions, Use Application Commands, Send Messages in Threads, Create Public Threads and Create Private Threads. Discord requires the bot to hold the bits it sets or denies in creation overwrites. The template uses these permissions to enforce member interaction and read-only board rules. |
| Tickets, Suggestions, Staff logs and Owner Change Log | Feature-owned private access, read/history, posting and embeds in approved destinations. Channel/overwrite changes require Manage Channels/Manage Roles as applicable. Manage Messages is required by the existing ticket write contract and is included in Core install. It does not replace Pin Messages. |
| Community forums | **Manage Threads** (optional, `RECOMMENDED_FEATURE_PERMISSIONS`; requested by the authorization link but never required for admission or setup) so Apply Template can pin the forum welcome posts in #discussions and #hobbies. |
| Minigames (`#counting`) | View Channel, Read Message History, Send Messages, Add Reactions and Pin Messages, all part of Core. Reading the numbers needs the optional **Message Content Intent** (Developer Portal switch, not a server permission); see [Minigames](MINIGAMES.md#privacy). |
| Minigames (`#monster-hunt`) | View Channel, Read Message History, Send Messages, Embed Links, Attach Files and Pin Messages, all part of Core. No Message Content Intent. |
| Minigames (`#coin-and-dice`) | View Channel, Read Message History, Send Messages, Create Public Threads, Send Messages in Threads, Attach Files and Pin Messages, all part of Core. No Message Content Intent. |
| Welcome post | View Channel and Send Messages; Embed Links for the card and Attach Files for its banner, all part of Core. Without them the post is plain text or has no banner. |
| Looking for players in game channels | View Channel, Send Messages and Embed Links, all part of Core. The ping of the game role needs the optional **Mention @everyone, @here, and All Roles** (`RECOMMENDED_FEATURE_PERMISSIONS`, owner choice 2026-12-31); without it the card appears without a ping. The bot itself blocks every ping of a role or everyone that its code does not name (default in `bot.py`), so grant it only to a version that has this default. |
| Translator channel | View Channel, Read Message History, Send Messages, Embed Links, Pin Messages, Manage Channels and Manage Roles (channel permissions), all part of Core. No Message Content Intent, no Manage Webhooks. The settings screen checks them before it uses a channel. |
| LFG and voice | Core publishes the LFG entry point. Private invite links require Create Instant Invite in their destination. Built-in temporary voice requires View Channel, Connect, Speak, Move Members and scoped channel/overwrite management; these are included in Core install. Voice permission changes belong to the responsible feature. |
| Event Manager and external Skills | Existing Skill capabilities authorize Host adapter calls. Host-managed event destinations require scoped channel creation/overwrites and approved view/history/send/embed access. Discord-native scheduled events are mirrored by the Host (`services/discord_scheduled_events.py`, owner choice 2026-12-21) and need the optional **Manage Events** (`RECOMMENDED_FEATURE_PERMISSIONS`); without it the mirror does nothing. Permission checks do not grant Skills access to arbitrary channels. |
| Marketplace, Affiliate, KAMEX, Streamer and specialist integrations | Preview each separately. Feed publishers get view/history/send/embeds/attachments only at approved destinations. Affiliate Stats also requires an explicitly verified Instant Gaming identity. Streamer follow roles require scoped assignment and hierarchy checks. Existing reference-only sections carry no install requirements. |
| Advanced repair and moderation | View Audit Log supports observer/adoption evidence where configured. Timeout, kick, ban, webhook management and mass mentions (except the game role ping above) are outside the baseline. Review individually if a feature needs them. Administrator is excluded from the install request. |

For roles, use **Server Settings → Roles → a role assigned to the actual GamerHQ bot** (not necessarily named Host) to review the missing permission or hierarchy. For channel findings, check effective Host member and role overwrites. A category change propagates to all synced children, while a channel-specific overwrite can end sync. Preserve private visibility and review affected children before any category change.

| Area | Existing implementation and policy |
| --- | --- |
| Public boards | onboarding_service.guide_overwrites / set_read_only preserve relevant custom policy while restricting member posts/threads; Staff/GamerHQ can publish |
| Instant Gaming feeds | instant_gaming_service.overwrites: News/Deals public read-only; Purchases/Ranking explicitly private; internal Staff posting follows the category |
| Staff identification | onboarding_service.is_staff recognizes non-default, non-managed roles with administrator/manage_guild/manage_messages/moderate_members |
| Tickets | ticket_service.private and check_private: creator + authorized Staff + GamerHQ; EVENT_REQUEST only adds the existing reviewed permissionless Event Manager role to that verified ticket chat (read/history/send while open; read-only when closed). No category, audit log, application or other support ticket access; no new Core permission. Old dedicated role access must be revoked and verified before an owner-confirmed remap; the entry action is hidden without a valid reviewed mapping. |
| Suggestions | cogs/suggestions.py private_overwrites and existing STAFF aliases/inbox mapping |
| Server Log | server_log_service: stored STAFF channel only; everyone/nonstaff denied view, Staff read/history, GamerHQ post/embed. No startup creation; unsafe visibility blocks notices. Administrators bypass Discord denies. |
| Game areas | game_service creates category/children gated by the game's role; @everyone denied visibility |
| LFG private events | cogs/lfg.py participant-specific text/voice access, reconciled after membership changes |
| Temporary event voice | services/event_voice_access.py: public event = everyone views, only players, staff and the bot connect; private event = hidden. Optional **Set Voice Channel Status** for the hint |
| Temporary voice | temp_voice_service resolves DB ownership, rechecks owner/Staff, preserves/restores connect overrides on lock/unlock |
| Music bots | music_bot_service allowlist and TEXT_RIGHTS/VOICE_RIGHTS; denies management rights and excludes protected/private areas |
| Streamer resources | cogs/streamer.py owns its follower/area/voice policies; do not treat them as common game rooms |

## Overwrite safety

An @everyone deny alone is insufficient if another role/member explicitly grants access. Check all relevant targets and effective permissions. Discord Administrator bypasses channel overwrites; channel denies do not neutralize that role.

Build private overwrites at creation time. Move channels without blindly syncing permissions from the destination; apply necessary privacy changes together with relocation. Preserve unrelated bits where the feature allows them. Read-only includes thread posting/creation where implemented, not just send_messages.

For Instant Gaming, the stored bot assignment (or INSTANT_GAMING_BOT_ID bootstrap fallback) must resolve to an actual external bot member. Grant only that identity the five posting/read/embed/attachment rights; do not grant everyone a bot permission or invent a role by name. Other integrations have separate boundaries.

Host/creator status is not blanket administration. /server setup is owner-only; administrative commands and persistent UI recheck current authorization. Temporary voice owners use GamerHQ controls rather than receiving general channel-management power.

## Verification

Managed-change approvals never import arbitrary overwrites. On the seven public support/
partner boards, an explicit approval may persist only `@everyone Send Messages`; other
managed bits remain authoritative. Private IG exposure or loss of required bot access is
auto-repaired and privately logged, never offered as an unsafe adoption. Log delivery
requires an existing private bot-log and fails closed if normal members could read it (Staff roles and the linked GamerHQ Staff role may);
the log and Server Check name the reason.

DEALS & SHOPPING uses the existing public read-only guide policy. Known information boards
retain category inheritance when their overwrites match; Instant Gaming feeds also need the
configured external bot's explicit posting grants. Unknown channels with independent
interactive overrides are untouched. If an unknown child is still permission-synced with a
category needing repair, category permissions are retained to avoid propagating changes to
that child. Known boards/feeds are repaired individually and Health reports the category
as REPAIRABLE; review that child's intended permissions before repairing the category.

Test ordinary member, Staff, owner/admin, configured bot and an unrelated explicit grant; test revocation and repeat repair. Include private/public relocation, bot replacement and unrelated override preservation when affected. Health diagnoses without writing. Offline overwrites are evidence of policy, not proof of actual Discord role hierarchy or external-bot configuration; use the [release checklist](../RELEASE_CHECKLIST.md) for live acceptance.


AFFILIATE STATS denies normal-member visibility and grants only Staff, GamerHQ management and the verified Instant Gaming identity access. Gaming Bots is a cosmetic group, never a private-access role. DealGecko has explicit Free Games posting rights only. Existing bot Administrator permissions cannot be neutralized by channel denies; health requests manual reduction.

## Read-only modes

The existing `onboarding_service.guide_overwrites` selects its mode by persisted managed ID first, then the channel alias. Both modes allow everyone to view/read history and deny normal messages, thread messages and public/private thread creation. Staff and GamerHQ retain publishing rights. Feature helpers retain integration-specific grants and adopted posting policy.

| Mode | Boards | Member interaction |
| --- | --- | --- |
| READ_ONLY_STATIC | rules, announcements, guide, gaming-news, free-games; Marketplace category default | Add Reactions denied; existing application-command and external-emoji policy retained |
| READ_ONLY_INTERACTIVE | welcome (Get Started), choose-your-games, choose-your-roles, suggestions, looking-for-group, support-gamerhq, need-support, gaming-deals, amazon (headset-deals), anime-deals, mouse-keyboard-deals, controller-deals, monitor-deals, pc-parts-deals, ai-tools (ai-news), electricity (random-coupons), community-events | Add Reactions and Use Application Commands explicitly allowed; existing buttons/selects retained |

Tournaments and Giveaways retain their existing permissions/content. Pure automatic news/free-game feeds do not need new reactions; deal/offer boards have link buttons or request actions. Unknown boards are not newly enrolled in repair. Custom visibility and unrelated overwrite bits remain untouched; only contract bits are repaired. Explicit child overrides override a restrictive parent on interactive boards; category changes retain the existing guard for unknown permission-synced children.

Discord has no separate channel permission for buttons/select menus. Allowing application commands does not bypass command-specific authorization. Standard Unicode/server emojis need no additional external-emoji grant here. `USE_EXTERNAL_EMOJIS` is the permission for other servers’ custom emojis and is left unchanged. `ADD_REACTIONS` denial prevents adding a new reaction, not joining an existing one. See the [official Discord permission reference](https://docs.discord.com/developers/topics/permissions).

Health compares these managed permission bits without writing, reports Repair availability, and checks Community Events placement/order. Owner `/server reconcile`, then `/server repair` (preview and confirm) applies changes; offline checks do not replace live ordinary-member acceptance.

## Optional dedicated game channels

The shared GAMING category is private by default. Each managed game text channel
denies @everyone visibility and grants its own allowlisted game role view/history
and chat. Staff/admin and GamerHQ retain access; unrelated explicit viewing grants
are removed on these channels only to enforce role-gated visibility. Notification
roles do not grant access. Existing unrelated deny bits are preserved.

STAFF games-log uses the private server-log policy: staff read/history, GamerHQ
posting/embeds, no ordinary member visibility. Candidate buttons recheck owner/admin
access; staff reading the log does not automatically authorize channel creation.

## Owner Change Log

Use a compact access list (at most @everyone, owner and GamerHQ), not one deny per
server/game role. Confirmed repair replaces this mapped channel's ACL only and
never changes guild roles or synchronizes broad STAFF grants into it.

An Administrator can still see the channel. Only the non-sensitive launcher is
posted there; history, change details and Undo/restore actions are owner-authorized
ephemeral responses. See [Owner Change Log](OWNER_CHANGELOG.md) for setup, retries,
privacy limitations and regression coverage.


### Skill message destinations (Issue #445)

Recurring Posts destination discovery is Host-owned and uses the current Discord
channel/role/member inventory. Text and announcement channels are eligible for
plain messages when the bot has effective View Channel and Send Messages and
the authenticated manager can view the channel. Private or Staff channels are
not excluded just because @everyone cannot view them. No global Administrator,
Embed Links or Read Message History grant is required for plain text; embeds
need Embed Links at send time. Preview/create/update and delivery revalidate
permissions; Discord remains authoritative at the send boundary. Missing rights
never trigger automatic permission or role changes.

## Community team recruitment (Phase 4, #459)

Initial private intake is optional, disabled by default per guild and position.
Only the current server owner can preview and confirm opening/pausing via
`/applications configure`. No permission or role grant is performed. Applicants
must be current members; answers go into the existing private support ticket
using its existing staff access policy, not a public channel. Existing staff
with approved ticket visibility can see application answers. This access scope
and retention must be reviewed before live activation; do not broaden Staff
permissions or grant access to applications merely to support events. Existing
support ticket requirements and recovery checks apply without new Discord
permissions. The future moderator role must not carry Administrator, Manage
Server or Manage Roles; no automatic Kick/Ban or unrelated private-area grants.
Official-event actions must be separately authorized by the Skill.

Each new application mentions the server owner once in the private `#ticket-logs`, with the
ticket link and without the answers. Everyone else is never mentioned there.

`/applications website` (owner only, off by default) lets people without membership apply on the
website. It creates one private channel with the ticket category's Staff access. The message there is
the only record of the contact details; any Staff member can delete it, and it expires by itself.

Application acceptance/decline is owner-only and separately confirmed; the
applicant alone may withdraw an undecided open application. Decisions persist
in the existing private ticket audit and do not assign a role, close the
ticket, or change permissions. Application history is excluded from generic
permanent ticket deletion until an explicit retention policy is reviewed.

Owner UX correction: current administrators as well as the owner can decide
applications in the private ticket; ordinary Staff cannot decide. Applicant edits
are limited to their own undecided ticket. Decline note is private; automatic
closure after verified delivery plus 24 hours retains history. Role assignment
still requires reviewed owner configuration and separate authorization checks.

Accept role assignment uses owner-configured existing dedicated role with exact
permission fingerprint, current hierarchy and channel grants checked. Moderator
may have Manage Messages, Manage Threads and Moderate Members only (existing
Staff ticket visibility applies); Event Manager role has zero direct permissions,
no arbitrary private access (only the typed EVENT_REQUEST chat exception described above). No Administrator, Manage Server, Manage Roles,
Kick/Ban or role creation. Durable pending grant is verified before acceptance;
uncertain effects are observed, never replayed automatically.

### Managed Rules

Rules uses the existing public-board permission contract: View Channel and Read
Message History for review; additionally Send Messages and Pin Messages for
publication/recovery. The existing read-only public Rules channel is required.
No extra Core permissions or role/category grants are introduced. Publication and
migration require the server owner; content editing uses the existing current
owner/Administrator authorization. Moderators with Manage Messages alone are not
authorized to edit the managed board. Native Discord Rules Screening is separate.

### Commentator / Caster

Commentator recruitment reuses the same private ticket decision policy. A
separate owner-reviewed existing role has zero direct permissions, no Staff
access, no unrelated private channel grants and no Official Event organizer
authority. Moderator, Event Manager and Commentator role mappings must remain
mutually distinct, including in the atomic mapping confirmation. No new bot
permissions or automatic voice access. Event-specific casting access is deferred
until the separately reviewed event voice design.

### Native Community forums

Forum creation uses the reviewed existing Manage Channels capability and parent category permission policy. Forum posting needs effective View Channel, Read Message History and Send Messages; replies need Send Messages in Threads. Staff thread moderation requires the appropriate Discord Manage Threads permission (verify separately; no blanket grant or Core mask expansion). Verify actual member and staff permissions on Staging before declaring the feature accepted. Never repair private visibility by widening access.

Manual community publishing uses fresh current guild/member/role and destination evidence. Owner, Administrator or actual Manage Messages/Manage Threads authority; effective View Channel and Read Message History for the actor, plus moderation permission at destination for non-owners. Host needs View Channel, Read Message History and Send Messages (Send Messages in Threads for open public threads), plus optional Create Polls only for native polls. Current public text/news channels and open public threads are supported regardless of managed mapping; private/role-hidden destinations, locked/archived threads and DMs are excluded. Explicit forum-topic creation is limited to linked public forums; non-moderated tags only. No new Core permission, no privilege grant to a role merely named Staff.

Alignment with the dedicated Moderator role (RC36 port, #466): the forum and
publishing checks read the actor's effective Discord permissions only. A member
holding the owner-mapped Moderator role qualifies because that role may carry
Manage Messages and Manage Threads; the mapping itself grants nothing extra.
Event Manager and Commentator roles have zero direct permissions and therefore
cannot publish. Forum setup/repair never adds or edits role permissions; the
reviewed Managed Rules editing rule (owner/Administrator only) is unchanged.
