# Production release with one approval

Owner decision 2026-12-22: the owner tests on Staging and approves; no more VPS
commands per release. This replaces the pasted `/root/rcNN.sh` scripts.

## A release

1. A release PR is merged to `main` (new `VERSION`, release snapshot).
2. When *Offline tests* are green on that commit, the workflow
   [Production release](../.github/workflows/production-release.yml) starts and waits.
   GitHub notifies the owner; the run summary shows version and scope.
3. Owner (or an AI session after the owner's OK, see below): **Review deployments** → tick **production** → **Approve and deploy**
   (or **Reject**). Nothing contacts the server before that.
4. The server builds, backs up, rehearses, switches and checks itself.
5. The last log line is `RELEASE_RESULT {"state": …}`.

Owner decision 2026-12-24: an AI session may approve a deployment for the owner, but
only after the owner has said OK to exactly this release in the project chat or thread.
It names the release and its content first, checks that the waiting run belongs to that
version and commit, follows the run to `RELEASE_RESULT` and tells the owner the result
and the Discord steps. Without that OK it never approves, also not through the API.

As of RC57 (2026-12-24) this does not work yet: GitHub refuses the approval from the Claude
GitHub App (`403 Resource not accessible by integration`), so the owner still clicks
**Approve and deploy**. Do not weaken the environment protection to get around this.

Manual start: Actions → **Production release** → **Run workflow** (branch `main`) →
`status` (only look), `deploy` (current `main` again) or `rollback` (previous
version). Each one waits for the same approval.

## What the server does (`tools/production_release.py`)

- Accepts only `status`, `deploy` and `rollback` from the restricted account
  `gamerhq-release` (SSH forced command, one sudo rule, no shell). `deploy` takes
  only the current head of `main`, and only a successor of the running commit.
- Builds on the image that is running now: `Dockerfile.host-overlay`, or
  `Dockerfile.skill-overlay` when `skill-upgrade.json` lists a version that is not
  installed yet. A new Skill has the source version `null` and names its ID and entry
  point under `newSkills`. Wheels are SHA-256 checked. Sources: `/var/lib/gamerhq-release/wheels`,
  the Staging wheel folders, the public release, then the private release with
  the token file `/etc/gamerhq-release/github-token` or the Staging one.
- A base with more than 40 layers is flattened first.
- Runs `scripts/update-reviewed-image.sh` of the approved commit, unchanged gates.
- That script also limits the bot to 512 MB RAM without swap (`docker update`, log line
  `REVIEWED_MEMORY_LIMIT_SET`). Not in `compose.yaml`: a change there stops approved
  releases. A restart or reboot keeps the limit; `rollback` and a manual
  `docker compose up --force-recreate` drop it until the next release or until
  `docker update --memory 512m --memory-swap 512m gamerhq-bot`. When `compose.yaml` changes
  in a manual release anyway, move the limit there.
- Runs as a systemd unit: a lost SSH connection does not stop it, and the same
  GitHub run never starts it twice.
- If the bot is not healthy after the switch, the previous image is started again.
  The database is never restored automatically (snapshot path in the recovery folder).
- Writes only categorical lines to the public Actions log. Full logs, root only:
  `/var/lib/gamerhq-release/runs/<run>-<attempt>/` (`full.log`, `build.log`, `bot.log`).

| `state` | Meaning |
| --- | --- |
| `ACTIVE` / `ALREADY_ACTIVE` | new version runs and is healthy |
| `ROLLBACK_DONE` | previous version runs and is healthy |
| `FAILED_OLD_VERSION_KEPT` | stopped before the switch, bot untouched |
| `FAILED_ROLLED_BACK` | switch failed, previous version runs again |
| `RECOVERY_REQUIRED` | neither version is healthy: owner and server access needed |
| `BASE_CHANGED_MANUAL_RELEASE` | `requirements.txt`/`.lock` or `compose.yaml` changed: needs a manual release |
| `SKILL_WHEEL_MISSING` | private wheel not found (and `token` missing): nothing changed |
| other | a check refused the release, nothing changed |

`REVIEWED_UPDATE_CHECK_FAILED line=N` names the failing line of the update script.

## One-time setup (owner)

1. Repository → Settings → Environments → `production`: **Required reviewers** = owner,
   **Prevent self-review** off (releases are merged with the owner's account),
   **Allow administrators to bypass configured protection rules** off, deployment
   branches: only `main`.
2. Root on the VPS: run `deploy/production/install-release-access.sh COMMIT`. It
   creates the account and key, tests a real login and prints one block.
3. Paste that block as environment secret `GAMERHQ_PRODUCTION_RELEASE_ACCESS`. It is
   shown once and must never go into a chat, issue or file.

The workflow fails closed: without an approval of the owner in the run it stops
before the secret is used.

New key: run the installer with `--new-key` and replace the secret. Remove access:
`--uninstall`. A change to `tools/production_release.py` needs the installer again
with the new commit (key and secret stay); the update script itself always comes
from the released commit.

## Moving to another server

Nothing in the repository or workflow names the server: address, port, host key and
login key are all inside the one secret. On the new server:

1. Move `/opt/gamerhq` (`app`, `data`, `backups`, `.env`) and the **running image**
   (`docker save` / `docker load`, tagged `gamerhq-bot:local`). The image cannot be
   rebuilt from the repository alone because of the private Event Manager wheel.
   Stop the bot on the old server first: never two bots on one Discord server.
2. The account `gamerhq` must own `app`, and `gamerhq-bot` must be healthy there.
3. Run the installer (setup step 2) and replace the value of
   `GAMERHQ_PRODUCTION_RELEASE_ACCESS`. From then on every release goes to the new server.
4. Run `status` once. Remove access on the old server with `--uninstall`.

`rollback` needs a release made on that server or the moved
`/opt/gamerhq/reviewed-update.*` folders together with the previous image.
