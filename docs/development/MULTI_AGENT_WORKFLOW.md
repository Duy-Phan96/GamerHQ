# GamerHQ — shared AI development team

Owner direction, 2026-12-11. This protocol extends the existing GitHub handoff queue; it does not replace repository ownership, the SDLC, the release workflow, or protected environment gates.

## 1. Flexible responsibilities, one integration authority

- The owner sets outcomes, priorities and approvals. A worker is any authorized development chat/session, not a permanent job title. Workers may develop features, diagnose bugs, review, test, document, help other workers or take over their tasks.
- The Release & Stability Manager (IRM, the integration/release authority) is an inferred or owner-assigned workstream role, not a chat name. The chat already coordinating integration and releases recognizes its own continuing responsibility from its conversation context and matching fresh GitHub release checkpoints; no repeated appointment is required. A new or feature-focused chat defaults to worker. Owner direction overrides inference; this protocol itself does not appoint a new controller. Its primary work is integration, review, dependency resolution, Staging/Servertest acceptance, protected Production releases and operational stability. It may diagnose and implement live/release-blocking bug fixes itself on dedicated fix branches or delegate them to workers. Routine independent feature development belongs with available workers. All fixes follow normal task claims, review, exact-head CI and release approvals.
- Record the active IRM workstream ID, scope and current release checkpoint in the existing relevant release/coordination issue; link it from active release records. Established release coordination in this chat plus matching current GitHub evidence and no conflicting claim is sufficient to record continuity, without asking the owner again. A chat title, shared GitHub login, old activity alone, or reading another chat's release evidence is insufficient. Verify the current claim and checkpoint before shared/live writes. If identity, assignment or competing claims are ambiguous, ask the owner once, record the answer and restrict activity to offline/read-only work pending resolution. An actual transfer requires a safe checkpoint, explicit release of prior authority and recorded acceptance by the successor; obtain owner direction if the transfer is unclear or disputed. Never operate two live release controllers in parallel. Recognizing a role never grants a release approval, permissions, environment access or additional repository authority.
- GitHub Issues and PRs are the durable shared message bus and task registry. A chat's private history or a pasted prompt is not authoritative. A worker cannot wake or directly message another ChatGPT conversation by posting here; active sessions must read the queue. Workers may share the same GitHub login; worker IDs identify workstreams for coordination only, not authenticated identities.

## 2. Read before working (including "weiter")

1. Read AGENTS.md, this protocol, relevant launch checkpoint, current release/roadmap and open handoff queue. For a known task also read its issue body, latest comments, linked PRs and actual current branch heads/CI. Do not select work from stale chat memory.
2. Respond to messages addressed to the task/workstream, check dependencies, review requested assistance and active claims affecting your scope. Search for duplicate issues/PRs. If a new user request matches an existing issue, reuse it; otherwise create a task issue with priority, desired outcome, acceptance criteria, constraints and target repository.
3. Identify the correct role for this session: worker by default; recognize IRM continuity when this chat's established release work matches the current uncontested GitHub checkpoint, or follow explicit owner assignment. Ask only if uncertain; do not assume authority from repository access. If a task is already owned, help read-only, request a scoped subtask, or arrange an explicit handover. Never silently start a second implementation.
4. Continue the claimed task autonomously across active sessions through implementation, documentation, focused tests, exact-head CI, corrections, self-review and readiness. Do not stop at an avoidable intermediate checkpoint or ask the owner to relay progress. If a genuine dependency or required approval blocks progress, record the exact blocker and choose independent authorized work rather than repeatedly retrying. Do not interrupt a frozen release for an ordinary new task.

The IRM discovers work by reading open handoff issues and linked PRs, especially latest READY_FOR_INTEGRATION and BLOCKED records. No prompt relay by the owner is required once all sessions follow this protocol.

### 2.1 System impact before implementation (owner clarification, 2026-12-11)

Before claiming ordinary feature implementation, inspect the existing behavior and record a proportionate impact assessment in the task issue. The assessment must describe the intended outcome, affected modules/contracts and consumers, unchanged behavior to preserve, security/tenant/data/permission and operational impact, dependencies, regression checks and rollback. A small diff is not evidence of small impact.

| Risk | Typical scope | Required preparation |
| --- | --- | --- |
| Low | Isolated copy, presentation or navigation with no contract or authority changes | Worker may proceed within normal authorization after documenting scope and relevant regressions. |
| Medium | Functional extension, shared UI/flow or integration with existing services | Identify affected callers and dependencies, preserve behavior, add targeted and cross-feature regression coverage; coordinate overlaps before writes. |
| High or unknown | Database/schema or stored-state semantics, authorization/permissions, tenant boundary, SDK/Skill Runtime/public contracts, startup/deployment/release controls, central architecture, destructive or broad cross-system change | Investigate read-only first; record concrete impact and proposed smallest safe change, obtain IRM coordination before implementation and any separately required owner authorization. |

Reassess if the scope, dependencies or actual diff expand. Pause new high-impact writes until coordinated; do not silently broaden a task. The IRM independently reviews the actual integrated diff and system impact, checks unintended changes and unaffected invariants, and can reject or request a smaller alternative regardless of the worker's risk rating or green CI.

### 2.2 Risk-based parallel development and bounded release scope (owner clarification, 2026-12-11)

New independent features remain permitted during an active release. Two active product feature tasks and two completed product features waiting for integration/release are planning signals, not hard limits or blanket stops. Count coherent outcomes, not PRs or subtasks; do not split work to evade impact review. Keep blocked/in-progress reservations visible; documentation, review and incident assistance are not additional product features. Maintain exactly one active integration/release candidate.

Before claiming an additional ordinary feature, check the queue, active scopes, dependencies, current release checkpoint and impact under section 2.1. Low- or medium-impact independent work may proceed on its own branch within existing authorization, including above the planning signals, if the worker records why the scope is isolated, why capacity is adequate, which shared behaviors and contracts remain unaffected, and how the work avoids interfering with active release qualification and other tasks. Prefer finishing existing work and assisting when an actual bottleneck exists; avoid accumulating unnecessary large changes. High or unknown impact, unresolved overlap/shared-contract conflict, or likely release interference requires IRM coordination before implementation. Stop or narrow the scope if new dependencies or critical effects emerge. Explicit owner-directed sequencing and task-specific deferrals still apply.

Development readiness is not release admission. The IRM independently reviews each candidate, decides when to integrate, and chooses a bounded release: normally one substantial functional feature, or two to three small coherent improvements. A ready feature can remain reserved in the backlog for a later release without stopping independent development. Never add unrelated scope to a frozen release, create a second active release candidate, weaken required checks, consume live environments as worker scratch space or bypass owner approvals. Critical incidents and release blockers take priority with documented scope and coordination. These planning signals are cooperative guidance, not atomic locks or automatic scheduling.

## 3. Shared coordination record and message format

Use existing issue comments for updates and durable decisions, PR comments/reviews for code-specific feedback. Link related issues in both directions. Keep messages scoped and sanitized; never post secrets, private logs, real Discord user/channel inventories, or production data.

A claim/checkpoint comment uses the following compact format (include only relevant optional fields):

```text
STATUS: IN PROGRESS
WORKER: <stable workstream ID, e.g. worker-445-inventory>
ISSUE: #<task>
REPOSITORY: <owner/repo>
BRANCH: <dedicated branch>
BASE: <ref + immutable SHA>
HEAD: <last verified SHA, if created>
SCOPE: <modules/contracts/files intended for writes>
DEPENDENCIES: <issue/PR/contract or none>
NEXT: <next action and expected evidence>
```

Record claim before code writes. Keep a visible current status/reservation, worker, branch and next gate at the top of the issue body (preserve the original requirements and historical comments). Update that header at meaningful state changes; mirror existing status labels if available, preserving unrelated labels. Re-read issue and active overlapping claims after posting and before changing any shared coordination state. Use latest issue/PR evidence, not GitHub assignee alone (many workers share a login). Record significant scope changes before editing newly overlapping areas. Do not post repetitive heartbeat comments with no change.

For collaboration, post a targeted message in the relevant issue/PR:

```text
TO: <worker ID | issue # | IRM>
FROM: <worker ID>
TYPE: REQUEST | REPLY | REVIEW | DEPENDENCY | CONFLICT | HANDOVER
SUBJECT: <short purpose>
DETAIL: <decision/question/required outcome>
REFERENCE: <issue/PR/commit, if useful>
NEXT: <requested action or none>
```

The recipient checks and responds in the same thread, linking the original message. A REQUEST is not permission to change scope, live resources, or another repository. If a response is not yet available, record the blocker and work on independent tasks. A completed answer or decision belongs in GitHub even if the owner already saw it in a chat.

## 4. Work claims, assistance and takeovers

- One active write-owner per task/branch; other workers may inspect, review and suggest changes at any time. A stable worker ID may be chosen per task/session; never impersonate a previous worker or infer another chat's state.
- Branches are isolated and issue-scoped (e.g. feat/480-topic, fix/445-topic, docs/478-topic). Record exact starting commit. A collaborator can implement a non-overlapping subtask in a separate branch with a linked issue, or take ownership via the protocol below.
- GitHub issue comments are advisory claims, not atomic distributed locks. If competing claims appear, stop before writes; prefer the first clearly valid recorded claim, resolve ambiguity with the current owner/IRM, and re-read. Do not assume GitHub timestamps prove a worker is inactive. Never force-push or overwrite another worker's branch. Verify expected current head/blob before each write; if the head changes unexpectedly, stop and inspect.
- Assistance: offer review, investigation or a patch on an independent branch; record the boundary and expected integration dependency. The current write-owner keeps responsibility unless explicitly transferred. A shared file is not automatically a conflict if changes are disjoint, but declare shared contracts and coordinate before overlapping edits.
- Handover: the departing worker records PAUSED or HANDOVER_AVAILABLE, exact branch/head, work already done, known defects/tests, open decisions and next action, explicitly releasing its write claim. The accepting worker records HANDOVER_ACCEPTED with its own ID, checks the current head and outstanding claims, and continues. Preserve history and existing commits. The old worker must re-read and must not resume writes after transfer.
- Owner-directed takeover is allowed after recording the owner decision. If the previous worker's state is unknown, do not edit its branch: fork the last verified head into a separate continuation branch and record the conflict/transfer for the IRM. No automatic claim expiration or unsafe assumption that a closed chat stopped all actions.
- Do not use shared main/develop, live database, Staging, Servertest or Production as worker scratch space. Workers may prepare offline diagnostics and fixtures; live activity is coordinated by the IRM and existing owner approval rules. Security incidents follow existing escalation/gates, never an ad hoc deployment.

## 5. Task state and readiness

Use consistent STATUS comments and a current visible issue header in the existing queue. Existing status labels, if available, may mirror the latest explicit state; do not create a competing tracker. Preserve older statuses and evidence; map existing descriptive statuses rather than deleting history.

| State | Meaning / next owner |
| --- | --- |
| BACKLOG | Approved or queued task, not claimed |
| IN PROGRESS | Active writer, branch and scope recorded |
| PAUSED / HANDOVER_AVAILABLE | Checkpoint recorded; write claim released |
| CI_RUNNING | Candidate frozen for current tests |
| NEEDS_REVIEW | Explicit review requested; not yet ready |
| BLOCKED | Exact unresolved dependency/owner decision; record whether write claim released |
| READY_FOR_INTEGRATION | Worker complete; integration prerequisites and evidence recorded; reserved for IRM, worker write claim released |
| INTEGRATED | IRM records target commit/PR, exact checks and included scope |
| STAGING_VERIFIED | Required representative live tests passed; list any explicitly accepted residual gaps |
| READY_FOR_PRODUCTION | Required release gates satisfied, awaiting owner approval |
| RELEASED | Exact deployed image/version and live acceptance recorded, close task when actual acceptance is complete |

A released write claim is not an unclaimed feature. IN_PROGRESS, CI_RUNNING, BLOCKED, NEEDS_REVIEW and all integration/release queue states reserve the work against duplicate implementation, including across project chats. Only BACKLOG or an explicitly recorded handover/reassignment permits a new writer. READY_FOR_INTEGRATION freezes the tested head and transfers the next decision to the IRM; the IRM records acknowledgement, acceptance or a scoped rejection/correction request. A rejected candidate returns to its worker or an explicitly assigned successor; other workers may review or offer help, not silently rewrite it. READY_FOR_PRODUCTION is a separate IRM gate after staging/release checks, never automatic owner approval. Keep the issue open until its agreed acceptance is achieved.

Separate development readiness from unresolved live diagnosis. A code-equivalent CI pass or offline-only result does not automatically make a task ready for integration when a required root-cause/contract gate remains blocked. For #445, report offline verified with live diagnosis pending; the IRM owns the deferred live checkpoint, not a second implementation.

A worker's READY_FOR_INTEGRATION record links the issue and PR, exact head/base, intended target, changed files, dependency order, acceptance criteria, test/CI evidence (including skipped tests, warnings and limitations), security/tenant/migration/persistence impact, release impact, known risks, rollback considerations, and the precise next action. Use draft PRs while incomplete; when stated worker gates are satisfied, explicitly mark ready for review if supported, record READY_FOR_INTEGRATION in the issue header and comment, and release the write claim. Do not change the qualified head unless a new correction is assigned. If GitHub cannot support a correct PR base, document the scoped commit transfer instead of forcing a merge. A new head invalidates old exact-head evidence until revalidated. For docs-only work record link/diff review and applicable checks; do not require a separate release just to deliver documentation.

## 6. Integration and release manager checklist

At each continuation, verify this session's own release responsibility against the current uncontested IRM claim and checkpoint:

1. First check active release phase, actual workflow results, approved candidate/controller/tenant identities and recovery state. Finish or safely checkpoint that coherent operation before adding scope. A live incident or release-blocking regression may justify a scoped fix by the IRM or delegation to a worker; record the issue, claim, dependency and exact impacted candidate. Do not mix unrelated feature changes into incident recovery. Other workers continue independent offline work without modifying the frozen release candidate or shared environments.
2. Scan open tasks and ready PRs; prioritize P0/P1 and owner-directed work, check stale CI, dependency order, duplicate fixes, overlapping modules/contracts and cross-repository ownership. Ask workers for specific follow-up in the issue rather than recreating their implementation.
3. Select a bounded batch and record included/deferred issues, integration base and target. Reserve integration/shared branch writes to the IRM. Independently review the complete candidate diff against its intended baseline and accepted scope, including system-wide effects, security, tenant isolation, public contracts, migrations, configuration/dependencies and unexpected changes. Reassess worker impact ratings; resolve conflicts or ask the worker for a scoped revision. Worker reviews and green CI are evidence, not substitutes for the IRM's own judgment. Respect existing branch topology. Never merge unrelated histories or reset/force-push a branch to make a PR work. If develop lacks released prerequisites, port only reviewed scoped changes to the proper next candidate and verify prerequisites.
4. Run normal exact integrated candidate CI and protected release checks. Worker CI evidence is useful but not a substitute. Keep staging/production/Servertest separate; run representative acceptance including security, tenant isolation, migrations and rollback when affected. Record tested versions, actual outcomes and residual limitations.
5. Apply existing explicit owner approvals, backup/restore, immutable image and protected cutover rules. No automatic promotion from green CI. Record terminal Production outcome and close only accepted tasks. If regression occurs, reopen existing issue and hand back precise failure evidence; do not start a parallel live release.

### 6.1 Optional scoped assistance with live functional acceptance

The IRM normally keeps integration, security checks, functional acceptance, fixes and release as one coherent responsibility. No permanent separate QA/live-acceptance role or second release controller is required. When overloaded, the IRM may explicitly delegate a bounded functional acceptance task in GitHub: identify the delegate, exact candidate commit/image and environment, approved test accounts/actions, test plan, evidence, stop conditions and return gate. Use only existing authorized test access; no delegated permission expansion, unapproved destructive Servertest action, Production testing or independent environment activation.

The delegate may diagnose failures and prepare fixes on a dedicated, recorded branch (within the impact and authorization rules), or request a scoped correction from another worker. Record actual failure evidence, stop affected acceptance and inform the IRM. Do not patch the running container, mutate the frozen candidate, bypass approval or independently deploy a fix. The IRM independently reviews the proposed correction, integrates a reviewed successor when appropriate and coordinates its activation under existing gates. Re-run required exact-candidate checks and repeat affected functional acceptance on the new candidate; reuse only demonstrably applicable evidence where existing rules permit. The delegate can continue the assigned acceptance after explicit renewed authorization and exact-candidate confirmation.

The IRM independently reviews acceptance evidence against the full release scope, security and regression requirements, resolves residual gaps, owns the final acceptance decision and prepares owner approval. Delegating evidence collection or fixing a defect never transfers integration/Production authority or removes any required check. If the delegate lacks access or encounters ambiguity, stop the affected test and return the blocker; do not invent evidence.

## 7. Rollout and limitations

This protocol is a repository-level operating agreement, not a new runtime or automated multi-agent scheduler. Existing branch protection, exact-head CI and release controls are unchanged. GitHub comments do not wake inactive sessions, prove a worker identity or provide hard mutexes; this requires cooperative participation and re-reading. Do not claim automatic enforcement or asynchronous agent-to-agent chat. If actual simultaneous branch edits become a recurring problem, design an independently reviewed atomic claim mechanism later instead of adding it speculatively now.

After integration, new/resumed project chats should read the current AGENTS.md and this document. The existing release-coordinating chat recognizes its role from its own work and GitHub checkpoints; record the claim and any later transfer in GitHub. Ask the owner only when the role or transfer cannot be resolved safely. There is no need to transfer a prompt for every task. Where a chat does not already follow repository instructions, add one standing instruction to the ChatGPT project settings to read the current repository coordination rules on startup/continuation. No project setting is changed by this PR.

Pilot: #445 demonstrates a scoped implementation, independent CI and durable handoff with Production verification still pending. Do not create a new live release solely for this documentation. The canonical roadmap remains the product priority source; the existing issue queue remains the shared task registry.
