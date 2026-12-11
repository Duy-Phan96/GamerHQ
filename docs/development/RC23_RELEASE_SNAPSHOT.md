# RC23 release snapshot — 2026-12-11

Scope: #445 only, Production configuration blocker. Baseline approved RC22 main `dc31ce5cc722f8f6ca3ae4b0f5a91e96b2cfcd44`, sealed RC22 image `sha256:162904e0bad71bca6bf5adf7d398c9b41ca68a9a33619f773c85e859deb882c4`.

Transfer exact two code/test blobs from #476 `f8aebfdd8367f166f821a15ff7b5dbe923d2d1cf`; existing reviewed inventory helper unchanged. Actual owner-local RC22 diagnostic legacy InvalidData vs reviewed PASS 121/121 (one opaque ServerHome). No actual in-process exception proof or destination eligibility proof yet. No changes to permissions, database schema, SDK, Skill pins or unrelated product behavior.

Package inventory: SDK 0.3.3, Event Manager 0.1.7, Progression 0.2.0, Recurring Posts 1.2.3, AWIN Affiliate 0.9.3. RC22 technical activation and basic smoke evidence #458/#486; preserve existing incomplete acceptance and role gates.

Pending: exact RC23 CI, verified immutable image, targeted Staging acceptance and separate owner-approved Production merge/cutover; actual Staff destination eligibility, review existing jobs, configure and verify scheduled delivery and privacy. No Phase 5 integration. No broad repairs. Preserve RC22 recovery evidence.
