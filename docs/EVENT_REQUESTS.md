# Events V2 — E1: event requests in the Host

Status: draft; no release or live acceptance. Owner approved on 2026-12-17,
independent review GO with conditions. Separate from membership/roster work
(#551, #608, #617). No merge before RC35 release or without owner approval.

## Member and Event Manager flow

1. When event requests are enabled by a valid reviewed Event Manager role,
   open Need Support and select **Talk to an Event Manager**. The modal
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
the board to the new default. The button and default invitation text are hidden
while no valid permissionless, below-Host Event Manager role is mapped. Custom
button settings are retained while its live control is hidden. Existing custom
text is preserved. The older Create Event remains available.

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
The owner can remap the Event Manager role with the existing reviewed
`/applications configure` workflow. Before committing a changed mapping,
the Host checks fresh channel identity, removes the previous dedicated role's
exact grant on open and closed request chats and verifies revocation via a
fresh inventory. Only then may it save the new mapping and reconcile those
tickets; no role is assigned to members, and no channels or history are deleted.
If inventory, an unresolved open reservation, a grant or its revocation cannot
be verified, the remap is refused; the previous mapping stays in place. Resolve
the reservation through existing owner-reviewed recovery before retrying.
If the old role no longer exists in a fresh role inventory, its ID cannot grant
access. A failed post-commit refresh needs review/retry; old grants were already
revoked. Role permission and hierarchy changes trigger reconciliation.

## Rollback note

**Integration gate A2 — BLOCKED pending separately authorized Staging rollback
acceptance.** RC35 does not recognize EVENT_REQUEST. The independent review
([#638](https://github.com/Duy-Phan96/GamerHQ/pull/638#issuecomment-7814465839))
identified possible audit KeyError on membership/assignment changes, raw JSON
in older opening text, and old managed-board validation rejecting a saved
EVENT_REQUEST action (including a customized board). The old ACL reconciliation
is expected to revoke the Event Manager grant rather than expose the tickets,
but this is not live evidence. Do not silently delete, convert or abandon
request records, overwrite customizations, or treat a backup restore as a
successful functional rollback.

Separate release-owner test (synthetic Staging data only, before integration):
1. Record the exact RC35 baseline and approved restorable snapshots. Using an
   isolated E1 candidate, create one open, assigned and one closed request;
   retain a normal support ticket, an application and a customized Need Support
   board containing EVENT_REQUEST. Record IDs, content, status and ACL evidence.
2. Execute the protected rollback to the exact RC35 candidate with retained
   request state. Exercise restart/recovery, member-role removal, request
   assignee cleanup, normal support creation, application access and board
   refresh. Verify no unknown-type exception, no raw request JSON publication,
   no unauthorized private access, and working non-event controls.
3. Restore E1 through the approved procedure. Confirm the same ticket/channel/
   message IDs and history, non-event workflows and least-privilege ACLs.
4. Record the exact versions, test results and restoration evidence in #638.
   If a check fails, keep integration blocked; separately review a compatible
   fallback Host or a non-destructive rollback strategy. No RC35, Staging,
   Production or live Discord actions are authorized by this PR.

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
  Confirm the action stays hidden before a valid mapping, even on a customized
  board; validate a remap with open and closed requests and a failed revoke.
  Configure the intended role in Production only after separately authorized
  release acceptance. Test invalid/missing role mapping and missing bot permissions without a
  duplicate/fallback public post. No Production or VPS operations in this PR.

E2: enforce event creation authority and active-series quotas in the proper
Skill contract; E3: organizer/ownership and Membership V2 integration after
#617; E4: Streamer-specific type; E5: calendar. All separately approved.
