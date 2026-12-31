# Member Profiles

## Member Profile V1

The V1 command is a **read-only projection** of existing authoritative state.
V2 stores only opt-in authored content and directory consent/binding evidence.

## Entry point

`/profile [member]`

Without a member argument, the command shows the caller's profile. A supplied
member shows the selected member's V1 profile in a requester-private response.

## Authoritative sources

| Profile field | Source of truth |
| --- | --- |
| Age | managed GamerHQ age role |
| Gender | managed GamerHQ gender role |
| Platforms | managed GamerHQ platform roles |
| Games | Game Library role mapping + current Discord membership |
| Server Booster | Discord native Server Booster role |
| Member since | Discord member join timestamp |

Unknown roles, retired mappings, notification roles, staff roles and internal
administrative metadata are not rendered.

## Privacy

V1 only projects information that is already represented as visible member
roles or ordinary Discord member state. It does not expose moderation state,
internal IDs, hidden configuration or arbitrary onboarding answers.

Future onboarding questions must **not** automatically become profile fields.
Each new field needs an explicit profile-safe decision.

## Relationship to onboarding and game selection

Member Onboarding and Update Profile remain the write paths for personal role
state. Choose Your Games remains the write path for game membership.

Member Profile only reads those existing sources.

## Future Skill integration

Progression, achievements, event history and similar features are intentionally
out of scope for V1. A future Skill-facing profile contribution contract may be
added when a real external Skill requires it.

Until then, Skills must not import private profile implementation details or
create competing profile state.

## Profile V2 — member cards (#502)

Owner decision 2026-12-16 (second Staging round): **every non-bot member has a
member card**; it is not opt-in. The bot creates and refreshes it.

| Button (Profile Settings) | Effect |
| --- | --- |
| Update Profile | Opens the **About Me** form: about me (400), hobbies and interests (200), looking for (200). Submit saves and refreshes the card. Nothing else to confirm. |
| Preview member card | Private view of the member's own card with a link to it in `#membercards`. |
| Personal Details | The existing optional age/gender flow (unchanged). |

When cards are written (`profile_directory_service.sync_card`):
- on member join, on role/display-name/avatar change, after Update Profile;
- a bounded pass every 10 minutes (at most 25 members per guild) backfills
  existing members and recreates a card that was deleted. Unchanged cards
  cost no Discord write; an uncertain earlier write (state publishing,
  withdrawing, review) is never retried automatically.

Each card and the private `/profile member` view of another member have a **Message** button
(owner 2026-12-29, `services/member_card_buttons.py`). It opens the member's Discord profile, where
one can write to them; the bot sends nothing, and Discord's own privacy settings decide who may.
**Say Hi** and **Follow** are frozen on member cards (owner 2026-12-30: **Message** and **Say Thanks** are enough;
`MEMBER_CARDS` in `services/contact_switch.py`). Only streamers can be followed, on their
[Streamer Card](STREAMER_HUB.md#streamer-card), once an administrator uses `/server manage` → **Members** →
**Follow Streamers** → **Turn On**. The kept code works like this:
**Say Hi** (owner 2026-12-29, `services/say_hi.py`) has the bot send the member a short private message
with the sender's name and a link to their profile: once a day per member, at most 5 members a day,
not during a timeout (off switch: setting `say_hi_off:<guild>:<member>`). Only the current day's pairs are kept (`say_hi:<guild>`). The Staging
pilot blocks all bot DMs, so the delivery itself cannot be tried there.
**Follow** (owner 2026-12-29, `services/member_follows.py`) appears only on cards of members who turned
**Let Members Follow Me** on; it is off by default. Followers (at most 25 followed members each) get one
private message about a minute after the member joins or hosts (organizer or co-host) a public event, with links to the event and the
card. Private events, joining again and further dates of a recurring event send nothing, and followers
who take part themselves are left out. Pressing **Follow** again stops it; turning the switch off removes
all followers. Leaving the server removes a member everywhere, with or without a card, together with their Say Hi
switch; departures missed while the bot was offline are caught up after the start (`contact_settings.forget_departed`). The member sees how many follow, not who.
Both switches are under **Preview member card** and behind **Say Hi** or **Follow** on the own card
(`services/contact_settings.py`).
While Say Thanks is on, there is also a **Say Thanks** button
([details](skills/progression.md#say-thanks-on-member-cards)). Existing cards get changed buttons in
the 10-minute passes.

A card shows the member as a clickable mention at the top (shows the server name, opens the Discord profile; mentions in embeds never ping; no separate title, so the name is not doubled; no username), avatar, About Me, interests, looking for (when
filled), current games and platforms (from roles) and member since. Age,
gender, staff/notification roles, XP/rank and booster status are never shown.
Leaving the server removes the card (existing departure cleanup); rejoining
creates a fresh card without the old text.

### Identity, permissions and lifecycle

- Cards live in their own bot-owned channel **`#membercards`** in COMMUNITY.
  Setup/repair (`community_structure_service.migrate_boards`) creates it once,
  maps it as `managed_channel:<guild>:membercards`, keeps its ID and history,
  and applies `profile_directory_policy.directory_overwrites`: everyone can read, ordinary
  members cannot post, react or create threads; staff moderation and the bot's
  post/embed rights stay. `#introductions` is a normal writable member chat again;
  the template (`server_operations.introductions_rights`) undoes only the everyone
  read-only bits an earlier build set. Setup/repair in the UI runs through the
  template, so `#membercards` is also a `SERVER_BLUEPRINT` row.
- If the channel is missing or not read-only, members get "Member cards are not
  set up correctly yet. Ask staff to run server setup or repair." instead of a
  generic error, and the reason is logged.
- The additive Host table `member_profile_cards` stores a tenant/member key,
  authored draft, opt-in choices, membership epoch, revision and opaque marker.
  Consent digests and exact bot channel/message IDs are operational evidence,
  not a copy of the authoritative role/game/Progression state. All effects are
  serialized and use a durable revision-checked intent before Discord writes.
- On a confirmed deletion of the exact old message, a newly confirmed preview
  may create a replacement. A wrong marker/author, remapped channel or ambiguous
  create response blocks a second create. Known pending/uncertain card bindings
  can be withdrawn explicitly after exact verification; a definitive Discord
  permission refusal is not treated as a successful write.
- Raw departure events (including uncached users) scrub authored data and remove
  a verifiable card. A bounded pass of at most 20 stored member identities every
  five minutes per guild checks exact membership/join epoch for missed events;
  it never searches Discord history or republishes. Rejoining never restores
  old text or automatically posts. Failed or ambiguous deletion is a review
  case, not confirmed removal.
- A minimal identity/revision tombstone prevents stale interactions from
  recreating old state. Draft deletion does not erase existing backups or a
  previous public snapshot. The owner must review backup retention and
  member-erasure handling before rollout.

### Moderation, recovery and release

Members can contact existing server staff or use Discord's native message
reporting. Staff should moderate inappropriate cards using existing rights.
Since 2026-12-17 new and re-rendered cards have no footer; the bot recognises its card by the stored message ID plus the member line (`<@id>` + "GamerHQ Member Profile"), older cards by their legacy footer marker until they are re-rendered. Profile cards are not onboarding pins. An opaque profile footer is excluded
from the legacy bot-pin cleanup even if the authored text resembles old guides.

A message with a lost initial send response and no confirmed ID remains blocked
for manual review. Staff must verify the exact guild/channel/message, bot author
and persisted marker before removing or associating it; no name-based recovery,
history sweep, manual SQL reset or automatic retry is provided by this feature.
If the directory is remapped/deleted, review the old bindings rather than
blindly recreating cards. An unresolved binding or withdrawal is a rollout
blocker, not an instruction to bypass review.

The owner-approved target design is recorded in
[Profile V2 concept (PR #601)](https://github.com/Duy-Phan96/GamerHQ/pull/601).
Community structure owns the directory ACL; Progression remains a separate
public-disclosure decision. Follow [database migration](DATABASE_MIGRATION.md),
[development workflow](DEVELOPMENT_WORKFLOW.md) and
[release workflow](../RELEASE_WORKFLOW.md). Before activation on Staging,
qualify the additive schema, existing data preservation, ACLs and rollback
with the release owner. Pilot startup requires the current schema; do not
attempt automatic live migration or permission expansion from the editor.

### Staging acceptance

1. On two member accounts, open Update Profile (opens About Me directly);
   skip/clear/modify all optional fields.
   Check the private V1 command and My Progression with Progression unavailable
   and available; no V2 XP/rank or private roles appear.
2. Preview without publication; cancel; publish one card with mentions,
   Markdown and emoji input. Edit the private draft, confirm the posted card
   did not change; then preview/publish and verify the same message ID.
3. Double-click stale confirmations and use the other account's controls:
   no duplicate card or cross-member write. Change a game/role between preview
   and confirm and verify a fresh preview is required.
4. Withdraw, verify the exact message disappears, reopen the retained draft,
   delete it separately, republish only after new consent. Remove/rejoin the
   test member and confirm no automatic card or retained authored text.
5. Check ordinary member posting/thread/reaction denial, staff moderation and
   bot posting. Preserve channel ID, unrelated messages, pins and custom
   restrictions. Repeat approved setup/repair and validate on Servertest;
   verify missing/remapped/private/conflicting mappings fail closed.
6. In isolated Staging failure tests, simulate lost create/edit/delete response,
   restart and externally deleted cards. No ambiguous second create or
   unrelated delete; verify exact known withdrawal and manual-review status.
7. Review backup/restore and rollback evidence; rollback must disable V2
   publication and retain verified state for deletion/review, not destroy
   member history. Review schema and ACL compatibility before any rollout.

No Staging or Production action is implied by implementation or offline CI.
