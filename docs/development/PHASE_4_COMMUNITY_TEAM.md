# Phase 4 — Community Team and Official Events (#459)

## Status and ownership

Development slices A and B1/B2: private intake, optional managed Applications
board and confirmed decisions (CI pending). No live activation, automatic
role grant, event team dashboard or official event Skill changes yet.
This is the chat's Phase 4; the canonical roadmap calls the broader work
Applications & Event Team. Distinct from Phase 3 optional event participation
applications (#453/#455, Event Manager Skill PR #19). Mainchat coordinates
#457 and all integration, release and live environments. Do not copy the
Phase 2/3 implementations or the forum publisher in #454. Feature branch
targets develop `37e0e733c53a6dd3738e498cfe0ed2217e5721ce`; transfer only reviewed slice diff to the accepted
successor, never merge unrelated histories. No cross-repository write authorized.

## Product / public English copy (preview, not posted)

# 📋 Join the GamerHQ Team

**Help us build a friendly gaming community!**

We're always looking for people who want to make GamerHQ a welcoming place
to find mates, play together and have fun.

**🛡️ Moderator**
Help new members, answer questions, support the community, keep discussions
friendly, enforce our rules fairly and help resolve conflicts. You don't need
to be online all day — reliability, patience and a positive attitude matter.

**🎮 Event Manager**
Organize gaming nights, tournaments and community events. Help players find
people to play with, coordinate schedules and bring new event ideas to life.

Interested? Apply for the position that suits you. We'll review your
application privately and get back to you.

Managed board: one mapped public read-only Applications channel in START HERE,
with Apply as Moderator / Apply as Event Manager. The existing template
preview includes it only after an owner has enabled at least one recruitment
position, or an existing mapping is present. Use the template's durable
creation checkpoints; generic uncheckpointed setup is blocked. Existing
customized content and channel/pin identities remain. Buttons are bound to
the current registered pin, its exact content and controls, then check
position availability privately; pausing never removes the board. Manual,
multiple, incomplete, unregistered noncanonical or otherwise ambiguous
message history is held for review, never overwritten/deleted. No automatic
channel/pin creation at startup, scheduled advertising or unsolicited pings.

## Slice A — private intake

- Owner: `/applications configure` selects position and desired enabled
  state; preview, confirm or cancel. Default paused independently per position
  per guild; no automatic activation on an existing server or fresh template.
  For GamerHQ, intended ongoing recruitment after approved acceptance.
- Member: `/applications apply` chooses position. Private notice explains
  existing staff visibility before opening two required 1–250 Discord-character
  answers. Modal and confirmation are actor/guild-bound.
- Reuse existing support ticket reservation, persisted type, private category,
  pin, staff overview, audit and recovery. One open application per member
  per position, independent of general ticket limit; general support unchanged.
  Answers stored only in private ticket/DB. Render escaped Markdown/mentions;
  existing publication suppresses mentions. No role is granted or approved
  by closing a ticket. Pausing recruitment retains existing tickets.
- Existing support-ticket access can include authorized Staff beyond the owner.
  Review that visibility before opt-in; applicants are informed. Do not broaden
  privileges to accommodate recruitment. Future dedicated reviewer policy
  must be designed explicitly. Existing ticket closure/retention rules apply.
- No schema migration: existing ticket_type field and settings. Older Host
  versions may not recognize the new ticket types (including audit display);
  do not authorize a rollback that reads them until compatibility is tested.
  Keep feature disabled until that gate. Never delete applicant data as a
  rollback workaround.

## Slice B — managed board and role decision

The optional managed board above uses the existing registry/template. Staff
can review/ask questions. Owner-only `/applications decide` accepts or declines
an open team application after a private snapshot-bound preview/confirmation.
Applicant-only `/applications withdraw` records withdrawal; no self-review,
duplicate decision, ordinary support ticket decision or decision on a closed
ticket. Decisions are immutable existing ticket audit entries, rendered in the
original private ticket. Closing is a separate action; uncertain message
delivery recovers from the stored decision. Generic permanent deletion is
blocked for applications pending an explicit retention policy. No role grant
is implied. Future separate role grant receipt: pending grant, observed exact
role membership, completed or held;
no repeat grants on ambiguous effects. Verify guild, actor, applicant,
role mapping/permissions/hierarchy and current membership at confirmation
and effect. Revoke only owned grants on a separately reviewed action.
Record metadata only in private audit. Provide applicant withdrawal and
reviewed retention policy. No automatic global Staff access for Event Managers.

Moderator responsibilities: welcome and guide members, answer questions,
triage support and reports, de-escalate conflict, remove spam and enforce
rules fairly, facilitate discussions/forums, support events and escalate
serious issues to owner/admin. No Administrator, Manage Server, Manage Roles,
default Kick/Ban, or unrelated private event/application access. Scoped
Manage Messages/Threads and optional timeout only after role permission
review; verify effective permissions and existing forum publisher behavior.

Event Manager: plan, host, coordinate and announce official events; manage
only own/assigned official events. No general moderation or unrelated
private-area access. Preserve normal member event creation/joining.

## Slice C — Skill contract handoff (read-only inspection)

Current Phase 3 source Skill PR #19 at
`34648024c7ebb2606656529e2301c93744f91b2a` (paired integration pending).
Do not infer a new public API or alter Skill-private implementation in Host.
Request an additive versioned public contract from the Skill owner:
- official marker and organizer/assignment metadata in canonical event data;
  no duplicate event, participant, recurrence or scheduler storage;
- trusted Host-derived actor/tenant/role authorization; enforce in Skill on
  every read/write; no caller-provided privilege flags trusted from UI;
- explicit owner/staff authority for assigning/reassigning organizers;
  organizers manage only own/assigned official events. Never expose unrelated
  private event, invite, participant application or answer data;
- preserve existing ordinary member events, direct join, invitations,
  optional participation applications, recurrence, host transfer, stable
  request IDs/revisions, resource lifecycle and retry idempotence;
- migration/rollback and public descriptors; exact installed-wheel pairing
  with SDK and Host, two-tenant isolation, denied forged actors, restart;
- expose trustworthy official-event completion signal for a later reviewed
  Progression phase, no XP awards now.

Host then extends existing event builder/My Events and private Event Team
dashboard/commands, using public contract. Reuse #454's confirmed scoped
publisher if accepted; no competing announcement mechanism or public posts
without explicit confirmation.

## Acceptance and release

- Focused intake tests: owner opt-in, role-specific availability, stale
  confirmation, invalid answers, duplicate concurrent applications,
  independent general support, pause retaining history, stale member and
  tenant mismatch. Run exact-head full CI/audits; no claimed live success.
- Before activation: two independent tenant DBs, distinct ordinary applicants,
  current staff access, forged/stale modal and configuration controls, private
  category access and permission denial, restart/recovery, retained history,
  prior-version rollback compatibility. Test owner-only approval separately.
- Mainchat handles actual staging/template tests, backup/rollback, exact Skill
  pairing and release approvals. Issue #459 remains open until all slices and
  live acceptance are complete. No VPS, production or active RC20 change.

## Source validation notes

Initial intake CI 48568622357 (Python 3.12) reported 2243 passed, 35 skipped,
2 failed: existing energy/support tests expected ACTIVE_TICKET_TYPES to mean
ordinary support types. Preserve that existing constant, admit the separately
opt-in TEAM_APPLICATIONS only in the ticket writer, and keep both existing
regression tests unchanged. Applications is an optional template entry and must
not count as deferred Core work when recruitment has never been enabled.

## Owner UX correction (2026-12-10)

Supersedes earlier command-first member flow. Public Apply buttons open the
short form directly; no member commands. The private ticket has Edit Application
(applicant only, prefilled answers before decision), Accept and Decline (owner or
current administrator only, server-side checks; no self-decision). Decline opens
a mandatory private message modal. Durable decline note and 24-hour deadline
are stored using existing settings/audit; deadline starts only after verified
private delivery. Tenant-scoped ticket maintenance closes (locks writing, keeps
history) after deadline; no channel deletion. Restart-safe due scan, no in-memory
24h timer. Generic premature close is blocked. Owner-only configuration remains
for setup. Accept role delivery is the next source slice; do not activate yet.

Accept implementation: one-time owner configuration via `/applications configure`
selects exact existing dedicated role; no role is created or elevated by the
bot. Owner/current admin Accept preview and confirmation binds the application
snapshot, mapped role ID/permissions and pending effect. On confirm, persist
role intent before Discord add_roles, verify actual member role by fresh fetch,
then atomically record acceptance and verified effect. An unknown effect blocks
other decisions and edits; a new Accept review may observe an already assigned
role, never issue a second grant. Existing role membership is not claimed as a
new grant. Moderator requires Manage Messages and at most Manage Threads and
Moderate Members, with existing Staff visibility explicitly disclosed; Event
Manager requires zero direct elevated permissions and no unrelated private
channel grants. Role mapping and channel grants are checked before assignment;
no auto role creation/revocation. Official Event authorization still requires
Skill contract and Host adapter. CI and live acceptance pending.

Final source refinement: member form opens directly from validated board
interaction and revalidates exact registered version/pin on submit. Edit and
Decline modal launch uses a fast local check; submit repeats fresh checks.
Only owner configuration remains a slash command (administrator default
visibility, owner checked at execution). Role mapping and activation are
committed atomically when supplied together. Decline closure publication has
a durable completion marker and retries only the existing private pin/lock;
if original delivery is repaired the full reading window restarts.

## Official event actor authority — paired SDK source candidate

The optional Host-neutral `ManagementActorAuthorityPort` on SkillContext
provides current invocation-bound read-only policy checks. Host derives actor
from trusted call_management, validates the guild, fetches current membership,
uses owner/admin or the already reviewed Event Manager role mapping. Only
owner/admin may ask whether another subject is organizer-eligible. Unknown
policy, missing port, actorless, wrong Skill/tenant, expired call or changed
role deny. No new Discord permissions, DB schema, SDK release or active RC20
change. The paired public policy IDs are event-manager.official.organize.v1 and
event-manager.official.administer.v1. Skill must
check before official user operations; no client-supplied privilege flag.
The exact candidate SDK source needs independent version/release review; not
part of released 0.3.2. Do not deploy official functionality on old SDK bytes.

## Existing Discord event UI candidate

The existing Event Builder uses the Skill describe officialPolicy only if all
three official management contracts are exposed. New eligible draft gets a
Type toggle in Advanced Settings; ordinary drafts have no new control. Official
classification is independent of recurrence, visibility and participation.
Existing official classification is displayed, never converted. Preview and save
repeat Skill authorization. Existing My Events offers an ephemeral Official
Events picker only for current eligible users, intersecting scoped official-mine
IDs with actor-bound list hints. Admin assignment uses UserSelect and fresh
preview/confirm, with eligibility/membership enforced by Skill. Existing public
cards display the official label only for authoritative public official records;
ordinary and private projections remain unchanged. No new member command,
channel, role or publisher. Internal accepted member-change reconciliation uses
trusted projection after private departure only. Mainchat must port the scoped
UI diff onto the accepted RC20 successor, retaining Phase 3 ParticipationView,
application routes, public-card Apply and newer cleanup semantics. Existing
Skill 0.1.6/SDK 0.3.2 released bytes are not changed; exact paired candidate
and versioned release are required before official activation.

Compatibility refinement: older Hosts or fixtures without a registry/official
contract hide the new controls. Ordinary member reconciliation retains its
existing actor-scoped lookup; only a failed official lookup in the internal
accepted-member-change continuation can use the trusted projection fallback.


## Owner extension: Commentator / Caster (2026-12-10)

Third ongoing recruitment position on the same Applications board: live match
commentary, explain gameplay and scores, highlight good plays, build atmosphere,
engage spectators and coordinate with the organizer. Button **Apply as Commentator**,
two questions: Why would you like to join the team? Which games would you like to
cast? Reuse private application tickets, edit, Accept/Decline, verified role grant
and 24-hour decline closure. Independent owner opt-in and separate existing role
mapping; no direct permissions, Staff or Official Event organizer authority.
No automatic private access, streaming permission or new channel. Roles must be
distinct across all three positions in the review and atomic confirm paths.

Event-specific caster assignment, event voice/spectator audio arrangements and
broadcast controls are a later coordinated design with #418 / #468; this slice
recruits commentators only. Avoid forced voice moves, automatic recording or
publishing, and unrelated private event access. No new Skill API or XP grant.
