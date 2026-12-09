"""Immutable RC15 Host-only admission evidence, without activation.

RC14 remains the exact fallback. This module has no Docker build, stop,
start, profile mutation, or Gateway operation. Protected enrollment and
cutover must call these checks; a successful probe is not authorization.
"""
import json

from .policy import Denied
from .shallow_packages import inspect_image
from . import rc14_packages as retained_rc14
from .rc10_packages import (
    CAPABILITIES, SDK_VERSION, SDK_SHA256, verify_candidate_sdk,
    _rehearse_restored_tenants, _verify_restore_rehearsal,
)
from .host_promotion import require_runtime_lifecycle

BASELINE_IMAGE = retained_rc14.CANDIDATE_IMAGE
BASELINE_COMMIT = retained_rc14.CANDIDATE_COMMIT
# Actual rootless Docker image ID, independently read back on the VPS.
# Public export run 48288376080; archive SHA256 7c8ad35a023e51d041837ad18ccb7637938af4ac1241540ac01b12d43dfd34e8.
PUBLIC_IMAGE = "sha256:bfbdc909a2602a676134d58754d79d1ae18e9a40ee40749fed951f131a45390a"
CANDIDATE_IMAGE = "sha256:1a2357f66a655672b136ce818d40a936c6bc23f83a879b99253fc9f21f952d3c"
CANDIDATE_COMMIT = "bd11d95d031541d7faea4203170c6db411ad2843"
SKILL_VERSION = "0.1.5"
FALLBACK_VERSION = "0.1.5"
SKILL_SHA256 = "ae384e1acb648b70517fd9d4cb40c25067a84ad0a1856a2479f50cf89fe9ca49"
SKILL_COMMIT = "673a7efe0358a292ba9fa9cc65ac472b7690f241"


def require_staging(backend):
    if backend.profile.get("environment") != "staging":
        raise Denied("OPERATION_NOT_ALLOWED")


def require_retained_release(release, installed_version):
    """RC14 intentionally retained the original RC13 descriptor on disk."""
    from .shallow_packages import require_retained_release as historical_release
    historical_release(release, "0.1.4")
    if installed_version != SKILL_VERSION:
        raise Denied("VERSION_REQUIRES_OWNER")


def inventory(backend, image):
    argv = ["docker", "run", "--rm", "--pull", "never", "--network", "none",
            "--read-only", "--log-driver", "none", "--cap-drop", "ALL",
            "--security-opt", "no-new-privileges:true", "--user", "10001:10001",
            "--memory", "128m", "--pids-limit", "32", "--entrypoint", "python",
            image, "-m", "tools.production_reviewed_update", "inventory"]
    return json.loads(backend.run(argv, timeout=60))


def require_inventory_unchanged(before, after):
    """Both images must contain the same exact reviewed inventory."""
    expected = {
        "awin-affiliate": ["gamerhq-skill-awin-affiliate", "0.9.3", "gamerhq_skill_awin_affiliate:create_skill"],
        "event-manager": ["gamerhq-skill-event-manager", FALLBACK_VERSION, "gamerhq_skill_event_manager:create_skill"],
        "progression": ["gamerhq-skill-xp-progression", "0.2.0", "gamerhq_skill_xp_progression:create_skill"],
        "recurring-posts": ["gamerhq-skill-recurring-posts", "1.2.3", "gamerhq_skill_recurring_posts:create_skill"],
    }
    packages = {row[0]: row[1] for row in expected.values()}
    packages["gamerhq-skill-sdk"] = SDK_VERSION
    if before != {"entries": expected, "packages": packages}:
        raise Denied("IMMUTABLE_RELEASE_CHANGED")
    if after != {"entries": expected, "packages": packages}:
        raise Denied("IMMUTABLE_RELEASE_CHANGED")


def verify_candidate_image(backend):
    require_staging(backend)
    public = inspect_image(backend, PUBLIC_IMAGE, CANDIDATE_COMMIT)
    candidate = inspect_image(backend, CANDIDATE_IMAGE, CANDIDATE_COMMIT, final=True)
    if len(public) != 18 or not 1 <= len(candidate) - len(public) <= 4 or candidate[:18] != public:
        raise Denied("OFFLINE_PROBE_FAILED")
    verify_candidate_sdk(backend, CANDIDATE_IMAGE)
    argv = ["docker", "run", "--rm", "--pull", "never", "--network", "none",
            "--read-only", "--log-driver", "none", "--cap-drop", "ALL",
            "--security-opt", "no-new-privileges:true", "--user", "10001:10001",
            "--memory", "128m", "--pids-limit", "32",
            "--tmpfs", "/tmp:rw,noexec,nosuid,size=32m", "--entrypoint", "python",
            CANDIDATE_IMAGE, "-m", "tools.skill_image_probe", "--skill-id", "event-manager",
            "--distribution", "gamerhq-skill-event-manager", "--version", SKILL_VERSION,
            "--sha256", SKILL_SHA256, "--wheel",
            "/opt/skill-release/gamerhq_skill_event_manager-0.1.5-py3-none-any.whl"]
    result = json.loads(backend.run(argv, timeout=60))
    if result != {"healthy": True, "gatewayStarted": False, "artifactSha256": SKILL_SHA256,
                  "runtimeApi": "1", "capabilities": list(CAPABILITIES)}:
        raise Denied("OFFLINE_PROBE_FAILED")
    return candidate


def verify_pair(backend):
    require_staging(backend)
    retained_rc14.verify_candidate_image(backend)
    layers = verify_candidate_image(backend)
    require_inventory_unchanged(inventory(backend, BASELINE_IMAGE), inventory(backend, CANDIDATE_IMAGE))
    return {"state": "RC15_PAIR_VERIFIED", "candidateImage": CANDIDATE_IMAGE,
            "fallbackImage": BASELINE_IMAGE, "candidateCommit": CANDIDATE_COMMIT,
            "candidateLayers": len(layers), "sdkVersion": SDK_VERSION, "sdkSha256": SDK_SHA256,
            "candidateVersion": SKILL_VERSION, "fallbackVersion": FALLBACK_VERSION,
            "skillSha256": SKILL_SHA256, "gatewayStarted": False, "activationAuthorized": False}


def rehearse_restored_tenants(backend, candidate, fallback, preview, *, run=None):
    require_staging(backend)
    if candidate != CANDIDATE_IMAGE or fallback != BASELINE_IMAGE:
        raise Denied("PILOT_CHECKPOINT_REJECTED")
    return _rehearse_restored_tenants(backend, candidate, fallback, preview,
        expected_fallback=BASELINE_IMAGE, fallback_version=FALLBACK_VERSION,
        candidate_version=SKILL_VERSION, run=run)


def verify_restore_rehearsal(prepared):
    if prepared.get("candidateImage") != CANDIDATE_IMAGE:
        raise Denied("PILOT_CHECKPOINT_REJECTED")
    _verify_restore_rehearsal(prepared, expected_fallback=BASELINE_IMAGE,
        fallback_version=FALLBACK_VERSION, candidate_version=SKILL_VERSION)


def require_runtime_package(backend, image, retained, runtime):
    require_staging(backend)
    if image == CANDIDATE_IMAGE:
        version = SKILL_VERSION
        verify_candidate_image(backend)
    elif image == BASELINE_IMAGE:
        version = FALLBACK_VERSION
        retained_rc14.verify_candidate_image(backend)
    else:
        raise Denied("IMMUTABLE_RELEASE_CHANGED")
    if runtime.get("version") != version:
        raise Denied("VERSION_REQUIRES_OWNER")
    require_runtime_lifecycle(retained, runtime)

def verify_prepared_packages(prepared):
    proof = prepared.get("packageQualification")
    if (prepared.get("candidateImage") != CANDIDATE_IMAGE
            or not isinstance(proof, dict)
            or type(proof.get("candidateLayers")) is not int
            or not 19 <= proof["candidateLayers"] <= 22
            or proof != {"state": "RC15_PAIR_VERIFIED", "candidateImage": CANDIDATE_IMAGE,
                "fallbackImage": BASELINE_IMAGE, "candidateCommit": CANDIDATE_COMMIT,
                "candidateLayers": proof["candidateLayers"], "sdkVersion": SDK_VERSION,
                "sdkSha256": SDK_SHA256, "candidateVersion": SKILL_VERSION,
                "fallbackVersion": FALLBACK_VERSION, "skillSha256": SKILL_SHA256,
                "gatewayStarted": False, "activationAuthorized": False}):
        raise Denied("PILOT_CHECKPOINT_REJECTED")
