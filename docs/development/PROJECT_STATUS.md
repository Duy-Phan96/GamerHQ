# GamerHQ Project Status

_Last reviewed: 2026-10-12_

> **Historical snapshot.** For today's state read the [roadmap and live status](../ROADMAP.md)
> and, for the product as a whole, the [platform overview](../PLATFORM_OVERVIEW.md).

This document is a concise strategic snapshot of the GamerHQ repository. It is
not a second operational backlog and does not replace GitHub Issues, pull
requests, the changelog, release snapshots or feature-specific documentation.

The snapshot was prepared from the current repository, code, tests,
documentation, Issues and pull requests. Important claims should continue to be
verified against implementation because documentation may lag behind code.

## Update — 21 November 2026: Multi-Guild Milestone 2

This is a **dated addendum**; the October 12 snapshot and qualitative ratings below are historical and are not a substitute for fresh verification.

- **Merged:** [PR #317](https://github.com/Duy-Phan96/GamerHQ/pull/317) into `develop` (2026-11-20). The exact two-guild Staging application (GamerHQ Staging and Servertest) reached `PILOT_ACTIVE`, `HOST_READY`, and a clear recovery latch. This is a bounded pilot, **not** public enrollment or a Production multi-guild rollout.
- **Tenant separation:** private secondary SQLite ownership, scoped command/component/modal/Web/Skill/scheduler admission and cross-tenant denial were accepted within the documented scope. The primary template has 55 resources configured; Servertest has 52 configured and 10 Core resources remaining. A partly applied customer template does not invalidate isolation.
- **Skill lifecycle:** Event Manager package 0.1.2 is installed but disabled in primary Staging; it is available but not installed for Servertest. The two statuses must not be conflated.
- **CI and GitHub operations:** post-merge `develop` CI [#44828382610](https://github.com/Duy-Phan96/GamerHQ/actions/runs/44828382610) passed all five jobs. `main` became the default/stable branch; `develop` remains the feature integration target. Owner-reported branch protection API readback confirms PR requirements, up-to-date CI, resolved discussions, blocked force pushes/deletion and administrator enforcement for both, with **zero** required approving reviews until another trusted maintainer joins. `main` requires `test (3.12)` and `test (3.14)`; `develop` additionally requires `staging-rhel`, `staging-web`, `staging-access`.
- **Evidence bounds:** live callback/command registry, complete member-role audit, real mutation paths, Skill runtime flags, fresh OS ownership/backup attestation, public guild onboarding and Production readiness remain unverified or require independent review. Do not present Milestone 2 acceptance as proof of these.
- **Owner reprioritization (2026-11-21):** No further test guilds are needed. The existing three-server setup is sufficient: **GamerHQ Staging and Servertest are the two testing guilds**, while Production is a separate live environment. The immediate goal is working, reliable GamerHQ features and a controlled Production release, **not** third-guild onboarding or a new tenant registry. Milestone 3 is divided into: (1) feature/UX inventory, (2) core member/admin workflow fixes and live acceptance, (3) optional template/Skill lifecycle checks, (4) resilience/backup/observability and (5) protected Production-release readiness. Existing acceptance gaps remain explicit. Canonical gates: [ADR-001](../architecture/decisions/ADR-001-guild-tenancy.md#milestone-3-functional-acceptance-and-production-readiness).

## Current owner priority — Community launch and functionality

The current delivery focus is **GamerHQ as a functioning gaming community**, not more test servers or an open-ended multi-tenant expansion. Use GamerHQ Staging as the production-like **functional mirror** and Servertest as the independent **template/new-install testbed**. The remaining immediate Production tasks are a read-only audit of intended vs actual **games, game roles and per-game channels**, targeted bug fixes, the end-to-end member journey and a protected release candidate.

Maintain separately owned long-term tracks: Skills/SDK, reusable server templates, TikTok video acquisition and (later) web/mobile. Full sequence, test gates and cross-repository ownership: [GamerHQ Product Roadmap](GAMERHQ_PRODUCT_ROADMAP.md). This status does not authorize Discord changes or Production deployment.

## Executive status

GamerHQ is an **advanced beta** rather than a prototype.

It currently serves two related purposes:

1. a Discord gaming-community product for finding players, organizing sessions,
   managing voice rooms and operating the community safely;
2. the first/reference customer for a portable Skill Runtime / SDK and a future
   thinner Discord Host.

The immediate priority is consolidation, not another broad feature expansion.
The repository already has strong safety, testing and deployment foundations;
the remaining risk is excessive scope and a historically broad Host.

## Product vision

The direct GamerHQ member value remains:

> Find Games. Find Mates. Play Together.

The primary product loop is:

```text
join community
    -> configure profile and games
    -> find or create an LFG/event
    -> join voice and play
    -> return to the community
```

The long-term platform direction is:

```text
GamerHQ Discord server
        -> thin GamerHQ Host / server observation
        -> public Runtime / SDK / capabilities
        -> independently released installed Skills
```

GamerHQ is the reference customer, not the platform boundary.

## Verified maturity and health

| Dimension | Rating | Current assessment |
| --- | ---: | --- |
| Product maturity | 4/5 | Advanced beta with real production operations |
| Architecture | 4/5 | Strong Runtime/Host boundary; historical Host remains broad |
| Feature completeness | 3.5/5 | Core community workflows exist; roadmap is much wider |
| Documentation | 4/5 | Extensive and professional, with some drift/duplication risk |
| Code quality | 3.5/5 | Strong safety patterns; several large management modules |
| Testing | 4.5/5 | Broad offline regression suite and synthetic Discord isolation |
| CI/CD | 4/5 | Python 3.12/3.14, package/build, preflight, audit and Compose gates |
| Security | 4/5 | Least privilege, scoped capabilities, backups and secret controls |
| Deployment | 3.5/5 | Reproducible scripts and rollback; release metadata needs cleanup |
| User experience | 3.5/5 | Good Preview/Confirm patterns; admin UX is historically grown |
| Business readiness | 3/5 | Strong technical base; external adoption is not yet validated |

These ratings are qualitative assessments. They are not code-coverage, adoption
or revenue metrics.

## Major strengths

### Safety-first operations

The repository consistently uses preview/confirm flows, stale-state checks,
authorization rechecks, idempotent repair, private access verification, verified
backups, migration rehearsal and explicit rollback procedures.

### Portable Skill architecture

The intended dependency direction is clear:

```text
Skill
    -> portable Runtime / SDK
    -> Host ports
    -> GamerHQ adapters
    -> Discord.py / SQLite
```

External Skills must not import private GamerHQ implementation code.

### Test and CI discipline

The test suite covers core community behavior, Runtime/SDK boundaries,
production safety, external Skill installation, authorization, restart/retry and
migration behavior. CI includes Python 3.12 and 3.14, dependency validation,
portable compilation, SDK wheel build, release preflight, full pytest,
repository audit, shell validation, Compose validation and production image
build.

## Main weaknesses and risks

### The Host is still broad

The current application contains many historical domain features in `cogs/`,
`services/` and `database/`. This is acceptable during transition, but should not
become the permanent platform boundary.

### Release metadata is inconsistent

At the time of this review, `main` identifies the accepted rc6 release while
`develop` contains newer functionality but still carries an older `VERSION`
value. The repository needs one documented rule for what `VERSION` means on
`develop` versus `main` and release-candidate branches. This is tracked in Issue
#133.

### Documentation drift

The README still describes the general support entry as a short form, while the
current implementation opens a simple private support chat without a required
form. Small mismatches like this should be corrected during consolidation.

### Scope remains large

GamerHQ currently spans community operations, gaming/LFG, voice, profiles,
onboarding, tickets, affiliate integrations, Runtime/SDK, Host Web APIs and a
large future Skill roadmap. New feature lines should be deferred until the beta
core and release process are coherent.

## Follow-up completed from this audit

- PR #129 completed the read-only Staff Ticket Overview and merged with green
  Python 3.12/3.14 CI.
- The release-note metadata regression was fixed by testing the current
  `[Unreleased]` bullets semantically instead of expecting one unrelated bullet
  at a fixed position.
- Issue #63 was closed in GamerHQ with a handoff because `gamerhq-web` owns that
  implementation.
- Issue #133 now tracks Host `VERSION` semantics.
- Issue #134 now tracks the measurable core-beta member journey.
- Issue #135 now tracks the thin-Host ownership inventory.
- Issue #136 now tracks repository/SDK licensing clarity.

## Completed strategic milestones

### Community and member foundations

- game selection and optional role-gated game channels;
- public/private LFG and scheduled events;
- temporary voice and member controls;
- member profile and onboarding management;
- Server Booster experience;
- private support tickets and audit lifecycle;
- staff-only active ticket assignment overview;
- managed server setup, repair, health and messaging.

### Skill Platform foundation

- portable Runtime/SDK contracts;
- capabilities and Host enforcement;
- Skill lifecycle, storage, secrets and scheduler;
- Management APIs and Management UI Schema;
- external package discovery and immutable pins;
- Host Web API surfaces;
- SDK packaging and conformance tooling.

### Independent Skills / integrations

- Recurring Posts externalized;
- XP & Progression externalized;
- Awin Affiliate integrated from a reviewed standalone package;
- read-only scoped scheduler job inspection added to SDK 0.2.0.

## Active consolidation work

### Release/version policy — Issue #133

Define one testable rule for `VERSION` on `develop`, release-candidate branches
and `main` without creating a second version source.

### Core beta acceptance — Issue #134

Verify the real member journey across onboarding/profile, games, LFG/events,
voice, support and restart stability.

### Thin Host inventory — Issue #135

Classify current domains as Host primitive, keep temporarily, Skill candidate or
legacy/retire before selecting another extraction.

### Licensing — Issue #136

Clarify whether MIT applies to the complete repository or only the packaged SDK
before broader third-party adoption.

## Roadmap recovery

### Committed / active scope

- consolidate release metadata and version semantics;
- define and verify the core-beta member journey;
- preserve the thin-Host direction;
- maintain repository ownership and handoff boundaries;
- inventory the current Host before the next extraction;
- continue extracting mature domain functionality only when contracts and
  storage/lifecycle behavior are stable.

### Proposed future scope

- Event Manager recurring events, followed by standalone Skill extraction readiness (Issue #153);
- reminders;
- polls/community decisions;
- creator/streamer Skill;
- giveaways;
- game-stat integrations;
- additional affiliate/provider Skills;
- Member Profile extraction when its boundary is mature.

### Explicitly deferred

- tournament brackets/check-in/history;
- opaque moderation/reputation automation;
- broad new web work from this repository;
- additional platform abstractions without a concrete Skill requirement.

The existing event system is functional; tournaments remain a later specialized
event capability.

## Recommended milestones

### Milestone 1 — Beta consolidation

**Status:** In progress

**Objective:** make the current development state coherent, documented and
release-ready before adding another broad feature line.

Completed:

- Staff Ticket Overview;
- semantic release-note metadata regression test;
- gamerhq-web ownership handoff for the old Host issue.

Remaining:

- define `VERSION` behavior across `develop`, release candidates and `main`;
- correct README/documentation drift;
- decide repository/SDK licensing and add the appropriate license file(s).

### Milestone 2 — GamerHQ core beta

**Status:** In progress

**Objective:** validate the real community journey rather than only individual
features.

Acceptance journey:

```text
member joins
    -> profile/onboarding works
    -> game selection works
    -> LFG/event creation and joining works
    -> temporary voice works
    -> support works
    -> restart preserves state and creates no duplicates
```

Issue #134 is the operational acceptance record.

### Milestone 3 — Thin Host inventory and extraction plan

**Status:** Planned

Classify existing Host modules as:

- Host primitive;
- keep temporarily;
- Skill candidate;
- legacy / retire.

Do not begin another extraction until Issue #135 identifies a stable,
high-value boundary.

### Milestone 4 — SDK / third-party readiness

**Status:** In progress

Focus on public compatibility policy, independent SDK distribution, developer
experience, licensing and proportional security/dependency automation.

### Milestone 5 — Event Manager maturation and extraction

**Status:** Planned

Extend the current event system with recurring events first, then prepare the
Event Manager for extraction into a standalone Skill. The sequence is:

1. add recurring series with timezone/DST-safe scheduling and explicit
   occurrence-versus-series editing/cancellation;
2. live-accept one-time and recurring event behavior;
3. separate domain state from Discord resource adapters and publish stable event
   lifecycle contracts;
4. perform extraction-readiness review;
5. create the standalone Event Manager Skill repository through the normal
   repository handoff process.

Issue #153 is the operational record for this work. GamerHQ remains the
first/reference customer after extraction.

### Milestone 6 — Growth features

**Status:** Future

After consolidation and Event Manager stabilization: reminders, polls,
giveaways, creator integrations, game stats and additional provider Skills.

## Prioritized execution backlog

### P1 — high value

1. Issue #133 — define and test `VERSION` semantics for `develop`, release
   candidates and `main`.
2. Issue #134 — execute the GamerHQ core-beta acceptance journey for the next
   reviewed release.
3. Issue #135 — produce the thin-Host ownership inventory before selecting the
   next extraction.

### P2 — important maintenance

4. Correct README and command-documentation drift.
5. Issue #136 — decide whether MIT applies to the whole repository or only the
   SDK; add explicit license file(s) accordingly.
6. Evaluate Dependabot and CodeQL/security scanning proportionally to current
   project maturity.

### P3 — planned / postponed

7. Issue #153 — add recurring events to the Event Manager and prepare its
   standalone Skill extraction.
8. Reminders and polls.
9. Tournaments, game stats and moderation/reputation features.

## Decisions still required

1. What does `VERSION` represent on `develop`?
2. Does MIT license the complete repository or only `gamerhq-skill-sdk`?
3. What measurable evidence completes the core-beta journey in Issue #134?
4. Which domain area should be the next extraction candidate after Issue #135?

## Recommended next release objective

The next GamerHQ release should be a **post-rc6 beta consolidation release**, not
a broad feature release.

Candidate scope:

- already-reviewed Awin Host integration;
- Owner Change Log grouping;
- SDK 0.2.0 scheduler inspection;
- Staff Ticket Overview;
- release/documentation consistency fixes.

Do not add tournament expansion, new game APIs, moderation automation or another
large platform initiative to that candidate.

## Next five actions

1. Resolve release/version metadata semantics in Issue #133.
2. Correct focused README/documentation drift.
3. Prepare and execute the core-beta acceptance plan in Issue #134.
4. Perform the thin-Host inventory in Issue #135.
5. Resolve licensing scope in Issue #136.

## Maintenance rule

Update this snapshot only after a meaningful audit, milestone or release change.
Use GitHub Issues and pull requests for day-to-day execution. Do not turn this
file into a duplicate task board.
