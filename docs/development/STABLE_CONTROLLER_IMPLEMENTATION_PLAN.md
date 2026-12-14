# R5 — Isolated implementation planning and baseline decision

Status: PLAN FOR REVIEW / NO EXECUTABLE IMPLEMENTATION AUTHORIZATION
Date: 2026-12-14

Owner approved the architecture direction and isolated development planning
in #528 comment 7702190998, referencing #574 exact proposal
ec82ce87f7cc87e1b7d4dbcf508625c909c62078. That approval does not authorize
a merge, changes to active controllers or workflows, or release execution.

## 1. Baseline inventory and blocking dependency

Read-only comparison of exact develop
526f9768f05b08e5c3514bc850b2c59298f95f14 and RC33 controller review #561
head 1cb62dd45a348ed1c15adcfbf3ad74259041e9ae:

| Path | Develop blob | RC33 review blob |
| --- | --- | --- |
| tools/staging_automation/pilot_generation.py | 78d3c088013140e60e65540df8459c16d33f5e79 | 94bf6a12356a49960d2c7813daf6995416ced14f |
| tools/staging_automation/pilot_activation.py | fa44238e9ebaa7a78e4e53d3c1ec26da7199cce4 | ecbc38e5d87635209acd3b057bd82ebbc160c0f0 |
| tools/staging_automation/pilot_cutover.py | e5817d7e6cfaf3a2bb0c9132d9485d0720ed8f7e | 37a1dddfc47b51f71f59577ff360013bdd96461b |
| tools/staging_automation/tenant_acceptance.py | 6de8f1b3d228568956abcab902cb051b6d75fdcd | f38199912105301058cc28609e8026b515fafe50 |
| tests/test_staging_pilot_enrollment_e2e.py | 79004aaae80ce6278a1ff118fd209d37f7ab8525 | db99df0ad9683561f1b9ba391b61dd923d00030a |

Generation is 100 vs 3146 lines, activation 176 vs 1110, cutover 386 vs
903 and enrollment tests 495 vs 3999 (split-line counts). These are
distinct source trees, not interchangeable baselines. Line counts are
not proof of functional or security equivalence. The reviewed RC33
source is not a fresh installed-state attestation.

Do not implement the controller refactor directly on the older develop
controller. First review the complete qualified source lineage, exact
test inventory, applicable security contracts and dependency differences,
and choose an independently reviewed future implementation baseline.
Preserve the frozen RC33 source and all previous release evidence. No
copy, cherry-pick, merge, or import of the RC33 controller is authorized
by this plan. No protected-branch reconciliation or operational change.

R1–R4b remain separate offline advisory components. R4a is Host-only
metadata reconciliation; R4b synthetic fingerprints are not authenticated
compatibility evidence. The two current helper blobs are
c73a9f7b184652f0ee546e81c276865fa0168123 and
6e9844c98429ec8935519b14572b63236acf3795.

## 2. Bounded future work packages

| Package | Deliverable | Review exit |
| --- | --- | --- |
| R5-A baseline decision | Review exact source lineage and historical tests; identify permitted isolated development base | Recorded base, ownership, preserved obligations and exact scope |
| R5-B contract design | Document controller versus candidate responsibilities; review supported profiles and independently authenticated evidence requirements | Security/architecture review; unknown or unsupported compatibility remains unqualified |
| R5-C isolated implementation | Minimal reviewed changes inside the authorized isolated source scope; preserve existing verification, permissions and recovery | Focused and complete applicable regressions, exact-head CI and review |
| R5-D qualification | Demonstrate actual compatibility and negative cases using separately approved isolated qualification | Independent acceptance evidence, no operational authority inferred |
| R5-E migration/adoption review | Review preservation of running baseline, rollback, protected workflow and ownership implications | Separate approved migration/rollback and operational authorization, subject to #478/#503 |

The present work is R5-A planning only. No executable files are changed.
R5-C source paths and branch cannot be selected until R5-A is complete.
Do not start a parallel controller or replace the active controller.
No further synthetic-only utility is proposed.

## 3. Acceptance matrix (not executed)

For each future authorized qualification case, record exact source head,
test identity, environment scope, expected result and observed evidence.

| Case | Expected outcome |
| --- | --- |
| Exact known baseline, no changes | Existing behavior and historical tests preserved |
| Two distinct sequential compatible actual app candidates | Actual evidence independently assessed on one approved isolated controller |
| Unknown/changed controller or security contract | No compatibility qualification |
| Wrong source or actual artifact bytes, forged/stale/replayed evidence | Rejected by required independent verification |
| Mixed Skill/SDK change or unsupported schema | No assumed compatibility; explicit applicable contract review |
| Conflicting worker submission | Existing sole IRM and immutable reviewed handoff preserved |
| Interrupted operation or recovery | Existing journal, rollback and isolation invariants demonstrated in approved fixtures |
| Missing backup/restore/permission/acceptance evidence | Mandatory gate remains unsatisfied |
| Claimed savings | Comparable observed enrollment and registration counts, CI duration, owner actions and elapsed lead time |

Retain the complete applicable historical controller qualification.
No test-lane reduction, security exception or operational approval follows
from this plan or from a green documentation CI.

## 4. Stop conditions and coordination

Stop executable implementation if the qualified source baseline or
required historical test inventory cannot be established, the proposed
scope touches a protected or active path, the trust/compatibility contract
remains unreviewed, or applicable authorization is missing. Preserve exact
heads and report the blocker instead of substituting synthetic evidence.

RC33 delivery remains independently blocked at #503 comment 7692883477.
Do not retry or reproduce the rejected operation by another route.
No alternate candidate deployment to escape that gate. Resolution through
the existing support case and authorized release process remains necessary.

The next decision is baseline and scope review, not deployment. No owner
VPS command, active controller, registration, workflow, Main, Production,
Staging or Servertest change is required for this documentation.

References: #528 comments 7701121442, 7701319810, 7702190998;
#478 comment 7697406634; #503 comment 7692883477; #561; #574.
