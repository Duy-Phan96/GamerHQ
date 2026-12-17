# Member Profiles V2 — opt-in member directory

**Status:** owner-approved target design (#502, 2026-12-11); concept only.
Current source baseline: RC33-based `develop` at
`23ef8dd9a5ad0039f9617ac570831ddf9416080b` (2026-12-16). No implementation, schema,
permission change, Skill change or release admission is implied.

Tracking: [#502](https://github.com/Duy-Phan96/GamerHQ/issues/502),
[#46](https://github.com/Duy-Phan96/GamerHQ/issues/46) / F05 in the
[product roadmap](GAMERHQ_PRODUCT_ROADMAP.md). See
[Member Profile V1](../MEMBER_PROFILE.md) and
[progressive enhancement](PROGRESSIVE_ENHANCEMENT.md).

> **Owner change, 2026-12-16 (after the first Staging test of #607):** the hub
> was too complicated and cards do not belong in Introductions.
> - **Update Profile** opens the About Me form directly. A second board button,
>   **Show on member card**, previews and then posts, updates or removes the card.
>   Gaming Setup, Roles & Preferences, the field selector and Delete Private Draft
>   left the profile flow (games/platforms/roles have their own boards; the
>   age/gender flow is the separate **Personal Details** button).
> - Cards always show games, platforms and member since; the private preview
>   remains the consent artifact.
> - Cards go to a new bot-owned read-only channel **#membercards** that setup or
>   repair creates in COMMUNITY. **#introductions stays a normal writable chat.**
>
> **Owner change 2, 2026-12-16 evening:** member cards are **not voluntary**. The bot
> creates and refreshes a card for every non-bot member. Update Profile = answer the
> questions and submit; a **Preview member card** button replaces Show on member card.
>
> Sections below that mention the hub or the Introductions directory describe the
> superseded first design; current behaviour is in [MEMBER_PROFILE.md](../MEMBER_PROFILE.md).

## 1. Goal and non-goals

Make it easy for members to introduce themselves and discover compatible
gaming partners without turning onboarding into a mandatory questionnaire.
The existing **Update Profile** entry opens a private editor; the existing
COMMUNITY Introductions channel becomes a read-only directory of voluntarily
published, editable profile cards.

- Preserve existing role/game selectors, private `/profile [member]` and
  member-owned My Progression navigation.
- Reuse the mapped Introductions channel and its history; do not create a
  permanent channel per member.
- Do not automatically publish existing profiles, onboarding answers, private
  role data, member matching, unsolicited DMs or a public web directory.
- First coherent increment: text, native avatar, selected profile-safe gaming
  fields, preview/explicit consent, one card, edit and withdraw.
- Additional image uploads and public XP/rank/badge projection are separately
  qualified extensions, not prerequisites for the text/avatar core.

## 2. Current source and ownership

| Existing surface | V2 boundary |
| --- | --- |
| `cogs/roles.py`: persistent `gamerhq:roles:select` button, `open_profile` and `RoleSelectionSession` | Keep launcher identity; delegate existing role writes from the private hub. |
| `cogs/profile.py`, `services/member_profile_service.py` | V1 is a read-only projection of role/game/native data; current `/profile` is ephemeral, rejects a foreign-guild target and exposes progression navigation only to self. Do not reuse the complete V1 embed or private game-list attachment as a public card: they can contain age/gender and unselected games. |
| Game Library and existing role mappings | Remain the authoritative source for current gaming selections. Use only a positive, reviewed public-field allowlist. |
| `services/managed_message_service.py` | Preserve the existing managed Update Profile message/launcher. Do not put individual profile cards in the singleton pin registry or pin them as old onboarding guides. |
| `services/community_structure_service.py` | Owns structure reconciliation; currently calls `set_writable` for Introductions. Directory policy must be coordinated here, not applied as a one-off Discord overwrite. |
| Progression Skill and Host member UI | Authoritative source for XP/levels/ranks/badges and their visibility; no copy of XP, awards or rank state in V2. |

Host owns the Discord UI, trusted identity, authored profile data, consent,
card binding and managed-channel access. Skills retain their own domain
state. No Skill-private imports, new cross-repository implementation or
parallel profile authority.

## 3. Member journey

1. **Update Profile** opens an actor- and guild-bound ephemeral hub. Keep
   **Roles & Preferences** and **Gaming Setup** as entry points to existing
   selectors. Their updates do not require a published card.
2. **About Me** opens the following optional English prompts. Allow skip,
   edit and clear. No sensitive personal information is required.

   | Prompt | Maximum |
   | --- | ---: |
   | About me | 400 characters |
   | What are your hobbies and interests? | 200 characters |
   | What are you looking for on GamerHQ? | 200 characters |

3. Let the member choose which supported gaming/native fields to display.
   Proposed conservative default: optional gaming fields are not published
   unless selected. The native display name and avatar identify the card.
4. **Preview Profile** shows the exact proposed public projection privately,
   including the destination and an explanation of what guild members can see.
   Nothing is posted or written to public state by preview.
5. **Publish Profile** is a deliberate confirmation of that preview revision.
   The first publication creates one bot-authored card; a later confirmation
   edits that exact card. Cancel leaves the previous public snapshot unchanged.
6. **Withdraw Profile** requests removal of the verified owned card. After
   confirmed removal, the member can edit a private draft and deliberately
   republish. Provide separate deletion of authored draft data (retention
   policy below). Existing role/game state is not reset.

## 4. Public card

English, compact and mobile-friendly. Omit empty sections; bound all fields
and total embed size, including Unicode; escape Markdown and mentions and
disable allowed mentions. Render only validated affirmative selections.

- Discord display name and native avatar; member since when approved.
- About Me, Gaming (selected games/platforms and supported opted-in
  playstyle/languages), Interests, Looking For.
- Future level/rank, badges and Server Booster only through current
  authoritative projections and reviewed disclosure policy.

No age, gender, real name, precise location, contact details, staff roles,
private draft, raw onboarding answers, notification-role list or complete
private game attachment. Never assume that data visible in a role or private
profile is suitable for a directory. No @everyone, role pings or auto-DMs.

## 5. Proposed state and lifecycle

A reviewed additive migration in the existing tenant-scoped Host store
(`database/tenants.py`, `database/db.py`) is required before implementation.
Conceptual records, not an accepted schema:

| Field group | Purpose |
| --- | --- |
| Guild ID + member ID | Unique tenant/member key, derived from trusted interactions; do not accept caller-supplied ownership. |
| Draft and monotonic revision | Newly authored optional content/field choices only; editable privately. |
| Last published revision and consent | Explicitly confirmed public snapshot; editing draft never silently changes it. Store choices and reviewed projection evidence, not a second authority for native/Skill state. |
| Verified channel/message binding | Exact managed Introductions identity and exact bot message ID, one card per consenting member. |
| Publication intent / outcome | Distinguish pending operation, confirmed publication/withdrawal and review required after uncertain Discord responses. |

Suggested states: draft-only, pending publish, published, pending withdraw,
review required. Serialize effects per guild/member; reject stale revision or
foreign actor. Verify current membership, channel mapping, effective permissions,
consent and message ownership before effect. Use exact durable identity; do
not discover by display name or scan unrelated messages. Persist intent before
a Discord write. A definitive failure is different from a lost response: no
second create following an uncertain send until identity is reconciled. A
failed/uncertain delete is not confirmed withdrawal.

On confirmed deletion of the exact card, an explicit new publish can recreate
it; no scheduled blind recreation. A remapped/missing channel, conflicting
message ID, member departure, staff moderation or lost response requires
reviewed reconciliation. No cross-guild reads/writes. Do not post during
repair simply because private drafts exist. No automatic re-publication on
rejoin. Reconciliation may later refresh approved native selections with
debouncing and permission/consent checks, but must never publish an unconfirmed
authored draft.

## 6. Community structure dependency

Coordinate with the owner of `community_structure_service` and the parallel
Community Forums/Publishing track ([#466](https://github.com/Duy-Phan96/GamerHQ/issues/466)).
This concept does not modify any of those modules.

- Use the exact mapped COMMUNITY Introductions text channel; retain its
  Discord ID, existing history and unrelated pins. Preserve existing
  conversations; cleanup is a separate owner-approved operation.
- Ordinary members may view cards, but not send messages, create public or
  private threads, or send in threads; review existing role/member overrides
  and effective rights. Preserve intended staff moderation and only the
  bot rights required for its own card lifecycle.
- `community_structure_service.migrate_boards` currently makes Introductions
  writable. A future scoped PR must align the template/blueprint in
  `server_setup_service`, mapping/adoption, structure migration/repair,
  restore, `server_operations` rights reporting and read-only health
  checks. Reuse reviewed read-only policy in `onboarding_service` only
  after checking its effective staff/Moderator and thread permissions.
  No wider Core permission grant or automatic grant of elevated roles.
- Existing onboarding obsolete-pin cleanup must not match authored profile
  text as an obsolete bot guide. Keep cards unpinned and outside legacy pin
  keys; protect verified profile identities and test adversarially similar
  text. Never delete user history as a side effect of setup.
- Discussions/Hobbies remain native conversation forums; Progression remains
  an independent board. The directory is neither a chat nor a forum.

## 7. Progression dependency

Coordinate with [#458](https://github.com/Duy-Phan96/GamerHQ/issues/458),
[#462](https://github.com/Duy-Phan96/GamerHQ/issues/462),
[#468](https://github.com/Duy-Phan96/GamerHQ/issues/468) and
[#511](https://github.com/Duy-Phan96/GamerHQ/issues/511), including the
current independent rank/board work. See [Progression](../skills/progression.md).

Current Host `services/progression_member_ui.py` exposes the self-only
`progression.member-status.v1`, `progression.leaderboard.v1` and
`progression.leaderboard-visibility.v1` navigation, gated on the installed
and running Skill. Self-status is not a public directory contract. Do not
reuse it to read another member or bypass leaderboard visibility. Rank
thresholds, current level, award sources and badge state stay in their
owning system; never award XP for publishing a card or calculate ranks twice.

Text/avatar core must function with Progression unavailable. A later
explicitly reviewed public-safe projection must respect the separate
visibility choices and current authority, omit unavailable/private fields
and remove revoked disclosure on approved refresh. Define the public
contract/visibility with the Progression owner before implementation; do
not modify `progression_*`, Event Manager or XP Skill repositories here.

## 8. Optional additional image

Native Discord avatar is the default and sufficient for core V2. A later
optional attachment can show a gaming setup, pet, hobby or a personal photo.
Verify supported upload/edit/removal mechanics in the pinned Discord
library, MIME and content validation, file size/dimension limits, metadata
and moderation handling, safe rendering and retention. No arbitrary URL
fetch (SSRF), external hosting by default, scraping or reliance on an
expiring ephemeral attachment URL as permanent storage. Preview, separate
consent and replace/remove are mandatory for that extension.

## 9. Acceptance and rollout

| Gate | Evidence before release |
| --- | --- |
| Existing member journey | Existing Update Profile and games selectors unchanged; self-only Progression and private `/profile` preserved. |
| Consent and privacy | Optional prompts, max lengths/Unicode, skip/clear/preview without public mutation, exact revision publish/edit/withdraw; no unselected or sensitive fields, mentions, private attachments or draft disclosures. |
| Identity and retries | Two members and two guilds; stale actor, role revocation, nonmember/bot, ambiguous binding, concurrent publish, lost send/edit/delete, restart, exact deletion recovery, no duplicate posts or unrelated deletion. |
| Directory ACL | Non-admin member can read but cannot send/thread/reply; intended staff and bot rights intact; effective overrides, repeated setup/adoption/repair/restore and missing/remapped channel; existing history unchanged. |
| Lifecycle | Moderation/report, departure, rejoin, deletion/retention and failed withdrawal handling; no automatic recovery publication. |
| Dependencies | Progression missing/disabled, opt-out and unauthorized disclosure; current authoritative selections and no XP/role writes by directory. |
| Release | Additive schema/provision/upgrade/backup/restore and rollback tests; exact-head offline CI and separately approved Staging two-account and Servertest repair/permission acceptance. |

Use the [development workflow](../DEVELOPMENT_WORKFLOW.md) and
[release workflow](../../RELEASE_WORKFLOW.md). Before any implementation,
coordinate exact base, shared files, migration, permissions and acceptance
with the owner and parallel workers. Rollback disables the publication
entry/effects and restores the reviewed prior ACL policy only when authorized;
retain history, verified bindings and member deletion controls. No destructive
automatic cleanup. Production remains a separate protected owner gate.

## 10. Decisions before implementation

- Confirm public optional-field defaults (proposed explicit opt-in), permitted
  native fields and the precise public Progression disclosure contract.
- Confirm moderation responsibilities/report route, departure/unpublish
  behavior and deletion/retention of private drafts, snapshots and backups.
  Proposed: withdraw removes verified public card; separate delete removes
  authored draft; removal on departure where identity is verified; uncertain
  outcome stays for reviewed recovery. No automatic republish.
- Approve concrete tenant schema and concurrency/recovery protocol,
  mapping/ACL migration and rollback before code.
- Confirm optional-image feasibility, moderation and retention in a later
  increment. Do not block the text/avatar core on that decision.

All of the above is a design/acceptance proposal constrained by the
owner-approved #502 experience, not a development or deployment approval.
