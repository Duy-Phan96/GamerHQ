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

## Documentation and release communication (owner decision, 2026-12-16)

- **Required reading first:** [docs/ROADMAP.md](docs/ROADMAP.md) (live / in progress / next) before selecting or starting work.
- **Required upkeep:** documentation is part of done. In the same PR, update `docs/ROADMAP.md` when a feature starts, merges, ships or is dropped; update the affected feature docs and `CHANGELOG.md`.
- **Every Production release** also updates the README status table (version, date, in development), moves released rows to *Live* in `docs/ROADMAP.md`, and adds `data/release_announcements/<VERSION>.md` written for members (benefit + where to go, plain wording without superlatives like "big"/"biggest") with a short Technical part. Only the community part is posted; the Technical part stays in the private staff preview (owner wish 2026-12-17). The owner can adjust the wording with **Edit** before **Send**.
- **Every member-facing feature** updates, in the same PR, every member text that mentions it: the single `#guide` message (`services/community_structure_service.guide_text`, owner 2026-12-21: one message the bot edits, no separate guide posts) with its translations in `data/translations/` (also for `#rules`; a test fails until they match), the FAQ (`data/faq/faq.md`) and the feature's own channel text (e.g. `#xp-progression` with its achievements, `#applications`, `#choose-your-roles`). Check these before calling a feature done.
- **Announcements only after acceptance** (owner 2026-12-21): a release announcement describes only what the owner accepted as working, never repeats an earlier announcement, and may follow later for the previous release. Fix releases get none of their own; until acceptance the owner skips the preview.
- **Check what is already posted** (owner 2026-12-21, after a repeated Events/guide section): before writing an announcement, ask the owner for a screenshot of the latest posts in `#announcements` (the repo does not know which previews were sent or edited) and read every announcement and bot post since the last accepted release. Drop every point already announced. If an announced feature really changed since, describe only the change ("X now also …"), never the feature again. Having worked on something is no reason to announce it.
- To publish through the bot, add a file (`data/bot_posts/`); never ask for or use a bot token. The bot only previews posts in the Staff `server-log`; the owner decides with Send or Skip. Never post to a public channel without that owner action. See [announcements, bot posts and guides](docs/development/RELEASE_ANNOUNCEMENTS.md).

- Where each channel text lives (and when the bot refreshes it): table in [SERVER_STRUCTURE.md](docs/SERVER_STRUCTURE.md#feature-and-channel-text). Texts rendered from live configuration (e.g. `#xp-progression`, `#server-boosters`) must still be checked for length and wording.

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
- **Releases by approval** (owner 2026-12-22): Production is deployed by the [Production release](docs/PRODUCTION_RELEASE_BUTTON.md) workflow after the owner clicks **Approve and deploy**. Never approve for the owner (UI or API), never ask for the key or secret, and no longer hand out `/root/rcNN.sh` scripts once the setup is done.
- Never read/expose real `.env` values. Back up before DB/schema work; no local + VPS bot against the live guild, force-push, `reset --hard`, automatic deploy or uncontrolled Discord deletion. ("Automatic deploy" means without the owner's approval.)
- Normal administration starts at `/server manage`; first-time setup is `/server setup`, technical tools belong under owner-only `/server dev`. Preserve the existing confirmed operation services.
- **Admin menus (owner request 2026-12-16):** [docs/ADMIN_MENUS.md](docs/ADMIN_MENUS.md) is the binding list of buttons under `/server manage` and `/server dev`. Before any click-by-click guide to the owner, check the exact labels there and in the code; never name a button that does not exist (there is no "Update/Repair" button). A PR that adds, renames, moves or removes such a button updates that file.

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
- Owner decision, 2026-12-16: `develop` was re-created from accepted `main` (RC33, `2414863`) because the previous `develop` had no common history with `main` and lacked RC33 product code. That history is read-only at `archive/develop-2026-12-16`; port selected work from it in separate PRs, never merge it wholesale. See [release workflow](RELEASE_WORKFLOW.md).

- **Staging before release for Discord structure** (owner 2026-12-21, after RC45/RC46 recoloured 155 roles and member names in Production): every change that edits Discord roles, role colours, role order or permissions (e.g. Apply Template steps, Cleanup Roles) must first run on Staging via **Apply Template**, with a look at one member profile and the member list, before it goes into a release. A PR whose notes still say "Staging check open" never goes into a release. Also check side effects Discord adds on its own (a role colour also colours the member name; the server holds at most 250 roles).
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

## Task-based development coordination (owner direction, 2026-12-15; proposed)

- Work directly on the owner's requested outcome using the existing issue/PR and a dedicated branch. There is no permanent AI release-manager role or mandatory handoff between chats for ordinary development. See [development coordination](docs/development/MULTI_AGENT_WORKFLOW.md).
- Read the relevant task, dependencies, current heads and CI; coordinate overlapping work before writes. Keep one writer per task/branch, preserve existing reservations and record meaningful decisions, test evidence and handovers in GitHub. Do not duplicate work or overwrite another worker's branch.
- The owner retains release and integration approval under the existing rules. Coordinate responsibility per release, not by chat title; no competing live operations. Existing active release checkpoints and assigned responsibilities remain intact until explicitly resolved by the owner at a safe checkpoint.
- Use the normal protected PR and release workflow, exact-head CI and environment-specific acceptance. Preserve all security, backup, rollback, privacy, permissions, tool safety and release gates, including documented blocked operations. This organizational change does not authorize any previously blocked operation, grant additional permissions, or change any frozen candidate.

## Cross-project handoffs
- Handoffs between GamerHQ projects live in one queue: the issues of the private repository [`Duy-Phan96/gamerhq-zentrale`](https://github.com/Duy-Phan96/gamerhq-zentrale) (owner decision 2026-12-28). It replaces the former `[HANDOFF QUEUE]` issues in this repository; do not create new ones here.
- At the start of every new work session, and whenever the owner says `weiter` or asks for the next task, read `PRIORITAETEN.md` and `REGELN.md` there, then its open issues with the label `an:entwicklung`, before inventing or selecting new work.
- Need something from another project: search open and recently closed issues there first, then open one with that project's label `an:<project>`. State the source, what, why, how to tell it is done and by when.
- Work that stays inside this project (bot, Skills, interfaces, releases) remains an ordinary issue or PR in this repository or the Skill's own repository.
- **This repository is public, the queue is private.** Never copy its content here; a bare link is enough.
- Do not interrupt an active coherent workstream merely because a new item appears. Respect priority, dependencies and safe checkpoints; P0 incidents and release blockers may supersede normal work.
- When work starts, comment with the branch or PR and set the label `in-arbeit`; use `blockiert` with the exact dependency when applicable. When accepted, add the final commit or release evidence and close the issue.
- If the queue is not accessible, return the complete handoff text and state clearly that it was **not queued**. Never imply that another project was notified when no issue exists.
- A handoff never bypasses repository ownership, review, CI, release or production rules, and it is not the owner's approval. It authorizes scheduling, not automatic implementation or deployment.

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
| Current status, what is live / next | [Roadmap and live status](docs/ROADMAP.md) |
| What GamerHQ is and can do; data and interfaces for website/app | [Platform overview](docs/PLATFORM_OVERVIEW.md) |
| Announcements, bot posts, #guide | [Announcements, posts and guides](docs/development/RELEASE_ANNOUNCEMENTS.md) |
| SDLC / Definition of Done | [Software Development Lifecycle](docs/development/SDLC.md) |
| Launch continuation / repeated failures | [Incident learning and current checkpoint](docs/development/LAUNCH_INCIDENT_LEARNING.md) |
| Repository ownership / handoffs | [Repository Ownership and Handoffs](docs/development/REPOSITORY_OWNERSHIP_AND_HANDOFFS.md) |
| GamerHQ server release snapshot | [Server Release Snapshot](docs/development/SERVER_RELEASE_SNAPSHOT.md) |
| AI-assisted development | [AI Development SOP](docs/sop/SOP-008-ai-assisted-development.md) |
| Workflow, validation, prompt examples | [Development workflow](docs/DEVELOPMENT_WORKFLOW.md) |
| Module ownership and startup | [Architecture](docs/ARCHITECTURE.md) |
| Buttons in `/server manage` and `/server dev` | [Admin menus](docs/ADMIN_MENUS.md) |
| Channels, roles, IDs and repair | [Server structure](docs/SERVER_STRUCTURE.md) |
| Visibility and overwrites | [Permissions](docs/PERMISSIONS.md) |
| Managed pins and editor | [Managed messages](docs/MANAGED_MESSAGES.md) |
| Game library / optional areas | [Game system](docs/GAME_SYSTEM.md) |
| Product launch priorities, environments and TikTok growth | [GamerHQ product roadmap](docs/development/GAMERHQ_PRODUCT_ROADMAP.md) |
| Lobbies, invites and event lifecycle | [LFG/events](docs/LFG_EVENTS.md) |
| External bots/services | [Integrations](docs/INTEGRATIONS.md) |
| Commands / operations | [Commands](docs/COMMANDS.md), [deployment](DEPLOY.md), [release checklist](RELEASE_CHECKLIST.md) |

Documentation describes the working tree, including uncommitted changes; it is not evidence of deployment. Verify current code when details disagree.
