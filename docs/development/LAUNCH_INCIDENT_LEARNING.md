# Launch incident learning and efficient execution

Owner direction, 2026-12-02: work more efficiently, recognize previous failures before repeating an action, and maintain durable project-local evidence. This guide is a working contract, not authorization for a deployment or permission change.

## Start here on every continuation

1. Read AGENTS.md, the active issue/PR and the latest checkpoint in this guide. Inspect the handoff queue as required; keep the active P0 workstream unless a genuine blocker supersedes it.
2. Check the newest actual workflow/job result, exact candidate and controller identity, and previous owner output before asking the owner anything. Reuse an existing waiting workflow; do not dispatch duplicates. Distinguish stale historical receipts from current evidence.
3. Identify the exact failed gate, what already passed, and the next action that changes the situation. Compare the failure signature with the table below. If a known failure recurs, use the proven recovery or diagnose the changed prerequisite, rather than repeat a failed command.
4. Before a write: validate the exact inputs, scope, current state, capacity, permissions and rollback path. A preflight rejection is not an outage. Preserve the running baseline. Do not retry a cutover until its blocker is resolved and verified.
5. Batch related fixes, run focused regression tests and the required CI matrix on the exact candidate, then request one consolidated owner action with expected success and safe failure output. Do not ask for logs already available in GitHub or for manual edits to a long script when a reviewed command can be supplied.
6. If two attempts at the same gate fail, stop blind retries. Inspect the actual source and state machine, record hypotheses separately from confirmed causes, and fix the root cause or explicitly defer a non-blocker. No arbitrary waiting, repeated broad audits, new architecture, new environments or requalification of unchanged evidence.
7. On handoff update the existing issue/PR with failure signature, cause confidence, affected version/environment, evidence links, failed approach, verified remedy, regression coverage, current state and next owner action. Keep this table compact and update it only when reusable learning changes. Never put secrets, private logs, member records or database dumps in the repository.

## Known failure signatures and proven remedies

| Signature / evidence | Confirmed cause or limitation | Reuse / prevention |
| --- | --- | --- |
| #329 GAMES_AUDIT_UNAVAILABLE / DISCORD_CHANNEL_MODEL_INCOMPLETE, one raw type 20 channel missing from modeled inventory | Audit coverage incomplete; not proof of a broken member journey. Frozen by owner direction. | Leave UNVERIFIED, do not repeat broad audits; reopen only with concrete launch impact. |
| RC5 ticket #0001 saved, channel not confirmed ready; recovery explicitly reported Manage Messages absent | Missing core grant confirmed; initial failure cause not fully proven. Separate source bug also found in immediate cache lookup after REST create. | #366 uses returned REST channel and shared checks. Verify existing ticket recovery, never create a duplicate blindly. |
| RC6 first cutover [46478108782](https://github.com/Duy-Phan96/GamerHQ/actions/runs/46478108782): STOPPING, no checkpoint, retention 14/14 | Full retention was a confirmed recovery blocker; sole original exception not proven. | [46647828650](https://github.com/Duy-Phan96/GamerHQ/actions/runs/46647828650) verified rollback after reviewed archival and checkpoint. #371 adds count and disk preflight before prepare and stop. Count incomplete batches too; never delete or move referenced evidence blindly. |
| RC6 second cutover [46677522169](https://github.com/Duy-Phan96/GamerHQ/actions/runs/46677522169): HOST_NOT_HEALTHY in VERIFYING | Candidate exited due to missing Manage Messages, Manage Server, Move Members. Old preview checked baseline requirements, not candidate. | #371 extracts exact candidate CORE_INSTALL offline and checks both enrolled guilds before stop; owner grants only required rights. Never use Administrator as a shortcut. |
| Active rollback fails despite sealed backup | retain_quiesced result lacked binding metadata expected by verifier; sealed receipt still must be independently checked. | #371 fixes envelope binding and tests real sealed receipt mismatch rejection. Verify both logical DB contents; no blind restore or manual latch clear. |
| [46701472802](https://github.com/Duy-Phan96/GamerHQ/actions/runs/46701472802): terminal recovery stopped healthy RC5, then failed | Old rollback fast path accepted ROLLING_BACK only, not PILOT_ROLLED_BACK; attempted unnecessary capture at full retention. | #371 adds terminal fast path. Owner restored exact fallback with existing verified proof, left ROLLING_BACK; [46714240070](https://github.com/Duy-Phan96/GamerHQ/actions/runs/46714240070) confirmed RECOVERY_TERMINAL_VERIFIED, latch false. Do not repeat old terminal recovery on unpatched controller. |
| BlockingIOError at LOCK | Operation lock is held, not proof of corruption; no changes before acquisition. | Bounded lock wait in reviewed sandbox; if still busy inspect holder. Never delete lock or kill an unknown process. |
| AssertionError at VERIFY_JOURNAL | Expected phase may be stale; in this incident terminal rollback had already been recorded. | Read actual journal/image/latch first, use named failure reasons, never assume a line number identifies an assertion without matching script. |
| Offline retention regression hard-coded 14 | New reviewed limit 20 invalidated old fixture. | Test actual hard bound plus explicit expected policy value and low disk rejection; don't weaken the test. |
| Older owner-local commands failed on hashlib.file_digest or /dev/tty r+ | System Python version and nonseekable TTY mismatch. | Use chunked hashlib or installed reviewed worker venv; shell read for approval; prefer pinned, checksum-verified installer over repeatedly pasted scripts. |
| RC6 -> main PR comparison returned no common history | Current branch topology differs; not a runtime fault. | Preserve existing release PR target develop; defer integration decision to Production release gate, no unrelated-history merge or history rewriting. |
| [46744369519](https://github.com/Duy-Phan96/GamerHQ/actions/runs/46744369519): PRIVILEGE_EXPANSION_REQUIRES_OWNER during prepare | New preflight rejected permissions before activation; exact missing guild/flags not emitted by current code. | Check both Staging and Servertest, use exact current CORE_INSTALL authorization link. Verify live grants with existing read-only check, reuse waiting prepare; no new deployment cycle or controller rewrite merely to retry. |

| #378 owner preview: SANDBOX_CHECK_FAILED / IMPORT_INSTALLED_SOURCE | Live failure stage confirmed; PEP 420 namespace path has no insert() (reproduced in isolated Python); exact original VPS exception was not retained. | Replace namespace path with explicit enrolled paths, verify controller module origins, report allowlisted exception type/import step, execute embedded worker in a real isolated interpreter with a namespace layout before another preview. Keep the sandbox and owner gates unchanged. |

## Current launch checkpoint (2026-12-02)

2026-12-03 targeted continuation: [RC6 cutover 46886969484](https://github.com/Duy-Phan96/GamerHQ/actions/runs/46886969484)
returned PILOT_ACTIVE; the older prepare-only checkpoint below is historical.
Owner diagnosis now reports RC7 enrollment blocked by Event Manager 0.1.2 pending
private-resource synchronization plus a durable effect claim. A claim produces
ManagementConflictError while the scheduler retains InvalidHostOperationError;
Skill.tick raises the first error across all events, so do not equate these failures.
Use the [targeted recovery procedure](EVENT_MANAGER_RECOVERY.md) for source evidence,
GET-only owner preview and maintenance safeguards. Do not change sealed checkpoints,
weaken HOST_READY or re-enroll the controller merely to bypass this blocker.
RC7 stays the release target; Apply and activation remain separate owner gates.

- RC6 frozen application commit `151acb38cfbea47184ed460525701ed8aeee90ce`, release PR #367, qualification #368, source fix #366 merged into develop. Do not change the frozen application for documentation-only work.
- RC5 recovery protected run [46714240070](https://github.com/Duy-Phan96/GamerHQ/actions/runs/46714240070) verified rollback; no production change. Controller repair #371 exact installed commit `15e8fc890cf903d1e46a0d5b40bcb81fb3a6ab5e`. Offline [46728944813](https://github.com/Duy-Phan96/GamerHQ/actions/runs/46728944813) and scoped [46728944846](https://github.com/Duy-Phan96/GamerHQ/actions/runs/46728944846) passed. Owner installation receipt: RC6_CONTROLLER_REPAIR_ENROLLED, retention 20, previous journal and preparation preserved, baseline HOST_READY, activationAuthorized false, no Gateway/DB/Discord/Production changes.
- Protected prepare [46744404398](https://github.com/Duy-Phan96/GamerHQ/actions/runs/46744404398) PASS on 2026-12-02 with exact RC6 candidate, both tenant restores, candidate permission/capacity preflight, container and fallback rollback rehearsal. Routine reconcile 46865691742 PASS. Preview verified at 10:49:54 UTC, expires 11:49:54 UTC (12:49:54 CET). **Next:** owner-protected cutover while fresh; check actual activation result. Do not reinstall the controller or generate another backup while the existing preparation remains valid. If expired, use the protected prepare path again only after checking capacity. No Production change.
- Retention extension to 20 is an owner-approved bounded mitigation, not a complete long-term archive lifecycle. Existing disk and database limits remain; four slots before prepare, three before stop. #370 remains open until the repaired prepare/cutover path is actually validated. No automatic archive deletion.
- After RC6 activation use [consolidated staging handoff](RC6_CONSOLIDATED_STAGING_HANDOFF.md) for one focused live acceptance session: permissions, existing ticket recovery, setup/repair, all 60 game chats (current count must be verified), onboarding and personal roles, public/private events, separate voice rooms, restart. #134 remains open until actual member journeys pass. CI does not prove CONFIGURED or LIVE_VERIFIED. Production requires separate explicit approval.

## Product rule: installation permissions

The owner wants normal new customers to install GamerHQ without manually editing bot roles. The application owner maintains Developer Portal Guild Install defaults and the canonical installation link from the actual Host CORE_INSTALL mask. Keep scopes bot and applications.commands, least privilege and no Administrator. Existing installations may need a reviewed reauthorization or manual repair; do not assume portal changes retroactively update grants. Separate server-level grants, channel overwrites and role hierarchy. Never ask for a bot token or bypass a server owner's consent.

Current RC6 already provides core_install_url and an owner-facing Host Permission Check in source; actual deployment/Portal settings are not verified. Before public launch, verify a fresh Servertest installation and permission repair. Future optional Skills declare their own extra permission needs; the Host checks them before activation, without adding all optional privileges to default installation. Future multi-customer behavior should isolate missing permissions to the affected tenant/function instead of terminating healthy tenants, while retaining fail-closed admission, privacy and resource authorization. This is a product requirement, not a change to the current RC6 safety policy.

## Status vocabulary

PLANNED -> IMPLEMENTED -> CI_VERIFIED -> CONFIGURED -> LIVE_VERIFIED -> DONE. A blocked state includes the next actionable prerequisite. Preserve earlier evidence; only invalidate what changed. Report owner action only when needed and do not claim a write, approval, CI run or deployment that has not actually happened.
