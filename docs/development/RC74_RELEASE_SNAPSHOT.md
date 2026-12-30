# RC74 Release Snapshot

## Decision

- **Release version:** `1.0.0-beta.2-rc74`
- **Release candidate PR:** `release/1.0.0-beta.2-rc74` → `main`
- **Prepared at:** 2026-12-29 from `develop` (`c80fa5b5`), which contains RC73 (`fb03554e`).

## Integrated scope

- **Weekly electricity offer** in `#random-coupons` (#938, #941): one card with a private ticket and the 10 € voucher, every Sunday at 18:00 (Berlin). It does not name the partner.
- **Awin bot:** can be selected under **Integrations** → **Awin Coupons** and may then post in `#random-coupons` only. Nothing is selected by this release.
- **Pinned rules in `#counting`** follow new texts again (#942).
- **Announcement for RC70 to RC74** as a reviewed bot post, instead of the unsent one for RC70 to RC73.

## External Skills

Unchanged: Event Manager 0.1.17, Progression 0.8.0, Translator 0.1.0 (disabled). Host overlay on the RC73 image.

## Data / configuration impact

- **Host database:** no schema migration.
- **Discord:** needs **Update Server** → **Apply Template** once: posts the first electricity card and updates the pinned text. No role change. The pin in `#counting` corrects itself at the start.
- **Environment:** new optional `AWIN_BOT_ID`, not needed. `compose.yaml` is unchanged.
- **Rollback:** image swap. First remove the electricity card with `/server manage` → **Community Features** → **Electricity Offer** → **Turn Off**, because RC73 does not know its button.

## Activation

GitHub → Actions → **Production - Release 1.0.0-beta.2-rc74** → **Review deployments** → **production** → **Approve and deploy**. Expected at the end of the log: `RELEASE_RESULT {"state": "ACTIVE"}`.

## Manual acceptance

- [x] Staging (2026-12-29): electricity card with voucher (accepted by the owner), **Apply Template**, pinned rules in `#counting`
- [ ] The daily copy of the `#counting` rules after 16:00 UTC with the new code
- [x] `RELEASE_RESULT ACTIVE` (2026-12-29 13:59 UTC)
- [x] Production (2026-12-29 14:04 UTC): Self-Test (0 failed), **Apply Template**, electricity card and pinned text in `#random-coupons`, pin in `#counting`

## Rollback

GitHub → Actions → **Production release** → **Run workflow** (branch `main`) → `rollback` → same approval. Result: `ROLLBACK_DONE`.
