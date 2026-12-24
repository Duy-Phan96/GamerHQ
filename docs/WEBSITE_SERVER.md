# Public website on the GamerHQ server

The website (`gamerhq-web`, [gamerhq.app](https://gamerhq.app)) runs as its own container
next to the bot, once for Staging and once for Production. This repository owns its place
on the server (`deploy/website/`); the website repository owns the application and its
releases. Refs #166.

```text
Production: visitor → Caddy (HTTPS, ports 80/443) → website → bot's Compose network → public API :8081
Staging:    owner's SSH tunnel → 127.0.0.1:13100 → website → gamerhq-staging-private → public API :8081
```

- `compose.yaml` of the bot stays unchanged, so the
  [Production release](PRODUCTION_RELEASE_BUTTON.md) keeps working. The website joins the
  existing network `app_default`; the bot is `gamerhq-bot` there and publishes no port.
- Staging lives in the rootless Staging daemon and is never public. The automatic Staging
  update reuses the bot's Compose files, so the connection survives every update.
- Caddy cannot reach the bot, only the website. The website has no access to a database,
  a bot's settings or the Docker socket.
- Read-only containers as UID 1001. Limits: Production 384 MB and 0.75 CPU, Staging
  256 MB and 0.5 CPU, Caddy 128 MB.
- SELinux stays on. Only the Caddyfile is mounted, with a private label (`:Z`).
- No access log: visitor addresses are not stored.
- Caddy removes the `Authorization` header, except under `/api/app/v1/`: the mobile app
  signs in with it there.
- No database migration.

## Who does what (owner rules, 2026-12-23)

- This project: code, merges, website releases. Every release goes to Staging first;
  the server refuses a Production release of any other version.
- "Server Maintenance": runs the server steps below after the owner passed them on.
- Owner: tests on Staging, starts website releases, clicks **Approve and deploy** for bot
  releases, enters the GitHub secret and the legal notice details.

## Files

| File in `deploy/website/` | On the server |
| --- | --- |
| `bot-api-staging.sh`, `bot-api-production.sh` | run by hand: switch the public API on or off |
| `sign-in.sh` | run by hand: switch the sign-in with Discord on or off |
| `install.sh` | run by hand: account, SSH key, files |
| `gamerhq-web-release.sh` | `/usr/local/sbin/gamerhq-web-release` |
| `compose.staging.yaml` | `/opt/gamerhq-web-staging/compose.yaml` |
| `compose.yaml`, `Caddyfile` | `/opt/gamerhq-web/` |
| generated | `/etc/gamerhq-web-staging/` and `/etc/gamerhq-web/`: secrets and settings, never in Git or a chat |

## Setup, in this order (root on the server)

`COMMIT` is a reviewed commit of this repository; the scripts are downloaded from exactly
that commit.

Staging:

1. `develop` with the public API ([public-api.md](public-api.md)) runs on Staging.
2. `bot-api-staging.sh enable`: restarts the Staging bot once and asks the API from a
   second container. Expect `STAGING_API_ENABLED`; otherwise the old settings are restored.
3. `install.sh COMMIT`: expect `WEB_INSTALLED`. The owner puts the printed block into the
   secret named in the website repository's release guide. It is shown once.
4. Website release to Staging from the website repository. Expect `WEB_ACTIVE target=staging`.
5. The owner tests: `ssh -N -L 13100:127.0.0.1:13100 gamerhq`, then
   <http://localhost:13100> in Chrome, Edge or Firefox.

### Sign-in with Discord

Optional, per target, after the steps above. Staging and Production use their own bot
application and therefore different values.

1. Owner: open the application in the [Discord Developer Portal](https://discord.com/developers/applications)
   → **OAuth2** → **Redirects** and save the address for the target:
   `http://localhost:13100/api/auth/discord/callback` (Staging) or
   `https://gamerhq.app/api/auth/discord/callback` (Production).
2. `sign-in.sh TARGET enable`: asks for the application ID and the client secret, checks
   both with Discord, then restarts that bot and that website once. Expect
   `SIGN_IN_ENABLED`; otherwise the previous settings return.
3. Test: open `/me`, sign in and compare with **My Progression**.
4. `sign-in.sh TARGET edit-on`: members may also change their own profile, join events and
   send requests. Needs a bot and a website version with these features. Expect `PROFILE_EDIT_ENABLED`; `edit-off` goes back
   to looking only.

**Reset Secret** in the portal invalidates the old client secret; the bot's token is a
different value and stays valid. The secret is stored in `site.env` of the target only.

### Production

After the owner accepted Staging:

6. A bot release with the public API is live (workflow **Production release**).
7. `bot-api-production.sh enable`: same image, one restart, no database change. Expect
   `BOT_API_ENABLED`; if anything fails, `.env` is restored.
8. `install.sh COMMIT --settings`: the owner enters the legal notice details
   (phone and tax number are optional).
9. Website release to Production. Expect `WEB_ACTIVE target=production`. Still not public.
10. Provider firewall: ports 80 and 443 (TCP) and 443 (UDP) open.
11. DNS: `gamerhq.app` and `www.gamerhq.app` point to the server.
12. `sudo /usr/local/sbin/gamerhq-web-release production go-live`: checks DNS, legal pages and free ports, starts
    Caddy and waits for a valid certificate. Expect `WEB_PUBLIC`. Otherwise it closes again.

## Afterwards

`TARGET` is `staging` or `production`.

Use the full path: `sudo` on this server does not search `/usr/local/sbin`.

| Command (root) | Effect |
| --- | --- |
| `sudo /usr/local/sbin/gamerhq-web-release TARGET status` | reads only: versions, health, free disk and memory |
| `sudo /usr/local/sbin/gamerhq-web-release TARGET rollback` | previous website version |
| `sudo /usr/local/sbin/gamerhq-web-release TARGET apply-settings` | restart with changed settings files |
| `sudo /usr/local/sbin/gamerhq-web-release production take-down` | close the site to the public, bot untouched |
| `sign-in.sh TARGET status` / `disable` | reads only / sign-in off (restarts that bot and website once) |
| `bot-api-TARGET.sh disable` | API off, secret removed (restarts that bot once) |
| `install.sh COMMIT --uninstall` | remove both websites, account and key |

A new website version that is not healthy is replaced by the previous one automatically.
`bot-api-production.sh` and a bot release use the same maintenance lock and cannot overlap;
`bot-api-staging.sh` waits for a running Staging update. If a script reports
`RECOVERY_REQUIRED`: repeat nothing, tell the owner at once.

## Checked and not checked

Rehearsed on a disposable machine with Docker 29, the bot image with a stand-in for
Discord, and the real website image: both connections on and off, restore after a failing
bot, installation with a real SSH login, Staging before Production, wrong checksum, wrong
commit, an archive carrying the bot's tag, unhealthy version, rollback, redirects and HTTPS
with a local certificate.

Confirmed on the real server by the owner on 2026-12-23, Staging only: installation, website
release, SELinux enforcing without a denial, sign-in with Discord, `edit-on` and saving a profile.
**Not checked yet:** rollback on the real server, the provider firewall and a real certificate.
