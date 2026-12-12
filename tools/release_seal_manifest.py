"""Offline expected-input manifests for two narrow seal profiles.

No execution plan, network, Docker, artifact verification or deployment.
Every operational gate stays NOT_RUN, even for an internally valid manifest.
"""
from __future__ import annotations

import argparse
import hashlib
import hmac
import json
import re
from pathlib import Path

SCHEMA = 1
PROFILE = "event-manager-only-overlay-v1"
HOST_ONLY_PROFILE = "host-only-unchanged-skills-v1"
HOST_ONLY_CHECKS = (
    "fallback_sdk_installed_bytes",
    "fallback_candidate_event_probe_equality",
    "exact_unchanged_skill_inventory",
)
HOST = "Duy-Phan96/GamerHQ"
SHA = r"[0-9a-f]{40}"
HASH = r"sha256:[0-9a-f]{64}"
RC = r"1\.0\.0-beta\.2-rc([1-9][0-9]{0,5})"
VERSION = r"(?:0|[1-9][0-9]{0,5})\.(?:0|[1-9][0-9]{0,5})\.(?:0|[1-9][0-9]{0,5})"
REF = r"release/[A-Za-z0-9][A-Za-z0-9._-]{0,100}"
MAX_BYTES = 64 * 1024
MAX_ID = 2**63 - 1
GATES = (
    "source_ci_and_skill_publication",
    "privilege_lock_and_live_baseline",
    "export_metadata_and_zip_bytes",
    "proof_archive_locks_and_packages",
    "oci_descriptor_bytes_platform_and_ancestry",
    "imported_image_and_build_commit",
    "verified_wheels_and_offline_overlay",
    "sealed_image_and_dependency_check",
    "installed_bytes_runtime_api_and_capabilities",
    "unchanged_payload_and_exact_inventory_delta",
    "unchanged_live_snapshots_and_seal_receipt",
)
PUBLIC_SKILLS = (
    "gamerhq-skill-xp-progression",
    "gamerhq-skill-recurring-posts",
    "gamerhq-skill-awin-affiliate",
)
EVENT_CAPS = frozenset(("storage.skill", "storage.atomic", "scheduler.jobs",
                        "discord.resources.manage"))
XP_CAPS = frozenset(("storage.skill", "storage.atomic", "audit.write",
                     "discord.messages.send", "discord.channels.read",
                     "discord.members.read", "discord.roles.manage"))


class ManifestError(ValueError):
    """Fixed diagnostic codes; never interpolate untrusted values."""


def need(condition, reason):
    if not condition:
        raise ManifestError(reason)


def exact(value, *keys):
    need(type(value) is dict and set(value) == set(keys), "UNEXPECTED_FIELDS")
    return value


def match(value, pattern):
    return type(value) is str and re.fullmatch(pattern, value) is not None


def integer(value, maximum=MAX_ID):
    return type(value) is int and 0 < value <= maximum


def digest(value):
    return match(value, HASH)


def version(value):
    return match(value, VERSION)


def unique_pairs(pairs):
    result = {}
    for key, value in pairs:
        need(key not in result, "DUPLICATE_KEY")
        result[key] = value
    return result


def no_constant(_):
    raise ManifestError("INVALID_JSON_CONSTANT")


def parse(raw):
    need(type(raw) is bytes and 0 < len(raw) <= MAX_BYTES, "INPUT_SIZE")
    try:
        return json.loads(raw.decode("utf-8"), object_pairs_hook=unique_pairs,
                          parse_constant=no_constant)
    except ManifestError:
        raise
    except (ValueError, UnicodeError, RecursionError):
        raise ManifestError("INVALID_JSON") from None


def canonical(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=True,
                      allow_nan=False).encode("ascii")


def sha256(data):
    return "sha256:" + hashlib.sha256(data).hexdigest()


def file_digest():
    # The caller independently supplies the expected reviewed module hash.
    return sha256(Path(__file__).read_bytes())


def identity(value):
    exact(value, "commit", "version", "image")
    need(match(value["commit"], SHA) and match(value["version"], RC)
         and digest(value["image"]), "INVALID_BASELINE_IDENTITY")
    return int(re.fullmatch(RC, value["version"]).group(1))


def artifact(value):
    exact(value, "id", "digest", "size")
    need(integer(value["id"]) and digest(value["digest"])
         and integer(value["size"], 1024**3), "INVALID_ARTIFACT")


def package(value):
    exact(value, "version", "source_sha256")
    need(version(value["version"]) and digest(value["source_sha256"]), "INVALID_PACKAGE")


def caps(value, expected):
    need(type(value) is list and all(type(x) is str for x in value)
         and len(value) == len(expected) and set(value) == expected, "CAPABILITY_PROFILE_MISMATCH")


def run(value):
    need(integer(value), "INVALID_RUN_ID")
    return value


def unchanged_inventory(m, event):
    """Compare two expected inventories, not observations of installed bytes."""
    expected = dict(m["public_packages"])
    expected["gamerhq-skill-sdk"] = m["overlay"]["sdk"]
    expected["gamerhq-skill-event-manager"] = {
        "version": event["version"], "source_sha256": event["source_sha256"],
    }
    fallback = exact(m["fallback_packages"], *expected)
    for value in fallback.values():
        package(value)
    need(fallback == expected, "HOST_ONLY_INVENTORY_MISMATCH")


def shape(manifest):
    """Validate expected parameters only. No observation is consulted."""
    need(type(manifest) is dict, "UNEXPECTED_FIELDS")
    host_only = manifest.get("profile") == HOST_ONLY_PROFILE
    keys = ("schema", "profile", "implementation_sha256", "candidate",
            "fallback", "production", "host_runs", "export", "overlay", "public_packages")
    m = exact(manifest, *(keys + ("fallback_packages",) if host_only else keys))
    need(type(m["schema"]) is int and m["schema"] == SCHEMA
         and m["profile"] in (PROFILE, HOST_ONLY_PROFILE), "UNSUPPORTED_PROFILE")
    need(digest(m["implementation_sha256"]), "INVALID_IMPLEMENTATION_DIGEST")
    c = exact(m["candidate"], "repo", "commit", "version", "ref", "base")
    need(c["repo"] == HOST and match(c["commit"], SHA) and match(c["version"], RC)
         and match(c["ref"], REF) and ".." not in c["ref"] and not c["ref"].endswith(".lock")
         and match(c["base"], r"docker\.io/library/python@" + HASH), "INVALID_CANDIDATE")
    candidate_rc = int(re.fullmatch(RC, c["version"]).group(1))
    fallback_rc, production_rc = identity(m["fallback"]), identity(m["production"])
    need(production_rc <= fallback_rc < candidate_rc, "INVALID_VERSION_ORDER")
    need(c["commit"] not in (m["fallback"]["commit"], m["production"]["commit"]),
         "CANDIDATE_EQUALS_BASELINE")
    # Production may legitimately still be the same version/image as fallback.
    f, p = m["fallback"], m["production"]
    need((f["version"] == p["version"]) == (f["commit"] == p["commit"])
         and (f["commit"] == p["commit"]) == (f["image"] == p["image"]),
         "BASELINE_IDENTITY_CONFLICT")

    h = exact(m["host_runs"], "full", "shallow", "export")
    ids = [run(h[k]) for k in ("full", "shallow", "export")]
    e = exact(m["export"], "public_image", "config_digest", "source_archive_sha256",
              "image_archive_sha256", "image_archive_bytes", "artifacts", "locks",
              "base_layers", "public_layers", "sealed_layers", "max_final_layers", "platform")
    for key in ("public_image", "config_digest", "source_archive_sha256", "image_archive_sha256"):
        need(digest(e[key]), "INVALID_EXPORT_DIGEST")
    need(len({e["public_image"], e["config_digest"], f["image"], p["image"]})
         == (3 if f["image"] == p["image"] else 4), "IMAGE_IDENTITY_CONFLICT")
    need(integer(e["image_archive_bytes"], 1024**3), "INVALID_ARCHIVE_SIZE")
    a = exact(e["artifacts"], "shallow-host-proof", "shallow-host-public-image")
    for x in a.values():
        artifact(x)
    need(len({x["id"] for x in a.values()}) == 2
         and len({x["digest"] for x in a.values()}) == 2, "DUPLICATE_ARTIFACT")
    locks = exact(e["locks"], "requirements.lock", "requirements-skills.lock")
    need(all(digest(x) for x in locks.values()), "INVALID_LOCK_DIGEST")
    # This first profile intentionally matches the reviewed shallow build shape,
    # not an arbitrary caller-supplied layer budget or architecture.
    need(all(type(e[k]) is int for k in ("base_layers", "public_layers",
                                        "sealed_layers", "max_final_layers"))
         and (e["base_layers"], e["public_layers"], e["sealed_layers"],
              e["max_final_layers"]) == (4, 18, 21, 32)
         and e["platform"] == "linux/amd64", "UNSUPPORTED_IMAGE_SHAPE")

    packages = exact(m["public_packages"], *PUBLIC_SKILLS)
    for x in packages.values():
        package(x)
    o = exact(m["overlay"], "sdk", "event", "progression")
    package(o["sdk"])  # SDK is recovered from the reviewed fallback image.
    event = exact(o["event"], "version", "source_sha256", "tag_commit", "pr_commit",
                  "fallback_version", "pr_runs", "main_run", "tag_run", "capabilities")
    need(version(event["version"]) and version(event["fallback_version"])
         and digest(event["source_sha256"]) and match(event["tag_commit"], SHA)
         and match(event["pr_commit"], SHA), "INVALID_EVENT_UPGRADE")
    if host_only:
        need(event["version"] == event["fallback_version"], "HOST_ONLY_EVENT_VERSION_CHANGED")
        unchanged_inventory(m, event)
    else:
        need(tuple(map(int, event["version"].split("."))) >
             tuple(map(int, event["fallback_version"].split("."))), "INVALID_EVENT_UPGRADE")
    # Three exact PR qualifications, then main and tag, as in RC26/27.
    prs = exact(event["pr_runs"], "portable", "host_pair", "official_pair")
    ids += [run(x) for x in prs.values()] + [run(event["main_run"]), run(event["tag_run"])]
    need(len(set(ids)) == len(ids), "DUPLICATE_RUN")
    caps(event["capabilities"], EVENT_CAPS)
    xp = exact(o["progression"], "tag_commit", "capabilities")
    need(match(xp["tag_commit"], SHA), "INVALID_PROGRESSION_TAG")
    caps(xp["capabilities"], XP_CAPS)
    # Progression has a single version/hash source (public_packages).
    # All public packages and SDK are unchanged across fallback/public/sealed
    # where applicable; that actual equality must be checked by the sealer.
    return m


def report(state, reason=None, manifest_digest=None):
    result = dict(state=state, authorization=False, deploymentReady=False,
                  operational_gates={gate: "NOT_RUN" for gate in GATES})
    if reason is not None:
        result["reason"] = reason
    if manifest_digest is not None:
        result["manifest_sha256"] = manifest_digest
    return result


def validate(raw, *, expected_manifest_sha256, expected_implementation_sha256):
    """Validate an independently pinned expectation set, never authorize use."""
    try:
        need(digest(expected_manifest_sha256) and digest(expected_implementation_sha256),
             "INVALID_REVIEW_DIGEST")
        m = parse(raw)
        shape(m)
        actual_implementation = file_digest()
        need(hmac.compare_digest(actual_implementation, expected_implementation_sha256)
             and hmac.compare_digest(m["implementation_sha256"], expected_implementation_sha256),
             "IMPLEMENTATION_DIGEST_MISMATCH")
        actual_manifest = sha256(canonical(m))
        need(hmac.compare_digest(actual_manifest, expected_manifest_sha256),
             "MANIFEST_DIGEST_MISMATCH")
        result = report("MANIFEST_CONSISTENT / NOT AUTHORIZATION",
                        manifest_digest=actual_manifest)
        if m["profile"] == HOST_ONLY_PROFILE:
            result["profile"] = HOST_ONLY_PROFILE
            result["host_only_checks"] = {name: "NOT_RUN" for name in HOST_ONLY_CHECKS}
        return result
    except ManifestError as exc:
        return report("MANIFEST_BLOCKED", reason=str(exc))
    except (ValueError, TypeError, KeyError, OSError, OverflowError, RecursionError):
        return report("MANIFEST_BLOCKED", reason="INVALID_OR_UNAVAILABLE_INPUT")


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("manifest")
    parser.add_argument("--expected-manifest-sha256", required=True)
    parser.add_argument("--expected-implementation-sha256", required=True)
    args = parser.parse_args(argv)
    try:
        with Path(args.manifest).open("rb") as source:
            raw = source.read(MAX_BYTES + 1)
        result = validate(raw, expected_manifest_sha256=args.expected_manifest_sha256,
                          expected_implementation_sha256=args.expected_implementation_sha256)
    except OSError:
        result = report("MANIFEST_BLOCKED", reason="INPUT_UNAVAILABLE")
    print(json.dumps(result, sort_keys=True, indent=2))
    return 0 if result["state"] == "MANIFEST_CONSISTENT / NOT AUTHORIZATION" else 2


if __name__ == "__main__":
    raise SystemExit(main())
