# Event Experience Patch — #503 working contract and acceptance

**Status:** independent source preparation; not integrated. RC24 base cb47da077e8cac7fec8b6a1ea973a9ba3565f2ce. Worker worker-503-event-experience. Phase 5 release first. External Skill source inspection is read-only. Proposed operation names below are not published or supported contracts yet.

## Lobby Admin — authority and privacy

Existing cogs/lobby_admin.py uses legacy SQL, an admin-only private overview including private titles/hosts, and confirmed admin-only channel setup. The legacy event authority barrier prevents native Skill mutations via legacy SQL. Do not widen its ACL or expose its historical board to moderators.

Host management_actor_authority adds an invocation-scoped lobby moderation policy (event-manager.lobby.moderate.v1): owner/admin or current human member with the reviewed MODERATOR_APPLICATION role. Reuse inspect_role and its existing role permission, hierarchy, recruitment/Progression separation and channel-inventory checks. Fresh membership and mapping after inspection are mandatory. No subject delegation, role grants or permission to manage official events. Existing ORGANIZE/ADMINISTER remain unchanged. No caller/contract consumes the new policy in the current package; it does not activate moderator access by itself.

Proposed Skill operations: lobby-list, lobby-close-preview, lobby-close-confirm (versioned public management contracts). Require trusted invocation policy on every operation; strict tenant, current human actor, event and occurrence identity, status and revision; no caller-supplied authorization flags. Public events only for delegated moderators initially; private events/official administrative operations stay owner/admin until explicitly reviewed. Return minimum necessary metadata (no private title/host, invite codes, answers, tokens, private chat IDs). Close semantics: cancel the eligible occurrence, not arbitrary event/series deletion; require reason and explicit preview/confirmation; preserve historical completion and never synthesize attendance or XP. Existing administrator workflows, setup and legacy confirmations remain. Skill owns audit and lifecycle; no actorless mutations, no parallel DB. Revalidate permission and revision on confirm; replay fails or returns prior durable receipt. Occupied/unknown/legacy voice remains; do not forcibly disconnect or retire associated chat. If contracts unavailable, fail closed. No grant to STAFF category or recruitment authority.

Host next slice after public contract: separate safe redacted board or generic persistent lobby entry in reviewed narrow channel, no historical private overview disclosure even through existing message history; review migration of existing lobby-admin channel before enabling access. Verify managed channel identity, existing IDs/messages/overwrites, and explicit admin preview/confirm. Do not broaden private history. Moderator access only to a sanitized panel; setup stays admin-only.

## Direct invitations and share

Candidate Event Manager 0.1.8 c647a50541839a60bd3ee0709c926b6155055330: reconcile text ACL = members + owner + nonrevoked current occurrence participants, not pending invitations. Pending invitation expiry and application-required accept semantics deliberately distinct. Proposed separate canonical chat entitlement for current unexpired named invitee, never auto-RSVP/member/voice/XP. Preserve all existing membership/attendance/participation policy; revoke on decline, expiration, host removal or invalid resource; no bypass of capacity/application approval. Scope to named same-guild verified recipient. Skill defines revisioned delivery claim/result or equivalent durable deduplication including uncertain DM outcomes; Host verifies canonical resource ownership and recipient effective channel access before sending real link. Disabled/missing chat, pending reconciliation and blocked DMs preserve inbox recovery; no private data in public messages. Existing public Share source sends verified message.jump_url; actual UX/legacy path needs diagnosis.

## On-demand Event Voice (#418)

Existing reconcile precreates voice at voiceOpenLeadMinutes; existing tick drives lifecycle. Propose public join-voice operation authorizes current accepted session participant (including eligible host), active event/open occurrence and voiceEnabled; reject invited-only, revoked, application pending, stale and cross-tenant. Use existing effect claim and occurrence resource key to create/reuse one room. No parallel scheduler or personal temp voice registry. Persist grace/last-empty evidence in canonical lifecycle, recover after restart, retire only verified empty owned channel; recheck current occupancy before delete, preserve occupied/unknown/legacy channels and event text/history. Reminders link verified chat/card before room exists; retain prior reminder preferences and explicitly reconcile voiceOpenLeadMinutes compatibility. Existing persistent manage card is identity-bound; new distinct action ID requires same tenant/channel/message/resource validation. Return private direct voice URL or existing allowed move; never forced move/disconnect.

## Navigation parity and integration

Preserve root Join/Apply/Leave/Skip Session and Switch Event. Players & Invitations contains Manage Players, Manage Applications and Leave Event Permanently when eligible. Event Settings opens existing editor. Organizer & Team contains Assign Organizer under trusted flags. Attendance contains My Attendance and Phase5 Confirm Attendance after scoped port. More Actions contains Pause/Resume, Cancel Session, Sync, Delete, All Server Events and Deleted Events. Unknown existing actions remain reachable. Group/Back re-fetch current actor-scoped state, no mutation. Existing public/official/My Events/inbox/legacy join-code entrypoints and all editor/draft/preview/confirmation/recurrence/visibility/participant/notification behaviors retained. Organizer live cause not proven; keep actual assignment preview, exact revision and current admin/target organizer checks.

Use initial source matrix in issue #503 comment 7635125317. Existing legacy lobby and personal voice paths unchanged; regression includes propose time, series scopes, share, invite/remove, personal room creation/cleanup. Port only reviewed hunks to Phase5 successor, preserve completion eligibility, outbox, dedup, role guards and installed pins. Never merge this old RC24 branch wholesale.

## Verification gates

- Navigation: exhaustive original operation reachability, fresh authority/Back, stale actor/tenant/private denial, session identity, application/official/attendance coexistence.
- Moderator: mapped role only; denied missing/drifted/revoked mapping, generic Staff, bot, foreign tenant, role collision, subject/actor spoofing and stale preview; admin setup and legacy ACL unchanged. Two isolated tenant databases; no private metadata, replay or undeserved XP.
- Invites: direct/application modes, chat entitlement distinct from membership, expiry/revocation, missing resource, verified URL, delivery dedup including uncertain result/restart, private isolation, no XP.
- Voice: accepted participant only, two tenants, simultaneous clicks, no-show/empty grace/rejoin race, restart, cancellation/recurrence, legacy resource preservation, reminders, personal voice and Voice XP regressions.
- Exact paired Host/Skill tests, full CI, migration/rollback, focused Staging acceptance and final owner approval belong to subsequent integration/release gates. This document and Host policy preparation do not authorize any cross-repository writes or deployment.


### Additional Host findings

Public Share now explicitly returns the canonical copyable message URL and an Open Event link button only after the existing owned-card identity/current public projection checks; the URL grants neither membership nor server admission. Existing legacy private host token behavior remains unchanged and is not exposed by native Share. Actual owner-reported UI failure still requires acceptance reproduction. Event management explains the Member Event / Official Event distinction to managers and why a non-admin official organizer cannot reassign; no authority or assignment operation changes. Existing eligible admin can reach Organizer & Team → Assign Organizer.

Important moderator integration constraint: existing team_recruitment_roles.inspect_role rejects direct view grants to unrelated private channels, including lobby-admin unless its narrow access policy is explicitly reviewed. Do not simply add an overwrite: it could invalidate the already accepted moderator mapping. For final integration, prefer a redacted ephemeral entry in the existing reviewed mod-commands area, or a separately reviewed managed lobby-admin channel with precise identity, sanitized history, limited allowed overwrites and reciprocal mapping compatibility. Existing Staff/support grants and admin-only historical board remain intact until the owner-reviewed migration. No broad exception to role inspection.


### Host companion voice resource safety

Separate successor branch feat/503-event-experience-host-pair starts at exact green RC24 Host #507. New behavior gated by installed event-manager voice-join.v1 contract; other Skills/older package retain existing behavior. Active matching guild/actor/contract invocation and fresh human member required before resource creation; scheduler may refresh only an existing mapped room, never create missing room. Preserve uncertain creation/retirement and legacy ownership. Original member ACL snapshots cleared only on known absent/new room or successful retirement. Host persists join grace for remote response loss; Skill separately persists its grace. Process-local bounded empty observations use gateway readiness, voice_states (including uncached users), cached identity/parent and member emptiness; invalidate on any voice state change, disconnect/resume/ready/unavailable and restart. Two empty observations at least 120 seconds apart and final synchronous guard before deletion. Existing scheduler drives cleanup; no parallel scheduler/DB. Discord has no atomic conditional-delete API: a remote join between final observation and delete is still possible, requires focused live acceptance and review. No claims of continuous proof across gateway failures; fail closed if state unknown. Actual card, link/move, invite/moderation UI and paired tests remain. No live changes, no new SDK version, no change to #507 or Phase5 branches.

Focused regression sources added for explicit creation versus scheduler-only refresh, known missing resource, uncertain creation and legacy absence, grace, uncached occupants, rejoin invalidation, restart, gateway unavailable, and tenant-isolated observations. Prior old-package/other-Skill behavior tests retained. No full Host successor or actual paired CI yet. Gateway event observation is conservative, not a transaction with Discord; live race testing remains mandatory.

Persistent Join Event Voice control added alongside existing Manage control for compatible installed contract and enabled chat. Both bound to existing text-channel/message/marker identity and bot author. Because the stable SDK area port does not expose voiceEnabled, the entry is visible on compatible event chats and the current Skill configuration/occurrence gate rejects disabled or unavailable voice; no domain policy inferred from Discord text. Current guild membership, exact current occurrence and event revisions, Skill authorization, canonical voice resource key and unique Host binding, parent, recipient overwrite/effective access and claim deadline checked before private link. Already connected users may be moved only when bot has Move Members in both rooms and target connect; otherwise private link. No new slash command, no private token, no automatic membership/XP. Existing Manage path preserved; actual SDK pair and live acceptance still required.

Exact observer module and its three regression tests copied to disposable local Python 3.13 harness; git blob hashes match 61f8948f14a63e8dc0b294ff562eb0b655412f47 and cc48dc5b8716889ad3a0d0e564a663eb3956d8bd; py_compile and pytest 3/3 PASS with minimal stub Discord classes, not real library or full repository CI. Additional Host tests cover actual resource binding/effective permissions and duplicate foreign mappings; source only, not executed. No new CI on successor yet. Effective retirement timing is conservative: 120s initial join grace, at least 120s empty observation, and existing five-minute Skill scheduler cadence; deletion is not guaranteed exactly 120s after departure. No changes to Phase5 or other projects.


### Direct invitation Host companion

Compatible installed claim/result pair gates the new path and persistent Review Invitation button. Editor only passes newly saved recipients, after successful synchronization. New native generation uses durable claim and one DM attempt: fresh same-guild nonbot member, fresh channel, current authoritative generation/pending/active state and reconciled channel ID, unique managed text resource, expected parent/marker, no uncertain state, explicit view/send, effective view/send/history, deadline. Event name and link button only after those checks; no auto resend if send or receipt ambiguous, no unverified link when sync fails. Legacy/old package consent notices retained; existing inbox fallback remains. Review Invitation selects only actor's fresh inbox row after owned card and current ACL checks, reuses Accept/Apply/Decline with revision and application approval intact. Decline now honors synchronizationPending to revoke pending chat ACL, using existing trusted continuation. No membership/voice/XP grant or new command. Re-read state narrows race but Discord sends/ACL writes are not transactional with Skill storage; expiration/revocation eventual through existing scheduler if immediate reconcile fails. Host tests and exact paired CI required. No changes to Phase5 or other projects.

Generic Web management gateway now explicitly denies all new Discord-only invitation notification, voice-join and lobby moderation contracts, before any runtime call. Keep this additive guard when porting Phase5 Web completion protection. Added seven focused Host regression functions for current invitation/claim/ACL, uncertain send/no resend, failed sync/fallback, actor-only review/apply, decline reconciliation, transport/Web denial and owned text mapping. Full new test execution pending. No changes in the Web repository or existing release branches.


### Moderator Host companion

Separate generic persistent Moderator Lobby Admin panel in already mapped private mod-commands under STAFF. Explicit existing owner/admin setup preview/confirm, fresh role inspection, channel/parent identity/ACL and bot publication permissions; no channel create or overwrite, no modification of existing private lobby-admin board/history. Shared stateless button verifies saved message/channel/author/content; ephemeral paginated allowlisted Skill lobby list, reason modal, fresh role recheck, actor/guild-bound 120s confirmation and revision-bound Skill close/audit. Exact committed result is the only continuation allowed to actorless reconcile that event and refresh its public card; failure leaves normal scheduler recovery. No broad moderator manage rights, private/official or legacy SQL access. No new slash commands. Older packages and existing legacy setup unchanged. Private/official policy is still a separate owner review. Full offline and paired tests pending; no live panel publication.

Self-review tightened missing parent/channel mappings, actual card guild/channel identity, fresh bot identity and modal selection bounds. Modal opens promptly (generic reason field only) and fresh authority is checked before preview and again on confirm. Added seven focused offline regressions for mapping/author, old contract/native gate, redaction/paging, revocation/stale/foreign confirmation, exact continuation, uncertainty/no replay, admin setup and changed confirmation. Source tests prepared only; full Host/Skill/pair CI not run. No new permission grant or role inventory policy changes. Existing private board unchanged.

Final self-review: use existing recovery readiness for closing already-public lobbies, not the public publication authorization (closing must remain possible when new public publication is disabled). Domain scope remains public nonofficial and authority unchanged. Added focused regression source. Isolated local Python 3.13 pytest: 31/31 PASS in 0.09s for four exact unchanged helper spans (mapping_id 282 chars FNV1a ce5c523c, bound_channel 479/6b218705, known_message 272/2ac49210, entry_matches+render 1237/a4df37df), compiled copied source with stub Discord type, DB, safe presentation function and synthetic data; checks invalid mappings, missing/foreign channel and parent, foreign/stale message/author, content/attachment/component identity, pagination and omitted metadata. Not the real Discord library, actual full module, or repository test suite. Eight new Host regression methods not yet executed. No new CI, no live publication; RC25 IRM qualification proceeds independently.


### Reminder transport (#418)

Native previous Skill tick materializes/transitions/reconciles; no delivery caller for its per-member reminder reservation found. Legacy LFG skips Skill-owned guilds and is unchanged. New Skill Host-only due and claim contracts retain configured lead and preference, current scheduled occurrence and existing per-member keys plus a chat key. Existing 30-second Host projection loop dispatches; no new timer, no voice creation. Fresh same-guild registered recipients only, native reconciled event card with unique resource, matching parent/topic/message/author, current ACL and actual voice control before link. Chat receives one reminder only with verified card; personal notices may fall back to My Events without a link. No mass mentions, no resend after uncertain reservation, no automatic membership/XP. Existing voice opening lead remains stored but no longer creates rooms. Existing actor path and Web deny reminder transport. Configured lead preserved rather than hard-coding 16 minutes; 0-minute configuration has no pre-start window and needs explicit semantics review. Actual cancellation/send race cannot be atomic with Discord; exact current claim and deadline narrow it. Five focused Host tests and three Skill tests prepared; not executed. No new capability, other repository, protected/live or release changes.

Self-review: Host now honors the authoritative sendBefore, including zero-minute at-start 60-second bound; exact hashed voice control for that owned card, not merely a prefix. Projection loop uses a conservative maximum 25 dispatch attempts and checks an eight-second soft work budget between awaits; one in-flight Discord call can exceed that budget. Large or heavily failing cohorts may miss a short reminder window; no resend after expiry, evaluate throughput before claiming scale acceptance. Added two focused Host test methods, not executed. No new timer or live changes.

## Second exact qualification correction

Skill #26 head 2860f5ca0ebc18df988cf1ad0610fcbea0e932db: both portable tests and Official/Phase5 pairs PASS; installed-wheel Host job 150363851150 (run 48892863609) reports 225 passed, 41 subtests, 2 failed. Both new reminder tests supplied a plain list as manifest.management_apis instead of the SDK's nested exposes field. Correct enabled and missing-contract fixture shapes to match existing Host test fixtures; production code and assertions unchanged. Rebind exact companion identity in Skill qualification workflows. Full rerun pending; no release or live changes.


## RC31 fix-forward: event-scoped temporary voice (owner direction 2026-12-13)

Scope #503/#418, Host #552 and Skill #38; independent draft branches only.
The voice action uses the additive event-manager.event-voice-join.v1 API
when supported, with event ID and revision. The new logical room identity
is voice:<eventId>; old occurrence identities remain distinct and owned.
New drafts enable voice by default; existing saved voiceEnabled=false is
preserved, since an intentional opt-out cannot be distinguished from an old
default. Enable such an existing event through its reviewed Advanced Settings
if desired. Reminders are independent. Occurrence attendance, XP, and all
invitation/application data remain untouched; unified membership is #551.
Until #551, accepted current-session participants and permanent members are
eligible, excluding revoked access and pending-only invitees.

### Migration, recovery and rollback gate

- Before any cutover, inspect the exact tenant-owned voice inventory, Skill
  occurrence receipts and any effect/resource claims. Reuse existing backup,
  restore and ownership checks. Ambiguous identities, pending creation,
  occupied/retained imported rooms and unmatched receipts block a new room for
  that event; never rename/rebind by name or force-disconnect users.
- Old occurrence rooms continue through the existing retirement path. The
  Host reserves the event-scoped identity only when conflicting occurrence
  bindings are absent or verified retired. Scheduler refresh cannot create
  new rooms. The event-scoped Skill record has a durable pending intent;
  unknown outcomes require reconciliation, not duplicate creation.
- Validate a production-shaped sanitized snapshot in isolated testing:
  old event + occupied room, leave/empty observations, exact retirement, new
  room creation/recreation, current membership revoke, restart/replay, and
  independent guilds. Preserve text channels, event data and attendance.
- Do not downgrade only the wheel after the new event-scoped record or
  resource is created. The previous Skill cannot reconcile the new key.
  Quiesce, verify owned new rooms and claims, retain occupied/uncertain rooms,
  and use the existing reviewed coordinated backup/restore and Discord
  resource reconciliation procedure. Do not restore a pre-cutover database
  over unreconciled new Discord resources. Escalate ambiguity; no forced
  removal or manual latch clear. A real rollback rehearsal and targeted
  Staging acceptance remain mandatory.
- Draft Host uses the normal development version; the sealed RC31 image and
  its branch remain unchanged. No release tag, candidate or controller change
  follows merely from these offline PRs. Publish a distinct immutable Skill
  version only after exact qualification and normal release authorization.
