# R5-C2a — versioned engine interface contract (#528)

This component implements typed API revision negotiation between an engine
and its future clients, such as a CLI and CI integration. It is not a
release evidence validator, deployment gate, or proof of trust in an engine.

An engine declares a finite list of exact supported major/minor revisions
and the capabilities available at each revision. A client declares the
exact revisions it understands and its required capabilities. The shared
interface is the highest explicitly common revision supporting all required
capabilities. Version numbering alone implies no compatibility, and
capabilities cannot be combined across revisions. If none matches, the
result distinguishes absence of a common revision from missing capabilities.
A missing-capabilities diagnostic describes the highest common revision.

The module is pure, standard-library Python with no external effects. It
does not inspect or trust an installed engine, validate artifacts, classify
real application upgrades, assess environment or database compatibility,
or authorize deployment. A future integration needs independently verified
engine identity and all existing operational requirements. API revisions
are not GamerHQ release numbers. No particular real RC transition is
supported by this component alone.

The branch starts at exact R5-C1 head
0f064b2c0aeb412c095979474e35a87a67ade4ec, whose offline CI passed. It
adds a disjoint domain module; no existing component is modified. The
full integration baseline, real adapters and operational qualification
remain subject to separate review. No RC33 source or rejected operation
is copied, modified or reproduced.

Run the new focused tests using the repository's normal offline isolation:

    python -m pytest -q tests/test_release_engine_contract.py

Tests cover two clients sharing one engine, explicit revision negotiation,
unavailable and conflicting revisions, capability separation, immutable
inputs and rejected invalid types. They use synthetic inputs and do not
establish actual engine identity, compatibility or release readiness.
