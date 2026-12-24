# RC60 Release Snapshot

## Decision

- **Release version:** `1.0.0-beta.2-rc60`
- **Release candidate PR:** `release/1.0.0-beta.2-rc60` → `main`
- **Prepared at:** 2026-12-24 from `main` RC59 (`a0f295f`) with the code of `develop` up to #809, without #688.
- **Why:** owner feedback on Counting and on old LFG roles after RC59 (2026-12-24).

## Integrated scope

- **Counting feedback** (#805): the second of two same numbers is a mistake; no fixed end and no promised gift, every full thousand is celebrated; the rules are posted again once a day.
- **Old LFG roles** (#809): Apply Template and Cleanup Roles find the 48 🔔 … LFG roles that had lost their registration: exact name pattern, no permissions, no members.
- **Default channels** (#808): Apply Template names Discord's reason when a new channel cannot become a default channel.

**Not included** (stays on `develop`): private temporary voice (#688, #804). Its Staging check with a moderator account is open.

## External Skills

Unchanged: Event Manager 0.1.15, Progression 0.8.0. Host-only overlay on the active image.

## Data / configuration impact

- **Host database:** no schema migration. Two new values in the existing `counting_state` setting; existing counts continue.
- **Discord:** at the start the pinned Counting rules renew themselves. **Apply Template** deletes the old LFG roles (cannot be undone; they have no members and no permissions), creates 20 rank step roles IV–I and assigns them, and renews one line in `#guide`.
- **Environment:** none. `compose.yaml` is unchanged.
- **Rollback:** image swap. Deleted roles stay deleted.

## Activation

GitHub → Actions → **Production - Release 1.0.0-beta.2-rc60** → **Review deployments** → **production** → **Approve and deploy**. Expected at the end of the log: `RELEASE_RESULT {"state": "ACTIVE"}`.

Then on the GamerHQ Discord server: `/server manage` → **Update Server** → the preview names the number of LFG roles → **Apply Template**.

## Manual acceptance

- [x] Staging: Counting texts and rules after #805 (2026-12-24 12:48 UTC, one account; two accounts only in automated tests)
- [x] Staging: Apply Template deletes unregistered LFG roles only; member list unchanged (2026-12-24 13:25 UTC, `develop` ce85e34: test role `🔔 Testcraft LFG` deleted, `LFG Testteam` kept, 0 failed)
- [x] `RELEASE_RESULT ACTIVE` (run 51597312681, 2026-12-24 14:02 UTC, recovery `/opt/gamerhq/reviewed-update.h7SEjB`)
- [ ] Production: new Counting rules in the pin; `#counting` accepts `1`
- [ ] Production after Apply Template (14:04 UTC): 48 LFG roles deleted, 20 step roles created, 0 failed, member list shows only the rank; steps in profiles follow with the backfill (25 members per 10 minutes)

## Rollback

GitHub → Actions → **Production release** → **Run workflow** (branch `main`) → `rollback` → same approval. Result: `ROLLBACK_DONE`.
