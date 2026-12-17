# Event Membership — Host stage 1

Status: development candidate for [#551](https://github.com/Duy-Phan96/GamerHQ/issues/551).
Design: [PR #608](https://github.com/Duy-Phan96/GamerHQ/pull/608).
The first stage is a Host-only UX improvement using the existing
Event Manager 0.1.13 public contracts; it does not activate unified membership.

## Member journey

- Open **My Events** or `/lfg manage` and select a recurring event.
- **Skip Session** skips the displayed occurrence, keeping the existing event
  membership. **Join Session** registers for the occurrence under the existing
  admission policy; it does not create permanent membership.
- **Leave Event** opens a private confirmation to end your own membership.
  Alternatively, use `/lfg leave-event` in the event chat or select an eligible
  event from the private picker. This also supports existing one-time events
  and paused events subject to Skill policy.
- Confirm **Leave Event** or choose **Keep Membership**. The existing Skill
  handles revocation, future registration, normal owner succession, official
  organizer requirements and empty-event retirement. Past attendance stays.
- The Host reports Discord synchronization as pending until its existing
  reconciliation completes. Ask staff to review a pending result; do not
  recreate the event.

The new control requires the advertised `event-manager.leave-membership.v1`
contract. Older packages keep their existing controls; the new slash command
reports that a compatible update is required. Existing `/lfg join`,
`/lfg leave`, invitations, applications and player/organizer management retain
their existing semantics. The new picker includes only the actor's current
legacy event membership or eligible open session participation, never unrelated
public events, pending invitations, historical participation or events visible
solely because of administrator authority.

## Technical boundary

- `cogs/event_navigation.py` separates occurrence and membership actions,
  with read-only UI eligibility; `cogs/event_manager.py` provides the
  capability-gated entry and actor/guild-bound calls.
- `cogs/event_attendance.py` rechecks the current human, event ID, mode and
  reviewed revision before invoking the existing self-leave API. The payload
  contains only event ID and revision. The Skill authorizes and commits the
  mutation; the Host never modifies the roster directly. Stale or incompatible
  confirmations stop without retrying a mutation with a new revision.
- Existing records without a membership-mode marker are legacy. An explicitly
  non-legacy/unknown marker is not supported by this stage's membership view
  or confirmation; this is not a full future-mode guard for all entry points.
  Existing invitation/transport paths remain legacy.
- No new storage, migration, permission, package pin or network endpoint.
  No changes to attendance/XP evidence, Say Thanks, event voice or the
  Event Manager Skill. The old self-leave continuation and ACL reconciliation
  are reused; live Discord access verification remains a separate acceptance
  gate. No production deployment is implied.

## Offline and Staging acceptance

From the repository root, with the normal development dependencies:

```sh
python -m pytest -q tests/test_event_membership_host.py tests/test_event_skill_discord.py tests/test_event_applications_host.py tests/test_event_host_transfer_notice.py tests/test_event_invitation_continuation.py tests/test_public_event_cards.py tests/test_my_event_channels.py
```

Test the two recurring actions separately, older package capability detection,
private picker filtering, current member/guild binding, stale revision,
incompatible mode, cancellation and Skill conflict without retry; check
existing invitation, application, host-transfer and public-card behavior.

For separately approved Staging acceptance, use two ordinary members on a
recurring public and a private event. Skip a session; verify future membership
and chat access remain. Leave on the next confirmation; verify only the leaving
member's access is removed and existing attendance is intact. Check a paused
event, ordinary host succession, official organizer rejection where applicable,
a stale confirmation and an unavailable-member case. Confirm pending Discord
synchronization is not reported as complete.

## Remaining scope

Unified roster, direct join/add/remove, frozen invitations for the new mode,
migration, capacity and effective ACL verification require the separately
reviewed Skill contracts and gates from #608. Stage 1 does not implement these,
does not rewrite legacy records and does not resolve the Say Thanks revocation
race.
