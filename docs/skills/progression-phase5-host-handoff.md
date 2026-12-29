# Phase 5 Host adapter preparation

Owner coordination: [#458](https://github.com/Duy-Phan96/GamerHQ/issues/458).
Skill draft: [gamerhq-skill-xp-progression #33](https://github.com/Duy-Phan96/gamerhq-skill-xp-progression/pull/33),
head 91111d01fa6c5613c6ddca395b14f18eaf522d11, unpublished 0.3.0 with
storage.atomic on SDK 0.3.2. No Host pin, workflow, release or deployment change.

Existing /profile gets a transient owner-only My Progression button only when
the complete new member contract set is available. The public profile stays
unchanged; XP, achievements, titles and status use an ephemeral member view.
Leaderboard visibility requires explicit confirmation, no public board/channel.
No new slash command or member database.

Existing minute voice sampler uses consecutive elapsed intervals, distinct
minute boundaries, two eligible humans, no AFK, configurable deafened policy,
stable interval/dedupe payload, exact retry until acknowledged, no catchup for
missed samples. Partial windows may be lost on restart; pending retries expire
after ten minutes. The Skill is authoritative for atomic receipt and overlap.
First Game signal now only comes from zero-to-one-or-more game-role transition;
member-stable dedupe remains. Since 2026-12-29 a bounded backfill
(`services/progression_games.py`, every 10 minutes, 25 members) also sends the
game signals for members whose profile already has the games but who lack the
achievement. Bots excluded. No voice audio or speech detection.

The existing private award-notice implementation and tests from PR #215 are
reused in this branch (not a second log). Do not apply #215 separately if this
combined Host patch is selected; no edit to #215 itself. Shared changelog is
reserved for Mainchat. Generic Skill audit still exists; review staff log
volume/duplicate notices before enabling (no claim of eliminating all audit
spam).

Phase 4 #459/#460 owns official event classification/authorization, Phase 3
#453 owns event applications. The existing legacy completed-LFG adapter is
preserved, not proof of actual attendance. No native award on create, join,
application or elapsed time. The reviewed public completed-occurrence evidence
contract is a blocking dependency for native event XP; issue #459 has a
cross-phase handoff comment. No event manager code modified by this patch.

Admin scalar settings use the existing management schema. A guided
achievement/reward configuration flow and explicit role mapping review still
need verification; no roles are created or granted automatically. Existing
permissionless role adapter remains authoritative. No production changes.

## Admin slice
The existing Progression menu now exposes paged achievement/reward editing, create metric or signal achievements, edit names/XP/conditions, enable/disable, cosmetic level-role selection, event caps, deafened policy and leaderboard activation. New rules initially disabled. All saves use the existing Confirm Save with read-only revision-bound Skill validation and actual bounded diff. Role preflight at review and confirm rejects managed and permission-bearing/access roles. Existing general reward bundles can be renamed/disabled; arbitrary multi-grant editing and changing claimed reward targets are not provided. No deletion, automatic role creation, retroactive grant or history reset. External Discord role reassignment after review still requires safety review; no live changes.

## Completion receiver and protected role/log policy
The existing public occurrence model distinguishes participants (registration) and attendance (explicit attendance at completion). Automatic scheduler completion alone does not populate confirmed attendance or a successful historical host. The new isolated CompletedOccurrenceEvidence consumer is intentionally not registered: Phase 4 must provide the reviewed trusted completion contract and cutover timestamp. It awards only current confirmed human participants, optionally a separately confirmed attending host. Official 50 replaces normal 25; participant dedupe identity is independent of classification; host award remains separate. It rejects cancelled, future, pre-cutover and cross-guild evidence, returns pending members for retry, and never polls or backfills. No new Event Manager model or public user entry point.
The shared role policy rejects existing managed profile/game/private Staff mappings at review and actual Progression role grant. Cosmetic level-role review also rejects positive channel overrides. Because the existing generic DiscordPort grant_role does not carry reward purpose, an externally repurposed role's arbitrary channel override is not reclassified at grant time; ordinary existing channel_access rewards remain supported. Review this before activation. Progression raw XP and signal audit and generic achievement audit are suppressed in the Discord log adapter; the reused #215 private milestone notice is the sole human-facing award projection. Config changes still audit through the existing private log. No automatic resend guarantee for lost milestone notices; receipts are authoritative.

## Additional anti-farming guard
Gateway voice departures/channel changes and configured deafen transitions invalidate unfinished observation windows even between minute samples, including peers left without another eligible human. Completed receipts remain retryable and cannot resurrect an interrupted window on acknowledgement. Voice remains presence evidence, not proof of speech. The legacy completed-LFG roster adapter is explicitly disabled when the new config-review contract is installed: it cannot prove confirmed attendance or successful hosting. Published older Skill behavior remains compatible, but the new candidate does not grant event XP until the trusted completion producer is connected. No native Event Manager edits or historical grants.

## Cosmetic role effect-time guard (supersedes earlier role limitation)
For Progression declaring storage.atomic (the unpublished 0.3.0 candidate), the existing Discord adapter rechecks the role, mapping, hierarchy and channel/category positive overrides immediately before the role-grant effect. A missing verification or positive override blocks the grant and the Skill retains its pending role intent. No other Skill or published 0.2.0 grant behavior is changed. Because the released DiscordPort grant_role has no reward purpose, the candidate deliberately fails closed for **all** access-bearing role grants, including explicitly configured channel_access grants where the role has positive overrides. Existing configs and previously held roles are preserved, not revoked; inspect and resolve affected configs before upgrade. Re-enable access-bearing rewards only with a reviewed purpose-bound public contract, not by weakening cosmetic safety. A Discord permission change after the final check or after a role is granted remains outside the atomic storage transaction; no automatic role removal or claim of eliminating that external race. Level roles remain cosmetic only.

## Cross-phase authorization collision guard
Phase 4 #460 at 338486fa6cbc1b8a5a2a23d2e9c67e122daac1ec defines services.team_recruitment_roles.mapping(guild, kind), MOD and EVENT. A reviewed Event Manager role can be Discord-permissionless yet confer privileged bot authorization. Reuse that exact mapping API if present, at both Progression preview and effect time; reject either mapped team role, malformed mapping and broken dependency. Earlier Host without the module remains supported. Do not copy its settings schema or add an alternate authority source. The reciprocal Phase 4 rule remains mandatory before pairing: mapping a role previously granted as a reward may authorize existing holders even when future Progression grants are blocked. Reject mapped/rewarded cosmetic roles and explicitly review current holders before enabling organizer authority, including historic grants. No automatic revoke or assumption that a role name proves purpose. Coordinate #459/#463. No Phase 4 file modified.

## RC21 compatibility follow-up (2026-12-11)
The actual immutable RC21 candidate f4bedf775716601a373260da0201df489743e4a6 includes the Commentator role and the authoritative services.ticket_service.TEAM_APPLICATIONS registry. Progression reuses all supported positions through the existing team mapping API, not only MOD/EVENT. Malformed or incomplete registries fail closed. No Phase 4 source change. Qualification on a separate test branch based on immutable RC21 is not permission to change the frozen RC21 release, main or develop. Native event evidence still requires a genuine producer; 0.1.7 transition stores attendance but no confirmed historical host, completion time or durable delivery contract. No speculative award from scheduler expiry or registration lists.

## Native completion binding (Phase 5 follow-up)
The new Event Manager #22, 0.1.8 candidate, exposes four additive completion contracts. Existing event controls show Confirm Attendance only for a current historical host with eligible completed snapshots and explicit per-guild activation. Select actual attendees (none selected by default), optional successful-hosting toggle, one permanent confirmation; recurring sessions and participant pages are bounded. No new slash command, channel, database or scheduler. Actor-bound preview/confirm, actorless bounded pending/ack; generic Web blocks all four contracts.
The existing Progression minute sampler redrives one page of pending receipts per admitted guild, rotating the cursor; independent of voice XP. The cutover setting progression_event_completion_not_before:<guildId> is deliberately unset by default. Mainchat must provision a reviewed UTC epoch in the correct tenant scope at rollout, preserve it across restart/rollback, never move it backwards to backfill. Missing/future/malformed values block delivery and UI. Receipt only acknowledged after terminal outcomes for every selected member; missing/bot members terminal skip, transient lookup failures retry. No live provisioning in this PR. At-least-once delivery with atomic XP dedupe, not exactly-once messaging. 72-hour host attestation policy requires owner review.

## RC25 published package qualification (2026-12-11)

The preceding candidate descriptions are historical. The released pair and SDK were verified against all packaged source bytes, exact SHA256, installed entry points and static/manifest capabilities on Python 3.12 and 3.14: [published pair CI](https://github.com/Duy-Phan96/gamerhq-skill-event-manager/actions/runs/48886781336), 68 tests + 10 subtests per interpreter. Host qualification base 7092c83de54967293eceab1493053b84201dad13. Event Manager 0.1.8 merge 1523b2d4e7702943bb5d630afc69766ef70fca55, wheel SHA256 c88906344401d582e903f6900782cd90983a19629d0234328af05c6f58e0b7b7; Progression 0.3.0 merge fa5b21ecb904fe0da0b5361720d34547d99de8f8, wheel SHA256 e07c16b28aa975d3032166c8e51088d1bbf876607e7fab2bfda9af64659aca9d. SDK SHA256 5db5a43d6f54fd674e3b5230a1d3a05abd61feda59722188b92f559bd5238b57. RC25 public image consumes the reviewed XP wheel; the private Event Manager overlay remains protected. No live activation or storage.atomic admission implied. The 72-hour host attestation policy, tenant-specific cutover, existing reward/config inventory, paired restore/rollback and protected acceptance remain separate gates.
