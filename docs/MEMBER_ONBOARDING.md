# Member Profile & Onboarding

GamerHQ treats member profile choices as application state backed by managed
Discord roles. Discord onboarding is an integration surface, not the source of
truth.

## V1 profile taxonomy

### About You

Optional:

- Male
- Female
- Non-binary / Diverse
- Prefer not to say

### Age

Optional:

- Under 18
- 18–20
- 21–22
- 23–24
- 25+

The former broad age bands are legacy values:

- 18–24
- 25–34
- 35+

GamerHQ must never guess a narrower replacement for an existing member.

Explicit profile repair therefore:

1. creates/adopts the current managed profile roles;
2. retires old GamerHQ role mappings to `legacy-profile`;
3. preserves the old Discord roles;
4. preserves existing member assignments;
5. lets members choose a current age band themselves through Update Profile.

## Onboarding questions

The canonical initial design is:

1. What's your age group?
   - optional
   - single answer
   - before join
2. How would you like to describe yourself?
   - optional
   - single answer
   - available in Channels & Roles rather than required before join
3. Which platforms do you play on?
   - optional
   - multiple answers
   - before join
4. What games do you play?
   - optional
   - multiple answers
   - before join
   - bounded popular-game subset only
   - More Games points members toward GamerHQ's full game selector
5. What would you like to hear about?
   - optional
   - multiple answers
   - notification/content interests

Do not duplicate the complete game catalog into Discord onboarding. The full
game library remains owned by GamerHQ's Choose Your Games flow.

## Server Management

Current path:

`/server manage → Member Onboarding`

Current server-side management supports:

- current profile/onboarding status;
- preview of GamerHQ's desired questions;
- Edit Question;
- Enable/Disable;
- Required/Optional;
- Before Join/Channels & Roles;
- Single/Multiple answers;
- Reset Defaults;
- review/confirm profile-role repair;
- safe legacy mapping retirement.

Question settings are stored in GamerHQ with a revision number so stale editors
fail closed.

Answer lists are not copied into the settings payload. Age/Gender/Platform/Community
answers are generated from current GamerHQ-managed role definitions, while the
Games question uses the current bounded popular-game subset. This keeps role/game
changes from creating a second stale onboarding catalog.

Changing desired settings does not automatically modify native onboarding. The owner must separately review and confirm publication.

## Discord sync boundary

Discord documents Get Guild Onboarding and Modify Guild Onboarding:
https://docs.discord.com/developers/resources/guild#modify-guild-onboarding
. The locked discord.py 2.7.1 supports Guild.onboarding() and
Guild.edit_onboarding() (introduced in 2.6):
https://discordpy.readthedocs.io/en/stable/api.html#discord.Guild.edit_onboarding
.

The existing Discord Setup Guide now reads the real native configuration and
reports enabled state, prompt count and default-channel count. A failed GET
is not evidence that onboarding is absent. This inspection makes no writes.

The supported write endpoint requires Manage Guild and Manage Roles. Enabling
onboarding requires seven qualifying channels, five writable by @everyone,
with the counting rules depending on mode. Do not create channels or weaken
overwrites solely to satisfy these constraints.

## Initial native setup

After the reviewed source has been deployed:

1. Once per server, enable Community in Discord Server Settings. Choose the existing
   rules channel for Rules and a private staff channel for Community Updates.
   Complete Discord's safety requirements as the owner. GamerHQ does not request
   Administrator or alter Community safety settings just to enable onboarding.
2. Open `/server manage → Member Onboarding → Preview Native Setup` as the owner.
   Choose **Review Recommended Channels**. The first Gaming Community template defines
   the recommendation policy; the Host resolves existing, uniquely mapped
   public Core text boards in START HERE, SET UP YOUR PROFILE, COMMUNITY,
   EVENTS, DEALS & SHOPPING and HELP & FEEDBACK,
   plus the verified permanent Chill Lounge, AFK and Create Voice channels in
   the mapped VOICE CHANNELS category. Voice defaults require public view/connect,
   canonical names and exact mappings; no dynamic, temporary, event, private,
   age-restricted, unmanaged/test, game-specific or Skill-owned rooms are added. The full catalog stays role-gated. If existing defaults are outside
   the recommendation, review them manually rather than silently removing them.
   Manual selection and Review Existing Defaults remain available.
   The implementation conservatively requires seven public text channels,
   five writable by @everyone, even in advanced mode. All previously configured
   defaults must be retained; no channels or permissions are changed.
3. Review each question and its role/channel mappings. Age and gender must remain
   optional, single-answer questions. The native gender question can be skipped;
   its no-role "Prefer not to say" option is not published. More Games is offered
   only if the existing Choose Your Games channel resolves to a public text channel.
4. Confirm Native Setup. The service re-reads Discord and validates the reviewed
   revision, guild, actor, resource mappings and current configuration.
5. The service reads the result back and persists the returned managed question
   IDs and before/after configuration. Repeat publication of an unchanged review
   does not perform another Discord write.
6. Test a new member's join, selected roles and independent profile/role controls.

## Synchronization and recovery

Repeat Preview Native Setup after changing desired questions. Only previously
published, verified GamerHQ-owned prompt IDs may be updated or removed.
Existing foreign questions are preserved, even when an exact match satisfies
the desired design. Conflicting titles or externally changed managed prompts
require manual review. Prompt IDs and unchanged role/channel answer IDs are
retained. Review previous and proposed options separately before confirming
updates; disabling a managed question removes it from the native prompt list.
Discord may affect existing member selections when answers are removed.

The Review Recovery action classifies a persistent pending write against its
exact before state or its verified expected result. Confirm Recovery reconciles
the local ownership record without replaying the Discord request. Any ambiguous
or divergent result remains blocked for manual owner review.

Review Undo restores the exact prior configuration of an additive publication
when the current native state still equals the verified result and all prior
questions and answers are unchanged. Confirm Undo is an explicit Discord write.
It does not promise to restore member selections; previously removed or
modified question/answer IDs cannot be guaranteed recoverable through this path.
Changes with missing IDs or drift require manual restoration. A failed undo is
also recoverable through Review Recovery. One undo level is supported.

All operations use the official Discord API. Live permission and member
acceptance remain open.

## UX standard

Every persistent onboarding/profile object should answer these questions:

- Can the user edit it later?
- Can they cancel/back out?
- Is current state visible?
- Are limits visible before submit?
- Is destructive intent confirmed?
- Does an error explain the next action?
- Can the operation be repeated safely?
- Are existing memberships/data preserved?

Member onboarding should remain short and understandable. More advanced
personalization belongs in GamerHQ's post-join profile/game selectors.

## New channels and existing members (owner test 2026-12-20)

Discord does **not** add new channels to existing members' channel list, and no
bot or server setting can. Tested on Staging with a normal member account:
turning Discord onboarding off did not help, and adding the new channels as
default channels with onboarding on only shows them under **Recommended** and
in **Browse Channels**. Bots cannot change a member's channel selection.

What GamerHQ does instead:

1. **Server Structure → Apply Template** adds new public Core boards (text
   channels and forums such as `#discussions`, `#hobbies`) to Discord's
   onboarding default channels, so members who join later get them
   (`member_onboarding_service.add_new_default_channels`). Additive only: no
   default channel is removed, questions, enabled state and mode stay
   unchanged, nothing happens while onboarding is off or an owner publication
   is unconfirmed. Forums are allowed as default channels and never count
   toward Discord's 7 public / 5 writable text minimum.
2. A release announcement can list its new channels with front matter
   `new_channels: discussions, hobbies`. The post then links them and explains
   **Browse Channels** and **Show All Channels**
   (see `docs/development/RELEASE_ANNOUNCEMENTS.md`).
3. The *Missing a channel?* line in the `#guide` message and `#faq`
   tells members once how to turn on **Show All Channels**; after that every
   new channel appears automatically for them.
