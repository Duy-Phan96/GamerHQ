# GamerHQ Gaming Community — functionality, launch and growth roadmap

_Owner direction clarified 2026-12-03; actionable plan, not a claim that all checks passed._

## Events V2 + Streamer Hub — high priority (owner 2026-12-17)

Owner direction: the event team (admins, Event Managers) creates events; members
and streamers suggest them, ideally as weekly events, without any level gate.
**Streamer slots are one of GamerHQ's main selling points**: every streamer gets a
fixed recurring slot to play with the community; the owner starts contacting
smaller streamers in the week of 2026-12-21, so the flow must be tested on Staging
by 2026-12-20. Host-only on top of #638 (E1); Event Manager Skill unchanged.
Details: [event requests](../EVENT_REQUESTS.md), [Streamer Hub](../STREAMER_HUB.md).
Superseded: level-based event slots (L10 = 1 …) and member self-service creation
as default (switchable with `/lfg creation-policy`).

## RC35 — XP activation and Community Ranks (in development), 2026-12-16

Base `develop` = RC33. Draft #594: R0 inventory, R1 ranks (owner decision: Bronze 1, Silver 5, Gold 10, Platinum 20, Diamond 35, Master 50, Grandmaster 75, Legend 100; not hoisted) and the public Progression board. No Skill change; XP activation is an owner action in `/server manage`. Next: owner read-only live check, exact CI, Staging acceptance, then release via `release/…-rc35`.

## RC33 — Stability & Member Experience, 2026-12-13

Same active #503 delivery. Exact combined Host #559 `357ebe59e3704c930bb000ee5516247040d09b28`: 49136952262 5/5 PASS; paired Event Manager #39 CI 49137006775, 49137006789 and 49137006800 all PASS. Skill merge/tag `80e2e2381461d6dfed202cd514dcc432a835af23`, main CI 49140075065 and tag publication CI 49140580823 PASS. Published preview 0.1.12 release 480641941; release asset metadata and installed-wheel Docker proof agree on wheel SHA256 `3171a854321c49133bd04565e795dffd38a26673d664ae720cd99b259c93b685`. Download and verify actual private bytes, including SHA256SUMS, before sealing. [Release checkpoint #503](https://github.com/Duy-Phan96/GamerHQ/issues/503#issuecomment-7677117852). Metadata-only RC33 successor; preserve all 30 reviewed combined paths except additive roadmap metadata. Scope: Event Voice join, health and last-leave lifecycle plus #520/#522/#523/#524/#526. RC32 Staging/Servertest remains active and rollback baseline; RC24 last verified Production. Next exact Host CI, public/private sealed image, reviewed controller compatibility, paired restore, targeted live acceptance and protected promotion. No automatic activation, permission expansion or separate organizer correction. #551 and #528 remain separate.

## RC32 — event-scoped temporary voice correction, 2026-12-13

Technical successor in the same #503 delivery, not a new feature batch. RC31 Staging/Servertest and RC24 Production last verified. Host #552 exact `23a2d48e5a9b17dde13bda0855caabcf5e03cf09` full CI 49107537986 PASS; Skill #38 merged `38f5dc00953dcdbb4a0c302118d4bba8e987cfb1`, tree equal to reviewed head, main CI 49110139376 PASS; tag `v0.1.11` verified, release CI [49110513707](https://github.com/Duy-Phan96/gamerhq-skill-event-manager/actions/runs/49110513707) active at preparation. [Central checkpoint](https://github.com/Duy-Phan96/GamerHQ/issues/503#issuecomment-7672340799). Scope: one event-owned on-demand temporary room independent of schedule, shared by authorized participants; preserve prior opt-outs, existing reminders, historical attendance/XP and unrelated Skill pins. Next exact release bytes verification, metadata-only Host successor qualification, isolated dual-tenant restore and coordinated recovery guard, targeted Staging/Servertest acceptance, then Production under existing conditional authorization. Do not merge the frozen RC31 base, force-delete occupied/unknown rooms, downgrade the wheel alone, or infer live success from CI. #551 and #528 remain separate.

## RC28 — bounded Host-only moderator restart correction, 2026-12-12

RC27 remains active in Staging/Servertest, Production unchanged. #533 Python 3.14 passed 2445 tests (37 skipped), three staging static jobs passed; Python 3.12 stopped at branch/version metadata preflight, not a feature-test failure. See [CI 48990525894](https://github.com/Duy-Phan96/GamerHQ/actions/runs/48990525894). RC28 is allocated to this release-blocking Host correction; #520's earlier provisional number is superseded, its frozen offline-qualified patch remains queued unchanged for a later candidate. Reuse identical runtime/test bytes; exact release-channel full/shallow CI and protected qualification pending. No new Skill release or live approval.

## RC27 functional acceptance — moderator restart regression, 2026-12-12

Protected activation 48984430372 returned PILOT_ACTIVE for RC27 Staging/Servertest; Production unchanged. Owner Test 2 screenshot shows the persisted Moderator Lobby Admin button timing out before the private overview opens. See [#503 evidence](https://github.com/Duy-Phan96/GamerHQ/issues/503#issuecomment-7653960248). Exact native startup source lacks the persistent ModeratorEntry registration (legacy cog only); [source review](https://github.com/Duy-Phan96/GamerHQ/issues/503#issuecomment-7654049327). This is a confirmed source defect, not independently established live causality. Bounded Host-only fix restores shared entry registration, with cold-dispatch regression; preserve board IDs, authorization, Event Manager 0.1.10, SDK 0.3.3 and Progression 0.3.0. No new feature or Skill release. Next exact CI, protected successor qualification/activation and failed functional test retest, then remaining scoped acceptance and separate Production approval. #520 stays deferred.

## RC27 — Event Experience transport correction, 2026-12-12

RC26 active in Staging/Servertest (cutover 48967681421); Production RC24 unchanged. Owner observed private profile PASS. Moderator setup/access worked after narrow mod-commands ACL correction, but both recurring and one-time lobby closure previews failed. #503 source-confirmed immutable Mapping contract mismatch; Event Manager #37 exact e68d528ca48d4b92ef5859cc9b017e1f3e160603 passed 7/7 CI and was merged with explicit owner approval as e82636645706390d79f3251ab9aee509093fdbed. Tag v0.1.10 verified; publication run 48971829175 terminal 4/4 PASS, published wheel SHA256 2245eaa07a96d929248a256aef43022c01041177d7922e2fc3dbf95ef4108293 matches the actual installed-wheel Docker proof. Reverify downloaded bytes locally before sealing. RC27 metadata-only Host candidate from exact RC26; no new feature scope, preserve all accepted data and permissions. Next verify actual released wheel and checksum, exact Host CI, public export/private overlay, paired restore and protected successor controller before separately approved activation; retest moderator closure and affected invites/voice/reminders, plus remaining Update 2 acceptance. Production Moderator naming/legacy retirement stays separately reviewed in #459. #520 provisionally reserved RC28, #511 and other worker branches independent. No live change or XP epoch/backfill.

## Update 2 — Event Experience candidate, 2026-12-12

RC25 is active in Staging/Servertest; Production remains RC24. Owner defers detailed XP functional acceptance until the second update and directs IRM to complete the #503 port. Host #516 combines the event patch and private profile fix #515; Event Manager #27 exact offline pair CI passes all seven applicable jobs, Host full CI still pending at this checkpoint. RC26 metadata candidate is not an approved release. Preserve Phase 5 and all existing data. The new duration-qualified Event XP policy (25/50 participant, 40 host after 60 minutes), Say Thanks (5 XP, 100 XP/day) and R2–R4 development remain coordinated in #458/#511 independently of the Event Experience Patch. No old policy activation, no automatic publication or live change. Final exact CI, package provenance, sealed image, successor controller and reviewed rollback are required before protected Staging approval.

## Development coordination — owner decision 2026-12-11

Use flexible AI workers on separate issue-scoped branches and GitHub Issues/PRs as their shared communication channel; the Release & Stability Manager (recognized from established release responsibility and fresh GitHub evidence, or assigned by the owner; independent of chat title) primarily integrates, coordinates live acceptance, manages protected releases and may diagnose/fix operational bugs or delegate them. Independent feature workers do not interfere with live operations or frozen releases. See [shared AI development team](MULTI_AGENT_WORKFLOW.md) and [#478](https://github.com/Duy-Phan96/GamerHQ/issues/478). Roll out after review; no new runtime, branch-protection changes, release or change to the existing product priorities is implied. The current release remains independent.

## Post-launch development roadmap V2 — owner approval 2026-12-09

RC17 Production is active and member acceptance was reported successful. See [release PR #437](https://github.com/Duy-Phan96/GamerHQ/pull/437): protected deployment, healthy container, 15/15 content updates, 17 editable boards, all four Skills enabled. Individual detailed Skill health remains a separate operational check. This post-launch decision supersedes the earlier development freeze and immediate pre-launch work order below; historical evidence remains intact. Community growth is handled in a separate conversation; this register covers engineering and server optimization.

| ID | Priority / outcome | Status | Next gate |
| --- | --- | --- | --- |
| M01 | Compact profile/role entry boards | Planned | Reuse private selector; one entry button per section, no role write on open |
| M02 | Browse Games and Quick Select | In development | Shared selector initial-group contract, persistent controls, safe managed-pin migration |
| M03 | Phase 1 release | Planned | Verify two members, restart, exact existing IDs, current text and roles; Staging then reviewed Production |
| E01 | Applications in START HERE | RC21 Staging verified | Preserve managed board; qualify shared board/Moderator permission fix |
| E02 | Event Manager role and decision workflow | Partial Staging acceptance | Moderator Accept and Event Manager Decline verified; 24-hour closure, positive Event Manager grant and explicit edit/self-approval tests pending; post-decline cooldown proposal not implemented |
| E03 | Official community events and team dashboard | Partial Staging acceptance | Owner creation, ordinary participation and negative organizer selection observed; verify eligible organizer transfer, role revocation and isolation |
| P01 | Progression baseline and award integrity | RC35 R0 source inventory done (#594) | Owner read-only live check, then owner enables Progression 0.3.0 (Staging first); see RC35_PROGRESSION_R0_INVENTORY.md |
| P02 | Member progression UI | RC35 in development (#594) | Owner decision 2026-12-16: ranks Bronze 1 … Legend 100 (#511). One rank role, rank in My Progression, public board (opt-in leaderboard); exact CI, Staging acceptance |
| P03 | Progression administration | Planned | Achievement/reward editors, announcement policy, correction audit, staged upgrade |
| O01 | Ongoing server improvements | Planned | Native onboarding, external integrations, managed pins, monitoring, reusable template; web later |

### Phase 1 — Member Experience
- Keep the existing Profile Settings / Update Profile and Suggest Role. Under Gaming Setup use **Choose Your Platforms**, and under Interests & Notifications use **Choose Interests & Notifications**. Public buttons only open the member-private selection. Render selected options green; changes edit the same private panel; do not toggle roles on entry.
- Rename Select Games to **Browse Games** without changing the existing behavior/custom ID. Add **Quick Select** with Popular, A–E, F–J, K–O, P–T, U–Z; include 0–9 / Other when applicable. Reuse the canonical actor-bound selector, membership-derived popularity, existing role mappings and immediate saved toggles. Empty ranges must be handled without a silent fallback to the wrong range.
- Preserve all current role assignments, managed message IDs, customized English copy and unrelated buttons. New action allowlists, persistent registration, render/reconciliation paths and explicit snapshot-checked migration must be reviewed together. No blanket repair or recreation of game channels. Legacy controls remain usable until migrated. Test concurrent members, authorization, duplicate delivery, restart and pagination. If legacy game pin registration is ambiguous, review identity first; no blind replacement.
- Acceptance: same public board IDs, exactly one private panel per interaction, no mutation on entry, correct personal state, no duplicates, owner-reviewed Staging then Production. Discord classic message components cannot interleave prose between button rows; choose a compact text/row layout or independently verified existing managed board rather than an unreviewed message split.

### Event Voice native join UX — RC32 follow-up (#418/#503)
- Owner confirmed eventual deletion of the synthetic empty RC32 event room; latency remains a UX gap. This isolated Host slice removes redundant controls after a successful native move, offers the verified channel mention/link privately for disconnected clients and performs one read-only health recheck for known synchronization-specific degraded reports. A non-PASS result still blocks joining. Actual client rendering, full CI, last-leave lifecycle optimization and live acceptance remain outstanding; no Skill, release or controller change.

### Event Voice last-leave lifecycle — RC32 follow-up (#418/#503)
- Paired offline candidate: the existing tenant-routed gateway listener can request retirement of only the verified event-owned empty voice room after a short observation guard. Preserve initial/pending join grace, exact resource/lease and Skill effect-claim checks, invalidate on rejoin/reconnect, retain the periodic scheduler for missing/uncertain evidence. Browser/member retirement requests denied. No event/occurrence/attendance/XP or ordinary temp-voice data changes. Companion Skill, exact paired CI, real Discord acceptance and protected release remain required.

### R5 — Member guide discoverability (#511)
- Isolated RC26-source candidate: clarify the existing Update Profile action and private `/profile` entry; mention My Progression only conditionally. No new board, command, skill route, feature activation, or changes to managed message identity. Preserve other guide sections and test the Discord message limit. Exact-head offline qualification and IRM scoped transfer remain required; do not include in RC26. R0–R4 and #502 remain independent.

### R5 — Profile game-list rendering safety (#511)
- Source-confirmed unbounded game list can exceed Discord's Gaming embed field limit. Isolated candidate bounds preview, retains platforms and omitted count, provides complete UTF-8 game list only in the existing requester-private response when needed and permitted by effective attachment rights and interaction size limit; otherwise the bounded private preview stays available. No role, XP, persistence, permission or #502 directory change; exact offline tests and IRM scoped transfer after RC26 required. Live attachment delivery remains to be verified.

### Repair report UX (#468)
- Independent owner-only Fix Common Issues preview/confirmation export: preserve Copy Report, add Download Report using the existing private UTF-8 helper, distinguish reviewed repair candidates from identity status and skipped/review-only resources; use the same frozen report in both panels. No new scan, repair, permission grant or confirmation bypass; revalidation still occurs at apply. Exact offline CI and future IRM scoped transfer/live acceptance required; post-XP member-list work remains deferred.

### Managed-message review UX (#468)
- Independent private editor cleanup: replace duplicate Preview/Save entry controls with one primary Review Changes; existing inert preview and final Save Changes remain mandatory. Preserve custom content, exact managed message IDs/pins, Reset to Default confirmation, Rules restrictions and all persistent public controls. Scoped offline CI and future IRM integration/acceptance; no RC27/RC28 scope expansion.

### RC32-base offline UX batch preparation — 2026-12-13
- #520, #522, #523, #524 and #526 isolated RC26-source CI passed. Exact non-roadmap patch blobs transferred to a separate offline RC32-base integration branch; integrated CI, final candidate admission and live acceptance remain pending. Event Voice correction #418 and organizer error work #468 are separate outstanding dependencies; no RC number, deployment, controller or Skill change is authorized by this preparation. See #503.

### Combined UX and Event Voice offline qualification — 2026-12-13
- Exact #556 UX batch and #557/#558 Voice source combined on separate qualification branch. Independent UX/Host CI passed; Event Manager 0.1.12 paired requalification remains pending after correcting a stale Phase 5 fixture version. No release allocation, live acceptance or deployment authorized.

### Phase 2 — Applications and Event Team
- Public read-only `📋・applications` in START HERE; expandable managed entry board with **Apply as Event Manager**. Two required questions: “Why would you like to become an Event Manager?” and “What kind of events would you like to organize?” No unnecessary personal data.
- Extend existing private support-ticket flow with EVENT_MANAGER_APPLICATION; one open application per member/position; authorized staff and applicant only. Staff review, optional questions, Accept/Decline, explicit confirmation and recorded decision. Acceptance grants only verified Event Manager role; handle role failure/retry and duplicate decisions safely. Preserve ticket history; no self-approval.
- Role has no Administrator, Manage Server, Manage Roles or generalized staff privileges. Members retain their own existing public/private/recurring event rights. Event Manager may create official events, manage own/assigned official events, coordinate and publish scoped announcements; authorized staff manage official events. Never grant access to unrelated private events or applications. Revalidate permission on every action.
- Proposed private `event-team` under EVENTS, dashboard and /event-team create/manage/upcoming/stats/announce. Reuse portable Event Manager Skill with versioned authorization and official-event metadata; no parallel event database. Review exact cross-repo contracts and ownership before implementation.

### RC24 Applications configuration blocker — 2026-12-11

- RC23 Production active/healthy; actual Staff destination selection PASS, owner accepted Staff recurring post configured and closed #445; first scheduled delivery 2026-12-12 not yet observed, nonblocking per owner. All three dedicated recruitment roles created, no assignments, legacy Moderator preserved. Applications board absent and owner configuration preview blocked by actual legacy `InvalidData` (#496).
- #498 exact two-file qualification head `6834d2a9d372384c2e3190fcb0c804acb6d974a4` passed offline CI 5/5 (2365/2363 tests passed). Draft RC24 candidate preparation is not independent authorization acceptance or release approval. Independent review, exact release candidate tests, immutable artifact, protected Staging and Production gates still required. No package upgrades, Phase 5, role grants or permission widening.
- Resume reviewed role mappings and optional Applications template entry; paused role mapping alone does not request the board. Preserve separate A04/A09/A10/A13 acceptance and official-event authorization requirements. No broad setup repair.

### RC23 scoped Production configuration blocker — 2026-12-11

- RC22 technical Production activation and basic health/Skill entry smoke passed; all four Skills enabled. Seven health areas still need review; no blanket repair. Owner prioritizes completing already Staging-tested Production configuration before Phase 5. See #458/#486.
- Private Staff Recurring Posts picker fails on Production RC22. Actual read-only REST replay: 121 resources, legacy decoder `InvalidData`, reviewed inventory 120 modeled + one opaque ServerHome (type 20), total 121. #445 confirms the inventory failure mechanism, not the exact caught interaction exception or individual destination eligibility.
- RC23 transfers only #476's reviewed two-file fix and regression onto exact RC22 main. Keep all Skill/SDK pins, permissions and private data unchanged. Exact CI, sealed artifact, Staging, protected Production gates and actual Staff destination/post setup remain pending. A04/A09/A10/A13 remain deferred Staging checks; privileged team recruitment stays unconfigured until accepted. Phase 5 and unrelated features remain queued.

### RC22 security successor — 2026-12-11

- Scope: #480 Moderator board permission compatibility, #483 reciprocal role protection for existing Progression 0.2.0, #485 installed-package contract tests, and reviewed #479 coordination documentation. Phase 5, new Skill versions, #445 diagnosis, and unrelated feature work remain separate.
- Qualification #485 exact `5357e733292048ed33395b9eb7145aa2aa802e97`, offline [48763713022](https://github.com/Duy-Phan96/GamerHQ/actions/runs/48763713022) 5/5 PASS; Python 3.12 2361 passed/35 skipped/37 warnings, 3.14 2359 passed/37 skipped/1302 warnings. Both real installed package tests passed. Source pin unchanged; this is not published-wheel byte equivalence or live acceptance.
- Next: exact RC22 release-head CI, immutable artifact/provenance, legacy role-holder audit, protected controller/restore, reviewed Staging repair and remaining RC21/RC22 acceptance, separate owner Production approval. See [RC22 snapshot](RC22_RELEASE_SNAPSHOT.md).

### RC21 Phase 4 acceptance — 2026-12-11
- [RC21 acceptance and incident record #471](https://github.com/Duy-Phan96/GamerHQ/pull/471): newly configured Moderator role received unexpected channel thread-creation grants from Applications template setup; acceptance was blocked by the role validator. A bounded Staging-only correction removed those grants; the owner then confirmed acceptance. The durable successor must prevent both incompatible allows during normal shared board setup/repair, without weakening role eligibility or unrelated private-channel safeguards. Existing managed boards with old grants require a reviewed repair; never rewrite manual channel permissions on startup.
- [UX follow-up #468](https://github.com/Duy-Phan96/GamerHQ/issues/468): copyable event-specific share URLs and actionable organizer eligibility errors are queued, not part of this fix. The 30-day per-member/per-position decline cooldown remains an unapproved proposal; currently one open request per position prevents duplicate submissions.
- RC21 remains frozen and active only on Staging; Production release awaits exact successor CI, reviewed board repair and acceptance. Retain all application and event history, including declined applications.

### Phase 3 — Progression & Achievements
- Existing external Skill 0.2.0; preserve namespace, existing XP, member IDs, configuration and reward ownership. Audit live config and trusted source delivery first, particularly external Event Manager completion integration (legacy LFG adapter alone is insufficient).
- Proposed initial XP: first game 25 once; voice 5/10 eligible minutes (two humans, no AFK, daily cap 180); completed event participation 25; completed host 40; verified official event 50 (define non-overlapping award policy); Booster 250 once; chat initially off. Values are proposals, not a live configuration. Stable occurrence/source/member dedupe, eligibility, caps, replay/restart and failure recovery; no join-only XP or farming.
- Existing standard curve 100 + 20L + 2L² XP to next level. Proposed highest-only permissionless ranks: Newcomer 1, Adventurer 5, Regular 10, Veteran 20, Elite 30, Legend 50, GamerHQ Icon 100. Only remove grants owned by Progression; never touch staff/game/booster roles.
- COMMUNITY `🏆・progression`: My Progress, Achievements, Leaderboard, How to Earn XP; private profile with level progress, eligible voice time, event stats, badges/titles. Public leaderboard privacy controls, weekly and all-time XP, voice, participation and hosts. No weekly reset of lifetime XP.
- Proposed achievements: First Game, First Mate, Voice Regular (10h), Voice Veteran (100h), First Event, Event Regular (10), Community Host (5), Community Organizer (25), Server Booster, GamerHQ Legend (50). Use trustworthy signals and one-time stable awards; do not invent historical activity.
- Admin: Overview, XP Sources, Level Curve, Achievements, Rewards, Leaderboards, Announcements, XP Audit. Edit via versioned public Skill APIs, review/confirm persistent changes, scoped role grants, correction audit, milestone-only announcements initially. Web-ready configuration; Discord first.

### Phase 4 — Server optimization
Native onboarding, Welcome/Rules/Announcements, PatchBot/Amazon/Instant Gaming integrations, targeted legacy pin registration, reusable template defaults, scheduler/health monitoring, then web dashboard. Preserve unresolved historical resources; no blanket setup.

### Release discipline
Develop in bounded slices on a separate branch from the verified RC17 main baseline. Do not deploy merely because a PR passes or merges. Each phase needs offline tests, owner-visible Staging acceptance and reviewed Production update with backup/rollback. No new test guild, unnecessary candidate churn, or changes to Production until authorized. Public content remains English. Proposed XP values/rank names and detailed Event Team commands may be refined before implementation.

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
| L05 | Private support tickets | RC11 owner-observed creator close and staff claim/denial PASS. #404 and combined #406 CI_VERIFIED (47695315466 / 47698422834); closed archive, private history and reviewed Staff deletion. #403 superseded. | RC12 live: closed history, staff-only deletion, two-member privacy and access revocation; preserve historical checkpoints. |
| L06 | Public discovery, participant-only rooms, host succession, empty/expired event retirement and button-based owner overview | RC10 owner confirms public create/join/leave, succession, empty cleanup, private invitation acceptance with manual Sync Event, private leave and permanent recurring membership Skip Session/Leave Event Permanently. RC11 owner confirms host succession with new-host notice, private invitation present and channel visible in recipient test, My Events button satisfactory. DM delivery unconfirmed (0/1), remaining issue [#597](https://github.com/Duy-Phan96/GamerHQ/issues/597): Host-only private transport outcome feedback and offline regression; actual DM delivery/rejection requires Staging acceptance. 72h boundary/domain retention CI_VERIFIED by exact Skill 0.1.4 tests, not elapsed-time live verification. Per-owner channels FROZEN / NOT_LAUNCH_REQUIRED. RC13 Production public event and host succession accepted; explicit Delete Event leaves retained native chat (#419). Skill 0.1.5 published at `673a7efe0358a292ba9fa9cc65ac472b7690f241`, release CI 48075187443 PASS. Host #420 exact CI 48072772569 PASS; main-based hotfix carries the four identical reviewed code/test blobs. | Verify exact paired image, backups, targeted Staging deletion/admin authorization/retry, and approved Production upgrade. No automatic retroactive deletion; imported channels protected. Optional invitation UX deferred. |
| L07 | Personal temporary voice | RC11 owner-observed rename, limit, lock/unlock, staff-target denial; #405 and combined #406 CI_VERIFIED (47697788194 / 47698422834), notification-only invites and confirmed room-scoped block/unblock. | RC12 live: ordinary member invite/block/cancel/unblock, non-owner denial, Close Voice and restart; no standalone rollout. |
| L08 | Ready-to-use first reusable server template | RC11 Servertest partial-install resume: 13 structural creates + Create Event entry, repeat 63 configured / 0 create / 0 blocked / 0 unresolved checkpoints; ordinary member hides STAFF and SUPPORT TICKETS, sees public boards/selectors. Two message reviews and legacy LFG parent drift remain. RC12 Production template fails on discord.py 2.7.1 top-level opaque ServerHome type 20; Event Manager category policy missing. #411 draft scoped compatibility and missing-only reviewed binding. | Finish #411 and exact Hotfix qualification; normal reviewed setup, repeat without duplicates and preserve private ACLs. Defer extra Servertest-only layout/optional work unless concrete launch impact. LFG intended START HERE, preserve ID/history. |
| L09 | Complete member journey and restart | #134 OPEN; use [RC6 functional handoff](RC6_CONSOLIDATED_STAGING_HANDOFF.md). | L02–L08 representative acceptance, exact deployed pins, one active instance; record only new failures. |
| L10 | Production launch of reference installation | RC12 Production active; exact image healthy, owner migration 107 legacy rows / 178 imported records PASS, Event Manager enabled; final launch BLOCKED by Setup/resource configuration and member/restart acceptance. #329 broad audit remains frozen. | Qualify the scoped #411 Hotfix and immutable Skill-bearing update path; normal reviewed Setup and scoped live smoke/restart. Preserve #410 main and actual Production state. |

Status vocabulary: PLANNED, IMPLEMENTED, CI_VERIFIED, CONFIGURED, LIVE_VERIFIED, DONE; BLOCKED records a concrete prerequisite. Owner-observed partial success is not whole-feature LIVE_VERIFIED. Dates and receipts describe last evidence, not guaranteed current runtime state.

## Post-launch community experience (owner direction 2026-12-09)

Production RC14 reference launch accepted by owner; [#419](https://github.com/Duy-Phan96/GamerHQ/issues/419) closed. Broader beta evidence remains open in #134. Current scope: relaxed English channel instructions without the slogan, using existing pins and editor; staged content and functional changes before separate reviewed Production apply. See #46 for detailed owner decisions.

| Priority | Outcome | Status / next gate |
| --- | --- | --- |
| P0 | Reviewed batch text updates using existing Managed Pinned Messages | Production public pin inventory received. Feature branch implements guild-bound export/import, preview, snapshot conflict protection, content-only save; CI and Staging acceptance pending. Only existing editable registry entries supported in first slice; expand canonical board coverage separately. No Production change. |
| P0 | Official managed Rules pin (#438) | Managed Rules development complete in #452 (exact head `6a8fd69b`, CI 5/5 PASS); port reviewed diff to RC19 successor, preserve existing content, text-only editor, JSON and fresh templates. Integration #456 and combined #457 CI PASS; included in RC20 candidate. Owner-reviewed fresh install, migration, editing and live acceptance pending. Canonical Phase 4; no native screening changes. See [handoff](MANAGED_RULES_PHASE_2.md). |
| P0 | Clear copy, current guides and links | Prepare channel-specific text updates, preserve existing components, affiliate disclosures, custom edits and identity; inspect skipped/restricted boards separately. No new announcement or duplicate cleanup without reviewed scope. |
| P1 | Consistent member UX | Reduce public controls; selective confirmations; #417 directional letter-range navigation worker CI passed, combined offline patch #520 passed on RC26 source; RC32-base batch acceptance pending; retain Quick Select and existing My Events button. No live release admission. |
| P1 | Event invitation and voice-ready link | #418, private invitation surface and explicit acceptance before chat access; T-16 when voice ready, scheduler/identity/retry checks. |
| P1 | Temporary voice guide, Manage Voice, spoken language | #415, optional language flag, no International choice; absence of language means no flag. #492 private panel guidance worker CI passed; combined offline patch #520 passed on RC26 source; RC32-base batch acceptance pending. Existing authorization and native invites preserved. No live release admission. |
| P2 | Further polish and new Skills | Member feedback, targeted health warnings, progression and other optional features separately. |

## Preserved product and platform backlog

GamerHQ is the first/reference customer and gaming community, not the boundary of the portable platform. Keep these workstreams visible but do not expand the frozen RC6 launch scope. Priority/order here is a planning choice, not authorization to deploy or implement unrelated features.

| ID | Feature / product goal | Track / status / reference |
| --- | --- | --- |
| F01 | Frictionless Guild Install: canonical permission mask, Developer Portal defaults, Add to Discord, scoped repair for older installs | P1 productization; RC6 core install URL and permission check source exist; portal/fresh-install live validation open. See incident guide. |
| F02 | Tenant/function-level degraded operation when grants missing; healthy unrelated tenants continue | Future platform; PLANNED, preserve fail-closed authorization and tenant isolation. Not a current admission change. |
| F03 | Server Booster experience: actual Discord boost state, lounge, thanks, perks and cosmetic milestones | #46; planned/live status unverified. No duplicate boost truth or pay-to-win. |
| F04 | XP, achievements, profile level/badges, meaningful event/voice/first-game/booster signals; private Staff award log | Progression external Skill; #46/#214/#458; RC22 security-only qualification of existing 0.2.0 on #480 base; reciprocal team-role protection before new XP features. Exact #485 installed source-pinned 0.2.0 pair and full CI PASS (48763713022); exact RC22 candidate CI, published wheel provenance and legacy role audit remain pending; no raw-message spam or live activation. |
| F05 | Portable member profile, platform/playstyle and community opt-ins | #46/#502; owner-approved target design in [Profile V2 concept](PROFILE_V2_CONCEPT.md). Text/avatar directory candidate with private draft, explicit public-field consent, exact card binding and withdrawal. Offline/CI and Staging schema/ACL acceptance required; public Progression fields and extra images remain separate. |
| F06 | Recurring Events and standalone Event Manager V2, one persistent event area and occurrence identity | #152/#153/#172/#208; 0.1.4 recurring permanent membership skip/leave LIVE_VERIFIED on RC10. Public Join currently means next session only; distinct Join Session / Join Series is a UX and domain-contract follow-up, not a launch blocker or implicit behavior change. Owner proposes temporary per-event invitation lobby with Accept/Decline, no actual chat access before acceptance; optional, bundle with next necessary release after privacy/lifecycle review. | Keep current semantics; separate reviewed series-enrollment operation, capacity, consent and regression tests in a later scope. |
| F07 | Tournaments, signups/check-in, brackets, host reputation, reminders and history | #46; deferred, separate legal/payment review before paid entry or prizes. |
| F08 | Portable scheduler and Recurring Posts, reminders, daily/weekly schedules, persistent retry/DST behavior | Existing external Recurring Posts example; #46; reminders separate semantics, actual live/version status unverified. |
| F09 | Polls, community decisions, giveaways | #46; planned; auditable draws, eligibility and clear rules. |
| F10 | Creator/streamer integrations, Twitch/YouTube alerts, creator roles/VIP | #46; planned. |
| F11 | Game stats integrations (official Riot, Steam, Battle.net APIs) | #46; deferred, API and privacy dependent. |
| F12 | Affiliate/Deals integrations, separate provider Skills (Awin, Amazon, future supported providers) | #46/#157; Awin reviewed integration exists but live acceptance open; separate Amazon bot is a distinct product/repository. |
| F13 | Reviewable moderation/reputation, appeals and staff controls | #46; deferred, no opaque punishment. |
| F14 | Health redesign and private Host Web API for first web alpha | #164 independent owner-facing read-only health presentation, prioritized actions and safe navigation prepared; exact-head CI/review and later Staging acceptance pending. #166 remains separate and queued. No change to release order or active environments. |
| F15 | Public Runtime/SDK, independent Skill repos, versioned capabilities, storage, scheduler, Marketplace and safe Skill management | #46; ongoing separate workstream; existing Recurring Posts/Progression reference pattern; optional permissions per Skill. |
| F16 | GamerHQ web portal and Discord login, marketplace, future mobile app | Separate web repository/roadmap; future product, use documented handoffs. |
| F17 | AI integration and assisted Skill authoring through public contracts | Future owner vision; PLANNED, not launch dependency; authorization and review boundaries retained. |
| F18 | SDK/repository licensing and external developer documentation | #136; owner decision pending before broader external SDK adoption. |
| F19 | Community polish, TikTok/Twitch acquisition, Discord join funnel | P1 after L09/L10; no automatic publishing. |
| F20 | Durable audit/undo of managed changes and readable Staff logs | Preserve existing confirmed operations; expand only where needed; #214 for progression awards; do not imply all mutation paths support Undo. |
| F21 | Move Message / Move Conversation — select individual messages or conversation ranges and relocate to eligible text channels or existing/new tagged forum topics | [#658](https://github.com/Duy-Phan96/GamerHQ/issues/658); owner concept 2026-12-17, proposed P2 / PLANNED (unscheduled). Host moderation, public-to-public only with no visibility widening; preserve unrelated introductions, copy/verify before deleting originals, suppress pings and audit partial failures. Next: review authorization, recovery and Discord API limits; offline/CI and Staging acceptance before a separately approved release. Does not displace Events V2 / Streamer Hub. |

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

- P1 concrete community promotion blocker: authorized private Staff text destinations in Recurring Posts, with explicit searchable selection and effective bot permissions. No new Skill release or privilege expansion.
- Status: CI_VERIFIED on integration PR [#447](https://github.com/Duy-Phan96/GamerHQ/pull/447), merged into develop at `37e0e733c53a6dd3738e498cfe0ed2217e5721ce`. RC19 source `3816966f` qualified; protected Staging prepare/cutover PASS, reduced owner functional acceptance, main promotion #448 `b9ff1512`, Production exact sealed image healthy. Final Production Discord smoke check unconfirmed; skipped live permission checks are not PASS. Preserve RC19 as successor baseline.
- Next gate: candidate CI and protected Staging acceptance of create/edit/daily delivery, revocation, restart and member privacy. No Production activation authorized.


### 2026-12-10 — RC20 Managed Rules and Event Participation Applications

- Combined Host integration [#457](https://github.com/Duy-Phan96/GamerHQ/pull/457), exact head `827c7a5ae004e633f3f9b02222a766adcc6776b3`, all five CI jobs PASS. Managed Rules #438 and optional event participation applications #453 only; no duplicate implementation or unrelated history merge.
- Owner approved bounded native one-time application policy, current host decisions, private answer redaction and best-effort notice. Direct Join remains default for existing/recurring/imported events. Event Manager 0.1.6 independently published after exact paired CI; published wheel checksum readback PASS. SDK 0.3.2 and public Skills unchanged.
- Freeze RC20 for exact candidate qualification; private package overlay, protected controller/restore, targeted Servertest and Staging acceptance and separately approved Production upgrade remain pending. See [RC20 snapshot](RC20_RELEASE_SNAPSHOT.md). Production RC19 remains active; final RC19 smoke not newly verified.
- Event participation applications are not staff applications/Event Team (canonical Phase 2); XP/Progression preparation #458 and VPS migration #446/#449 remain separate and excluded. Do not mark broader phases complete.


### 2026-12-10 — Phase 4 successor integration (#459, #463)

- RC20 exact merged main `77d66779ff54a3682a041eb6655b0d9c2f965bd7` is live and technically healthy; owner Production smoke remains unconfirmed. Keep RC20 frozen.
- Reuse isolated recruitment/official source #460 `266569687d7abef8cd2621834d1bea0a402471f8` and Skill #21 `b30c7107d7505a2b21ea14797c11522975f833dd`; qualification-only #467 and paired Skill CI 48592774052 pass, not released package identities. See [Phase 4 design](PHASE_4_COMMUNITY_TEAM.md).
- Port to RC20 successor; preserve Managed Rules, Manage Voice, cleanup and Phase 3 application flows. No live recruitment, role grant or SDK/Skill release. Official creation/assignment Discord-only; role/privacy and exact successor paired tests required.
- Owner priority after RC20: Phase 4, then Phase 5 #458, then UX #468 and demand event voice #418. Community Forums #466 and other backlog remain separate.

- Owner extension: ongoing Commentator / Caster recruitment as third position in Phase 4, using the existing board, private tickets and a dedicated permissionless role. Event-specific casting and broadcast/voice controls coordinated with #418/#468 afterward. No automatic Staff, organizer or voice access.

### 2026-12-10 — RC21 Phase 4 release freeze

- Phase 4 #469 6725c2e17a61ad2fc9be82a3e6198dde412dc4ae CI PASS; SDK 0.3.3 and Event Manager 0.1.7 published and paired CI PASS. See [RC21 snapshot](RC21_RELEASE_SNAPSHOT.md).
- Exact freeze-head CI, public and protected overlay image, controller/restore, Staging and separately approved Production remain open. RC20 remains baseline. Phase 5 #458 remains next; no duplicate implementation.
### Community forums and recurring event preparation — 2026-12-10

Owner requested two native forums under COMMUNITY: discussions and hobbies, with reusable topic tags, list layout, seven-day archive default, required tags and normal member participation. Existing channels, custom tags and user threads must survive setup and repair. Keep setup explicitly reviewed; no automatic recurring content. Workstream `feat/community-forums` is independent of the current release. Initial Host implementation extends existing template/setup/reconciliation/health paths; full offline CI and Staging/Servertest acceptance remain required before integration. See [community forum acceptance](COMMUNITY_FORUMS.md). Owner correction: no Recurring Posts forum scheduling in this scope. Preserve the existing private Staff destination work (#445) and bump reminders. Instead inspect/reuse existing message composition and preview paths for a scoped, manually confirmed staff/moderator `Post as GamerHQ` action (text or native forum with title/tags), separate from managed pins, no new scheduler/SDK/Skill dependency. Owner clarification: /community post targets current public chat without channel argument; /community poll sends native Discord poll in that chat; /community forum-post selects a linked forum only for a new topic. No custom voting or scheduling. Initial implementation committed; CI and runtime acceptance pending. PR #454 initial CI failed two new actor-fixture tests; fix fixture and re-run changed-head CI before acceptance. No release or Production authorization.

### 2026-12-16 — RC36 Community forums port (#466)

- Forums #454 and recovery test #569 ported from `archive/develop-2026-12-16` onto the RC33-based `develop`; overlaps with Manage Voice/`channel_inventory` in `server_operations.py` and the Phase 4 Moderator role policy reconciled. Guide: [Community forums](COMMUNITY_FORUMS.md).
- Status: draft PR against `develop`; exact-head CI, Servertest/Staging acceptance and owner release approval pending. RC35 (XP/ranks) and RC34 (fixes) are separate; no Production change.
