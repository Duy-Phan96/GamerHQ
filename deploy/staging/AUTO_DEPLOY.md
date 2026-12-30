# Automatic Staging updates from `develop`

Owner decision 2026-12-16: Staging follows every `develop` head with green CI,
without a click per update. One root command installs it; afterwards a systemd
timer on the VPS does the work. It replaces the per-RC controller generations
(`enroll_staging_rcNN.py`, `staging-rcNN-pilot-*.yml`) for routine updates.

## How one run works (every 3 minutes)

1. Read the running `gamerhq-staging-bot` container in the rootless Staging
   daemon. An unhealthy bot is left alone (`HOST_NOT_HEALTHY`),
   except after a server restart ([below](#after-a-server-restart)).
2. Ask the public GitHub API for the `develop` head. It is a candidate only when
   all required checks (`staging-web`, `staging-access`, `staging-rhel`,
   `test (3.12)`, `test (3.14)`) succeeded on that exact commit.
3. Download that commit and build `deploy/staging/Dockerfile.auto-overlay` on
   top of the active image. All Python packages stay byte-identical unless:
   - `requirements-skills.lock` changed: the public Skill pins are installed
     (`pip --no-deps`, URLs pinned by commit or `#sha256`);
   - `deploy/staging/private-skills.json` pins a version that is not installed:
     the wheel must match the pinned SHA-256 (see below).
   Each build adds about 20 layers. When the active image has more than 40
   layers it is first flattened into one layer (`docker export` → `docker
   import`, Env/WorkingDir/User/Cmd kept, tag `gamerhq-staging-auto:flat`),
   because too many stacked layers make overlayfs fail with `mount options is
   too long` (2026-12-20). Rollback still uses the image that ran before.
   A change to `requirements.txt` or `requirements.lock` stops with
   `BASE_DEPENDENCIES_CHANGED`; that needs an owner-built base image.
4. Probe offline (`--network none`): `BUILD_COMMIT`, `pip check`, all sources
   compile, no Skill disappeared, private pins installed.
5. Stop the bot, snapshot `/app/runtime/data` (all tenant databases, last five
   kept in `/var/lib/gamerhq-staging-auto-deploy/snapshots`), start the
   candidate with the same Compose files and wait for Docker health and
   `tools.container_health`.
6. If the candidate is not healthy: restore the snapshot, start the previous
   image and verify it (`ROLLED_BACK`, that commit is skipped from then on). If
   that fails too, the updater latches `RECOVERY_REQUIRED` and does nothing
   until the owner runs `clear-recovery`.

Build failures keep the old bot running and are retried at most three times per
commit. Production (`/opt/gamerhq`, its Docker daemon and data) is never touched:
the service runs as `gamerhq-staging-bridge` and those paths are inaccessible.

## After a server restart

The first run starts 5 minutes after the restart and brings Staging back:

- **Containers that were running** start again: the bot first
  (`STARTED_AFTER_RESTART`), then `gamerhq-translator` and `gamerhq-web-staging`
  (`companions` in the configuration). At most three tries per container and
  restart. A failing website or translator never blocks the bot. If Docker
  cannot start a container any more (2026-12-29: `container with given ID already
  exists`), it is created again from its own Compose files with the same image;
  the translator was not created by Compose and is only logged.
- **Containers stopped on purpose** more than 10 minutes before the restart, or
  at any time after it, stay off. To keep Staging off across a restart, run
  `pause`; the updater then starts nothing.
- **An interrupted update** is finished. The updater notes each step under
  `pending` in its state: a new version that was already starting is checked and
  recorded (`DEPLOYED`) or rolled back with its snapshot (`ROLLED_BACK`); before
  that point the old version starts again (`INTERRUPTED_UPDATE_REVERTED`) and
  the next run repeats the update.

Docker's own restart policy is not enough here: on 2026-12-29 the website had
`unless-stopped` and Docker still failed to start it at boot (exit 128), and it
does not know about half-finished updates.

## Time from merge to Staging

Measured 2026-12-23/24: CI on `develop` 15 to 29 minutes (serial `pytest` alone
14 to 22), then up to 10 minutes until the timer looked, then build and restart.
Since then CI runs the tests in parallel with temporary databases in RAM, and
the timer runs every 3 minutes. Do not go below 3 minutes: the updater reads the
public GitHub API without a token (60 requests/hour per address, up to two per
run). A merge cancels the running CI of the previous `develop` head, so merge
finished PRs together rather than a few minutes apart.

## Install (one root command)

The command is generated per installer commit (the SHA-256 of the installer is
part of it). It downloads `deploy/staging/install-auto-deploy.sh` from that exact
commit, checks it, and the installer checks the updater against its pinned
SHA-256 before installing:

```bash
C=<commit>; curl -fsSLo /root/install-auto-deploy.sh \
  "https://raw.githubusercontent.com/Duy-Phan96/GamerHQ/$C/deploy/staging/install-auto-deploy.sh" \
  && echo "<installer sha256>  /root/install-auto-deploy.sh" | sha256sum -c - \
  && bash /root/install-auto-deploy.sh "$C"
```

Success prints `AUTO_DEPLOY_INSTALLED`. Re-running with a newer commit updates
the updater; configuration and state are kept. `--uninstall` as second argument
removes timer, service and wrapper.

## Operate (as root)

| Command | Effect |
| --- | --- |
| `gamerhq-staging-auto-deploy status` | deployed commit/image, previous image, last result |
| `journalctl -u gamerhq-staging-auto-deploy -n 50` | log of the last runs |
| `systemctl start gamerhq-staging-auto-deploy` | run now instead of waiting |
| `gamerhq-staging-auto-deploy pause` / `resume` | stop or resume automatic updates |
| `gamerhq-staging-auto-deploy retry` | retry a skipped/failed head once more |
| `gamerhq-staging-auto-deploy clear-recovery` | after a manual fix of `RECOVERY_REQUIRED` |

## Private Skill wheels

`deploy/staging/private-skills.json` pins private Skills (today Event Manager)
by version, release tag and wheel SHA-256. The updater looks for
`<distribution>-<version>-py3-none-any.whl` in
`/var/lib/gamerhq-staging-auto-deploy/wheels` and `/opt/gamerhq-staging/artifacts`.
If missing, it downloads the release asset with a read-only token from
`/etc/gamerhq-staging-auto-deploy/github-token` (owner-created, `root:<bridge group>`
`0640`, never in Git). Without wheel and token the run stops with
`PRIVATE_WHEEL_MISSING` and the old bot keeps running.

## Skills on trial

A public Skill that is not released yet can run on Staging alone. The overlay
Dockerfile installs it from a pinned commit and names it in
`GAMERHQ_TRIAL_SKILLS`, which the bot loads in addition to
`GAMERHQ_EXTERNAL_SKILLS`. No server file changes, and Production images do not
contain it. Today: none. The Translator ran this way until its release 0.1.0
([setup](../../docs/TRANSLATOR.md)).

After the trial set `ENV GAMERHQ_TRIAL_SKILLS=` (empty) instead of deleting the
line: every image is the base of the next one and passes its variables on.

## Memory and CPU of the Staging area

Bot, Staging website, trial services and every image build share one limit: 2 GB
memory and 1.5 cores (owner, 2026-12-28, with `systemctl set-property` on
`user@UID.service` and the user's `docker.service`). The setup script still
creates 1 GB and half a core; with that, building a second image left the bot
online but too slow for Discord's 3 seconds. After a move to another server set
the limit again, and do not build by hand while somebody tests on Staging.

## Not covered

- Base dependency or Python version changes (owner-built base image).
- Production: unchanged, see the release workflow.
- The legacy controller workflows stay installed but their `health`/`smoke`
  operations reject the new image (they are bound to the RC33 generation). Use
  `status` above instead.
