# GamerHQ Host Web API V1

The Host Web API is a thin authenticated transport over
`GamerHQWebPlatformService`. It does not own Skill state, configuration, or a
second database.

The public website uses a different, read-only listener: [public-api.md](public-api.md).

New to GamerHQ? Read the [platform overview](PLATFORM_OVERVIEW.md) first: it explains
the product, the data and what this API does not cover yet.

## Boundary

```text
gamerhq-web / trusted BFF
        ↓ Bearer service secret
GamerHQ Host Web API V1
        ↓
GamerHQWebPlatformService
        ↓
Skill Runtime / Management APIs
```

The browser must not call this listener directly. The gateway does not enable CORS; browser-facing access belongs in the trusted BFF.

## Safe defaults

The transport is disabled by default and binds to `127.0.0.1:8080` when
enabled. Keep the loopback binding when gamerhq-web/BFF is deployed on the same
host.

Required configuration when enabled:

```text
GAMERHQ_WEB_API_ENABLED=true
GAMERHQ_WEB_API_HOST=127.0.0.1
GAMERHQ_WEB_API_PORT=8080
GAMERHQ_WEB_API_SECRET=<long random server-to-server secret>
```

The shared secret must be at least 32 characters and must never be exposed to
browser code.

## Trusted request headers

Every request requires:

```http
Authorization: Bearer <GAMERHQ_WEB_API_SECRET>
```

The BFF supplies the Discord guild IDs already authorized for the signed-in
session:

```http
X-GamerHQ-Authorized-Guild-Ids: 123456789,987654321
```

This header is trusted only because the request itself is authenticated as the
server-side BFF. The browser must never be allowed to set or forward this value
directly to the Host API.

For actions of a signed-in person the BFF also sends their Discord user ID:

```http
X-GamerHQ-Actor-Id: 123456789
```

The Host checks that this person is a member of the server and, for everything except
the member event contracts below, that they may manage it. Without the header a call
counts as a trusted service call, so the BFF must always send it for browser requests
and must never copy it from the browser.

### Contracts an ordinary member may call

`event-manager.my-events.v1`, `event-manager.attendance-plan.v1`,
`event-manager.attendance-save.v1`, `event-manager.invitations.v1` and
`event-manager.invite-response.v1`. All other contracts need a server manager. Event
voice, reminders, invitation delivery, lobbies, applications, official events,
completion, Say Thanks and the achievement catalogue setup are Discord-only and
answer `403` with the code `guild_forbidden` (`hosts/gamerhq/web_platform.py`).

## V1 routes

- `GET /api/v1/me/servers`
- `GET /api/v1/servers/{guildId}/skills`
- `GET /api/v1/servers/{guildId}/skills/{skillId}`
- `GET /api/v1/servers/{guildId}/skills/{skillId}/management-schema`
- `GET /api/v1/servers/{guildId}/skills/{skillId}/deployments`
- `POST /api/v1/servers/{guildId}/skills/{skillId}/install`
- `GET /api/v1/servers/{guildId}/resources/channels`
- `GET /api/v1/servers/{guildId}/resources/roles`
- `POST /api/v1/servers/{guildId}/skills/{skillId}/management/{contractId}`
- `PUT /api/v1/servers/{guildId}/skills/{skillId}/enabled`

The response shapes mirror the existing transport-neutral web platform service.

## Error envelope

Transport errors use:

```json
{
  "code": "machine_readable_code",
  "message": "user-safe message"
}
```

The gateway does not expose private Skill exceptions.

## Deployment note

No public port is required for the first same-host integration. If the web BFF
is later deployed on a different machine, add a private network or TLS-authenticated
reverse proxy rather than exposing this administrative listener directly to the
internet.


## Discord resource options

The trusted web BFF can load read-only server resources for generic
`discord_channel` and `discord_role` Management UI fields:

- `GET /api/v1/servers/{guildId}/resources/channels`
- `GET /api/v1/servers/{guildId}/resources/roles`

These routes use the same server-side guild authorization as every other Host
Web API operation.

Channel items expose:

- `id`
- `name`
- `kind`
- `position`
- `categoryId`
- `categoryName`

Role items expose:

- `id`
- `name`
- `position`
- `managed`
- `isDefault`

These endpoints are read-only presentation resources. They do not replace
Skill-side validation. A Skill remains authoritative about whether a selected
channel or role is valid for its operation.


## Guild Skill installation

Host package presence and guild installation are separate lifecycle states.

A package may be present in the host Runtime registry but not yet added to a
specific Discord server.

Add a host-available Skill to one authorized guild with:

`POST /api/v1/servers/{guildId}/skills/{skillId}/install`

The operation is idempotent.

It creates/updates host-owned per-guild lifecycle state with:

- `installed=true`
- `enabled=false` for a new installation

Installation does not automatically enable the Skill and does not execute Skill
lifecycle code.

For backward compatibility, the existing enable path still marks a Skill as
installed when older Discord management flows enable it directly. This
compatibility behavior is transitional until every client has an explicit
review/add flow.

The host cannot dynamically download arbitrary Marketplace code through this
endpoint. The Skill package must already be installed and registered in the
host deployment. Marketplace package deployment/orchestration remains a
separate platform concern.


### Management-before-enable

An installed Skill may expose its Management APIs while still disabled.

This intentionally supports:

`Review capabilities → Add → Configure → Enable`

Only the management router uses guild installation availability. Runtime
execution, Scheduler delivery, events and lifecycle start behavior remain gated
by Skill enablement.

This separation allows safe configuration before a Skill begins operating.


## Configured lifecycle state

`configured` is an authoritative per-guild Skill lifecycle state. It is not
inferred from whether a Skill merely exposes Management APIs.

New Add-to-Server installations begin with:

- `installed=true`
- `configured=false`
- `enabled=false`

Successful mutating Management UI contracts mark the Skill configured. Read-only
and preview/validation contracts do not.

For Management UI Schema V1, configuration mutations include:

- the schema's top-level write contract;
- collection create;
- collection update;
- collection pause/resume (`set-active`);
- collection delete.

Existing lifecycle rows migrate as configured to preserve deployed server
behavior. Enablement remains independent from configuration.
