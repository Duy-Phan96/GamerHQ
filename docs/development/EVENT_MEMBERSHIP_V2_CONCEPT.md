# Event Membership V2 — one event roster

**Status:** Concept / owner and architecture review required. No implementation or rollout authorized by this document.

**Scope:** [GamerHQ #551](https://github.com/Duy-Phan96/GamerHQ/issues/551), [Event Manager Skill #24](https://github.com/Duy-Phan96/gamerhq-skill-event-manager/issues/24). Related: [#503](https://github.com/Duy-Phan96/GamerHQ/issues/503), [#468](https://github.com/Duy-Phan96/GamerHQ/issues/468), [#453](https://github.com/Duy-Phan96/GamerHQ/issues/453), [#463](https://github.com/Duy-Phan96/GamerHQ/issues/463), [#418](https://github.com/Duy-Phan96/GamerHQ/issues/418), [#511](https://github.com/Duy-Phan96/GamerHQ/issues/511).

**Reviewed source:** Host `develop` at `5b0469b6be567be9ec937fb4e184ac2ad40bb9ad`; external Event Manager [v0.1.13](https://github.com/Duy-Phan96/gamerhq-skill-event-manager/tree/b83b9ddc43ee470b2457760faf3f5fac004bc9ad), commit `b83b9ddc43ee470b2457760faf3f5fac004bc9ad`. This is a source comparison, not proof that those packages are installed together in any environment. The reviewed Host lock still lists Progression 0.3.0; the Say Thanks companion is Progression 0.4.0. Qualify the actual immutable pair at release.

See [Event Manager V2 architecture](../skills/event-manager-v2.md), [applications handoff](../skills/event-manager-applications-host-handoff.md), [event cutover](../skills/event-manager-cutover.md), [repository ownership](REPOSITORY_OWNERSHIP_AND_HANDOFFS.md) and [testing](TESTING.md).

## 1. Goal and non-goals

Owner-visible behavior:

- Join Event makes a current human member an event member immediately, with managed event-chat access.
- An authorized host explicitly selects Add Player; the selected current human becomes a member without an invitation/acceptance round trip.
- Leave Event and authorized Remove Player remove that membership and its managed access. The host cannot remove arbitrary users from the guild.
- Membership persists across recurring sessions. An independent Skip Session records scheduling intent without leaving the event.
- One roster, one capacity policy and one owner/organizer relationship; historical scheduled, attended and completed occurrences remain distinct evidence.
- Preserve host succession, empty-event lifecycle, public discovery and private conversation. No new pending invitation flow in the new mode.

Non-goals: replace the Event Manager Skill, copy its logic into the Host, redesign official event authority, change XP rates/awards, Say Thanks, Profile V2 (#606), staging scripts, the Progression Host adapters or the event-voice lifecycle. Do not delete legacy invitation/application records or user content, force voice disconnects, change guild roles, start a new release, or perform a direct SQL migration.

## 2. Current source and ownership

| Current source (reviewed) | Implication |
| --- | --- |
| Skill `service.py`: `event.v2:<eventId>` contains `members`, `ownerId`, `enrollmentOrder`, invitations and revocation data; `occurrence.v2:<eventId>:<startAt>` has `participants`, `optOut`, attendance, lifecycle and config snapshot. | Two different membership-like views can grant access. They are not interchangeable with actual attendance. |
| Skill `participate`, `attendance_action`, `leave_event`, `materialize`, `reconcile`; `roster.v2:` revision and `effect.v1:` effect claims. | Existing occurrence participation, roster CAS, effect serialization and owner handover supply the domain extension points. |
| Skill `skill.py`: current v1 management endpoints, `consent_payload`, roster editor, direct-invite and application flows. | Current rules often turn new roster entries into invitations; simply changing button labels would not implement V2. |
| Skill `reconcile`: desired chat ACL currently unions persistent members, current occurrence participants and direct chat grants. | V2 must derive managed membership access from its one authoritative roster, not that legacy union. |
| Host `cogs/event_manager.py`: `call`, `member_action`, legacy attendance/participate fallback, actor and tenant binding; `hosts/gamerhq/skill_resources.py`: `ensure_area`, ownership markers, saved permission values, synchronization pending. | Host owns Discord UI, trusted identity, ownership and ACL projection. Public Event Manager discovery is public, but the individual event conversation is participant-only even for public events. |

The Skill owns roster, admission, capacity, revisions, idempotency, scheduling, authorized state transitions and their result/reason contracts. Host owns authenticated current-guild actor, selected current human verification, existing official/management authority, Discord UI and resource effects. A Discord channel overwrite is not a membership record; do not infer new membership from a channel, message, historical voice presence or a pending invitation.

## 3. Proposed mode and member journey

Add an explicit versioned membership mode to the Skill's existing event state. Existing records default to legacy mode; new unified-mode creation requires reviewed Host/Skill support and an approved default. An unknown mode or a missing contract is unavailable, not a fallback to an access-granting legacy path. Use existing event identity, resource key, request identity and tenant scope.

| Action | Unified-mode behavior |
| --- | --- |
| Join Event | Public direct-join event, or already authorized private admission; bind the actor from the interaction. Validate active event, eligibility, capacity and current revision; add only that actor. Private discovery or possession of an event ID, old join code or stale invite is not authorization. |
| Add Player | Only current authorized host/manager for this event (official events use existing official authority); verify the explicitly selected current human in this guild. Show that this grants event-chat access. Commit directly; never accept an arbitrary list supplied by a member. |
| Leave Event | Current member can leave even when paused, subject to existing official-organizer succession requirements. Revoke managed access, remove future participation, preserve completed attendance and evidence. |
| Remove Player | Same removal semantics; target must be an existing member. Current owner changes go through existing succession/official reassignment; no self-promotion or role grant. |
| Skip Session | Set occurrence-specific opt-out without removing event membership or chat access; no invented attendance and no XP. A later unskip obeys current eligibility and occurrence rules. |
| Manage Players | One roster with current role/owner and a clear count; distinct attendance plan/history UI. Use English action labels and stable, actionable failure messages (#468). |

Proposed capacity: count unique current roster members (including owner) against `maxPlayers`; an occurrence skip frees scheduling presence, not a roster slot. No over-cap admission, including concurrent Add/Join. No automatic eviction on cap reduction. Over-cap legacy events and the owner's capacity-policy decision remain migration gates.

For public direct join, an explicit new successful join may clear a prior ordinary leave marker only if the existing admission/moderation policy permits; it must not clear a ban, moderator exclusion or private revocation without authorized admission. Private events allow only the authorized selecting manager to add a new member; no automatic discovery of private events. Preserve the existing staff/admin permission envelope; Discord administrator bypass cannot be represented as a successful member-level ACL denial.

## 4. Proposed public Skill contracts and atomicity

Candidate names (not implemented or approved): `event-manager.membership-get.v1`, `membership-join.v1`, `membership-add.v1`, `membership-leave.v1`, `membership-remove.v1`, `membership-skip.v1` under the same prefix; separate `membership-migration-preview.v1` and `membership-migration-apply.v1`. Reuse existing public event and occurrence reads where compatible; preserve every existing v1 contract and legacy semantics on legacy events. Old endpoints must not mutate unified mode via an alternate roster path.

- Bind tenant from runtime, actor from trusted Discord context; re-check current human membership and existing manager/official eligibility at execution. Only add/remove accept an explicit target, verified by the Host; join/leave are self-only. A skip identifies an open occurrence. Private reads return no member info to unauthorized callers. No member IDs, roles or authority flags supplied by the UI are proof.
- Use event revision, roster revision, relevant open occurrence revisions and a scoped request id (operation, event, actor, target, occurrence if applicable). Results include resulting roster revision, stable reason code, changed/no-op, and synchronization status. Conflicting replay identity or stale revision is rejected, valid retry returns the prior result without a second effect; fresh controls read current state.
- One atomic Skill transaction checks existing event/roster/effect keys and affected active/scheduled occurrences. It applies the roster, ownership/enrollment order, revocation markers, future materialization/skip projection and durable resource synchronization intent. Check capacity under CAS; no read-then-write race or partial multi-row success. Bound the affected scheduling horizon; if it cannot be committed safely, block instead of partial writes. Immutable terminal occurrence rows and evidence are never rewritten to make the new roster appear historical.
- Preserve current `createdBy`, resource key, config snapshots, existing event/occurrence IDs, receipts and audit history. Normal owner succession uses the earliest eligible remaining member in established enrollment order. Official owner departure requires a current qualified successor under reviewed official authority or the existing empty-event path; no automatic role granting. Keep #468's reviewed reason/eligible picker; the RC31 organizer transfer was owner-confirmed (issue #551 comment 7671626474), not a new redesign.
- Empty event goes through existing deleted/retirement lifecycle, preserving records and resource ownership checks; cancel only still-open scheduling work where existing policy permits. Do not delete history, manually disconnect voice members or bypass retained-area safeguards.

## 5. Discord resource projection and legacy freeze

A storage transaction cannot atomically change Discord ACLs. Reuse the reviewed Skill reconcile/effect claim, Host resource mappings and pending synchronization state; include the intended roster revision and verify ownership before changing an existing channel.

1. Preflight tenant, identity, managed channel and permissions, including effective role/member overrides; block unsafe or ambiguous ownership rather than creating a duplicate channel.
2. Commit authoritative membership with pending resource intent. Join/Add reports complete only when the exact selected member's intended chat ACL is verified; otherwise return pending and offer reviewed retry. Never fallback to public conversation or grant a category/role.
3. Leave/Remove ends domain authorization immediately; deny event operations and future joins for the revoked access. Reconcile only the Skill-owned view/send bits, preserving original unrelated bits and existing resource ownership. Verify effective member-level access (not just stored ACL); while revocation is incomplete, report incomplete, block additional access-increasing operations and retry through the normal bounded recovery path. Discord may still permit access until the overwrite is repaired; this is a blocking privacy failure, not success. No sweeping ACL resets or broad grants. Admin bypass/independent custom permissions require explicit review.
4. Re-read the authoritative revision before acknowledging effects. Crash/lost response, partially changed ACL and missing member lookup recover through the same mapping and durable intent. Repeated reconciliation must not create new channels, cards, notifications or invitations.

For unified mode, hide Invite/Accept/Decline, invitation-based Manage Players and DM prompts in all normal Discord, management UI and public card routes. Freeze legacy handlers and data, including direct invite generations, expiration, receipts and notification state; do not delete code, tests or existing messages. A persisted old component resolves the actual event mode and current identity/revision at execution: return a safe ephemeral unavailable/refresh message for unified mode without mutation or private data. A stale invitation cannot become a Join Event or become newly authorized access. Guard notification claim/delivery/retry and scheduler entry points against new unified-mode invitation effects; preserve existing delivery receipts for audit/rollback. Legacy events remain supported and unchanged until reviewed per-event migration.

Application-required events (#453) retain their current admission policy and stay in legacy mode pending a separate owner decision. Do not route a pending/rejected applicant into direct Join/Add as a workaround; preserve all application and invitation data.

## 6. Boundary with Event Manager 0.1.13 (Say Thanks), voice and Progression

The immutable 0.1.13 [Say Thanks contract](https://github.com/Duy-Phan96/gamerhq-skill-event-manager/blob/b83b9ddc43ee470b2457760faf3f5fac004bc9ad/docs/511-presence-appreciation.md) owns occurrence voice-presence evidence and the accepted-thanks ledger, not the membership roster.

| Contract / state in 0.1.13 | V2 boundary |
| --- | --- |
| `appreciation-authorities`, `appreciation-presence`, `appreciation-candidates`, `appreciation-accept` | Trusted Host-only, existing epoch, occurrence identity, confirmed presence, current human verification and revoked-access checks. Join/Add or Skip alone never satisfies presence. Giver requires 60 confirmed minutes, recipient any confirmed presence; reconnects retain time, gaps do not count, occurrence resets. Keep existing two-hour post-end window, cancelled/deleted constraints, bot/self/duplicate checks. |
| `presence.v1:<event>:<start>:<member>`, `thanks.v1:`, `thanks-pending.v1:`, `thanks-stats.v1:`, `thanks-pair.v1:` | Do not migrate, purge, merge, or rewrite; accepted receipt identity and original occurrence, giver, recipient, time and epoch remain immutable. Remove/Leave revokes new eligibility; already committed receipts/evidence remain valid. |
| `appreciation-pending` → `progression.appreciation-award.v1` → `appreciation-ack`, `appreciation-stats` | Preserve delivery/terminal-result acknowledgment and replay safety, including pending receipts at migration or rollback. No second award, no counter repair from roster, no change to giver/recipient policy, cap or achievements. No new public transport exposure. |
| Existing completion evidence / Host progression bridge | Historical completion/attendance evidence and original XP recipient identities stay authoritative; do not reinterpret old participants using the current roster, invent activity or cause XP replay through a migration. Progression and its Host adapters remain outside scope. |
| `event-voice-join`, `event-voice-retire`, existing voice resource entitlement | Consume the separately reviewed #418/#503 event-named Temp Voice entitlement. No second voice implementation, forced disconnect, automatic grant to legacy invitees or change to attendance attribution. Session-independent voice lifecycle must not create fictional occurrence evidence. |

**Open integration gate:** 0.1.13's `AppreciationLedger.occurrence` reads the event and then occurrence rows; `_accept_one` checks `revokedAccess` but its receipt transaction checks the occurrence, presence and receipt/counter keys, not the event record. Do not assume the new roster CAS alone linearizes Leave/Remove against an in-flight acceptance, including completed occurrences still inside the grace window. Paired concurrency tests must establish that an acceptance cannot commit on stale authority after revocation, without rewriting historical rows or changing receipt semantics. If the existing reviewed synchronization seam cannot prove this, unified-mode activation stays blocked pending a separately authorized Event Manager/Say Thanks review. This concept neither fixes nor changes Say Thanks code. The same qualification applies to join/leave racing voice entitlement and completion. Release scheduling belongs to the release owner.

## 7. Affected files (future authorized implementation only)

| Repository | Likely files and responsibility |
| --- | --- |
| Event Manager Skill | `gamerhq_skill_event_manager/service.py` (roster/atomic admission/leave/materialization/reconcile), `skill.py` (manifest/contract routing/legacy feature detection/editor), `domain.py` (validation), `moderation.py`, `official_authority.py` (reuse authorization and handover); `migration.py`, `import_v1.py` (preview and compatibility), `direct_invites.py`, `application_policy.py`, `applications.py` (guard legacy/new-mode boundaries). Review only: `appreciation.py`, `presence.py`, `completion.py`, `event_voice.py`, `voice_lifecycle.py`; no Say Thanks change in this scope. |
| GamerHQ Host | `cogs/event_manager.py`, `cogs/event_editor.py`, `cogs/event_navigation.py`, `cogs/event_attendance.py`, `cogs/event_applications.py`, `cogs/event_official.py` — adapter, English UI, authorized picker, stale components and separation of occurrence attendance. |
| GamerHQ Host | `hosts/gamerhq/skill_resources.py` (owned ACL effects and persistent event-card controls), `services/public_event_cards.py`, `services/my_event_channels.py` (discovery, current membership only in unified mode), `hosts/gamerhq/management_actor_authority.py` / existing transport routing (`hosts/gamerhq/web_api.py`) review trusted actor/contract exposure, `hosts/gamerhq/event_cutover.py` and existing migration/authority adapters (review, not new cutover implementation). |
| Tests (both) | Skill `tests/test_service.py`, `test_event_departure.py`, `test_attendance_planning.py`, `test_migration.py`, `test_direct_invites.py`, `test_applications.py`, `test_official_events.py`, `test_resource_integration.py`; Host `tests/test_event_skill_end_to_end.py`, `test_event_skill_discord.py`, `test_event_invitation_continuation.py`, `test_event_host_transfer_notice.py`, `test_event_applications_host.py`, `test_public_event_cards.py`, `test_my_event_channels.py`, `test_event_sync_recovery.py`, `test_event_authority_cutover.py`. Add dedicated membership/migration/paired tests; run existing Say Thanks and completion/XP suites unmodified. |

Exact future edits depend on the accepted contract and reviewed source at implementation time. The present PR changes this document only. No `progression_*`, Profile V2, Say Thanks, staging or external skill code changes.

## 8. Migration and rollback plan

1. **Inventory only:** per tenant, identify installed package pair, explicit mode, event revision, current roster/owner, enrollment order, open occurrence participants/opt-outs, pending invites/applications, grants/revocations, official eligibility, resource identity and existing access. Use Skill-owned public preview; no direct SQL, new datastore, private data export or production discovery in this concept.
2. **Classify:** retain verified current persistent members/owner as candidate roster; do not union session-only participants, old attendance, pending invitees or voice members. Report unresolved session-only humans (including public), private ACLs/grants, missing identities, conflicting roles, duplicates, over-cap events, active sessions/grace window and application-required policies. Leave any ambiguous event in legacy mode until a reviewed decision. Preview proposed add/retain/revoke counts and access impacts for each affected identity, private to authorized review.
3. **Review and checkpoint:** require owner decisions in section 10; use exact revision-bound preview, approved existing backup/restore and paired version compatibility. Preserve prior mode, records, resource mappings, invitation generations, delivery state and audit. No automatic membership grant or silent removal. Drain accepted receipt delivery through its unchanged normal pipeline; ensure no disputed in-flight operations at mode switch. Prefer a quiescent event boundary and block unsafe active/grace-window conversions.
4. **Apply per event:** Skill-owned, idempotent CAS bound to the reviewed snapshot; explicit approved roster and deterministic default for new recurring occurrences; retain terminal evidence. Freeze invite creation and old callbacks, reconcile ACL deltas, verify actual membership and effective resource visibility. On partial failure retain pending state and deny unsafe access increases; report conflict and stop further migration.
5. **Observe and recover:** rehearse on sanitized fixture tenants before isolated Staging/Servertest acceptance. Compare exact ID/count/access, known pending receipts and unchanged history; restart and rerun. No automatic production activation.
6. **Rollback:** compatible dual-mode candidate keeps old mode and immutable per-event migration evidence. Before any new-mode write, an explicit revision-bound revert may restore the reviewed prior mode/projection if safe. After new-mode transitions, never blindly restore an old roster or re-enable invites (would regrant revoked access/lose new membership); require a new reviewed reverse plan preserving all committed changes and current revocation. A legacy-only binary must not operate on a unified event. If safe inverse cannot be proven, stop and use the separately authorized existing recovery process; never overwrite newer presence/thanks/completion/XP records or Discord content.

## 9. Test plan and release acceptance

| Gate | Required evidence |
| --- | --- |
| Domain positive | Public Join, authorized private Add, self Leave, authorized Remove; one roster and correct capacity. Recurring join → skip → unskip → next occurrence → leave; one-time event; paused leave, normal host succession, empty event and retained terminal history. |
| Authorization negatives | Wrong guild/foreign or departed member, bot, nonmember, wrong actor/target, stale role/owner, private guessed ID/code, revoked access, admission-required event, unselected recipient. Official reassignment to qualified existing member succeeds; nonmember, insufficient role and wrong tenant denied; role grants unchanged. |
| Concurrency / idempotency | Last-slot race Join/Add, duplicate/replayed/stale component, competing Remove/Join/Skip/owner-transfer, scheduler/materialization overlap, lost response and restart. Exactly one successful transition, stable error reason, no over-cap, no duplicate grant or unintended state. |
| Discord effect/privacy | Public board stays discoverable, event chat stays participant-only. Two ordinary humans and one other guild: explicit access, revoke and actual negative visibility/send; old invite/DM, stale controls, delayed callback; pre-existing unrelated overrides unchanged. Simulate permission denied, identity loss, ambiguous ownership, stale revision, interrupted write and restart; pending/retry or blocked, no duplicate resources or blanket access. |
| Legacy / migration | Existing v1 workflows and tests pass unchanged in legacy mode. Preview mixed recurring/once, pending invites/application-required, private current and historical session-only participants, over-cap or revoked cases. No automatic admissions. Stale preview rejects; repeated apply is idempotent; verify backup/restore and safe rollback before/after new-mode writes, preserve IDs/history/counters. |
| Say Thanks / completion / XP | Run unchanged 0.1.13 presence/appreciation and companion progression tests; 59 vs 60 minutes, reconnect/gaps, repeated occurrences, revoked giver/recipient, pending receipt retry, stale acceptance racing Leave/Remove including grace window, completion replay and isolation. No changed award amount, duplicate award or new XP from roster/skip/migration. Any unresolved authority/evidence race blocks activation. |
| Actual wheel pairing | Build and test reviewed external Skill wheel + exact Host/SDK + companion Progression wheel in offline fixtures (two tenants, real Runtime and SQLite). Verify package/version/contract manifests, no extra capabilities, existing v1 behavior, diffs exclude protected areas. Record exact commits, artifacts, CI and review evidence. |
| Staging / Servertest | Release owner separately approves controlled functional run. Use owner test accounts, staged public/private events, recurring/one-time/official cases and clean/partial install in Servertest. Record actor/revision, expected vs actual access, synchronization, restart, migration/rollback and no duplicate resource/receipt/XP; preserve private data. No production authorization from this document. |

Pass all domain, privacy, regression and paired CI gates before requesting Staging; independently review security and migration integrity. The release owner coordinates exact immutable versions, existing release workflow, Staging/Servertest and protected release independently. No merge, tag, enrollment, build or live command is requested by this concept.

## 10. Decisions before implementation

1. Confirm event-level capacity (proposed), behavior on lowering capacity, and when per-occurrence scheduling capacity may differ.
2. Review session-only participants, pending invitations and already granted temporary private access individually; never auto-admit old private participants or invitees. Confirm approved mode switch and reverse-plan policy.
3. Decide whether optional applications remain supported as separately admitted events (safe default: leave legacy) or are explicitly frozen later; separate product approval and policy migration.
4. Confirm new-event default and per-event enablement after paired CI; approve self rejoin and moderation-exclusion semantics; preserve official eligibility/reason contract.
5. Resolve the 0.1.13 revocation/concurrent receipt and voice/completion integration gates before enabling unified mode. Any required Say Thanks changes require separate authorization.
6. Approve separate Skill and Host design handoff, branches and exact paired wheel acceptance. No implementation is authorized by the concept PR.

