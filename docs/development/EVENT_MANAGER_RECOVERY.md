# Event Manager interrupted-effect recovery (#359)

## Evidence and scope — 2026-12-03

The owner's current live diagnosis identifies RC6 application
`151acb38cfbea47184ed460525701ed8aeee90ce`, repaired controller
`15e8fc890cf903d1e46a0d5b40bcb81fb3a6ab5e`, Event Manager 0.1.2,
one pending private text resource with intact channel/message ownership and one
durable effect claim. RC7 enrollment is blocked by enabled-Skill health.
This document records supplied evidence separately from new live verification.

Source findings, checked against the installed Host commit and Skill v0.1.2:

- The original public-event error in #359 is a Host `allowPublic=false` rejection.
  That predicate does not explain the currently diagnosed private event.
- `EventService.reconcile()` reserves `effect.v1:<id>` atomically and releases it
  in `finally`. A crash or interrupted/failed cleanup can leave the durable claim;
  ordinary handled resource errors alone do not prove why it survived.
- A retained claim causes `ManagementConflictError`, not
  `InvalidHostOperationError`. The latter cannot be attributed to this claim from
  the scheduler's stored exception type alone.
- `EventManagerSkill.tick()` attempts all events and raises the first failure.
  A separate public event can therefore mask the private event's claim failure.
  The GET-only preview reports current source predicates separately; they are
  not reconstructed historical traces.
- Host resource leases expire; Skill effect claims intentionally have no automatic
  expiry recovery. No existing public recovery API clears them after proving an
  old worker absent. Claim age alone must never authorize removal.

## Preview without changing the RC7 prerequisite

The enrolled Bridge has no `event-recovery-preview` operation. Its existing
`tenant-acceptance` operation calls `backend.health()` and requires HOST_READY,
so it cannot collect this degraded-Skill case. Neither its OIDC admission nor
the RC7 enrollment health gate should be weakened to make a repair pass.

`tools/preview_staging_event_recovery.py` follows the existing owner-local
enrollment/diagnostics pattern: immutable source/self verification, exact
repaired controller and ancestor checks, existing operation lock, existing
staging account and systemd sandbox, verified rootless Docker, exact live RC6
container, and ephemeral source injection into that container. The collector
uses the installed Host's existing GET-only Discord adapter, no Gateway login,
and `db.read_only()`. It verifies the original sealed checkpoint through the
installed verifier and reports the existing four-slot capacity guard separately.

It does not install a controller, add credentials/SSH access, enroll an operation,
change policy, stop/restart the Host, create a backup, clear a claim or modify
Discord. All historical controls and journals are compared after collection.
RC7's required predecessor controller remains unchanged.

The owner runs a checksum-verified copy of this tool pinned to the reviewed PR
commit with `python3 -I -B <tool> --source <same-40-character-commit>`. The handoff
provides one complete Bash block with actual values after CI verification.
The preview contains only resource bindings, hashes, fixed reasons and counts;
never post private database snapshots, invite codes, event text or credentials.
`quiescenceVerified=false` and `applyAuthorized=false` are intentional.

## Bounded maintenance primitive

`hosts/gamerhq/event_recovery.py` is a maintenance library, not a member-facing
endpoint or an automatically admitted Bridge operation. Its write session
requires the real existing deployment operation-lock descriptor, the fixed
Staging database/bot/guild and the same exclusive OS instance lock as `bot.py`.
An active old worker prevents entry even after all leases expire. Locks remain
held during backup, atomic claim removal and regular asynchronous reconciliation.

Preview binds the exact event, claim, resource, policy, tenant Skill domain-state
fingerprint, authoritative channel/category/unique marker and bot-owned message.
The live observer streams this namespace within 5,000 rows/8 MiB and inspects at
most 100 events; an oversized scan fails closed instead of exhausting Host memory.
It expires after ten minutes. Apply requires the owner approval string containing
the preview hash and revalidates the state. A consistent SQLite backup is checked
for integrity and logical equality and fsynced before a BEGIN IMMEDIATE transaction
removes exactly the verified claim and records a durable reconciliation receipt.
No schema migration is needed. Event IDs, memberships, history, occurrences,
visibility, policy and resource mappings are not manually rewritten.

The regular `event-manager.reconcile.v1` management contract performs subsequent
effects and clears synchronizationPending on success. A failure remains pending
with `RECONCILIATION_REQUIRED`; a retry neither clears a new claim nor repeats a
completed effect. Other resources/claims are not cleaned. This slice deliberately rejects public events and uncertain resource
creation/publication. A voice-enabled private event may now qualify for a
text-only preview only with no occurrence voice binding, no active or imminent
scheduled session (voice lead plus ten-minute margin), and only idle, unbound,
unreserved managed voice rows. These rows are bound into the snapshot hash.
The recovery library requires the dedicated TextOnlyRecoveryRuntime for Apply
in this case. Its registered context factory supplies a resource port that
rejects every voice effect and every unrelated/public area even if the Skill
materializes an unexpected occurrence. An unexpected effect remains an explicit
reconciliation failure; no voice configuration is altered. The protected
maintenance runner still requires qualification; preview does not authorize Apply.

Owner's latest audit: 18/20 retained batches (two free, four required), 29.76 GiB
free; capacity is a slot issue, not a disk-space issue. Public event is active
with no active/future occurrence and voice disabled; its policy conflict is
separate and must be resolved through a reviewed lifecycle/configuration decision,
not a blanket public permission change. Private event has voice enabled, 22
occurrences, 11 future, zero active, zero occurrence voice bindings, two managed
voice rows without mapped channels. Idle reservation flags and time margin still
need verification; no live write authorized.

The subsequent live preview verified capacity and checkpoint but returned the
generic voice rejection again. Source comparison against installed 0.1.2
`EventService.current_session` identified a conservative false rejection:
a persisted scheduled occurrence that has already ended cannot be a current
voice session. Match the exact end-time condition (occurrence configSnapshot
duration, falling back to event configuration); retain the active/imminent
session, binding, reservation and pending guards. Fixed diagnostic codes now
identify each voice predicate without printing private content. The original
live voice predicate is not yet confirmed; do not assume the source defect
explains it. The deny-voice runtime remains mandatory for Apply.

Apply is **not exposed by the preview tool**. After live preview verifies this
exact supported case, qualify the protected maintenance runner against that
binding, review its stop/restart and rollback evidence, obtain explicit owner
Apply approval, and then invoke the primitive. Do not execute ad-hoc SQL or import
the private session class to bypass maintenance admission.

## Live preview passed; qualify maintenance boundary

Owner receipt for 43e1563: EVENT_RECOVERY_PREVIEW, one pending resource and one
claim, IDLE_UNBOUND_TEXT_ONLY with two idle rows, verified checkpoint and
capacity, no mutations. Both exact-commit offline workflows passed. The plan
expires after ten minutes; do not reuse it for a later Apply. Scheduler failure
count 357 and public policy conflict remain separate.

The new host-side maintenance envelope in tools/event_recovery_maintenance.py
holds the actual inherited operation lock; verifies Staging, exact original
RC6 container/image, owner plan and preflight before stopping; requires the
container exited with no PID before running the maintenance callback; always
attempts restart of only the same verified container after a stop/apply
failure. It never restores an old DB, starts a fallback image or treats
Docker readiness as Skill health. Unit regressions simulate stop errors after
exit, failure in Apply, changed container identity, bad receipts, restart
failure, active operation lock and invalid/expired approval.

This is a library slice, not an installed launcher or live Apply admission.
The remaining launcher must use the exact installed RC6 Host sources and
verified 0.1.2 Skill artifact, inherit the real lock FD in the host-side
maintenance process (Docker exec/run cannot inherit arbitrary host FDs),
and verify actual same-inode DB instance-lock exclusion. It must qualify the
scoped REST adapter and backup on a disposable installation before exposing
Apply. No additional privileges or credentials and no mutation of the
historical RC6/RC7 controls. A fresh approved plan is required after that
qualification. Public event lifecycle requires separate scoped review.

## Simplified claim-only maintenance path

Prefer the new host-side claim-only path to installing another Discord-capable
Skill runtime on the VPS. The same shared stdlib snapshot implementation is
used by the GET-only in-container preview and the stopped-host transaction.
The claim release rechecks the exact RC6 identity, existing operation lock,
database/instance-lock identities, plan expiry, full snapshot and consistent
exclusive backup; it atomically removes only the reviewed claim and persists
RECONCILIATION_REQUIRED. No resource flag, policy, voice configuration,
occurrence or Discord object is modified. After the same RC6 restarts, the
already installed ordinary scheduler owns reconciliation and any normal voice
effects. A failed scheduler or pending resource remains a failed acceptance
gate; the claim-only receipt is never a health PASS.

The owner launcher must still prove the host files are the same inodes as the
running container mounts, verify fresh ownership and the approved plan under
the operation lock, and qualify the complete stop/restart integration before
any live Apply. No extra credentials, network permissions, wheel installation
or direct Discord writer is needed for this path. Keep the existing guarded
management primitive for offline regression coverage; do not invoke it ad hoc.

## Owner launcher integration

The immutable owner-local preview now has a qualification-only mode and an
interactive recovery mode. It first obtains the normal GET-only plan, then
retains its real operation flock throughout a second sandbox invocation. The
root-owned mode-0440 handoff packet is hash-pinned; the sandbox requires stdin
to be the exact same open lock description (verified by fstat and reacquiring
the flock), not a newly opened file or pipe. The second invocation rechecks
rootless/RC6/checkpoint/capacity, obtains a fresh matching Discord ownership
snapshot, proves the host database and instance-lock inodes equal those
observed inside the live container, checks the running Host's held lock and
host-side access, and compares the same SQLite snapshot.

Qualification mode never stops the Host or writes SQLite. Recovery mode
requires the exact fresh owner-approved plan hash and only then calls the
existing stop/restart envelope and claim transaction. The sandbox receives
write access only to the existing Staging data directory in these modes.
The normal scheduler owns subsequent Discord synchronization. A recovery
receipt is not proof of Skill health. Real systemd stdin descriptor forwarding
and actual host storage access are not verified by mocked CI: run the live
qualification first. If it rejects, do not stop the container or bypass the
lock. A systemd/host crash may interrupt restart; inspect the exact container
before retrying an unconfirmed outcome. No automatic DB restore or Production
operation is introduced.

## Live launcher handoff failure

The owner qualification on 4db61a2 returned APPLY_LOCK / FileNotFoundError,
before the stop/restart envelope. The previous bootstrap used one stage for
both the named operation lock and an ephemeral packet under the default
temporary directory; the exact missing file was not preserved. The next
revision uses a short-lived root-owned, mode-0750 directory under the existing
protected /etc/gamerhq-staging tree, group-readable only by the Staging account
with the packet mode 0440. This removes dependency on the caller's TMPDIR and
a shared /tmp mount namespace. No existing directory permissions or sandbox
settings are changed. Lock and packet checks now report separate stages and
fixed missing-file reasons; the inherited open-description flock, hash and
ownership checks remain mandatory. Offline regressions execute the actual
embedded worker bootstrap for missing lock, incorrect FD, missing packet and
bad packet hash. Live qualification remains required before any stop or Apply.

## Verification and release continuation

Offline regressions cover intact-resource recovery, active-worker exclusion,
expired claims without worker proof, channel/message ownership changes, backup
failure, stale previews, idempotency, private ACL preservation, failed regular
reconciliation, closed/read-only sessions, and tenant/Production denial. Optional
installed-package tests exercise the real 0.1.2 public contract and health. The
disposable Linux root fixture tests actual Git/object reads, immutable files,
ownership and operation locks; only external systemd/Docker/Discord collection is
substituted. None of these tests is live Discord acceptance.

After authorized recovery, require zero pending resources and claims, Event Manager
PASS, an actually successful scheduler run, HOST_READY, valid original RC6 sealed
checkpoint, sufficient capacity and unchanged Production. Then rerun the existing
RC7 qualification/enrollment path on its original pinned controller. Activation
is a separate owner-protected operation. No RC8 is implied.

Green RC7 prepare/cutover PR runs are registration checks: their live jobs were
skipped. RC6 cutover run 46886969484 is the verified Actions PILOT_ACTIVE receipt;
it is historical evidence, not proof of current recovery or RC7 installation.
Issues #361 and frozen #329 remain separate.
