# GamerHQ repository instructions

## Scope and working state
- GamerHQ and GamerConnect are separate projects. Do not modify GamerConnect unless explicitly requested.
- Inspect git status/diff and the affected implementation/tests first. Preserve pre-existing work.
- Keep changes task-scoped. Reuse existing services, DB helpers, config and UI patterns; do not add a parallel subsystem.
- Avoid opportunistic refactors. Explain a larger refactor if required for the task.

## Product ownership and environment roles (owner decision: 2026-11-21)

**Owner clarification, 2026-12-03: deliver a reusable Discord Host with a ready-to-use first server template.** GamerHQ is the owner's first customer/reference server, not the platform or the only supported server design. The first Gaming Community template should produce a coherent usable server with minimal manual setup. Validate it through GamerHQ Staging and the existing Servertest before protected Production rollout. Finish basic member journeys and installation; optional feature expansion follows independently. Do not start a wider platform rearchitecture or require unrelated roadmap features for initial template acceptance.

**Release-first clarification, 2026-12-03:** finish the first usable Gaming Community template and deploy the first real productive version to the owner's GamerHQ server so the owner can start community promotion. Treat this as the same immediate milestone, not two sequential product initiatives. Freeze feature scope to existing promised core workflows and concrete launch blockers. Do not delay launch for new templates, general platform refactoring, new Skills, cosmetic polish or customer-specific enhancements; those can proceed independently after the protected first release. Batch necessary fixes and reuse valid acceptance evidence. A failed safety/privacy/data-integrity gate remains blocking; do not lower existing release controls. Use the actual versioning policy at the release gate rather than assuming a stable 1.0 tag.

**Ownership boundary:** reusable setup, permission checks, review/apply/recovery, identity and Skill lifecycle belong to the Host; category/channel defaults, initial roles, game catalog, recommended onboarding channels and welcome copy belong to the selected template; each installed server owns its instance configuration and Discord IDs. Do not hard-code the first customer's name, IDs or preferences into generic Host contracts. Keep existing template keys and compatibility; no speculative template engine or additional template is required now. Discord Community enablement and its required rules/staff update channel selection remain an owner-guided prerequisite. Automate supported onboarding/default channel publication after review; never widen permissions just to satisfy Discord validation.

Treat these as **distinct workstreams with separate backlogs, release gates and ownership** even when they share Runtime/SDK contracts:
- **GamerHQ Community / Production server (P0 now):** owner-operated gaming server; game catalog, role selector, per-game channels, LFG/events, voice, onboarding, support, moderation, bug fixing, member UX, launch readiness. This repository owns the Host adapters and the GamerHQ customer-specific integration.
- **Portable Skills (later/parallel):** independently versioned, installable packages and the generic Host SDK/runtime; Skill domain implementations remain in their owning repositories. GamerHQ consumes reviewed immutable versions; it does not silently duplicate or modify Skill-private code.
- **Server templates / installer (P0 first usable template):** onboarding, fresh installation, Gaming Community starter structures, idempotent preview/confirm/repair and resource ownership; use Servertest for destructive/fresh-install acceptance only with explicit owner approval. Future templates and optional modules do not block the first usable template.
- **Website and future app:** separate future product surfaces with their own repository, release and acceptance lifecycle; no website/mobile implementation is implied by a Discord change.
- **TikTok/community growth:** separate content/acquisition track to attract gamers to the Production server; content planning, original short-form videos, Discord join/onboarding funnel and measurement. Never publish or post automatically without owner approval.

**Exactly three existing Discord environments are sufficient for present work:**
1. **GamerHQ Production** — actual community destination. Stable real member data, messages and channels. Apply *only* accepted releases through existing Production release/backup/owner-approval gates. Do not use as a disposable test guild.
2. **GamerHQ Staging** — *production-like functional acceptance*, a controlled mirror of Production's **intended server structure, channel/role policy, game configuration and enabled feature behavior** for testing and upgrading fixes before Production. First compare actual inventories, versions and mappings; drift is a finding, not permission to overwrite. Keep distinct Discord IDs, databases, tokens, private content and test membership; reproduce production configuration using approved/sanitized fixtures or idempotent templates, **never copy production secrets or private user data**.
3. **Servertest** — independent clean/partial-install and template/first-time setup acceptance: preview, idempotence, role/channel permissions, missing-resource repair, uninstall/rejoin and permission failure paths. It is **not** required to mirror Production; its intentionally incomplete template is not a bug in the live community. No extra test guild is needed.

**Required delivery path:** inspect Production read-only and compare against Staging; implement/validate in `develop` and tests; verify functional changes on Staging with relevant evidence; separately test fresh-install/template effects on Servertest when applicable; freeze a candidate and pass backups, rollback, privacy and owner-acceptance gates; only then request a protected release to `main` / GamerHQ Production. Never synchronize Production databases, Discord IDs or member-private resources into Staging.

**Next concrete product priority:** use the canonical roadmap's dated launch register and current gate; Games → role selector → game visibility → game-specific channels remain required before Production. Reuse `docs/GAME_SYSTEM.md`, the existing Games management/Show Game preview, and persisted game/channel ownership. Plan any missing channels by verified role/game inventory; only create/move with explicit scoped confirmation, preserve IDs/history, and run member-permission and duplicate-prevention checks. Follow with the existing LFG/events, voice, onboarding, permissions and bug backlog. Use [GamerHQ product roadmap](docs/development/GAMERHQ_PRODUCT_ROADMAP.md) as the canonical ordered backlog for this initiative.

## Invariants

- GamerHQ acceptance uses repository tools, Discord/Host APIs and protected VPS workflows. Do not use Computer Use or control the owner's desktop unless the owner explicitly requests it.
- Persisted SQLite/config is authoritative for managed resources where implemented. Prefer stored Discord IDs; names are fallback discovery, not proof of ownership.
- Setup/sync/repair must be retryable and idempotent: no duplicate channels, roles, messages, overrides or records. Treat ambiguity as manual review.
- Preserve private/Staff visibility and least privilege. Never make private state public through repair, migration or fallback.
- When a feature needs a Discord permission, update the permission matrix and reuse the read-only capability checks. Keep optional privileges out of the Core install mask and test missing grants and overrides before adding writes.
- At a multi-guild entry point, derive and authorize the guild before binding its tenant scope. Keep database, Discord resource, callback, cache and job identities within that binding. Test two guilds before expanding a live admission policy.
- Preserve unrelated channels, messages, pins, custom overrides and user content. Destructive operations retain existing confirmation/dependency checks.
- Keep secrets, runtime DBs, logs, backups, transcripts and private user data out of source/output. Use existing environment/config for deployment-specific IDs and settings for managed runtime IDs.
- Keep health/inspection read-only. A real bot start changes Discord state; it is not a test.
- Production is `/opt/gamerhq/app` on `main`; `/opt/gamerhq/data` is authoritative runtime state. Follow [production rules](PRODUCTION_RULES.md) and [operations](docs/PRODUCTION_OPERATIONS.md) for Remote SSH work.
- Never read/expose real `.env` values. Back up before DB/schema work; no local + VPS bot against the live guild, force-push, `reset --hard`, automatic deploy or uncontrolled Discord deletion.
- Normal administration starts at `/server manage`; first-time setup is `/server setup`, technical tools belong under owner-only `/server dev`. Preserve the existing confirmed operation services.

## Progressive enhancement

Preserve working behavior and established UX by default. Extend existing systems
incrementally rather than replacing them wholesale. Before a feature change:
inspect the existing functionality and user experience; identify the smallest
compatible extension; preserve interaction patterns and terminology; avoid broad
redesigns unless explicitly requested; document unavoidable breaking UX changes;
explain alternatives and obtain product-owner direction before major changes
requiring product decisions; add regression tests for previously supported flows.
Apply this policy to Host, Skills, Web and future platform components. See
[development guidance](docs/development/PROGRESSIVE_ENHANCEMENT.md).

## Development lifecycle

- `main` is the intended stable/default branch; `develop` remains feature integration. Explicitly target feature/fix PRs at `develop`; preserve existing PR bases. Never change repository default/protection/environment settings without owner approval. See [default-branch migration](docs/development/MAIN_DEFAULT_MIGRATION.md).

- Start with the acceptance outcome and the evidence that will prove it. Check repository and read-only live evidence before asking for information.
- On every continuation of release/incident work, read the [launch incident learning and current checkpoint](docs/development/LAUNCH_INCIDENT_LEARNING.md). Compare known failure signatures before retrying; after two failures at one gate, stop blind retries and fix the root cause or record the blocker. Verify latest actual evidence, reuse waiting workflows, consolidate owner actions, and update the durable issue/checkpoint with new reusable findings. Never rerun a passed audit without a changed prerequisite.
- Maintain the [canonical product roadmap](docs/development/GAMERHQ_PRODUCT_ROADMAP.md) on every meaningful owner decision, feature change, milestone or acceptance result. Read the launch register before selecting work; update status, evidence and next gate, retain deferred/superseded requirements and link detailed existing issues (especially #46/#134). Do not remove features just because they are not in the active release. Avoid duplicate roadmaps or routine no-change commits. Preserve separate repository ownership and update the incident guide when new reusable lessons emerge.
- Batch related changes around a complete, reviewable outcome. Run focused regressions first, then the required matrix on the candidate. Consolidate genuine owner decisions and approvals into one handoff.
- Follow [docs/development/SDLC.md](docs/development/SDLC.md) for normal/architectural work.
- Follow [Repository Ownership and Handoffs](docs/development/REPOSITORY_OWNERSHIP_AND_HANDOFFS.md). Cross-repository work is allowed only when the owner explicitly authorizes it; use a dedicated branch/PR in every target repository, preserve that repository's architecture/release rules, and document the source request, target change and resulting commit/PR.
- AI-assisted work follows [SOP-008](docs/sop/SOP-008-ai-assisted-development.md): inspect → restate → architecture check → plan → smallest coherent change → test → diff self-review → human summary → PR.
- Use the central Definition of Done proportionally; do not add bureaucracy to trivial changes.
- When another repository is required, prefer a handoff by default. If the owner explicitly authorizes end-to-end cross-repository work, make the target change in that repository on its own branch/PR and leave a traceable handoff/completion record in both projects. Each target repository still owns its implementation and release.
- Use ADRs only for durable architectural decisions; see [ADR guidance](docs/architecture/decisions/README.md).

## Shared AI development team (owner decision, 2026-12-11)

- Read and follow [Multi-agent workflow](docs/development/MULTI_AGENT_WORKFLOW.md) on startup and every continuation (including "weiter"). GitHub Issues/PRs are the shared communication and task record for all development sessions, not only cross-repository handoffs.
- Workers have flexible responsibilities: develop, diagnose, review, test, document, assist or explicitly take over tasks. Record task-scoped write claims, exact branch/base/head, scope, dependencies and next action; re-read overlapping claims before writes. Do not edit another worker's branch without recorded transfer. Claims are advisory, not atomic locks.
- Infer the current workstream's role from its established responsibilities and matching fresh GitHub issue/PR/release checkpoints, not its chat title. A chat already coordinating releases recognizes itself as Release & Stability Manager (IRM) and records continuity without repeated appointment; ordinary development chats remain workers. Owner direction overrides role inference. The IRM discovers ready work, reviews dependencies, owns shared-branch integration and coordinates live Staging/Servertest/Production under existing approvals. It may diagnose and fix live/release bugs directly on dedicated fix branches or delegate them with a recorded claim. Workers independently prepare features, fixes, tests and PRs on their own branches without interfering with a frozen release or live environment. Record the active IRM claim and any transfer in GitHub; verify there is no competing controller before shared/live writes. If continuity or authority is ambiguous, ask the owner and restrict work to offline/read-only preparation until resolved. Role recognition is not release approval. No simultaneous live release controllers. Do not copy prompts between chats as a required handoff step.
- Make the current task state, worker, branch, reservation and next gate visible at the top of its issue; preserve requirements and append durable evidence at meaningful state changes. Continue claimed work through implementation, documentation, tests, corrections and self-review until READY_FOR_INTEGRATION unless genuinely blocked. Mark ready explicitly and release the write claim to the IRM queue, not back to the backlog. Do not duplicate reserved tasks; the IRM records review/acceptance or a scoped correction request, integration and release gates.
- Before ordinary feature implementation, assess system impact, dependencies, overlap and team capacity under MULTI_AGENT_WORKFLOW.md; high/unknown impact or likely release interference requires IRM coordination and existing owner approvals. Two active/two waiting product features are planning signals, not hard stops: independent low/medium-impact work may proceed on isolated branches with documented scope and capacity, without affecting other features or frozen releases. Reassess on scope changes; prioritize release blockers and existing work, avoid excessive accumulation, retain explicit owner deferrals and exactly one active release candidate. The IRM independently reviews the complete candidate and all safety/release gates. Optional scoped live functional acceptance delegation can include diagnosis and isolated fixes, never independent activation, in-place patches or a second release controller; requalify changed candidates and preserve IRM final accountability.
- Use targeted issue/PR messages for assistance, reviews, dependencies, conflicts and handovers. Do not assume inactive chats receive or act on messages. If blocked, record the exact gate and pursue independent authorized work; preserve other workers' changes and the frozen release.
- The normal PR target remains develop where compatible. If branch histories or prerequisites differ, record the reviewed scoped transfer for the IRM; never force integration or weaken CI. Cross-repository authorization and existing protected release requirements remain unchanged.

## Cross-project handoff queue
- GitHub Issues in `Duy-Phan96/GamerHQ` are the durable queue for shared worker tasks and requests originating in gamerhq-web, external Skills or other repositories.
- Queue issues use the title prefix `[HANDOFF QUEUE]`, include a priority such as `[P0]`–`[P3]`, and record the source repository, problem, requested public outcome, acceptance criteria, compatibility/security constraints and release impact.
- At the start of every new work session, and whenever the owner says `weiter` or asks for the next task, inspect open `[HANDOFF QUEUE]` issues before inventing or selecting new work.
- Do not interrupt an active coherent workstream merely because a new queue item appears. Respect priority, dependencies and safe checkpoints. P0 incidents/release blockers may supersede normal work; otherwise leave the item queued.
- Search existing open and recently closed queue issues before creating another one. Update the existing item when it represents the same outcome.
- When work starts, add a queue comment with `STATUS: IN PROGRESS` plus the branch/PR. Use `STATUS: BLOCKED` with the exact dependency when applicable. When accepted, add the final commit/release evidence and close the issue.
- A prompt in another ChatGPT conversation is not the durable source of truth by itself. The corresponding GitHub queue issue is authoritative for cross-project scheduling and must be checked without requiring the owner to paste the prompt again.
- If GitHub write access is unavailable, return the complete handoff prompt and state clearly that it was **not queued**. Never imply that another project was notified when no queue record exists.
- A queue item never bypasses repository ownership, review, CI, release or production rules. It authorizes scheduling, not automatic implementation or deployment.

## Validation and handoff
- Run relevant offline tests for behavior changes; add regression coverage for bugs, authorization, retries and persistence where affected.
- Use pytest or tools.test, never raw unittest discovery that bypasses isolation. See the workflow and tests/AGENTS.md.
- Do not hide existing failures. Report what ran, results, limitations and any tests not run.
- Run git diff --check and git status --short before completion. Check affected documentation links.
- Owner standing authorization (2026-12-06): routine task-scoped development commits, pushes to dedicated feature/fix/docs branches, and draft PR creation are approved without repeated per-change confirmation. Preserve the current review, exact-head CI and protected branch rules. This does not authorize merges into protected branches, release/cutover, live destructive actions, permission expansion or Production changes. Do not deploy or connect a live bot as routine validation.
- Report changed files, implementation summary, tests/results, architecture/security/migration impact, material assumptions/risks, follow-ups and owner actions.
- End with OWNER ACTION REQUIRED and exact applicable commands.

## Read selectively
Start with the relevant row; do not load every document or historical report.
| Task | Reference |
| --- | --- |
| SDLC / Definition of Done | [Software Development Lifecycle](docs/development/SDLC.md) |
| Launch continuation / repeated failures | [Incident learning and current checkpoint](docs/development/LAUNCH_INCIDENT_LEARNING.md) |
| Repository ownership / handoffs | [Repository Ownership and Handoffs](docs/development/REPOSITORY_OWNERSHIP_AND_HANDOFFS.md) |
| GamerHQ server release snapshot | [Server Release Snapshot](docs/development/SERVER_RELEASE_SNAPSHOT.md) |
| AI-assisted development | [AI Development SOP](docs/sop/SOP-008-ai-assisted-development.md) |
| Workflow, validation, prompt examples | [Development workflow](docs/DEVELOPMENT_WORKFLOW.md) |
| Module ownership and startup | [Architecture](docs/ARCHITECTURE.md) |
| Channels, roles, IDs and repair | [Server structure](docs/SERVER_STRUCTURE.md) |
| Visibility and overwrites | [Permissions](docs/PERMISSIONS.md) |
| Managed pins and editor | [Managed messages](docs/MANAGED_MESSAGES.md) |
| Game library / optional areas | [Game system](docs/GAME_SYSTEM.md) |
| Product launch priorities, environments and TikTok growth | [GamerHQ product roadmap](docs/development/GAMERHQ_PRODUCT_ROADMAP.md) |
| Lobbies, invites and event lifecycle | [LFG/events](docs/LFG_EVENTS.md) |
| External bots/services | [Integrations](docs/INTEGRATIONS.md) |
| Commands / operations | [Commands](docs/COMMANDS.md), [deployment](DEPLOY.md), [release checklist](RELEASE_CHECKLIST.md) |

Documentation describes the working tree, including uncommitted changes; it is not evidence of deployment. Verify current code when details disagree.
