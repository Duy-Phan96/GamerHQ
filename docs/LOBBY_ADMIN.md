# Private lobby administration

Use `/server manage` → **Lobby Admin** → **Confirm Admin Channel** to create or
update **📋・lobby-admin** in the existing private STAFF category. This is an
explicit setup action: startup never creates channels or replacement boards.
The normal setup/repair inventory is unchanged; this optional admin channel is
owned and maintained by the Lobby Admin entry in Server Management.

Only the guild owner, members with the Discord **Administrator** permission,
and GamerHQ may read the channel. A generic staff/moderator role is not sufficient.
Setup keeps stored channel IDs, never adopts an unknown channel by name alone,
and stops on ambiguity or changed resources. An uncertain creation is reserved
in SQLite for manual review instead of creating a duplicate on retry.

The pinned board displays up to six events and opens a paginated private list
for all remaining events. It shows event title, host, start, public/private flag,
participant count and cached voice occupancy. Both public and private events
are included, scoped to this guild. Invite codes, tokens, notes and chat content
are never copied to the overview or operational log. The board checks for changes
every 60 seconds; unchanged state does not trigger another Discord edit. All
member-facing role selectors and event builders keep their current behavior.

Select an open event, review the effects, then use **Confirm Close Event**.
Membership and administrator rights are rechecked before execution. Confirmations
are bound to the actor, guild, event fingerprint and a two-minute timeout. Changed
or already closed events are rejected. Closure uses the existing `lfg_events`
state and is an explicit administrative exception; normal `/lfg manage` remains
creator-only. Admins do not impersonate the host.

Closure marks the event cancelled, disables its event invitation and expires
pending time proposals atomically. An audit record containing administrator ID,
event ID and timestamp is stored in SQLite in the same transaction. A compact
Server Log entry records the action without copying private event details.

## Safe cleanup

An occupied event voice is retained, together with its private event chat. The
closed event remains listed as awaiting cleanup. Once the voice is empty, the
existing event cleanup handles its tracked resources. Unknown/unavailable voice
state or a Discord error must not be treated as an empty room. Shared LFG/game
channels are not deleted. Public event cards retain the existing 24-hour terminal
history window. Event records and the administrative audit remain in SQLite.

No deployment, bot login, existing lobby closure or live Discord cleanup is part
of implementing or testing this feature. Test via pytest with temporary databases
as described in [Development workflow](DEVELOPMENT_WORKFLOW.md).


## Native Event Manager moderator panel (Event Experience Patch)

When the compatible successor Skill is installed and owns events, an administrator
can use the existing **Lobby Admin** setup → **Moderator Lobby Admin** →
**Publish Moderator Panel**. This publishes a separate generic button in the
already reviewed mapped **mod-commands** channel. The existing admin-only
lobby-admin channel, message history and all legacy setup/close functions stay
unchanged. No channel creation, role assignment or permission overwrite occurs.
The owner/admin must preview and confirm the exact current role and channel
binding; missing permissions or mappings stop setup instead of broadening access.

The button opens a private paginated view of public nonofficial active lobbies
with name, date, session state and registration count/capacity only. Select an
eligible session, enter a reason, review and confirm within two minutes. The
Skill verifies current reviewed moderator authority and revisions at each
operation and records closure and audit atomically. No legacy SQL or impersonation.
Only the selected occurrence is cancelled, not the event series or text history.
Occupied/unknown voice is retained by the existing resource lifecycle.
Setup is owner/admin only; moderators gain no additional server permissions.
Private and official moderation, and any change to the original admin channel ACL,
remain outside this delegated scope. Existing role mapping and accepted staff
access are preserved. No production setup or activation is authorized here.

The generic reason modal does not reveal event details and opens without a Discord
role-inventory round trip; its submit checks current Skill authority before the
preview, and confirmation checks it again. Opening the panel or paging likewise
requires fresh authority. Panel publication requires the current Host's existing
View Channel, Read Message History, Send Messages and Manage Messages on the mapped
channel; those checks are read-only and do not add a role or Core install grant.

Closing an already existing public lobby is a recovery action, not permission to
publish new public events. The Host still requires an active compatible Skill
and its existing recovery health gate; an owner disabling new public publication
does not itself prevent an authorized closure. If card synchronization cannot
complete, the saved closure remains and normal recovery continues.
