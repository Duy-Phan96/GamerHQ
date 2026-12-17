# Events V2 — E1: event requests in the Host

Status: draft; no release or live acceptance. Owner approved on 2026-12-17,
independent review GO with conditions. Separate from membership/roster work
(#551, #608, #617). No merge before RC35 release or without owner approval.

## Member and Event Manager flow

1. Open Need Support and select **Talk to an Event Manager**. The modal
   **Plan a Recurring Event** asks for Game, Event title, Preferred day, time
   and timezone, Recurrence, and Event description. Cancel sends nothing.
2. Submit; **Open Request** links to the private request chat, or **Open Existing
   Request** opens the one already pending. A failed/uncertain creation reports
   the saved reservation instead of creating a duplicate channel.
3. Event Managers use **Claim Request**, **Request Changes** and **Close Request**.
   The applicant can close their own request; closure retains history and does
   not accept, reject or create an event. Staff can still use the existing
   support overview, recovery and reviewed deletion. Discuss changes or reasons
   for declining in the private chat; there is no separate acceptance workflow.
4. Event Manager may use the existing event creation workflow independently.
   No automatic event creation, ownership transfer, roster or XP change.

Need Support is the pilot entry rather than the event board, avoiding the
ongoing #617 work. If the owner customized the board, preserve those changes;
add/enable the Event Request action in Managed Messages or explicitly reset
the board to the new default. The older Create Event remains available.

## Level and spam policy

The current member's own read-only Progression management contract
`progression.member-status.v1` supplies the advisory level at request time.
If missing/unavailable, say so. Lower-level members may still discuss an idea;
the ticket is never an entitlement or a reservation for an event slot.
Proposed active series quotas: L10 = 1, L25 = 2, L50 = 3, L75 = 4, L100 = 5.
Series quota enforcement, approved exceptions, and level-loss policy belong
to E2, not this Host ticket pilot.

Exactly one non-closed request per guild/member (including uncertain creation),
regardless of support-ticket limit. Subsequent requests at least 24 hours apart
and at most three retained requests per rolling seven days. Existing reviewed
Staff permanent deletion can remove rate history; members cannot delete it.
User input is bounded and mentions are suppressed. No public notifications.

## Storage, privacy and recovery

Reuse support_tickets and ticket_audit with EVENT_REQUEST type. Title is subject,
structured fields and the advisory level are a bounded JSON description, no
schema migration, new tables, bulk mutation or Skill-private storage. The
existing transactional reservation and marker recovery prevent double submits
and repeated Discord creates after uncertain responses.

An existing owner-reviewed Event Manager application role (permissionless
and mapped by ID, never by name) is required before a new request can be opened.
The grant is only on the persisted typed channel (tenant, category binding,
channel ID and marker); requester, existing authorized Staff and Host retain
existing access. The role may view/read/send on open requests, view/read on
closed requests; no thread creation. It receives no support-category, logs,
other support ticket, application or Staff dashboard access. Existing owner
recovery and Staff deletion checks remain unchanged. Action authorization
rechecks membership and Event Manager role, including a current member fetch
before a request mutation. Member-role removal revokes access through Discord;
existing ticket reconciliation clears invalid assignments.

The team-recruitment inventory validation accepts only the exact existing
EVENT_REQUEST role overwrite, not an arbitrary private grant or marker copy.
Role remapping is blocked while any event request record exists, to prevent
leaving the old role's access behind. Owner review of existing request history
is needed before remapping; no automatic deletion/role assignment.

## Rollback note

Older Host versions do not recognize EVENT_REQUEST. Before any future rollback,
review private retained request channels and the typed records; do not silently
delete or reclassify them. A rollback is not tested or authorized by this PR.

## Acceptance

- CI on exact draft head: focused ticket and entry-binding regression plus
  the existing full Python test matrix. Local dependency availability is not
  a substitute for CI.
- After authorized merge/Stage deployment: open Need Support as a normal
  member; submit all five fields; try again, confirm same ticket; confirm
  private links, level/unavailable copy and no member pings.
- As mapped Event Manager, confirm visibility of only Event Request tickets
  (no Staff logs or support chats), claim, request changes, and close.
- As another regular member, confirm no visibility/action access; remove
  Event Manager role, confirm loss of access and assignment cleanup; restart
  and confirm same channel and pin. Verify support and application flows.
- Check low-level and unavailable Progression users; no event or slot created.
  Test invalid/missing role mapping and missing bot permissions without a
  duplicate/fallback public post. No Production or VPS operations in this PR.

E2: enforce event creation authority and active-series quotas in the proper
Skill contract; E3: organizer/ownership and Membership V2 integration after
#617; E4: Streamer-specific type; E5: calendar. All separately approved.
