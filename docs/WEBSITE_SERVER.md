# Public website on the production server

The website (`gamerhq-web`, [gamerhq.app](https://gamerhq.app)) runs as its own container
next to the bot. This repository owns its place on the server (`deploy/website/`); the
website repository owns the application and starts its own releases. Refs #166.

```text
Visitor → Caddy (HTTPS, ports 80/443) → website → bot's Compose network → public API :8081
```

- `compose.yaml` of the bot stays unchanged, so the
  [Production release](PRODUCTION_RELEASE_BUTTON.md) keeps working. The website joins the
  existing network `app_default`; the bot is `gamerhq-bot` there and publishes no port.
- Caddy cannot reach the bot, only the website. The website has no access to the
  database, the bot's `.env` or the Docker socket.
- The website runs read-only as UID 1001 with at most 384 MB memory and 0.75 CPU.
- SELinux stays on. Only the Caddyfile is mounted, with a private label (`:Z`).
- No access log: visitor addresses are not stored.
- No database migration.

## Files

| File in `deploy/website/` | On the server |
| --- | --- |
| `bot-api.sh` | run once by the owner: switches the public API on or off |
| `install.sh` | run once by the owner: account, SSH key, files |
| `gamerhq-web-release.sh` | `/usr/local/sbin/gamerhq-web-release` |
| `compose.yaml`, `Caddyfile` | `/opt/gamerhq-web/` |
| generated | `/etc/gamerhq-web/bot-api.env` (secret), `/etc/gamerhq-web/site.env` (legal notice), both root only |

## Setup, in this order (owner, root on the new server)

Every step needs the owner's go. `COMMIT` is a reviewed commit of this repository on
`main`; the scripts are downloaded from exactly that commit.

1. A bot release with the public API ([public-api.md](public-api.md)) is live.
2. `bot-api.sh enable`: writes the settings, restarts the bot once (same image), asks
   the API from a second container and restores `.env` if anything fails. Expect
   `BOT_API_ENABLED`.
3. `install.sh COMMIT`: expect `WEB_INSTALLED`. Paste the printed block into the secret
   named in the website repository's release guide. It is shown once; never into a chat.
4. `install.sh COMMIT --settings`: asks for the legal notice details.
5. First website release from the website repository. Expect `WEB_ACTIVE`. Still not public.
6. DNS: `gamerhq.app` and `www.gamerhq.app` point to the new server.
7. `gamerhq-web-release go-live`: checks DNS, legal pages and free ports, starts Caddy
   and waits for a valid certificate. Expect `WEB_PUBLIC`. Otherwise it closes again.

## Afterwards

| Command (root) | Effect |
| --- | --- |
| `gamerhq-web-release status` | versions, health, free disk and memory |
| `gamerhq-web-release rollback` | previous website version |
| `gamerhq-web-release apply-settings` | restart with changed files in `/etc/gamerhq-web` |
| `gamerhq-web-release take-down` | close the site to the public, bot untouched |
| `bot-api.sh disable` | API off, secret removed (restarts the bot once) |
| `install.sh COMMIT --uninstall` | remove website, account and key |

A new website version that is not healthy is replaced by the previous one automatically.
Do not run `bot-api.sh` during a bot release; both use the same maintenance lock.
`docker compose down` of the bot reports that its network is still in use; that is harmless.

## Checked and not checked

Rehearsed on a disposable machine with Docker 29, the bot image with a stand-in for
Discord, and the real website image: enable, disable, restore after a failing bot,
installation with a real SSH login, release, wrong checksum, wrong commit, an archive
carrying the bot's tag, unhealthy version, rollback, redirects and HTTPS with a local
certificate. **Not checked:** AlmaLinux 9 with SELinux enforcing, the provider firewall and
a real certificate. These are checked in steps 2 to 7.
