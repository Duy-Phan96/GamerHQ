# GamerHQ RC20 release snapshot

Version `1.0.0-beta.2-rc20`; prepared 2026-12-10. Exact candidate is the immutable release PR head. **BLOCKED FOR LIVE DEPLOYMENT** until exact candidate qualification, protected Staging and separate owner approvals. Owner approved private Skill release and RC20 preparation, not activation.

## Integrated scope and evidence

- Previous accepted main RC19 `b9ff1512331024c8dc775c469ab5ca080d1f8a70`; live application source `3816966f9d51c6aeff8d5da39ca39e654af9fcae`, sealed image `sha256:e58feb1e3b89f58eb2b18a7a8d5cd2d9ca5c7b250bc5d90c458b5b55cf17b52f`. Preserve verified RC19 fallback; actual runtime identity must be rechecked before operation. No new RC19 functional acceptance claimed.
- Managed Rules #438/#452 transferred into #456, exact `3b09915db6528fc5c7b5fc952c8c63324eee736a`, CI 48562533532 5/5 PASS. Event Applications #453/#455 uses only RC19 transfer `6b8456dbd9095917aba65cda43f0b7a17724494a`. Combined #457 `827c7a5ae004e633f3f9b02222a766adcc6776b3`, 24 nonoverlapping paths verified against selected inputs, CI 48566734180 5/5 PASS (2329 passed/35 skipped Python 3.12; 2327 passed/37 skipped Python 3.14).
- This release adds only version/changelog/snapshot/roadmap metadata on that reviewed combined source. Preserve existing RC19 compact controls, cleanup, permission gates and private channel discovery. Do not merge unrelated develop histories or separately merge the earlier source PRs.
- Event Manager 0.1.6 private release tag `v0.1.6`, source `8744b9f1bc4ba6aa5878ea94bc538062bcd9d534`, Skill #20. Exact tag CI 48571217987 PASS: 125 tests per Python, 171 Host tests plus 37 subtests, isolated Docker probe PASS, no Gateway; paired Host was combined #457, not this new metadata head. Main CI 48570622573 PASS. Authenticated owner release readback: wheel and sdist SHA256SUMS PASS, wheel digest equals tested tag artifact. Do not substitute earlier CI-only wheel.
- No live Discord, DB or Production mutation during qualification. CI evidence is not functional acceptance.

## Immutable package plan

| Package | Version | Reviewed source/artifact |
| --- | --- | --- |
| Event Manager | 0.1.6 | Private wheel SHA256 `d4691fb25764a276d9fda98e125baab32ffbacc530485d93890a638bb7b02049` |
| SDK | 0.3.2 | Released wheel SHA256 `afd992d56d81eccea2db35ea2fd3e7650842e0c13ce1b3999b2e2e2f235f2f9f` |
| AWIN Affiliate | 0.9.3 | Existing public lock `efdfc37256f69b1f868e6355c0d7906e0f85d078` |
| Recurring Posts | 1.2.3 | Existing public lock `7656616a3259d70bc09ac10446cb0965d9ec6a6c` |
| Progression | 0.2.0 | Existing public lock `b8226977adad5ea966f77805f6a4c0f56b78be17` |

The public `requirements-skills.lock` is unchanged. Private Event Manager and SDK overlay remain protected; no private wheel, authenticated URL or credential in public CI or artifacts. Verify installed bytes, entrypoints, runtime API 1 and unchanged four capabilities, exact public base and overlay layer parity. Candidate image IDs do not exist yet. Use reviewed public image artifact and protected offline overlay; no generic rebuild of live container.

## Data/configuration and rollback

- No new relational schema or bulk data migration in the transferred changes. New opt-in events can add application metadata and private Skill storage rows. Existing omitted/default Direct Join configuration, event/resource identities and membership are preserved. Upgrade state/version compatibility must be proved on separate restored tenant copies; do not infer forward or reverse compatibility from the absence of a schema change.
- Managed Rules uses existing verified START HERE channel, registry, reviewed preview/confirm, text-only edits. No automatic live conversion, extra category/channel or legacy cleanup. Preserve native screening/onboarding and original manual rules until separately approved removal.
- No new environment variable, secret, public dependency or capability expansion identified in the transferred patch. Rebuild exact Host and protected overlay required. No generic Web opt-in writes.
- RC19 Event Manager 0.1.5 fallback wheel SHA256 `ae384e1acb648b70517fd9d4cb40c25067a84ad0a1856a2479f50cf89fe9ca49`. Older package cannot parse opt-in configuration; **never restart it against an upgraded writable store after opt-in writes**. Verify separately retained pre-upgrade backups and independent fallback restore, exact candidate restore/lifecycle, and review intervening domain/Discord effects before any recovery. No automatic data replacement, deletion or downgrade. Fix forward or explicitly reviewed lossless recovery when post-upgrade effects exist.
- Existing RC19 controller and `scripts/update-reviewed-image.sh` require unchanged inventory; they are not authorized for this version-changing pair. Prepare candidate-specific protected controller and reviewed Skill-upgrade production path with a strict one-package delta, fresh backups, no auto downgrade, verified active runtime/restore and separate approval. Reuse existing protected mechanisms; no new parallel deploy system. Do not weaken historical generation checks or modify RC19 artifacts.

## Remaining acceptance

- [ ] Exact release PR CI and Shallow Host qualification; reviewed base digest; private overlay and immutable final image proof.
- [ ] Exact candidate/fallback installed-wheel and restored two-tenant qualification with actual runtime version transition, old state preservation and synthetic native opt-in lifecycle/retry/privacy/rollback tests. Existing paired CI alone is not full end-to-end opt-in or restore acceptance.
- [ ] Candidate-specific protected prepare/enrollment/cutover, backup capacity and independent restore; explicit Staging approval; verify one Gateway, exact package inventory and health.
- [ ] Servertest fresh setup: one official Rules pin, unchanged native screening and repeated setup identity; Staging owner reviewed migration and exact manual text preservation, editor JSON and stale/ambiguous permission denial. Follow MANAGED_RULES_PHASE_2.md. Obsolete manual fixture removal separate approval only.
- [ ] Staging Event Applications: existing builder/entry paths, direct public/private/recurring regression, one-time optional application flow, private questions and current host review, no access before admission, valid invitation only, no duplicate resource IDs, stale/retry/restart and DM fallback, tenant isolation. Follow event-manager-applications-host-handoff.md and Skill handoff. No real DMs outside approved test accounts.
- [ ] Separate owner approval for Production main promotion, package-changing update, backup/restore and activation, followed by scoped acceptance. Production Rules migration and obsolete manual removal separately authorized.

## Exclusions

VPS provider migration #446/#449, XP/Progression #458, canonical staff applications/Event Team, Web client, official events, broader template changes and unrelated backlog excluded. Keep source PRs and issues as traceable checkpoints. No Production activation authorized.
