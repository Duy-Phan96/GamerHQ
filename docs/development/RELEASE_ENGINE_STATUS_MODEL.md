# R5-C1 — isolated operator status model (#528)

This first implementation slice is a pure, descriptive domain component for a
future stable deployment engine. It does not replace a controller or establish
release readiness. It is not connected to any registered workflow, deployment
script, environment, journal or artifact.

## Contract

The immutable Status and Observation values in tools/release_engine/status.py
carry an operation UUID, contiguous observation sequence and fixed phase/event
vocabulary. The observe function projects one already-established observation
onto a status; it never invokes a command or makes an authorization decision.
Observations for another operation, duplicate/skipped sequence numbers and
unsupported transitions are rejected without changing the prior status.
Uncertainty is terminal for this projection; recovery needs its own
independently verified evidence, not a local status override. A completed
projection alone is not evidence that a deployment succeeded.

The model is deliberately independent of any historical controller source.
The first-slice baseline is exact Develop
526f9768f05b08e5c3514bc850b2c59298f95f14. That baseline is not a claim of
compatibility with the installed controller, nor approval of a full R5
integration baseline. The existing controllers and operational journals remain
unchanged; a future reviewed integration must preserve their contracts and
historical regression requirements. No frozen RC33 code or rejected helper
is copied, modified or used.

## Validation

From the repository root with its normal offline test isolation:

    python -m pytest -q tests/test_release_engine_status.py

Synthetic tests cover ordinary observations, rejected checks, cancellation,
uncertainty, terminal status, operation/sequence mismatch, invalid types and
immutable status values. They are not tests of a live deployment or evidence
of artifact provenance, approval, durable recovery, tenant isolation or actual
controller compatibility. R5-C1 cannot activate any release.

Next: review this bounded contract and exact CI, establish the separately
reviewed full integration baseline, then connect it to future authorized
lifecycle components. Operational adoption remains separate under #528/#503.
