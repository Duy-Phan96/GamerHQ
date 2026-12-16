# RC33 Production activation (draft)

`scripts/activate_reviewed_rc33.py` switches Production once from the exact RC24
image to the exact sealed RC33 image (#503). It exists because
`update-reviewed-image.sh` rejects every Skill version change, while RC33 changes
Event Manager 0.1.7 → 0.1.12 and Progression 0.2.0 → 0.3.0.

**Status: draft.** Merging or passing tests does not authorize an activation.
Independent review, exact-head CI and the protected owner approval come first.

## Contract

- Pinned: both image IDs, RC24 checkout, RC33 source commit, Skill inventories and
  the restore probe that passed the online qualification (same SHA-256).
- The executed file must be byte-identical to the one in approved `main`, and all
  image build inputs in `main` must equal the RC33 source commit.
- Checked before downtime: Compose project/service/path/config hash, mounts, single
  instance, effective configuration, unchanged SDK/AWIN/Recurring Posts bytes,
  online backup, restore with both images, free space, maintenance lock.
- No build, pull, configuration change or Discord repair; no automatic database restore.

## Phases and failures

| Last recorded phase | Automatic behavior | `recover` |
| --- | --- | --- |
| none | RC24 was never stopped | not applicable |
| STOPPING, CHECKPOINTED, SOURCE, TAGGING | same RC24 container is restarted | allowed, after a crash |
| CANDIDATE_MAY_HAVE_STARTED, VERIFYING | none; state is preserved | refused; owner may use `rollback` |
| ACTIVE | finished | refused; owner may use `rollback` |
| ROLLING_BACK, DATABASE_RESTORED | none | refused; repeat `rollback` |
| RECOVERED_PRESTART, ROLLED_BACK_RC24 | finished | not applicable |

The journal is `/opt/gamerhq/rc33-activation/journal.jsonl`, written and synced
before each step. Interrupts are honored between steps only.

## Faulty RC33: return to RC24

Owner decision, 2026-12-15: a genuinely faulty RC33 returns to RC24. The command
restores the RC24 image **and** the backup taken at the stop, because that pair is
rehearsed during the switch. RC24 with a database written by RC33 is not qualified.

- Every change since the stop is lost; Discord messages and channels are not undone.
- The RC33 database is kept in `/opt/gamerhq/rc33-activation/rejected-*`.
- Backup, image and configuration are verified before RC33 is stopped.
- An interrupted rollback is completed by running the same command again.
- The checkout stays on `main`; do not run `update.sh` or rebuild afterwards.

First exclude an outage of Discord or the network, which RC24 would share.

```bash
python3 -I /root/activate_reviewed_rc33.py rollback "RETURN TO RC24 WITH THE STOP BACKUP"
```

## Owner commands after approval and merge

As root. `TARGET` is the approved 40-character `main` commit.

```bash
TARGET=...
runuser -u gamerhq -- git -C /opt/gamerhq/app fetch origin main
umask 077
runuser -u gamerhq -- git -C /opt/gamerhq/app show "$TARGET:scripts/activate_reviewed_rc33.py" > /root/activate_reviewed_rc33.py
python3 -I /root/activate_reviewed_rc33.py check "$TARGET"
```

`check` fetches `main`, writes one preview backup and starts short-lived isolated
containers; it never stops the bot. Only after its PASS has been reviewed:

```bash
python3 -I /root/activate_reviewed_rc33.py activate "$TARGET" "APPROVE RC33 PRODUCTION ACTIVATION"
```

Then perform the live member, Event Manager and Progression acceptance.
