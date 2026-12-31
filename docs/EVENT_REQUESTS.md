# Events V2: event requests and team-run events

Status: in development on `develop` (Events V2 + Streamer Hub package, target
Staging test by 2026-12-20). Based on #638 (E1), GO with conditions from the
independent review; conditions A1, A3 and A4 are done, A2 (rollback) is covered
by the Staging rollback check below.

## Owner decisions (2026-12-17)

- **The event team creates events.** Only the server owner, administrators
  (Administrator or Manage Server) and holders of the reviewed Event Manager role
  can create events. Members and streamers send a request instead.
  `/lfg creation-policy` (Manage Server) can switch back to *Everyone*.
- **Hosting by rank** (owner 2026-12-31, replaces "no level gate"): every member may
  request an event. From **Silver** the member hosts it: Silver 1, Gold 2, Platinum and
  higher 3 events at the same time (running events plus requests that wait). The event
  team confirms **every** event. See [Rank perks](skills/progression.md#rank-perks).
- **Recurring is encouraged.** The form recommends *Weekly*; *Every two weeks*,
  *Monthly* and *One-time* remain selectable.
- **Streamers fill in the same form** (titled *Request a Streamer Slot* for the
  🎥 Streamer role). Creating the event from the request makes the streamer its host. See [Streamer Hub](STREAMER_HUB.md).

## Member flow

1. **Create Event** in `#suggest-event` (or `/lfg create`): team members get the
   builder as before. Everyone else chooses what kind of event it is (Game Night, Tournament,
   Challenge, Beginner Session, Party & Social, Watch Party, Something Else) and gets the form.
   Need Support also shows **Create an Event** once the Event Manager role is set.
2. The form asks for Game, Event title, Preferred day/time/timezone, How often
   (select) and Event description. Cancel sends nothing.
3. A private request chat opens (or the existing one). Below Silver: one open request per member,
   24 h between requests, at most three per rolling week. From Silver the rank limit counts
   (Silver 1, Gold 2, Platinum 3), also as requests per day, and three times that per week.
4. The Event Manager uses **Claim Request**, **Request Changes**, **Create Event**
   and **Close Request**. **Create Event** opens the event builder prefilled with
   title, game, description, the requested weekday(s) for a weekly request, the requester as
   event member and the *Official Event* type when available. The team sets
   weekday/time (the requested time is shown to them, never put into the public
   description), previews and creates. Streamers and members from Silver become the
   host right then (public event) and get a message in the chat; if that fails, the team
   sees a note and uses **Assign Organizer**. Closing keeps the history.

The Create an Event controls stay hidden (and the redirect says so) while no
valid, permissionless, below-Host Event Manager role is mapped. **Production
note:** with the team-only default, map the Event Manager role
(`/applications configure`) when this ships, otherwise members can neither create
nor suggest events. Request text is bounded, mentions are suppressed, nothing is
posted publicly.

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

## Rollback note (review condition A2)

RC36 and older Hosts do not know the `EVENT_REQUEST` ticket type. Before the
Event Manager role is mapped, no request rows exist and a rollback is a plain
Host rollback. Once requests exist, an older Host may fail on them (audit
KeyError, raw JSON in the opening text, board validation of the saved
`EVENT_REQUEST` button). The older ACL repair is expected to revoke the Event
Manager grant rather than widen access, but that is not live evidence.

Check on Staging before Production activation (synthetic data only): create an
open, a claimed and a closed request plus a normal support ticket; roll the
Staging Host back to the current Production image, restart, confirm support
tickets still work and no request becomes visible to the wrong people; roll
forward again and confirm the same channels and history. If this fails, map the
Event Manager role in Production only after a compatible fallback is reviewed.
Never delete, convert or abandon request records to make a rollback pass.

## Acceptance (Staging)

- Member: **Create Event** asks for the kind of event; the form opens,
  *Weekly* is preselected; submit opens one private chat; a second click opens
  the same chat. No pings, no public post.
- Event Manager: sees only event request chats (no Staff logs or support chats),
  **Claim Request**, **Create Event** (prefilled builder, requester as member),
  **Close Request**. Admin and Event Manager still create events directly.
- Streamer role: form is titled *Request a Streamer Slot*; after creation the
  streamer is the host; the event appears in `#streamer-schedule`; the
  streamer can manage it under **My Events → Official Events**.
- Another member cannot see or use the request; removing the Event Manager role
  removes access; restart keeps channel and pin.

Deferred (only if real demand appears): Skill-level creation authority and
series quotas (E2), Membership V2 integration (E3, after #617), calendar view
beyond the weekly schedule (E5).
