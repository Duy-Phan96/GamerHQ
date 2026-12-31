# Native Community forums — guide, implementation & acceptance

## Guide (RC36 port, 2026-12-16)

Status: ported from the archived develop history (`archive/develop-2026-12-16`,
merge `2a33a91` of #454) onto the RC33-based `develop`, together with the
recovery regression from #569 (#568). Target release: RC36. Not release
accepted; no live Discord change has been made by the port.

### What the feature adds

| Part | Files | Purpose |
| --- | --- | --- |
| Forum defaults | `services/community_forums.py` | Tags, guidelines, list layout, 7-day archive, required-tag flag, read-only settings check |
| Setup / repair | `services/server_operations.py`, `server_setup_service.py`, `structure_adoption_service.py`, `resource_restore_service.py` | `forum` kind in the template rows: create under COMMUNITY, adopt an existing forum, restore after intentional removal |
| Health | `services/health_service.py` (one isolated block) | Read-only forum check: mapping, visibility, defaults, placement, member posting |
| Publishing | `services/community_publishing.py`, `cogs/community_publishing.py`, `cogs/server.py` | `/community post`, `/community poll`, `/community forum-post` |
| Tests | `tests/test_community_forums.py`, `test_community_publishing.py`, `test_community_forum_recovery.py` | Defaults, idempotence, permissions, receipts, tag-edit recovery |

### Owner steps after a release containing RC36

1. Discord Community must be enabled (Server Settings → Enable Community).
   Without it the setup row shows `Blocked: Enable Discord Community ...`.
2. Run `/server manage` → Server Structure (or `/server setup` on a fresh
   server) and open the preview. Two new rows appear: `discussions` and
   `hobbies` (kind `forum`, parent COMMUNITY). Nothing is created by preview.
3. Confirm. The Host creates each forum with tags, guidelines, list layout and
   7-day archive, stores the channel ID, and only then sets *require tag*.
   If that last edit fails, the forum stays mapped; run the repair from the
   same preview. It never creates a second forum (#568 test).
4. Check `/server manage` → Health. Expected: both forums `PASS`. A
   `MANUAL_REVIEW` names the exact difference (missing tag, wrong parent,
   member posting not verified). Health never writes.
5. Live acceptance on Staging (see Gates below): normal member creates a
   tagged post and replies; moderator closes/locks a thread; private channels
   stay invisible.

### Who can publish

`/community post`, `/community poll` and `/community forum-post` require the
server owner, Administrator or an effective Manage Messages / Manage Threads
permission. The owner-mapped Moderator role from Phase 4 qualifies because its
reviewed fingerprint may include those permissions; Event Manager and
Commentator roles carry no direct permissions and cannot publish. The command
never grants roles or permissions. Details: [Permissions](../PERMISSIONS.md#native-community-forums).

### Overlap reconciliation with RC33 (`main`)

- `services/server_operations.py`: RC33 added the Manage Voice parent proof and
  `channel_inventory` reads. The port keeps both and adds `forum` next to them:
  the voice-parent signature and the forum-config signature are both recorded;
  forum rows use `setup_policy` like voice boards; `guild.create_forum` is used
  only for `kind == 'forum'`, after the unchanged Manage Voice re-verification.
- `tests/test_server_operations.py`: fresh-template counts move by the two
  forums (Will create 44 → 46, Already configured 58/68 → 60/70).
- `docs/PERMISSIONS.md`: forum section added after the RC33 Phase 4 sections,
  plus an alignment note on the dedicated Moderator role.
- Not ported: the archived R5 release engine (#528) and unrelated archive work.

### Starter content (2026-12-16)

Owner **Apply Template** (as `server_setup_service._repair_server` → `community_forums.ensure_starters`) sets the default reaction 👍 only when the forum has none, and creates one tagged welcome post per forum, stores its ID (`forum_welcome:<guild>:<forum>`) and pins it. Repeats only re-pin; a deleted welcome post is recreated once. Pinning needs Manage Threads in the forum. Since 2026-12-17 the authorization link also requests Manage Threads as an optional permission (`RECOMMENDED_FEATURE_PERMISSIONS` in `services/discord_permissions.py`; never a Core gate), so the owner adds it with one click in **Host Permission Check → Review Discord Authorization**; a missing grant is reported, the bot never grants itself rights.

### Tags added later (2026-12-31)

A hobby is always a role and a tag with the same name. To add one: `ROLE_GROUPS` in `services/role_service.py`, `TAGS` and `NEW_TAGS` in `services/community_forums.py`, a question in `IDEAS` (`services/forum_buttons.py`). **Apply Template** adds the tags in `NEW_TAGS` once to an existing forum, in front of *Other*; existing tags keep their IDs, and a tag staff deletes later does not come back (`forum_new_tags:<guild>:<forum>`). Discord allows 20 tags per forum and 250 roles per server: count the free roles first.

### Buttons in the welcome posts (2026-12-23)

Owner wish 2026-12-22: buttons like the streamer guide in `#streamer-lounge`. Code: `services/forum_buttons.py`.

| Forum | Button | Result (always private) |
| --- | --- | --- |
| `#discussions` | **Topic Idea** | A question to start a post with, plus the matching tag |
| `#discussions` | **Suggest an Event** | The existing event suggestion form |
| `#discussions` | **Submit Suggestion** | The existing server suggestion form |
| `#discussions` | **Game Night Vote** | Choose a game, see [below](#game-night-vote-2026-12-24) |
| `#hobbies` | **Choose My Hobbies** | The existing hobby roles, only that group |
| `#hobbies` | **Posts for My Hobbies** | Up to 10 active posts whose tag matches the member's hobby roles |
| `#hobbies` | **Topic Idea** | As above, from the member's hobbies if they picked any |

There is no "New Topic" button: a post created by the bot would belong to the bot, so the member could not edit it. Discord's own **New Post** button stays the way to post.

`ensure_starters` edits the stored bot post in place (`update_starter`, shared with the streamer guide) and only on a difference. `forum_welcome_posted:<guild>:<forum>` records the post and text version; the template preview lists an outdated post until **Apply Template** has updated it. A post by someone else is never edited. After changing buttons only, change `WELCOME` too (it names every button), otherwise the preview does not list the update.

Staging check: `/server manage` → **Update Server** → **Apply Template**, then press each button once in both forums.

### Game Night Vote (2026-12-24)

Owner wish 2026-12-24: the weekly vote belongs in `#discussions`, not on the website. Code: `services/game_vote_post.py` (post and buttons), `services/game_vote.py` (votes).

- **Apply Template** creates one post by the bot, *Game Night Vote*, with the tag **Polls**. It is not pinned; Discord allows one pinned post per forum and that is the welcome post. A deleted post is offered again in the next preview.
- **Vote** opens a private picker with all games of the library: pages, **Search Game**, **Remove My Vote**. One vote per member and week (Monday to Sunday, Berlin time), changeable. Only numbers are shown.
- The post is edited after each vote, and by a 10-minute check when a member left or a new week began. An archived post is reopened for that.
- After a week with votes the bot writes one message without a ping in the post (last week's winner) and sends the result to the private `#staff-suggestions`. The event team decides and creates the event; the bot never does. A week without votes stays silent.
- Settings: `forum_welcome:<guild>:game-night-vote` (post), `game_vote:<guild>` (votes), `game_vote_shown:<guild>` (shown text).

Staging check: **Apply Template**, vote in the post and through the pinned post, change and remove the vote.

### Known limits

- Mocked Discord tests only; native forum creation, tags and polls still need
  Staging acceptance.
- No scheduled forum posts; Recurring Posts is unchanged.
- A native poll cannot be the starter of a forum topic; use `/community poll`
  inside the existing thread.

## Original implementation notes (#454)

Scope: Gaming Community template adds `discussions` and `hobbies` under COMMUNITY. Existing setup ownership and per-guild managed channel mappings are retained. The creation path initializes tags and guidelines, list layout, seven-day archive default, then persists the resource mapping before requiring a tag. A failed second write must be reviewed or repaired without recreating the channel. Existing tag IDs, posts, history and custom settings are not replaced. Health reports missing defaults for owner review. Community mode is a prerequisite; same-name incompatible resources and stale mappings require review. The parent permission policy is preserved; no Administrator or extra member role is added. Normal-member effective access and staff moderation still require a live acceptance check.

## Gates
- Offline CI: full repository matrix plus focused tests for native defaults, duplicate and wrong-type handling, stale mappings, permission denial, no writes during preview/health, retry after tag-edit failure, existing tag/history preservation, owner-driven restore and tenant isolation.
- Servertest: owner-reviewed partial/fresh template setup; repeat preview with no new duplicate creates; review existing text channel collision; confirm no implicit posts.
- Staging: member can create tagged posts/reply; staff can moderate; no access to private channels; restart/repair preserves IDs, tags and content.
- Production: existing release process, immutable artifacts, backup and rollback, explicit owner approval.

## Owner scope correction — manual community publishing (2026-12-10)

Scheduled forum delivery is **out of current scope**. Recurring Posts remains the existing scheduled-message facility, including owner-approved private Staff bump reminders. Preserve the existing Host private destination work (#445), installed Skill pin, schedule data, channel permission checks and manual-bump policy; no change to Skill, SDK or runtime scheduler required for forums. External Skill issue https://github.com/Duy-Phan96/gamerhq-skill-recurring-posts/issues/34 is superseded for the current plan; do not activate any automated forum prompts.

Instead provide an authorized **Post as GamerHQ** action in the existing moderator/staff management surface. Review existing command/UI code, open development branches and the canonical message-management service first; reuse compatible drafting/preview/confirmation patterns. Current `/server pinned-messages` is an owner/admin editor of existing managed pins, not proof of a standalone moderator publisher. Do not broaden its admin authorization or repurpose Recurring Posts test-send. A separate narrow posting permission is required, using verified staff/moderator authority rather than name matching. Scope it to the current guild and current public chat (text/news or open public thread), with live actor/bot effective rights and no private-channel metadata leaks. New forum topics are the exception: explicit linked forum selection. No arbitrary cross-channel posting. Members keep normal Discord posting. Flow: current chat → content (or question/options for poll) → ephemeral preview → explicit one-time confirm → receipt/link. New forum topic: explicit forum → title/content → existing tag(s) → preview/confirm. Validate tag IDs and membership, required tags, title/content limits and permissions again at confirmation; suppress mentions by default; reject stale/double confirmation, record actor/channel/result in private audit, do not automatically retry uncertain delivery. Do not create managed pins or recurring jobs as a side effect. Staff role must not acquire general server-management privileges. A private-area access role alone does not grant publishing; use genuine moderation authority. Keep the existing editor and scheduled-message workflows unchanged.

Acceptance: authorized moderator can manually publish a text message and a forum post; regular member cannot invoke bot publishing; role revocation, unauthorized/foreign guild or private destination, invalid/deleted/moderated tags, preview cancel, double click and uncertain Discord send are covered; no cross-guild writes or new schedules. Verify on Staging before production release. Owner clarification: `/community post` and `/community poll` bind the current text/news channel or open public thread, without destination argument. `/community forum-post` is a separate explicit selection for creating a new topic in a linked discussions/hobbies forum. Native discord.py Poll with 2–10 answers, 1–168 hours and optional multiple choice; no custom vote storage/scheduler. Require Create Polls only for poll, Send Messages in Threads for existing thread, no implicit unarchive or unlock. Private/role-hidden destinations remain excluded. Forum starter native poll is not supported by the pinned create_thread interface; use /community poll inside the existing thread. Current chat need not be a mapped template channel; only new forum topic creation requires exact managed forum/category IDs. Fresh member/role/channel/category reads at preview and confirmation; owner or actual Manage Messages/Manage Threads/Administrator authority, with effective destination access. No role-name trust or automatic grant. Non-moderated tags only in V1. Local receipt stored before send (no automatic application retry); private server-log notification best-effort. Runtime acceptance and CI pending. No new Skill or scheduled job.

Event Manager may use existing event creation flows; recurring events can initially be manually scheduled; no automatic event or forum posting. Recurring and Special Events and Party Game Nights are organizational formats, not new mandatory Host entities.

## CI checkpoint
First PR #454 run (48561729878) failed two new tests in both Python matrix jobs; Python 3.12 reported 2247 passed, 35 skipped and 2 failed. The failures were missing authorized member fixtures, not a confirmed Discord forum failure. Register the actor in the existing fake guild member list, matching the existing operation tests; do not relax production authorization. Re-run changed-head CI before acceptance.

CI run 48568683760 on 2849ec29a5f0cedc9a5ede047a79569096c46ef2: all five jobs passed. Python 3.12: 2257 passed, 35 skipped; Python 3.14: 2255 passed, 37 skipped. Final narrow polish corrects double-escaped poll-preview newlines and adds a regression assertion; no publishing, permissions or scheduler changes. Re-run exact-head CI before merge.

Status: implementation candidate, not release accepted. No live Discord changes or scheduling performed.
