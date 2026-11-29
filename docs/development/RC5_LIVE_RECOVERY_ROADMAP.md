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
- Discord native onboarding is currently stored as a desired design; the current owner UI explicitly offers manual publishing, not synchronization. Confirm supported official integration before adding a native writer. Configure Community onboarding only with owner approval; do not guess channel IDs, add privileged roles or alter access just to meet Discord's default-channel requirements.
- Existing deployed RC5 source already has reviewed role initialization, EVENTS placement and public card paths. Source presence does not prove setup has been applied to either guild. Use current owner review/confirm flows, inspect exact failing resource and safe permission checks before writing new provisioners.
- Avoid repeated broad audits and new features; use focused actionable failure evidence. No automatic production writes, no secret/private ticket content, no new skill system.
- Keep RC5 deployment frozen; changes enter Develop via reviewed PR. Consolidate functional source fixes into the next candidate once tested; apply reviewed Staging configuration independently when safe. No premature production promotion.

## Initial slice

Personal member preference response uses existing persistent role IDs and toggle service; renders a member-bound ephemeral selection from freshly fetched roles. Shared channel buttons remain neutral (Discord message state is shared). Preserve direct single-click role grant and existing Update Profile. CI and live validation pending.
