# Consolidated recovery candidate — Staging acceptance handoff

Date: 2026-11-30. Parent work: #134, #357, #358, #359; source PR #366.
Decision updated 2026-12-02: RC6 deployed on Staging; functional acceptance OPEN. Production not approved or changed.
Active candidate: 1.0.0-beta.2-rc6, application commit 151acb38cfbea47184ed460525701ed8aeee90ce.

## Current evidence

- 2026-12-02: [prepare 46886659322](https://github.com/Duy-Phan96/GamerHQ/actions/runs/46886659322) PASS; [cutover 46886969484](https://github.com/Duy-Phan96/GamerHQ/actions/runs/46886969484) PASS, PILOT_ACTIVE, activationAuthorized=true, productionChanged=false. Exact image sha256:b975e9b982a1073566577c85e00817e938d1e1e46b7bff91e40c3a2aa8870fac, generation active-pilot-rc6-v5. Repaired controller 15e8fc890cf903d1e46a0d5b40bcb81fb3a6ab5e. Both tenant restore and rollback rehearsals PASS; checkpoint tenant-pilot-y3z8y1o5. This supersedes historical RC5 deployment and CI pending statements below. Functional member acceptance remains open.

- Last owner-reported active Staging: RC5 source 509e547c6e95c3d3f9d08ea9de98ada9ffbabc5b, release PR #363. Prepare 46262451126, cutover 46262609322, generation active-pilot-rc5-v4. These are historical receipts, not proof of current runtime identity.
- RC5 owner confirmed 59/59 initialized game roles, 60 selectable games, one mapped chat, zero newly created chats, and working game selection. Required launch policy is now one role-gated chat per selectable game, staff/admin visibility.
- Support entry READY; saved ticket #0001 not confirmed ready; recovery explicitly reported missing Manage Messages. Original creation failure still unverified.
- Native onboarding, green role buttons, public event boards/card and separate Create Voice rooms are outstanding live acceptance.
- Last completed full source CI at 50212b3: 5 failures, 2117 passed, 36 skipped (Python 3.14); Games security rehearsal and all three infrastructure jobs passed. 98c8608, 5416148 and cb0b1cb corrected the older voice fixtures and exact blocked-row counting. New CI pending at this checkpoint. No local checkout available in the connector/container (network DNS failure); no local pytest or git diff --check claim.

## Freeze and qualify one candidate (completed; historical procedure)

1. Complete both workflows on the exact final #366 head. Resolve failures only; no new feature scope. Review changed files for unrelated changes, permission/tenant boundaries, and source whitespace. Merge #366 into develop only after the required review and checks. No auto-merge.
2. Freeze the resulting exact develop SHA. Compare against RC5 source; the last source comparison at cb0b1cb showed only the recovery workstream files relative to the common develop base, with the old candidate's metadata commit excluded. Recheck exact final candidate including VERSION/changelog. Cut a single release/1.0.0-beta.2-rc6 branch, promote Unreleased notes and fill versioned snapshot using RELEASE_WORKFLOW.md. Verify candidate CI and release readiness; do not silently advance the candidate.
3. Compare immutable Skill pins and actual installed Event Manager artifact/authority, DB schema/startup compatibility, overlay file allowlist and current Staging image/controller. Source changes in #366 use existing tables/settings; no new schema files or external Skill pin changed in the reviewed source diff. The deployed overlay must be qualified for all changed Host paths, including new functionality; do not assume earlier RC5 allowlist covers them.
4. Reuse existing protected Staging backup/restore/rollback and activation path (see #364 and its RC5_STAGING_HANDOFF.md). Existing main prepare/cutover workflows are pinned to active-pilot-rc5-v4 and cannot authorize new source. Prepare an exact candidate-bound controller/registration change under existing owner gate only if necessary. No repinning the running generation in place, no bypass of deployment-security, no new SSH policy/credential or security architecture.
5. Owner approves the exact new Staging source and reviewed controller binding, then protected preparation (verified storage, archive/image, dual-tenant backup/restore/rollback, no Gateway start) and protected cutover. Verify exact runtime/image, tenant admission, one active gateway and rollback target. Do not copy Production database or alter Production.

## One functional session after Staging activation

Use two unrelated regular Staging member accounts A/B and an owner/staff account. Record only sanitized evidence and IDs/counts necessary for acceptance. Each owner preview must be confirmed only for the intended resource.

| Order | Action | Pass criteria |
| --- | --- | --- |
| 1 | /server manage → Host Permission Check | All required core grants verified; review scoped authorization if missing. Check effective private/public resource access and role hierarchy separately. |
| 2 | /tickets overview → #0001 → Review Recovery | Recover existing ticket, preserve ID, no replacement. A and B independently create tickets; unrelated member cannot access, staff can claim and close. |
| 3 | /server setup → Use Template / Resume Setup; review missing resources, then repair/reconcile where appropriate | Existing IDs/history preserved. Separate create-event and looking-for-group boards in EVENTS; missing/conflicting required boards remain blocked, not falsely complete. Run repeat preview; no duplicate resources or unintended permissions. |
| 4 | Games → compact catalog and layout (RC7 #375, not yet deployed) | Owner superseded 60 individual chats with max 45 entries and one member-facing Games category. Do not initialize more RC6 overflow. After RC7 protected activation, review reserve hides, group franchises, privately archive hidden rooms/reuse active channels, confirm missing canonical chats; A/B role isolation and admin visibility, preserve IDs/history. See GAME_CATALOG_COMPACT_PLAN.md. |
| 5 | Member Onboarding → Preview Native Setup | Community and existing public defaults verified (conservative 7/5 rule). Owner reviews exact question mappings. New member gets actual Discord onboarding; age/gender optional, platform/games choices assign correct roles. A/B independent green/grey personal role buttons, repeat preview/confirm idempotent. |
| 6 | Skills → Event Manager → Review Public Events if not yet authorized; /lfg manage → existing event → Sync Event | Public card in verified LFG board; join/leave updates same message/occurrence. Private event never appears publicly. Existing saved event retained; no blind creation after pending sync. |
| 7 | Create Voice | A/B separately join the generator, receive distinct tracked rooms and automatic move; owner controls apply only to own room; occupied room retained, final leave removes empty room. |
| 8 | Restart and repeat selected checks | Protected restart only; tracked ownership and persistent controls work; no duplicate channels/messages/roles. Existing user content retained. |

All rows remain OPEN except previously verified game-role setup/selector and support entry. If a row fails, record exact symptom and reason, fix the narrow blocker, do not restart unrelated audits. #329 remains frozen unless concrete launch blocker emerges. Run the separate fresh-install/template checks on Servertest only with explicit scoped owner approval; do not rebuild Production.

## Release decision

Staging live acceptance is distinct from CI. #134 remains open until actual member journeys and privacy checks pass. Production requires separate exact candidate approval, preflight and existing backup/rollback gates. No Production approval is implied by this handoff. This checkpoint records the already completed protected Staging activation. No further live mutation or Production approval is implied.
