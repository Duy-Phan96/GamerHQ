# GamerHQ Gaming Community — functionality, launch and growth roadmap

_Owner direction clarified 2026-12-03; actionable plan, not a claim that all checks passed._

## Community team recruitment — owner extension 2026-12-10 (#459)

Workstream Phase 4 (chat sequencing; canonical Applications & Event Team E01–E03).
Keep role recruitment distinct from Phase 3 per-event participation applications.
GamerHQ intends to recruit Moderators and Event Managers on an ongoing basis once
owner-approved. See [#459](https://github.com/Duy-Phan96/GamerHQ/issues/459) and
[design/acceptance](PHASE_4_COMMUNITY_TEAM.md). Intake and opt-in managed board
source are prepared in draft PR #460; exact-head CI pending. No live recruitment
enabled, no role or official-event authority granted. Role decision/grant
workflow requires follow-up.
Official-event authorization and persistence remain in the Event Manager Skill;
do not duplicate those in Host. Preserve #454 community forums/publisher and #457
RC20 integration; Mainchat owns release coordination. Phase 5 XP is out of scope.

## Product goal and priority

**Ship a ready-to-use reusable Gaming Community template on the Discord Host.** GamerHQ is the owner's first reference installation, not the product boundary. The first usable template includes coherent core structure, entry messages, roles/game selection, reviewed onboarding and the existing basic member journeys. Support independent optional Skill selection and later expansion, not a mandatory all-features bundle. Keep the existing deployment and privacy gates.

Host owns reusable installation, authorization, review/apply/recovery and Skill lifecycle. Template owns starter layout, catalog, role defaults, recommended onboarding channels and default copy; the installed guild owns its IDs, configuration, permissions and content. Preserve existing compatibility and customer overrides. No new test guild, speculative generic framework, extra template or feature expansion is necessary for this milestone.

First-template acceptance: install/review on an approved clean or partial Servertest, verify repeat setup does not duplicate resources or erase owner changes, and use Staging for representative member workflows. The owner performs the one-time Discord Community setup (rules and private updates channels); use reviewed automatic default channels/questions where supported. Existing GamerHQ Production launch remains a separate protected deployment after acceptance.

### Release-first scope freeze (owner clarification, 2026-12-03)

Deliver the first genuinely productive release of the first template and the GamerHQ reference installation in the same milestone, so the owner can promote the community. The template must be ready to use, not feature-complete for all future use cases. Required: functioning installation/resume, safe permissions, roles/game chats, native onboarding, existing basic public/private events and LFG, temporary voice and private support flows, representative restart/no-duplicate evidence and protected Production preflight/backup/rollback/owner approval. Keep the current RC7 acceptance baseline; bundle concrete corrections into the next qualified candidate instead of creating a release for each small issue. Additional templates, Skills, visual polish, game catalog tuning and customer-specific optimization are post-launch parallel tracks. No new architecture work unless necessary to remove a demonstrated launch blocker. Release naming follows the existing versioning policy; this decision does not itself authorize a deployment.

GamerHQ's member promise: **Find Games. Find Mates. Play Together.**

### My Events scope freeze (owner decision, 2026-12-06)

The existing ephemeral **My Events** button and `/lfg manage` are the supported personal overview. The owner explicitly prefers this interface over a permanent channel per organizer to avoid channel proliferation. Freeze per-owner overview-channel creation, synchronization and recovery as optional work; absence of the channel is not a launch blocker. Preserve the earlier incident and two uncertain creation intents without clearing or retrying them manually. RC11 still contains the automatic projection loop: this scope decision is not runtime deactivation. Review removing or disabling that loop by default in the next otherwise necessary reviewed release before broad template use; no dedicated release or uncontrolled resource deletion. Actual event channels, their lifecycle, access restrictions, host transfer and invitation flow remain required. See [#359](https://github.com/Duy-Phan96/GamerHQ/issues/359).

## Roadmap maintenance contract

This is the canonical Host product roadmap; [#46](https://github.com/Duy-Phan96/GamerHQ/issues/46) retains the detailed member/Skill backlog. Read this register and the [incident checkpoint](LAUNCH_INCIDENT_LEARNING.md) before selecting work. On every meaningful feature change, new owner requirement, acceptance result or priority change, update the affected row with desired outcome, priority, evidence/issue, status and next dependency. Preserve superseded decisions explicitly, and keep deferred features visible rather than deleting them. Routine no-change checks need no extra commit. Use existing issues and project-local roadmaps rather than duplicate trackers. Keep implementation, CI, configuration and live acceptance separate; DONE requires the intended acceptance, not merely a merge. Changes to other repositories use the handoff queue.

## Current launch register — 2026-12-06

| ID | Desired outcome | Status / evidence | Next gate |
| --- | --- | --- | --- |
| L01 | Stable deployment and recoverable operations | RC11 LIVE_VERIFIED Staging: [prepare](https://github.com/Duy-Phan96/GamerHQ/actions/runs/47689858331) and [cutover](https://github.com/Duy-Phan96/GamerHQ/actions/runs/47690073169) PASS, PILOT_ACTIVE; final candidate 21 layers, SDK 0.3.2 and Event Manager 0.1.4. Both tenant restores and exact RC10 fallback verified. Production unchanged. | Preserve the accepted RC11 image and rollback evidence; finish functional acceptance before Production preflight. |
| L02 | Native onboarding and coherent member profile | RC8 five-question recommendation published/read back; owner reports fresh member onboarding satisfactory. Suggested legacy General/event rooms remain. Public Events preference replaces Stream Updates in pending bundle; static mapped Chill Lounge, AFK and Create Voice defaults added for direct visibility. | Review role setup, canonical voice layout, republish updated defaults and verify fresh member role grants/voice display. No public-event notification delivery added. |
| L03 | Personal role buttons and game selection | RC7 owner confirms green role buttons, multi-game selection and profile updates work. | Independent two-member and restart evidence remains separate; no redesign. |
| L04 | One role-gated chat per selectable game, staff/admin visibility | RC7 Staging owner confirms 45/45 selectable, 60 retained chats, one visible Games category, grouped AoE/CoD and 15 archived chats; repeat preview zero moves; normal-member view hides archive (#375). | Preserve compact starter defaults and verified existing IDs. Additional cross-member/restart checks in L09. |
| L05 | Private support tickets | RC11 owner-observed PASS: reviewed staff closure, fresh ticket #0003, staff claim, ordinary member denied Take Ticket/Waiting for User. Owner accepts creator closure with retained history; closed ticket absent from active-only overview. Supersedes staff-only closure draft #403; #404 implements closed archive, private history link and reviewed permanent Staff deletion. Corrected exact head `4a5480c` CI: Python 3.12 and three infrastructure jobs PASS; 3.14 pending at observation. Historical obsolete #0001/#0002 recovery checkpoints retained. | Finish exact-head CI and bundled Staging live acceptance: closed history, staff-only deletion, two-member privacy and access revocation; no blind checkpoint clearing. |
| L06 | Public discovery, participant-only rooms, host succession, empty/expired event retirement and button-based owner overview | RC10 owner confirms public create/join/leave, succession, empty cleanup, private invitation acceptance with manual Sync Event, private leave and permanent recurring membership Skip Session/Leave Event Permanently. RC11 owner confirms host succession with new-host notice, private invitation present and channel visible in recipient test, My Events button satisfactory. DM delivery unconfirmed (0/1). 72h boundary/domain retention CI_VERIFIED by exact Skill 0.1.4 tests, not elapsed-time live verification. Per-owner channels FROZEN / NOT_LAUNCH_REQUIRED. | Retain private inbox and post-accept access; confirm no pending-invite access to actual chat if needed. No separate deployment for optional invitation UX. Continue L05 support acceptance. |
| L07 | Personal temporary voice | RC7/RC8 separate rooms and empty cleanup PASS; RC11 owner confirms own-room management, rename, limit, lock/unlock and Staff target removal denial (#360). Owner requests open-by-default rooms under normal category policy, actual Invite notification, confirmed individual exclusion and Unblock. #405 implements these without widening role/category access; CI pending. Preserve earlier static Chill Lounge/AFK/Create Voice adoption and visibility requirements. | Qualify #405 and bundle with #404; verify ordinary member invite/block/unblock, non-owner denial, Close Voice, static defaults and restart. No standalone rollout. |
| L08 | Ready-to-use first reusable server template | RC8 deployed; owner accepts MARKETPLACE, START HERE and COMMUNITY; public-events creation 1/1, no failed/blocked, one remaining LFG entry review. Owner wants native Discord system messages in COMMUNITY/newbies; template-scoped reviewed destination implemented, no automatic channel deletion. RC7 compact layout evidence retained. | Finish remaining core checks and privacy correction; separate approved Servertest installation/resume/repeat. |
| L09 | Complete member journey and restart | #134 OPEN; use [RC6 functional handoff](RC6_CONSOLIDATED_STAGING_HANDOFF.md). | L02–L08 representative acceptance, exact deployed pins, one active instance; record only new failures. |
| L10 | Production launch of reference installation | BLOCKED by remaining L02/L05–L09 acceptance; #329 frozen unless concrete release impact. | Exact approved candidate, independent Production preflight/backup/rollback, owner approval, scoped smoke. Branch topology decision at release gate. |

Status vocabulary: PLANNED, IMPLEMENTED, CI_VERIFIED, CONFIGURED, LIVE_VERIFIED, DONE; BLOCKED records a concrete prerequisite. Owner-observed partial success is not whole-feature LIVE_VERIFIED. Dates and receipts describe last evidence, not guaranteed current runtime state.

## Post-launch community experience (owner direction 2026-12-09)

Production RC14 reference launch accepted by owner; [#419](https://github.com/Duy-Phan96/GamerHQ/issues/419) closed. Broader beta evidence remains open in #134. Current scope: relaxed English channel instructions without the slogan, using existing pins and editor; staged content and functional changes before separate reviewed Production apply. See #46 for detailed owner decisions.

| Priority | Outcome | Status / next gate |
| --- | --- | --- |
| P0 | Reviewed batch text updates using existing Managed Pinned Messages | Production public pin inventory received. Feature branch implements guild-bound export/import, preview, snapshot conflict protection, content-only save; CI and Staging acceptance pending. Only existing editable registry entries supported in first slice; expand canonical board coverage separately. No Production change. |
| P0 | Clear copy, current guides and links | Prepare channel-specific text updates, preserve existing components, affiliate disclosures, custom edits and identity; inspect skipped/restricted boards separately. No new announcement or duplicate cleanup without reviewed scope. |
| P1 | Consistent member UX | Reduce public controls; selective confirmations, game navigation #417; existing My Events button retained. |
| P1 | Event invitation and voice-ready link | #418, private invitation surface and explicit acceptance before chat access; T-16 when voice ready, scheduler/identity/retry checks. |
| P1 | Temporary voice guide, Manage Voice, spoken language | #415, optional language flag, no International choice; absence of language means no flag. Existing authorization and native invites preserved. |
| P2 | Further polish and new Skills | Member feedback, targeted health warnings, progression and other optional features separately. |

## Preserved product and platform backlog

GamerHQ is the first/reference customer and gaming community, not the boundary of the portable platform. Keep these workstreams visible but do not expand the frozen RC6 launch scope. Priority/order here is a planning choice, not authorization to deploy or implement unrelated features.

| ID | Feature / product goal | Track / status / reference |
| --- | --- | --- |
| F01 | Frictionless Guild Install: canonical permission mask, Developer Portal defaults, Add to Discord, scoped repair for older installs | P1 productization; RC6 core install URL and permission check source exist; portal/fresh-install live validation open. See incident guide. |
| F02 | Tenant/function-level degraded operation when grants missing; healthy unrelated tenants continue | Future platform; PLANNED, preserve fail-closed authorization and tenant isolation. Not a current admission change. |
| F03 | Server Booster experience: actual Discord boost state, lounge, thanks, perks and cosmetic milestones | #46; planned/live status unverified. No duplicate boost truth or pay-to-win. |
| F04 | XP, achievements, profile level/badges, meaningful event/voice/first-game/booster signals; private Staff award log | Progression external Skill; #46/#214; actual installed release and acceptance must be verified; no raw-message spam. |
| F05 | Portable member profile, platform/playstyle and community opt-ins | #46; planned expansion, preserve privacy and native profile. |
| F06 | Recurring Events and standalone Event Manager V2, one persistent event area and occurrence identity | #152/#153/#172/#208; 0.1.4 recurring permanent membership skip/leave LIVE_VERIFIED on RC10. Public Join currently means next session only; distinct Join Session / Join Series is a UX and domain-contract follow-up, not a launch blocker or implicit behavior change. Owner proposes temporary per-event invitation lobby with Accept/Decline, no actual chat access before acceptance; optional, bundle with next necessary release after privacy/lifecycle review. | Keep current semantics; separate reviewed series-enrollment operation, capacity, consent and regression tests in a later scope. |
| F07 | Tournaments, signups/check-in, brackets, host reputation, reminders and history | #46; deferred, separate legal/payment review before paid entry or prizes. |
| F08 | Portable scheduler and Recurring Posts, reminders, daily/weekly schedules, persistent retry/DST behavior | Existing external Recurring Posts example; #46; reminders separate semantics, actual live/version status unverified. |
| F09 | Polls, community decisions, giveaways | #46; planned; auditable draws, eligibility and clear rules. |
| F10 | Creator/streamer integrations, Twitch/YouTube alerts, creator roles/VIP | #46; planned. |
| F11 | Game stats integrations (official Riot, Steam, Battle.net APIs) | #46; deferred, API and privacy dependent. |
| F12 | Affiliate/Deals integrations, separate provider Skills (Awin, Amazon, future supported providers) | #46/#157; Awin reviewed integration exists but live acceptance open; separate Amazon bot is a distinct product/repository. |
| F13 | Reviewable moderation/reputation, appeals and staff controls | #46; deferred, no opaque punishment. |
| F14 | Health redesign and private Host Web API for first web alpha | Handoff queue #164/#166; P1 queued, not current P0. |
| F15 | Public Runtime/SDK, independent Skill repos, versioned capabilities, storage, scheduler, Marketplace and safe Skill management | #46; ongoing separate workstream; existing Recurring Posts/Progression reference pattern; optional permissions per Skill. |
| F16 | GamerHQ web portal and Discord login, marketplace, future mobile app | Separate web repository/roadmap; future product, use documented handoffs. |
| F17 | AI integration and assisted Skill authoring through public contracts | Future owner vision; PLANNED, not launch dependency; authorization and review boundaries retained. |
| F18 | SDK/repository licensing and external developer documentation | #136; owner decision pending before broader external SDK adoption. |
| F19 | Community polish, TikTok/Twitch acquisition, Discord join funnel | P1 after L09/L10; no automatic publishing. |
| F20 | Durable audit/undo of managed changes and readable Staff logs | Preserve existing confirmed operations; expand only where needed; #214 for progression awards; do not imply all mutation paths support Undo. |

## Separate workstreams, shared contracts

| Workstream | Goal and current priority | Owns / does not own |
| --- | --- | --- |
| **GamerHQ Community (P0)** | Finish the Production server, fix bugs, improve member UX, prepare launch and ongoing operations | Owns Gaming Community flows and Host integration, not private implementations of external Skills |
| **Skills / Runtime (P1, separate)** | Reliable independently installable/upgradable Skills and SDK contracts | Separate package lifecycle; GamerHQ consumes reviewed pinned versions |
| **Server templates (P0 first template)** | Ready-to-use Gaming Community starter, Preview/Apply/Repair, reviewed onboarding, idempotence and permission safety | Template-specific defaults; tested on Servertest; no Production writes without owner review |
| **TikTok growth/content (P1 once join path passes)** | Create short-form video content with clear invite/onboarding funnel and measurable outcomes | Content scripts, capture/edit/publish plan; owner approval required for publishing |
| **Website (future)** | Public portal / management experience for server owners and gaming communities | Separate web project; no production web feature commitment here |
| **Mobile app (future)** | Companion experience if member demand and contracts justify it | Separate future project; not a dependency for current launch |

Cross-project requests follow the [repository ownership and handoff contract](REPOSITORY_OWNERSHIP_AND_HANDOFFS.md) and existing GitHub handoff queue. Do not merge independent roadmaps into one mega-PR or central context thread.

## Existing server/environment contract

| Environment | Purpose | Allowed approach |
| --- | --- | --- |
| **Production GamerHQ** | Real community, release destination and only server we actively promote | Read-only initial inventory, safe existing resource preservation, release candidates accepted on Staging, backups/rollback and explicit owner-approved deployment |
| **GamerHQ Staging** | Functional **production-like mirror** for testing all server updates and bug fixes | Match the **desired** Production layout, roles, game/channel policies and feature configuration through redacted fixtures and separately owned IDs; verify drift, permissions and behaviors before accepting |
| **Servertest** | Fresh installs, templates, independent Skill/setup lifecycle, partial states, permission denials and idempotence | Intentionally differs from Production; isolate test data; run mutation tests only after explicit review/authorization |

A mirror means **functional/configuration parity**, not identical Discord snowflake IDs, copied live databases, transcripts, member records, production credentials or private roles. Do not destroy Staging's test state merely to resemble Production. A repair/preview must show differences and request consent before writes.

## Delivery roadmap — sequenced

### P0.1 — Baseline functional inventory and release scope

**Tracked execution:** [Issue #329 — Production vs Staging Games/Channels read-only audit](https://github.com/Duy-Phan96/GamerHQ/issues/329). Existing member-journey acceptance is [Issue #134](https://github.com/Duy-Phan96/GamerHQ/issues/134). Do not open duplicate Games readiness work when the existing services already cover it.

**Outcome:** one verified, dated matrix comparing Production vs GamerHQ Staging, with actual resource IDs/permissions, deployed Host/Skill pins, feature status and owner-visible discrepancies. **Current decision:** #329 is frozen UNVERIFIED; do not repeat broad audits unless a concrete launch blocker makes it necessary. Use targeted functional evidence instead.

- Use authenticated **read-only** bot/Host inventory and existing `/server health`, Games administration, setup/permissions and release-snapshot tools; prefer automation and redacted evidence to Computer Use.
- Capture desired vs observed categories, managed messages, game roles, games visible/hidden, canonical game channels, permissions, linked resource IDs, LFG/event/voice destinations, Staff/Support visibility and unresolved setup journals.
- Record each feature as `PASS`, `PARTIAL`, `BUG`, `NOT_CONFIGURED` or `UNVERIFIED` with issue links, owner, severity and reproduction. Never infer a Production state from Staging alone.
- Inventory existing GitHub Issues and the `[HANDOFF QUEUE]` before opening duplicates.

**Gate:** baseline evidence published to a normal development PR/issue, no production writes and no accidentally copied secrets or member data.

### P0.2 — Games and associated channels (first functional priority)

**Outcome:** players can select the intended games, receive only their game roles, and find the appropriate role-gated text channels without duplicate resources or lost messages.

1. Audit visible/hidden catalog games, game-role mapping, existing Games category, stored channel IDs, linked older channels and missing/blocked channels **on both Production and Staging, read-only first**.
2. Owner clarification 2026-11-29 supersedes the earlier optional-chat policy: every selectable game should have a role-gated chat; hidden games remain hidden. Create only the verified missing chats through reviewed capacity-safe batches, not every seed game indiscriminately.
3. Reuse existing `/server manage → Games → Manage Visible Games` / `Set up Games Channels` / Show Game flows. Display clear per-game `Ready / Not set up / History kept / Review` states with Preview → Confirm. Use `docs/GAME_SYSTEM.md` for current contract.
4. Verify that Show creates/reuses managed Games categories with capacity-safe overflow and one channel per confirmed game; Hide preserves history and IDs; existing chats are moved/relinked only through reviewed confirmation.
5. Test permissions with an ordinary member, other-game-role member, owner/staff and bot. Selection does not imply notification opt-in. Repeated Show/Hide and restart do not create duplicate categories, channels, roles or messages.
6. Validate on GamerHQ Staging, then propose **separate, owner-approved Production resource setup/release** with exact preview, backups where state changes, and rollback/repair path.

**Gate:** approved initial game list; no stale/ambiguous mappings; verified role gates, member UX, repeatability and retained history. Do not claim the Production channels exist until independently checked.

### P0.3 — Core member journey, bug fixing and usability

**Outcome:** a new player can join → read welcome/rules → set profile → select games → find/create LFG/event → enter voice → receive support, without needing an admin.

- Run the established [core beta acceptance](CORE_BETA_ACCEPTANCE.md) by release candidate, not by an unfrozen `develop` head.
- Prioritize broken slash commands/buttons, stale Discord interactions, missing permission explanations, duplicate managed messages, confusing setup navigation and saved-state/restart errors.
- Check Event Manager per-guild lifecycle explicitly: **primary Staging installed but disabled vs Servertest available but not installed** as last observed. Do not interpret package availability as installed/enabled or turn on Skills implicitly.
- Use focused issue/PR batches with screenshots only when voluntarily provided; automated APIs/fixtures first. Existing user data/channels survive all fixes.
- Recheck game catalog, LFG public/private joins, event creation/recurrence, voice ownership and ticket privacy after relevant changes.

**Gate:** no P0/P1 blockers in the intended member journey; representative member, moderator and owner acceptance recorded.

### P0.4 — Release, operations and Production launch gate

**Outcome:** a frozen, verifiable release candidate can be promoted to the real GamerHQ server safely.

- Validate both Python CI versions, required `develop` checks, exact immutable Host/Skill versions, configuration/secret capability preflight and migration rehearsal on **copies**, not Production DB.
- Verify Staging parity and candidate feature acceptance, restart/idempotence, scheduler, rate limits, health/logging, least privilege and actionable error reporting.
- Fresh verified backups and independent restore test, rollback plan, production permission/storage checks and release snapshot.
- Explicit owner approval for Production deployment, then scoped smoke/observability; revert or hold on any failed gate.
- Readiness does not imply Production is already running the candidate.

**Gate:** `ACCEPTED FOR DEPLOYMENT` only for an exact SHA/version after evidence and owner consent; use [Server Release Snapshot](SERVER_RELEASE_SNAPSHOT.md) and [Production operations](../PRODUCTION_OPERATIONS.md).

### P1 — Discord server community polish and promotion funnel

**Outcome:** the Production server is welcoming and valuable before outside traffic arrives.

- Validate welcome/rules, role selection, Games discovery, LFG onboarding, announcements, community/support moderation, discoverable channels and sensible empty-state guidance.
- Write a concise positioning message and non-spammy invitation flow. Check onboarding conversion with aggregate measurements where permitted; avoid unnecessary personal tracking.
- Review product copy, permanent invite management, moderation guidelines, support coverage and community-events cadence.
- Promote only when the first-session member journey and moderation are ready.

### P1 — TikTok content and acquisition (separate growth project)

**Outcome:** reproducible original short videos lead interested gamers to a functioning GamerHQ community.

- Content pillars: quick LFG/game-finding demonstrations, member-friendly Games selector walkthrough, real community events (with participants' permission), gaming tips/news with proper rights and brief behind-the-scenes development clips.
- Prepare a **two-week pilot editorial calendar** as a separate content work item, e.g. 3–4 posts/week; quantity is a proposed experiment, not an existing cadence.
- For each video: hook (first seconds) → one clear community benefit → brief screen/demo or original gameplay → call to join GamerHQ Discord. Do not promise prizes or capabilities not launched.
- Define capture/consent, copyright/music policy, captions/subtitles, platform-compliant link placement, editing template, publishing checklist and owner approval. Do not automatically upload content or collect member data.
- Review aggregate performance weekly: views, completed watches, profile/link actions, valid joins and active participation. Optimize actual member activation, not just clicks.
- Coordinate cross-posts or website landing pages later under their own repo/product owners.

**Gate:** first member journey is functional; server moderation and join route reviewed; content assets are original/authorized.

## Known work and non-goals

- **Servertest** was observed with ten pending Gaming Community resources (STAFF and SUPPORT TICKETS categories plus eight private staff channels). This is an incomplete test template, not proof the Production community is broken; apply only in a separately approved template test.
- Two-guild Staging isolation and read-only previews have bounded acceptance. Live callback registry, full member-role audit, mutation-path tests, fresh OS/backup attestations and Production-readiness evidence require additional checks.
- Do **not** add a fourth guild or another test environment; no bulk recreation of Production channels, unreviewed Game-channel creation, public tenant onboarding, unreviewed Skill installs, or immediate website/app launch.
- Long-term Skills, templates, web and app are separate products/tracks, not blockers for completing the current GamerHQ server.
- No Computer Use/owner desktop control by automation unless explicitly requested.

## Working method and acceptance evidence

Work in priority order; close real bugs before new capabilities. For each feature create one narrowly scoped issue/PR on `develop`, show baseline → desired behavior → tests → Staging acceptance → Production impact → exact next owner action. Keep AI/Codex context per project boundary; link cross-repo dependencies through durable handoffs. Do not treat a passing test or merge as permission to deploy.

**Immediate next engineering work:** L01 permission/prepare gate, then RC6 functional acceptance L02–L09. The earlier broad audit-first sequence is superseded by the owner-approved targeted launch path. The roadmap is not approval to perform live writes.


### 2026-12-10 — Private Skill message destinations (#445)

- P1 launch follow-up: Host-side explicit channel selection for Recurring Posts,
  effective Discord permission checks, no Skill upgrade or migration.
- Status: implementation candidate; exact-head CI and Staging acceptance pending.
- Next gate: verify private text channel create/edit and scheduled delivery on
  Staging, confirm normal member cannot see it, then use protected release process.

Owner UX clarification (#459, 2026-12-10): member applications are button-only,
with short editable answers and private ticket. Admin Accept assigns the reviewed
role; Decline includes a private message and closes after 24 hours of verified
delivery. No member commands. Source in progress; no live activation.

Button-only recruitment and role assignment source implemented in #460; exact-head
CI, role configuration/visibility and release acceptance remain pending. Official
Event Skill authorization is independent and not yet implemented.

Official event internal foundation: Skill PR #21 exact base d46f476 source
CI passed (130 tests each Python version and installed-wheel Host CI). Optional
management actor authority SDK/Host source now under paired review in #460;
no released SDK change, no live official event activation. See #463.

Official Events Discord UI source prepared in #460: existing Advanced Settings,
My Events scoped picker, admin organizer review and public-card label. No new
member slash commands or parallel dashboard channel. Paired SDK/Skill release,
RC20 successor port and exact CI/live acceptance remain gated.

### Community forums and recurring event preparation — 2026-12-10

Owner requested two native forums under COMMUNITY: discussions and hobbies, with reusable topic tags, list layout, seven-day archive default, required tags and normal member participation. Existing channels, custom tags and user threads must survive setup and repair. Keep setup explicitly reviewed; no automatic recurring content. Workstream `feat/community-forums` is independent of the current release. Initial Host implementation extends existing template/setup/reconciliation/health paths; full offline CI and Staging/Servertest acceptance remain required before integration. See [community forum acceptance](COMMUNITY_FORUMS.md). Owner correction: no Recurring Posts forum scheduling in this scope. Preserve the existing private Staff destination work (#445) and bump reminders. Instead inspect/reuse existing message composition and preview paths for a scoped, manually confirmed staff/moderator `Post as GamerHQ` action (text or native forum with title/tags), separate from managed pins, no new scheduler/SDK/Skill dependency. Owner clarification: /community post targets current public chat without channel argument; /community poll sends native Discord poll in that chat; /community forum-post selects a linked forum only for a new topic. No custom voting or scheduling. Initial implementation committed; CI and runtime acceptance pending. PR #454 initial CI failed two new actor-fixture tests; fix fixture and re-run changed-head CI before acceptance. No release or Production authorization.
