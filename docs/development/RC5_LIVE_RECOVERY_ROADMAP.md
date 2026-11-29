# RC5 live acceptance recovery roadmap

Owner observations on 2026-11-29, Staging RC5 `509e547c6e95c3d3f9d08ea9de98ada9ffbabc5b`, cutover 46262609322. #134 remains the release gate; #329 remains frozen open. No production rollout until live failures are resolved. CI proves source behavior, not actual Discord configuration or member paths. Preserve functioning Update Profile, role assignments and event save paths.

| Order | Scope | Observed | Done only when |
| --- | --- | --- | --- |
| 1 | Member onboarding and personal preference UX | Native questions absent; profile and Nintendo role grant work, no green state | Reviewed native questions published with existing safe roles and new member verification; shared panel opens personal green/grey state and correct add/remove, isolated between two members |
| 2 | Games catalog (#357) | Only one selectable game; role grant works | Existing Initialize Default Games review/confirm provisions intended role catalog; Popular/A–Z and selection verified live; all selectable games have role-gated chats in managed capacity-safe categories; hidden choices preserved |
| 3 | Support | Entry reports unavailable | Existing entry mapping/Staff permissions repaired with exact cause and reviewed setup; two members have isolated tickets; Staff take/wait/close and history verified |
| 4 | Event layout and public cards (#358/#359) | Event saves; no public card, Create Event/LFG layout not applied | EVENTS contains separate Create Event and Looking for Group; preserve existing LFG ID/history; use existing public-policy authorization and Skill; public card appears and join/leave updates same ID; private event never listed |
| 5 | Temporary voice | Generator acts as shared ordinary voice | Existing configured generator triggers member-owned rooms, two members get independent rooms, owner controls and cleanup live verified; no duplicate or unsafe channel moves |
| 6 | Final release | Core journey incomplete | Repeat only affected live paths, check health and restart persistence once, exact candidate and owner-approved production release |

## Execution rules

- Work on one functional slice at a time, starting with personal role UX. Each slice records source change versus actual configuration action, CI and live evidence separately. Do not close issues based on CI alone.
- Official Discord Get/Modify Guild Onboarding and the locked discord.py 2.7.1 Guild.onboarding()/edit_onboarding() are verified in the public documentation. The existing owner UI reads native state and has an owner-confirmed initial publication and managed update path. Recovery and bounded additive undo are implemented; live verification remains open. Configure Community onboarding only with owner approval; do not guess channel IDs, add privileged roles or alter access just to meet Discord's default-channel requirements.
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

## Phase 1 checkpoint — native synchronization and recovery

- CI run [46297297214](https://github.com/Duy-Phan96/GamerHQ/actions/runs/46297297214) at `8abefd6d` failed two existing UI expectations on both Python versions (3.12: 2095 passed, 2 failed, 34 skipped). Native onboarding regression tests passed; no claim of successful whole CI. `38152093` updates the expectations to the owner-only native setup action and covers non-owner visibility.
- `eea3469a` adds managed question synchronization with stable prompt and unchanged-answer IDs, selective removal of verified owned questions, foreign-question preservation, and persistent pending-state recovery. `64fc8661` exposes recovery and update/removal review. `6103412f` and `a44ccfee` add exact-state additive undo and separate before/after review pages. `c8f2918d` adds seven regressions. `43a3f05a` documents limits.
- Status: IMPLEMENTED for owner-reviewed initial publication, managed edits/removal, exact before/after recovery and additive undo. Fresh CI pending. Undo intentionally refuses changes with modified/removed prior IDs or external drift; Discord member selections are not guaranteed recoverable. No local pytest via connector.
- Next: confirm exact new CI, resolve failures if any; review Staging default-channel availability and apply the native setup only after the consolidated candidate is deployed and explicitly confirmed. Verify join and role selection with two members. Phase 1 stays open until LIVE_VERIFIED. Phase 2 #357 remains next; no new deployment, no production changes, #329 remains frozen.

## Phase 2 checkpoint — live roles and owner-required game chats

- Prior exact head `2e91755ce0abfd8b1608f8572c398af2f0176cfb` passed CI [46300577361](https://github.com/Duy-Phan96/GamerHQ/actions/runs/46300577361), all five jobs. PR #366 ready for review; not deployed.
- Owner live RC5 result: Confirm Initialize Games completed 59/59, 60 selectable games, one existing chat, zero new chats. Owner reported selection worked. Catalog role setup CONFIGURED and member interaction owner-reported PASS; independent two-member and restart verification remain open.
- Owner clarified: every selectable game should have a role-gated chat; administrators see all. Missing 59 chats are a functional gap, not desired optional coverage. Existing chat IDs/history and hidden games preserved. Source adds explicit managed overflow categories, owner-only batches of up to 20 missing chats, preview/confirm soft-limit override, health coverage and regression cases. Commits `ab6e6b8`, `a813174`, `7efe23b`, `129ebe1`, `c6894fe`, `d3f57ba`, `047965c`, `b651346`, `cea8c4e`. New source requires CI and qualified Staging deployment before running it. Current RC5 has the earlier one-category setup only.
- Next: verify latest CI, review any conflicts in game/channel paths, consolidate recovery candidate and apply the reviewed missing-chat waves after protected Staging deployment. Test role grants/removal visibility with two unrelated member accounts and admin/staff visibility. Keep #357 open. No Production changes.

## Phase 3 checkpoint — support ticket creation

- Phase 2 exact head `6523413bf67a81cb780641671a113e28c3084222`: Offline tests [46305005711](https://github.com/Duy-Phan96/GamerHQ/actions/runs/46305005711) and Games observer security rehearsal [46305005638](https://github.com/Duy-Phan96/GamerHQ/actions/runs/46305005638) both PASS. Missing-chat implementation CI_VERIFIED, not deployed.
- Ticket source review found a concrete cache race: successful channel creation saved its ID but immediately published by looking the channel up in the Gateway cache. The returned REST channel could be valid before the cache had it. `0968aa0` publishes from the returned channel, verifies ownership markers on every publication, rejects stale category bindings and counts all category children toward capacity. `30f679a` shares readiness checks with `ce2d12c` owner Support & Requests UI. `8ac4fdd` covers cache lag, stale binding and wrong marker. Fresh CI required.
- Owner-reported "Unavailable" remains a live observation; its precise cause is not proven. On current RC5 the existing owner flow /server manage → Support & Requests → Check Need Support is already available. Read-only check distinguishes entry identity/registry from repairable binding; do not confirm a repair unless the exact reviewed result calls for it. After new candidate deployment, destination readiness is displayed separately.
- Next: use that existing check or retry the support button as owner and capture the actual error text. If entry ready, verify private category, permission gate and actual ticket creation using two members. No automatic permission expansion, no replacement or deletion of tickets. Event and voice phases remain open.
