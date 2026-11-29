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
3. What games do you play?
   - optional
   - multiple answers
   - before join
   - bounded popular-game subset only
   - More Games points members toward GamerHQ's full game selector
4. What would you like to hear about?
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

Answer lists are not copied into the settings payload. Age/Gender/Community
answers are generated from current GamerHQ-managed role definitions, while the
Games question uses the current bounded popular-game subset. This keeps role/game
changes from creating a second stale onboarding catalog.

These settings do not currently modify Discord's native Community Onboarding
configuration.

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

Native publication remains open. Until the reviewed writer is available,
the owner can use Discord Server Settings → Onboarding to select existing
public default channels and configure the reviewed questions with existing
safe roles. Preserve foreign questions, keep age/gender optional, and run a
new-member join test. Do not use undocumented endpoints or desktop automation.

Future sync must include:

- Preview;
- stale-state detection;
- explicit confirmation;
- bounded answer counts;
- role/channel ownership validation;
- idempotent update;
- safe handling when Discord onboarding is disabled or unavailable.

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
