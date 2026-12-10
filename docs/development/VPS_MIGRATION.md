# Portable VPS migration — Phase 1.5 (2026-12-10)

## Owner decision
Development and ordinary operations continue during provider search and migration preparation. RC18 is the observed baseline, not a required final export version. Current VPS €7/month, renewal 2027-01-04; target <=€10 gross/month, preferably <=€7, monthly cancellable, no annual prepayment. Prefer 4 x86 vCPU, 8 GB RAM and >=100 GB disk; consider smaller only with demonstrated headroom. Reserve 7–10 days parallel hosting; if a suitable offer comes late, retain old VPS another billing period. Parallel hosting does NOT mean parallel live bot gateways or schedulers.

## Two separate inventory products
1. Public-repo, read-only discovery script `scripts/migration/inventory.py`: dynamic containers (including stopped), image IDs, mount classes, volume names, Compose project/service names, host resources, unit/timer names, checkout metadata. No secret values, raw Docker environment, logs or DB contents. Review output locally before sharing; names/metadata can still be sensitive. No backup, consistency or restore claim. Incomplete results block relying on this inventory.
2. Future private export manifest: exact current per-service source, image archive hashes, application configuration, mount paths and ownership, data backups, dependency and ingress settings, encryption keys, host-specific enrollment and rollback plan. Must remain owner-local/encrypted; never commit secrets. Implement separately.

## Continuous change contract
- No long development freeze. Every discovery run reflects actual state, not a hardcoded RC18 catalog. Review additional/removed containers, volumes, services and timers; unknown items block final migration completeness.
- Capture new inventory after meaningful changes and before destination rehearsal. Rehearsal is evidence for its exact manifest only. If image, source, schema, skill, service set, config or data changes, assess/re-run relevant checks.
- During final approved cutover, coordinate maintenance locks and pause writers/schedulers per application; create fresh consistent snapshots and final image/config parity. A preliminary archive never substitutes for final data. Detect drift and fail closed. No simultaneous gateways, n8n executions or duplicate affiliate delivery.
- Keep old VPS isolated but recoverable until target acceptance. Post-cutover writes require deliberate authoritative-state reconciliation for rollback. No cancellation until owner approval.
- Source/target Staging controller setup must preserve isolation and recovery evidence while rebuilding machine-specific trust (UID mappings, SSH host keys, rootless daemon, systemd). Never blindly copy host identity or Docker daemon storage.
- Include current GamerHQ Production/Staging, Amazon affiliate, n8n (encryption key, database/volumes, webhooks) and Traefik (ingress/TLS/DNS), plus any newly discovered services. Inspect dependencies privately; no assumed fixed list.
- No new application runtime release needed for inventory documentation. Follow-up export/restore tooling requires disposable validation, then owner-local execution.

Tracking: #446; runtime acceptance #442. Discovery script is not a cutover command.

## Per-service export and restore contract (discovery validated 2026-12-10)

| Service | Preliminary rehearsal | Final approved export / restore |
| --- | --- | --- |
| GamerHQ Production | Existing tools.backup_database online SQLite backup and integrity/identity verification; no prune | Coordinate maintenance lock with deploy/backup timer, stop writers, fresh verified DB, private runtime data/config and existing backup history, current exact image archive, clean source/release/Skill identity; restore offline before gateway |
| GamerHQ Staging | Use existing qualified controller backup and tenant restore mechanism, not generic live directory copy | Freeze controller jobs/enrollment transitions and gateway for final snapshot; preserve all tenant data and protected recovery references, current sealed image and private wheels; rebootstrap destination trust, requalify controller and re-enroll through reviewed transitions |
| Amazon affiliate | Inspect private Compose and runtime data; determine actual database engine, scheduler and queue semantics before any export | Stop posting/queue writers, preserve authoritative data, config, exact image and queue delivery/idempotency state; prove no duplicate scheduled deliveries |
| n8n | Inspect DB engine, execution modes, encryption key source and all mounts privately; no workflow execution/export of decrypted credentials | Stop webhook/workflow execution and writers; consistent DB/volume snapshots, encryption-key source and all bind dependencies; restore with ingress disabled, validate credentials without revealing them; re-enable workflows only on approved target |
| Traefik | Review shared Compose files, ingress/DNS/TLS ownership and private configuration | Preserve certificates and configuration with file modes/ownership; recreate Docker socket, never archive socket; coordinate DNS and ingress with n8n |
| Stopped RC3 | Historical evidence only; inspect shared mounts and recovery references | Do not start or delete automatically; retain verified historical evidence/rollback material as applicable |
| Unknown/new service | Explicit review required | Fail closed until export, restore, ownership, scheduling and rollback policy assigned |

Discovery receipt: 5 running, 1 stopped legacy, 0 unknown; 9 bind mounts, 2 named volumes, 1 socket; all 8 active Compose-file references found (references may share files). Private path report stays owner-local. This is not a declaration of export readiness. Review root and user systemd units/timers, cron, external databases/network dependencies, private configuration, UID/subuid mappings, ACLs and SELinux context separately. No secrets in public commits.

### Bundle requirements (future implementation)

- Fresh per-service manifest with exact image content IDs, archive hashes, application version and source, current configuration, data schema, mount and restore mapping, ownership/mode/ACL policy, dependencies, snapshot times and integrity evidence. No unreviewed archive paths, device nodes, symlinks or socket extraction; no Docker daemon directory cloning.
- Reconcile inventory at capture start and end; explicit approved changes invalidate relevant rehearsal evidence. Global point-in-time consistency requires an application-aware quiesced export; preliminary online database backup is only one service's recovery point.
- Store temporary private artifacts with restrictive permissions and space budget; encrypt before off-host transfer, authenticate manifest and verify actual restore on disposable/offline target. Keep encryption key separately. No unencrypted credentials or DB uploaded to GitHub.
- Never restore onto existing authoritative data automatically; explicit target identity and owner approval required, no implicit activation. Destination hardware/OS qualification independent of prior source state.
- Release, configuration and feature work can continue until actual short maintenance windows; do not treat early snapshots as final.

## Initial preparation acceptance — 2026-12-10

Owner-local evidence in #449 (no credentials or private manifests committed):
- Dynamic inventory and private dependency inventory PASS on AlmaLinux 9.9. Both Docker daemons complete; 5 active, 1 stopped legacy, no unknown containers; all 8 active Compose references found.
- Production SQLite backup, integrity/identity and exact RC18 offline logical restore PASS (2,211,840 bytes).
- Amazon SQLite backup and offline logical restore PASS (229,376 bytes); queue and link-delivery tables verified present.
- n8n SQLite backup and offline logical restore PASS (1,982,464 bytes); default DB path confirmed; encryption key stored in persistent config. No credential decryption tested.
- Traefik volume present; one top-level JSON file discovered, TLS contents/restore not validated.
- Encrypted explicit-file rehearsal PASS (3 DBs, 4,434,003 ciphertext bytes, OpenPGP AES256, SHA256 2dd2ea80dd85ed5528aaf6a0199dbed3ac304a619d56c6e4cdcea33d31ad1b1f); decrypt, archive and payload parity verified locally. No off-host copy/verification yet. It is not a full server export.
- No active service changed, no gateway started, no destination available. Initial source-side discovery and database/bundle format rehearsals complete; full export tooling, application config/volume export, exact image transfer, destination bootstrap, Staging portability and TLS restore remain open. No claim of exportReady.

Owner priority after this preparation milestone: RC19 private Recurring Posts channel fix (#445/#448) before Event Manager Applications or Progression. Reuse exact qualified sealed image if current state permits. No long freeze while waiting for VPS offers. Re-run discovery and capture current release/data/config when a target is selected.

## Destination installation and restore runbook — approval gates

This is a procedural checklist, not a fully automated installer. Every command and manifest must be derived from then-current inventory, exact approved source, provider capabilities and private paths. Do not run deployment steps against the existing authoritative source as a trial.

### A. Purchase and qualify a clean target
- Owner approves verified monthly total <=10 EUR including compulsory extras, no annual commitment/prepayment, provisioning and cancellation terms. Reserve at least 7–10 days overlapping hosting; extend old service if deadline unsafe.
- Verify target identity/SSH host key out of band and retain console/rescue access. Patch OS from signed repos, configure named admin accounts, SSH and firewall; preserve SELinux/AppArmor, audit and isolation. Qualify x86_64, filesystem capacity/inodes, systemd/cgroup v2, user namespaces, rootful and rootless Docker, Python prerequisites, backups, networking and clock. No globally relaxed security policy.
- Install production dependencies using current DEPLOY.md and staging prerequisites using current deploy/staging/OWNER_SETUP.md plus exact qualified controller. Recreate user IDs/mappings, modes and ACLs deliberately; do not copy source machine ID, host SSH keys, sockets, daemon storage or stale systemd runtime state. No auto-start of imported applications or gateways.

### B. Prepare fresh private export and verify transport
- Re-run both discovery scripts, inspect all new/changed services, user units, cron, ingress, data and external dependencies. Confirm private Compose paths, environment-file sources, mount mappings, keys, file types and ownership; explicitly review legacy/unknown resources. Assign each dependency an export or recreate rule.
- Keep an encrypted, independently verified off-host backup before any cutover. Use SQLite online backup helper for preliminary DB recovery points. Existing tested Staging controller backup/dual-tenant restore procedure applies to current enrolled generation; export required recovery journal, protected backup references, exact retained packages/images without cloning machine-specific trust. This portability step needs separate qualification.
- Produce exact image archives per daemon using docker image save of reviewed current content IDs; record archive hashes and image identities; load and verify on destination without starting. Preserve private wheel checksums and current Skill inventory. Do not copy Docker storage directories.
- For final consistent application data/config, use service-specific maintenance windows and existing locks. Stop/disable all relevant writers/schedulers, prevent automatic restarts and inbound execution, and capture fresh DBs, persistent data, private configs and required historical backups. Do not tar live SQLite/WAL as a replacement for a consistent backup.
- Explicit manifest covers relative archive names, source/restore mapping, type/mode/UID/GID, ACL/SELinux restore policy, image/source/package versions, snapshot timestamp and digest. Reject unreviewed symlinks, sockets, devices and unsafe paths. Use audited archive handling for directory trees; current encrypted_bundle.py accepts only explicit regular files, not a general full-volume exporter. Encrypt before transfer, keep password separately, verify ciphertext digest and decrypt/manifest/payload checks on target. Never upload secrets to GitHub. Local round-trip alone is not off-host proof.

### C. Offline restore and rehearsal
- Restore into new isolated paths/volumes only, with no live credentials exposed, outbound gateway connections or public ingress. Validate ownership/ACLs and application-specific DB/schema integrity, logical data parity, package identities and service configs. No destructive overwrite of authoritative data.
- Production: exact current qualified image, current database and Skill state, private config, historical backups, backup timer and maintenance lock. No gateway for offline restore.
- Staging: rebootstrap destination controller, recreate host-specific enrollment and trust using approved procedures, preserve tenant identities and protected recovery references. Prove dual-tenant restore, capacity, worker/daemon isolation and controller/recovery checks. Update GitHub SSH destination and known-hosts only with verified new key, never disable host verification. Rehearse then switch Staging first with source isolated, owner-approved protected transition.
- Amazon: preserve queue, link-delivery deduplication, marketplace settings, scheduler and exact image; verify no duplicate posting.
- n8n: restore persistent config containing encryption key with matching SQLite database and other bind/volume dependencies; validate workflows and credential usability without printing/decrypting into logs, keep executions/webhooks disabled until approved.
- Traefik: restore reviewed config/certificate files and permissions, recreate socket binding, validate routes and TLS on destination without changing public DNS until cutover. Never expose Docker socket publicly.
- Unknown dependencies or drift invalidate relevant rehearsal evidence. Record actual target acceptance before authorizing any production switch.

### D. Owner-approved service cutover and rollback
- Agree window and authoritative source per service; recheck current manifest/release, stop source writers and prevent restarts, final consistent export, encrypted transfer, offline verification. Switch only after explicit approval and all gates. No duplicate gateways, affiliate delivery, n8n workflows or scheduler execution.
- Start target once; verify health and Discord member/Skill smoke tests, scheduler delivery, queue states, ingress/TLS/webhooks, backup schedule and measured peak CPU/RAM/disk. Coordinate DNS/IP allowlists and GitHub trust. Monitor with old VPS isolated for at least the planned overlap.
- If failure before target writes, restore source authority only after disabling target. If target writes occurred, stop both relevant writers and reconcile authoritative data explicitly; do not revert to stale source DB. Preserve incident evidence.
- Cancel old VPS only after owner approves final acceptance, off-host recovery verified and cancellation cutoff confirmed. If any gate fails, retain current VPS and extend hosting rather than rush.

## Re-entry checklist when a provider is available

Fresh inventory → actual target qualification → full export scope and tooling review → verified off-host copy → isolated target restore → protected Staging acceptance → separately approved Production/auxiliary cutover → observation → owner-approved cancellation. Track remaining gates in #446. RC19 can proceed before provider purchase.
