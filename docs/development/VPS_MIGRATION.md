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
