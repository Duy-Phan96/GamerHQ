# Phase 3 Host adapter — separate development workstream

Source owner clarification 2026-12-10: finish Skill and Host preparation in the
Phase 3 development chat; Mainchat remains sole integration/release/deployment
coordinator. [Queue #453](https://github.com/Duy-Phan96/GamerHQ/issues/453).
Skill draft [PR #19](https://github.com/Duy-Phan96/gamerhq-skill-event-manager/pull/19),
exact prepared head 34648024c7ebb2606656529e2301c93744f91b2a.
Skill domain implementation, product matrix, rollback, private retention and
SDK checksum are in its EVENT_APPLICATIONS_HANDOFF.md.

The Host branch feat/event-participation-applications starts at develop
37e0e733c53a6dd3738e498cfe0ed2217e5721ce. RC19 #448/#450, Phase 1.5 #449 and
Phase 2 #452 are not edited. RC19's shallow release history has no common
ancestor with develop; do not merge unrelated histories. The Mainchat should
transfer only the reviewed Phase 3 patch to the actual successor and preserve
the RC19-specific event deletion/recovery and private Skill destination
changes. Shared roadmap/changelog, version, locks, SDK, workflows and
controllers are intentionally reserved for the Mainchat/other phases; this
issue is the durable phase coordination record.

## Existing surfaces, not duplicates

- Existing Create Event / /lfg create and SkillEventEditor, existing
  Advanced Settings -> Participation, nested local question edit (leading *
  denotes required); Apply updates parent draft and original preview/confirm
  performs the sole existing create or update. No extra create request ID.
- Direct Join default primary controls unchanged. Application Required shown
  only when all nine exact management IDs and reviewed participationPolicy
  descriptor are present; only native one-time events. Existing members
  retained. Existing invitation picker switches Accept to Apply for opt-in
  invitations, and rechecks old callbacks. Public card changes Join to Apply
  in place, preserving event/occurrence marker and direct-card digest.
- Existing My Events entry/picker contains Applications, even for an applicant
  not yet registered. Private views use existing EventView actor/guild guard,
  ephemeral responses, explicit Preview/Confirm, stable request ID, withdrawal
  confirmation, current-owner paginated review, fresh revision checks, and
  existing resource reconciliation after admission. No new slash command,
  channel, bot, database, scheduler, public board or persistence engine.
- Host checks current public-event policy, trusted Discord caller and actual
  non-bot same-guild target on acceptance. Skill remains authoritative for
  private invite eligibility, revisions, capacity, membership, application
  state, and atomic writes. No response payload actor override.
- Existing private DM helper is shared by invitations and decision notices.
  Claim/result are transport-only, bound to the exact decision/recipient,
  expiration, and private delivery. A rejected/uncertain send never rolls
  back membership or triggers automatic resend; a pending untouched decision
  can be notified from Manage Applications. No application answers in public
  cards, channels, notifications, or unexpected-error logs. A Discord send
  acknowledgement is not proof the recipient read the message.
- Web is deliberately out of scope; generic Web management denies all
  application operations and opt-in config writes until reviewed Web UX and
  trusted transport policy. No changes to the separate Web repository.

## Validation / transfer

New offline adapter tests are in tests/test_event_applications_host.py.
Existing tests and snapshots remain unchanged. The Host's ordinary CI
exercises old Skill pairing/regression and synthetic adapter contracts.
It cannot prove an unpublished private Skill wheel is paired with this exact
Host. Mainchat must run exact installed-wheel integration on successor,
including two guilds, both entry points, direct and opt-in flows, stale controls,
full/competing approvals, actual private area access, invite revoke/reissue,
owner transfer, DMs disabled, resource recovery, and rollback. See Skill handoff.
Do not start Gateway, alter a tenant or publish artifacts as part of this PR.

Status until exact-head CI and independent source review pass:
PHASE_3_HOST_DRAFT_IN_PROGRESS. Once ready, mark implementation prepared;
the separate release / staging / production gates remain mandatory.
