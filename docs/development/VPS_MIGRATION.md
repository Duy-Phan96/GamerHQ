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
