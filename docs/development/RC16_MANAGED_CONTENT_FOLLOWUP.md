# RC16 managed content follow-up — release preparation only

RC14 is the last accepted Production version; RC15 is the active Staging version. This record does not authorize any merge, activation, deployment, or live mutation.

## Scope
- RC15 sealed source bd11d95d031541d7faea4203170c6db411ad2843.
- Consolidated qualification-only PR #432 head e4177afadbc012d55351ba6fd8b558feac55cd2b, tree 84834803fed66a11c47d5828155857647714594e.
- Exact source qualification: Offline tests 48326337367 not complete at preparation; Shallow Host qualification 48326337389 PASS and Games security rehearsal 48326337355 PASS. Staging Access, RHEL and Web jobs PASS. Require complete exact-head CI and release-candidate CI before admission.
- This commit changes release metadata and this record only. If qualification fails, preserve this draft and qualify a corrected immutable release source; do not activate it.

## Accepted RC15 live evidence
- JSON export, changed-row preview, apply and member access checks PASS.
- Portable pack: 24 rows, 6 READY, 18 REVIEW_REQUIRED, six SAVED. Verified channel references. No conflict or pending apply.
- Review breakdown: 12 missing registrations, four intentional manual-review templates, missing General mapping, one retired notification action. The existing General channel was intentionally removed in Staging; do not create a replacement automatically.
- Read-only diagnostic: nine registered boards, all pending=false; retired ROLE_stream-updates prevents Interests & Notifications from appearing in editor. Existing suggestions, Event Manager and Temporary Voice accepted; do not repeat baseline tests absent changes.

## Exact candidate build and protected admission
- Reuse the reviewed RC15 host-only pipeline; never bypass the protected deployment-security environment or reuse an earlier generation or receipt.
- Public base previously reviewed: docker.io/library/python@sha256:5b5fe805d367f8f5a359ded6ab2652b7f9a206453ee6ee789c0045ba6ec15016. Run explicit reviewed-base export for the final exact RC16 source. Verify archive digest, inner manifest/config and source labels before import.
- Require fresh package inventory and exact byte verification of retained SDK 0.3.2 and Event Manager 0.1.5 (plus other installed Skills). No package upgrade intended. Historical wheel hashes and accepted image details in RC15_MANAGED_CONTENT_SNAPSHOT.md are not a fresh verification.
- Active Staging RC15 generation active-pilot-rc15-v14; controller #430 commit 42d315f54816bdfed93d76516f2f93d16f3b1572. Previous sealed RC15 image sha256:1a2357f66a655672b136ce818d40a936c6bc23f83a879b99253fc9f21f952d3c. Prior activation 48306916527 PASS. Verify live state again, fresh backup capacity, package and rollback rehearsals. RC16 requires a separately reviewed controller/candidate admission, not a relabel of RC15.
- Production remains untouched until exact release, protected live Staging acceptance, verified host-only update and approval.

## Focused live acceptance
1. Upload unchanged export: report only, no generic error, no writes. Replay a previously applied portable pack: unchanged or protected review outcomes, no unconfirmed writes.
2. Review Existing Pins: register only uniquely verified existing mapped pinned Host messages; preserve content, IDs, controls and pin state. Unknown, absent, protected or invalid records stay in review.
3. Review Notification Controls: exact retired button only, require existing assignable Public Events role, explicit confirmation, preserve text and role assignments. Verify Interests & Notifications is editable and the replacement action works. Noncanonical controls remain in review.
4. Review Information Pins: owner only; at most the two new introductions in existing public Host channels. No automatic creation if history/ownership is ambiguous. Verify Manage Voice entry opens the existing authorized panel; do not retest unrelated room functionality. Preserve dynamic listings and Skill resources.
5. Check fresh registry/export and health; document intentional skips and any unresolved blocker. No blanket setup/repair.

Status: preparation only; full exact CI, reviewed public export, protected overlay, backup/rollback, focused live acceptance and Production approval are outstanding.
