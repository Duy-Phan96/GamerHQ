# RC5 live acceptance recovery roadmap

Owner observations on 2026-11-29, Staging RC5 `509e547c6e95c3d3f9d08ea9de98ada9ffbabc5b`, cutover 46262609322. #134 remains the release gate; #329 remains frozen open. No production rollout until live failures are resolved. CI proves source behavior, not actual Discord configuration or member paths. Preserve functioning Update Profile, role assignments and event save paths.

| Order | Scope | Observed | Done only when |
| --- | --- | --- | --- |
| 1 | Member onboarding and personal preference UX | Native questions absent; profile and Nintendo role grant work, no green state | Reviewed native questions published with existing safe roles and new member verification; shared panel opens personal green/grey state and correct add/remove, isolated between two members |
| 2 | Games catalog (#357) | Only one selectable game; role grant works | Existing Initialize Default Games review/confirm provisions intended role-only catalog, preserves explicit hidden choices; Popular/A–Z and selection verified live; no mass channel creation |
| 3 | Support | Entry reports unavailable | Existing entry mapping/Staff permissions repaired with exact cause and reviewed setup; two members have isolated tickets; Staff take/wait/close and history verified |
| 4 | Event layout and public cards (#358/#359) | Event saves; no public card, Create Event/LFG layout not applied | EVENTS contains separate Create Event and Looking for Group; preserve existing LFG ID/history; use existing public-policy authorization and Skill; public card appears and join/leave updates same ID; private event never listed |
| 5 | Temporary voice | Generator acts as shared ordinary voice | Existing configured generator triggers member-owned rooms, two members get independent rooms, owner controls and cleanup live verified; no duplicate or unsafe channel moves |
| 6 | Final release | Core journey incomplete | Repeat only affected live paths, check health and restart persistence once, exact candidate and owner-approved production release |

## Execution rules

- Work on one functional slice at a time, starting with personal role UX. Each slice records source change versus actual configuration action, CI and live evidence separately. Do not close issues based on CI alone.
- Official Discord Get/Modify Guild Onboarding and the locked discord.py 2.7.1 Guild.onboarding()/edit_onboarding() are verified in the public documentation. The existing owner UI reads native state and has an owner-confirmed additive initial publication path. Managed edits and undo remain open. Configure Community onboarding only with owner approval; do not guess channel IDs, add privileged roles or alter access just to meet Discord's default-channel requirements.
- Existing deployed RC5 source already has reviewed role initialization, EVENTS placement and public card paths. Source presence does not prove setup has been applied to either guild. Use current owner review/confirm flows, inspect exact failing resource and safe permission checks before writing new provisioners.
- Avoid repeated broad audits and new features; use focused actionable failure evidence. No automatic production writes, no secret/private ticket content, no new skill system.
- Keep RC5 deployment frozen; changes enter Develop via reviewed PR. Consolidate functional source fixes into the next candidate once tested; apply reviewed Staging configuration independently when safe. No premature production promotion.

## Initial slice

Personal member preference response uses existing persistent role IDs and toggle service; renders a member-bound ephemeral selection from freshly fetched roles. Shared channel buttons remain neutral (Discord message state is shared). Preserve direct single-click role grant and existing Update Profile. CI and live validation pending.

## Phase 1 checkpoint — 2026-11-29

| Work point | Issue | Cause / source status | Evidence | Staging and live status | Next action |
| --- | --- | --- | --- | --- | --- |
| Personal role buttons (P0) | #134 | Original personal view toggled on each click, including repeated stale clicks; explicit desired state and role ID checks now added under existing per-member lock. IMPLEMENTED. | 7363451, db55e5c, 4d7c0cf; first-slice commit 83b1c3768 passed Offline tests run 46275376307 (five jobs); new commits require fresh CI. | Not deployed or live verified; owner RC5 failure remains authoritative. | Verify new CI, then confirm two members' independent green/grey state, add/remove and reopen. |
| Native onboarding (P0) | #134 | Existing desired-state management had no native publication path and incorrectly reported no official API. Read-only inspection and corrected guide IMPLEMENTED; writer remains PLANNED. | 5968797, fc110f4; official [Discord Guild API](https://docs.discord.com/developers/resources/guild#modify-guild-onboarding) and [discord.py API](https://discordpy.readthedocs.io/en/stable/api.html#discord.Guild.edit_onboarding). | CONFIGURED/LIVE_VERIFIED not established. | Add managed platform question, resolve role/channel IDs, preview current vs desired, preserve external prompt IDs, bind confirmation to reviewed revision/state, persist ownership and recovery; validate Discord default-channel constraints without permission widening. |
| Game library (P0, next phase) | #357 | Owner reports one selectable game; exact live initialization/binding failure not established. Existing Initialize Default Games review/confirm remains the repair path to inspect. | RC5 owner observation; no new live evidence. | Pending phase 1. | Trace setup/repair call path and actual catalog counts; do not create mass game channels. |

Phase 1 remains open. No Production or Staging runtime changes were performed in this checkpoint. Issue #329 remains frozen. Local pytest could not be run via the repository connector; use the exact new head's Offline tests before promotion. No claim of live acceptance.

## Phase 1 checkpoint — native initial publication

- Prior exact head `d78ddc30a0fa4655a29568072ea7fecdce5671b1`: Offline tests run [46293799703](https://github.com/Duy-Phan96/GamerHQ/actions/runs/46293799703) completed successfully. Personal preference source is CI_VERIFIED at that head only; live acceptance remains open.
- Native onboarding: `e3a9682b` adds platform defaults and initial writer to the existing desired-state service; `5e090110` and `e6985ba1` connect owner-only channel selection, paginated review of question mappings and confirmation. Preserves foreign prompts and existing default channels; uses official discord.py API. `48291a86` adds offline regressions; `6bf901cf` documents the setup. Status IMPLEMENTED for the additive path, fresh CI pending.
- Conservative initial channel constraint: seven existing public non-age-restricted text channels, five writable by everyone; no automatic permission/channel changes. Age and gender stay optional. More Games requires the existing public selector mapping. The no-role gender option is represented by skipping the optional question.
- Remaining: managed prompt editing/removal with stable IDs and explicit rollback/recovery, verify no unintended role/permission effects, test exact candidate CI and staging onboarding with two members. If the channel constraint is not met, review actual Staging channels rather than broadening access.
- Next: inspect new CI and resolve regressions, then complete the managed update/recovery path before Phase 1 live acceptance. No Staging/Production mutations, no release bump and no change to frozen #329.
