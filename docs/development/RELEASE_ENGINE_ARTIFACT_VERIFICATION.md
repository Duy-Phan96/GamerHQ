# R5-C2b — offline artifact byte-integrity verification (#528)

The existing R2–R4 tools provide advisory evidence and metadata comparisons.
The new release_engine.artifact component checks actual bytes from an
already-open binary stream against an explicit expected size and SHA-256.
It is intentionally independent of the status and API negotiation modules.

The caller supplies the expected identity from an independent source and a
fresh binary stream at the beginning of a stable object. The result is one
of MATCH, SIZE_MISMATCH, DIGEST_MISMATCH or UNREADABLE. A matching digest
cannot compensate for an incorrect size. A larger stream is rejected after
one extra byte, without reading the remaining contents. Reads are bounded
to one MiB per request; the stream is neither closed nor rewound. Partial
reads are supported. Error results contain only a classification and the
number of accepted bytes read, not stream data or exception contents.

This is byte integrity, not authentication, provenance, image identity,
an environment check, a deployment decision or a proof of authorization.
The caller is responsible for authenticating expected metadata and binding
the stream to the object being assessed, including immutable source and
lifetime guarantees. The module does not open paths, select files, run
commands, fetch network resources or inspect installed runtime payloads.
It does not impose a timeout on a caller's blocking stream.

Tests use ordinary disposable binary files and synthetic byte streams.
They cover actual file contents, altered same-size content, early EOF,
trailing bytes, empty content, bounded and short reads, read failures,
invalid input, and preservation of caller ownership. Run through the
repository's standard offline pytest entry point:

    python -m pytest -q tests/test_release_engine_artifact.py

The isolated branch is based on Develop 61e4d056f9b4f99fbf54891c189390c698cfee08
(the merged #578 tree). This is an independently reviewable offline
component, not the full R5 operational integration baseline. No existing
controller or RC33 helper is modified, and no existing runtime check is
replaced. Operational integration still requires reviewed source identity,
historical regression coverage, actual environment and artifact binding,
and all existing approval and recovery obligations.
