# R5 — Stable controller architecture review

Status: PROPOSED / DESIGN ONLY
Date: 2026-12-14
Coordination: #528, #478, #503. Not an accepted ADR or operational approval.

## Problem and evidence

The current release-specific controller design has repeatedly required new
generation, controller qualification and registration for application changes.
The RC33 controller review #561 (head 1cb62dd45a348ed1c15adcfbf3ad74259041e9ae)
documents an 18-path controller delta against the RC32 baseline. It is a
review reference, not an attestation of the current installed bytes.

R1–R4b are integrated at develop 526f9768f05b08e5c3514bc850b2c59298f95f14;
post-merge CI 49298016708 passed all five jobs. Those utilities prepare and
compare metadata, not trusted operational evidence or actual compatibility.

RC33 main 3174765d8d3d969f84d9bbf30725b679e72258ef remains frozen.
RC33 Staging/Servertest acceptance and Production online qualification
remain recorded in #503. Production was last verified at RC24.
The outstanding RC33 cutover-helper qualification rejection (#503
comment 7692883477) is independent of this architecture proposal.
Do not use this proposal to retry, replace or bypass that blocked operation.

## Proposed decision

Separate the qualified controller's implementation and security contract
from individual application-release evidence, incrementally within the
existing controller ownership boundary. No parallel controller authority.
Retain existing release and security checks, environment boundaries and
owner approvals. Do not equate compatible application changes with an
authorization to deploy.

| Existing responsibility (review reference) | Proposed architectural boundary |
| --- | --- |
| pilot_generation.py: release-specific generation and transition documents | Distinguish application evidence from controller contract; preserve transition safety and history |
| pilot_activation.py: preparation, CI, backup capacity and permission checks | Stable security and preparation responsibilities; fresh checks for every candidate |
| pilot_cutover.py: journaled activation and recovery | Preserve transactional and recovery semantics; no adoption or refactor in this proposal |
| tenant_acceptance.py: protected read-only acceptance | Preserve exact environment and candidate acceptance binding |
| enrollment E2E suite: historical installer and recovery regressions | Retain complete qualification for controller changes; any future test-lane change requires independent review |
| R1–R4b metadata tools | Advisory development input only; no direct trust or authority |

## Contract review criteria

The following are design requirements, not an implemented schema or a
list of sufficient conditions for release approval.

- The exact installed controller identity, reviewed implementation and
  security contract must be independently established before any claim of
  reuse. Matching caller-supplied fingerprints is insufficient.
- Every release must retain its own immutable candidate, fallback,
  source, CI attempt, artifact, image, package and acceptance evidence.
  Review the authentic source, actual artifact bytes and applicable
  release constraints independently.
- Distinguish actual controller/security-contract changes, compatible
  application candidates, and unknown or unsupported compatibility.
  Unknown or conflicting evidence must not permit reuse.
- A changed Skill or SDK version is not automatically compatible or
  incompatible. Review actual contracts, lifecycle and storage impact.
  R4a currently handles Host-only metadata with an empty Skill-publication
  collection; neither R4a nor R4b qualifies mixed Skill releases.
- Preserve all required source, build, provenance, isolation, permissions,
  backup, restore, rollback and functional acceptance checks. No change
  in their authority or required review is approved here.

## Review threats and acceptance evidence

| Risk | Required negative or positive qualification |
| --- | --- |
| Wrong controller or changed security contract | Independently observed identity mismatch; refuse compatibility |
| Forged, stale, replayed or substituted evidence | Reject independently; no candidate authorization |
| Different candidate or artifact bytes | Reject mismatch even if metadata matches |
| Incompatible SDK, Skill or storage contract | Reject unknown/unsupported contract; assess actual migration impact |
| Conflicting worker handoffs | Preserve exact heads, ownership and independently reviewed evidence; reject stale/conflicting handoffs |
| Interruption and rollback | Verify recovery and history preservation using approved isolated fixtures |
| Tenant/environment confusion | Demonstrate isolation and unchanged security scope |
| Claimed release improvement | Compare two consecutive real compatible app candidates under one independently qualified controller; measure CI, enrollment and registration counts, owner actions and elapsed lead time |

No tests in this table have been run as part of this design document.
R4b synthetic results do not fulfill the real-candidate qualification.

## Alternatives and consequences

A. Keep per-release controllers: proven existing process, continued
qualification overhead. Remains the default until another approach
has been independently approved and qualified.

B. Incremental separation (preferred): reuse a qualified controller
only when actual compatibility has been demonstrated. Introduces a
durable compatibility contract and independent review requirements.

C. Parallel controller or wholesale replacement: not preferred because
it creates additional ownership, migration and security risk.

## Migration, rollback and team compatibility

Preserve the frozen RC33 candidate, prior controller and existing fallback
and recovery evidence. Do not install, register, migrate or activate
anything as a result of this document. A later operational transition needs
a separately reviewed plan, isolated qualification, recovery demonstration
and existing approvals, in the applicable sequencing under #478/#503.
No protected branch, controller, workflow, permission or environment
changes are included here.

Continue existing issue/PR-based worker coordination: single IRM authority,
dedicated branches, immutable reviewed heads and dependency-ordered
handoffs. Review concurrent isolated submissions and stale/conflicting
handoffs before adoption. External repository work requires its own
authorization and public-contract review.

## Next decision

Review this document as a bounded architecture proposal. If accepted,
record the durable decision using repository ADR conventions and agree
an exact isolated implementation scope and test matrix separately.
Do not treat approval of this design as permission for active controller
changes, new registered workflows, release publication or deployment.

RC33 remains a separate blocked delivery. Resolution of the existing
support case and qualification through the authorized release path are
still required. No savings or actual release progress is claimed from
this document alone.

References: #528 comments 7670629092, 7672526616, 7700685949, 7701121442;
#478 comment 7697406634; #503 comments 7680010573, 7692883477; #561;
#571, #572, #573; RELEASE_EVIDENCE_RECONCILIATION.md and
RELEASE_CANDIDATE_COMPARISON.md.
