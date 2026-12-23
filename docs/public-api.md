# Read-only API for the public website

`hosts/gamerhq/public_api.py` serves the public website (`gamerhq-web`). It is a
separate listener from the [Host Web API](web-api.md), which is administrative and can
write. The two share no port, secret or route.

```text
Browser → gamerhq-web server → private network → GamerHQ public API
```

The browser never calls this API. The website server holds the secret and caches answers.

## Configuration

Disabled by default. Restart the bot after a change.

| Variable | Meaning |
| --- | --- |
| `GAMERHQ_PUBLIC_API_ENABLED` | `true` starts the listener |
| `GAMERHQ_PUBLIC_API_HOST` | Bind address, default `127.0.0.1` |
| `GAMERHQ_PUBLIC_API_PORT` | Port, default `8081` |
| `GAMERHQ_PUBLIC_API_SECRET` | 32+ random characters, different from `GAMERHQ_WEB_API_SECRET` |
| `GAMERHQ_PUBLIC_API_CLIENT_ID` | Application ID of the website's Discord sign-in, set by `deploy/website/sign-in.sh`. Empty: `/public/v1/me` does not exist |

Do not publish the port to the internet. In a container, loopback is only reachable from
inside that container. The owner switches the API on with `deploy/website/bot-api-staging.sh`
or `bot-api-production.sh`, which set all values and test the private connection: [WEBSITE_SERVER.md](WEBSITE_SERVER.md).

## Routes

Every request needs `Authorization: Bearer <GAMERHQ_PUBLIC_API_SECRET>`. Only GET and
HEAD exist. All data belongs to the server in `GUILD_ID`. Answers are cached for 30 seconds.

`GET /public/v1/events`: public sessions of the next 14 days, the same list as
`#event-calendar`. `available` is `false` while the Event Manager is not running events.

```json
{
  "available": true,
  "days": 14,
  "events": [
    {
      "title": "Friday Night",
      "game": "Rocket League",
      "startsAt": "2027-01-08T19:00:00Z",
      "players": 5,
      "capacity": 8,
      "recurring": true,
      "official": true,
      "streamer": false
    }
  ]
}
```

`game` and `capacity` can be `null`.

`GET /public/v1/games`: games members can currently choose, sorted by name.

```json
{"games": [{"name": "Minecraft", "tags": ["Sandbox", "Survival"]}]}
```

`GET /public/v1/me`: the signed-in member's own progress, the same numbers as
**My Progression**. Also needs `X-Discord-Access-Token`, the token from the member's
sign-in on the website (scope `identify`). The bot asks Discord whose token it is and
refuses tokens of other applications. There is no way to ask for another member, and
the website secret alone reads nobody's progress. Not cached.

```json
{
  "member": true,
  "level": 13,
  "totalXp": 9200,
  "levelXp": 200,
  "levelXpNeeded": 1300,
  "rank": {"name": "Gold III", "level": 13},
  "nextRank": {"name": "Gold II", "level": 15},
  "sources": [{"label": "🎙️ Voice", "xp": 6000}],
  "achievements": [{"name": "First Steps", "times": 1}]
}
```

`{"member": false}` means the person is not in the server. `levelXpNeeded` is `null` at
the maximum level, `rank` and `nextRank` can be `null`.

`GET /public/v1/leaderboard`: up to 100 members, highest total XP first. Only current
members who chose **My Progression → Show Me on the Website** and confirmed.

```json
{"entries": [{"name": "Example", "level": 13, "rank": "Gold III", "totalXp": 9200}]}
```

`GET /public/v1/streamers`: streamer cards, sorted by name. Only current members with the
Streamer role who pressed **Card on Website** in the pinned `#streamer-lounge` post and confirmed.

```json
{"streamers": [{"name": "Example", "link": "https://twitch.tv/example", "games": "Rocket League", "when": "Wed, 8 PM CET", "about": "Relaxed ranked games."}]}
```

Errors use `{"code", "message"}`: `401 unauthorized` (website secret),
`403 sign_in_required` (member token), `503 unavailable`.

## Privacy rule

Add a field only if every visitor of the website may see it. Member IDs,
Discord channel, message and event IDs, private events and the names of participants or
hosts stay out. `/public/v1/me` is the exception: it answers only the member it is about.

Member names appear only on the leaderboard and on streamer cards, and only with the
member's own consent for the website (owner 2026-12-22). Each of the two is a separate
choice, and both are separate from what is visible inside Discord. Consent is stored in the
settings `website_consent:leaderboard:<guild>` and `website_consent:streamer:<guild>` as
member ID and join time, so it ends when the member leaves, also after a rejoin.

The **Card on Website** button appears in the pinned `#streamer-lounge` post once it is refreshed with
**Apply Template** while the public API is on.
