# RC15 managed community messages — preparation only, NOT qualified

Proposed immutable Host version: 1.0.0-beta.2-rc15. RC14 remains the accepted Production baseline. No release, merge, or activation is authorized by this file.

## Source and evidence
- RC14 main: 8e8bbe973d03334e902e797fd06c5a691dcff5fb.
- Scoped main-based feature candidate #428: 619d151d8dc12f426655b7d6dd4a349d5b0a8b9e, exact CI 48286243963 pending at preparation. Develop #426 head 016ee2d345464d0e1ae798dd126ef419c8b12140, exact CI 48286223068 pending. Both Games security rehearsals and three infrastructure jobs passed; full Python qualification still required.
- Prior Python 3.12: 2233 passed, 1 failed, 35 skipped; fixed old fresh-template board count with explicit Temporary Voice identity checks, not a runtime change.
- This preparation changes VERSION, CHANGELOG and this record only. If either feature candidate requires a fix, rebuild this preparation on the final qualified source; do not activate or force-update a reviewed branch.

## Build and verification
- Use existing shallow-host-qualification.yml on the eventual exact release branch. Previously approved RC14 base: docker.io/library/python@sha256:5b5fe805d367f8f5a359ded6ab2652b7f9a206453ee6ee789c0045ba6ec15016 (RC14 #421). The existing PR workflow may use a discovery digest; only explicit reviewed-base export is eligible for intake.
- Run release_preflight --expect-channel candidate and release_readiness --expect-channel candidate --json; exact release CI and explicit workflow_dispatch public image archive/proof must pass. Verify archive digest, inner manifest/config and image source/version before importing. No private artifacts in GitHub CI.
- Preserve all current package versions; RC14 accepted SDK 0.3.2 and Event Manager 0.1.5. Previously verified wheel hashes: SDK afd992d56d81eccea2db35ea2fd3e7650842e0c13ce1b3999b2e2e2f235f2f9f; Event Manager ae384e1acb648b70517fd9d4cb40c25067a84ad0a1856a2479f50cf89fe9ca49. Reverify on protected VPS, compare complete live inventories, and build/qualify the isolated overlay. No new Skill release or configuration migration intended.
- RC14 accepted Production image at previous acceptance: sha256:1b2d097fcef2763caf5242f4310ea63aee8966a271f535c9ff49fb0ce6e14293. Current image, inventory, backup capacity and protected controller generation must be read back; historical evidence is not current verification. Never run old fixed RC14 cutover with a new image or reuse stale admission receipts.
- Use #428's focused Staging acceptance gates, including scoped message review, repeat import, protected custom copy, live controls, ordinary-member denial, Public Events listing isolation, Temporary Voice and restart. Missing General mapping or ambiguous publication stays in review, no blanket repair.
- Prepare reviewed Host-only deployment against unchanged package inventory and exact RC15 image, fresh backup/restore and rollback evidence; preserve existing controller/owner protection. No production activation until Staging and protected release checks pass. No automatic DB restore.

## Status
Metadata prepared only. Full tests, immutable public export, protected overlay, live staging, production preflight and approval are NOT complete.
