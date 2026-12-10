"""Immutable RC20 Skill-upgrade admission evidence, without activation.

RC19 remains the exact fallback. This module has no Docker build, stop,
start, profile mutation, or Gateway operation. Protected enrollment and
cutover must call these checks; a successful probe is not authorization.
"""
import json

from .policy import Denied
from .shallow_packages import inspect_image
from . import rc19_packages as retained_rc19
from .rc10_packages import (
    CAPABILITIES, SDK_VERSION, SDK_SHA256, verify_candidate_sdk,
    _rehearse_restored_tenants, _verify_restore_rehearsal,
)
from .host_promotion import require_runtime_lifecycle

BASELINE_IMAGE = retained_rc19.CANDIDATE_IMAGE
BASELINE_COMMIT = retained_rc19.CANDIDATE_COMMIT
# Actual rootless Docker image ID, independently read back on the VPS.
# Owner-reported RC20_PUBLIC_IMAGE_INTAKE_PASS and RC20_SEALED_IMAGE_PASS.
PUBLIC_IMAGE = "sha256:bd5faab78564280f1793afb957d700223e6f92d0971755ba30504a07ac8f8ad6"
CANDIDATE_IMAGE = "sha256:ce44137209db3d4789f1b4d57c4f0efc03bf2a74d4e29fab6440da95e7a9ae7a"
CANDIDATE_COMMIT = "94525b417fe0701ff24aa39d13fa75886b47c93b"
SKILL_VERSION = "0.1.6"
FALLBACK_VERSION = "0.1.5"
SKILL_SHA256 = "d4691fb25764a276d9fda98e125baab32ffbacc530485d93890a638bb7b02049"
FALLBACK_SKILL_SHA256 = retained_rc19.SKILL_SHA256
SKILL_COMMIT = "8744b9f1bc4ba6aa5878ea94bc538062bcd9d534"


def require_staging(backend):
    if backend.profile.get("environment") != "staging":
        raise Denied("OPERATION_NOT_ALLOWED")


def require_retained_release(release, installed_version):
    """RC19 retained the original reviewed 0.1.4 descriptor on disk."""
    from .shallow_packages import require_retained_release as historical_release
    historical_release(release, "0.1.4")
    if installed_version != FALLBACK_VERSION:
        raise Denied("VERSION_REQUIRES_OWNER")


def inventory(backend, image):
    argv = ["docker", "run", "--rm", "--pull", "never", "--network", "none",
            "--read-only", "--log-driver", "none", "--cap-drop", "ALL",
            "--security-opt", "no-new-privileges:true", "--user", "10001:10001",
            "--memory", "128m", "--pids-limit", "32", "--entrypoint", "python",
            image, "-m", "tools.production_reviewed_update", "inventory"]
    return json.loads(backend.run(argv, timeout=60))


def require_inventory_delta(before, after):
    """Allow exactly Event Manager 0.1.5 -> 0.1.6, nothing else."""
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
    expected["event-manager"][1] = SKILL_VERSION
    packages["gamerhq-skill-event-manager"] = SKILL_VERSION
    if after != {"entries": expected, "packages": packages}:
        raise Denied("IMMUTABLE_RELEASE_CHANGED")


def verify_candidate_image(backend):
    require_staging(backend)
    public = inspect_image(backend, PUBLIC_IMAGE, CANDIDATE_COMMIT)
    candidate = inspect_image(backend, CANDIDATE_IMAGE, CANDIDATE_COMMIT, final=True)
    if len(public) != 18 or len(candidate) != 21 or candidate[:18] != public:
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
            "/opt/skill-release/gamerhq_skill_event_manager-0.1.6-py3-none-any.whl"]
    result = json.loads(backend.run(argv, timeout=60))
    if result != {"healthy": True, "gatewayStarted": False, "artifactSha256": SKILL_SHA256,
                  "runtimeApi": "1", "capabilities": list(CAPABILITIES)}:
        raise Denied("OFFLINE_PROBE_FAILED")
    return candidate


def verify_pair(backend):
    require_staging(backend)
    retained_rc19.verify_candidate_image(backend)
    layers = verify_candidate_image(backend)
    require_inventory_delta(inventory(backend, BASELINE_IMAGE), inventory(backend, CANDIDATE_IMAGE))
    return {"state": "RC20_PAIR_VERIFIED", "candidateImage": CANDIDATE_IMAGE,
            "fallbackImage": BASELINE_IMAGE, "candidateCommit": CANDIDATE_COMMIT,
            "candidateLayers": len(layers), "sdkVersion": SDK_VERSION, "sdkSha256": SDK_SHA256,
            "candidateVersion": SKILL_VERSION, "fallbackVersion": FALLBACK_VERSION,
            "skillSha256": SKILL_SHA256, "fallbackSkillSha256": FALLBACK_SKILL_SHA256,
            "gatewayStarted": False, "activationAuthorized": False}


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
        retained_rc19.verify_candidate_image(backend)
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
            or proof["candidateLayers"] != 21
            or proof != {"state": "RC20_PAIR_VERIFIED", "candidateImage": CANDIDATE_IMAGE,
                "fallbackImage": BASELINE_IMAGE, "candidateCommit": CANDIDATE_COMMIT,
                "candidateLayers": proof["candidateLayers"], "sdkVersion": SDK_VERSION,
                "sdkSha256": SDK_SHA256, "candidateVersion": SKILL_VERSION,
                "fallbackVersion": FALLBACK_VERSION, "skillSha256": SKILL_SHA256,
                "fallbackSkillSha256": FALLBACK_SKILL_SHA256,
                "gatewayStarted": False, "activationAuthorized": False}):
        raise Denied("PILOT_CHECKPOINT_REJECTED")


def require_prestart_rollback(record, current):
    """RC20 cannot automatically downgrade after any possible candidate start.

    Even unchanged SQLite content cannot prove absence of remote Discord effects.
    Caller must stop any running candidate and retain the recovery latch and
    checkpoints before invoking this guard; it performs no mutation itself.
    """
    if (record.get('candidateMayHaveStarted') is not False
            or record.get('phase') not in {'STOPPING', 'CHECKPOINTED', 'ROLLING_BACK'}
            or not isinstance(current, dict) or current.get('Image') != BASELINE_IMAGE
            or current.get('State', {}).get('Running') is not False):
        raise Denied('RECOVERY_REQUIRES_OWNER')
