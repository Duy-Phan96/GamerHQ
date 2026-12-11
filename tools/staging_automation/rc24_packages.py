"""Immutable RC24 same-version security-release admission evidence, without activation.

RC23 remains the exact fallback. This module has no Docker build, stop,
start, profile mutation, or Gateway operation. Protected enrollment and
cutover must call these checks; a successful probe is not authorization.
"""
import json
import re

from .policy import Denied
from .shallow_packages import inspect_image
from . import rc23_packages as retained_rc23
from .rc21_inventory import _expected
from .rc10_packages import (
    CAPABILITIES, SDK_PROBE,
    _rehearse_restored_tenants, _verify_restore_rehearsal,
)
from .host_promotion import require_runtime_lifecycle

BASELINE_IMAGE = retained_rc23.CANDIDATE_IMAGE
BASELINE_COMMIT = retained_rc23.CANDIDATE_COMMIT
# Actual rootless Docker image ID, independently read back on the VPS.
# Owner-reported RC24_PUBLIC_IMAGE_INTAKE_PASS and RC24_SEALED_IMAGE_PASS.
PUBLIC_IMAGE = "sha256:5f2df6d150c99eb031b399f689ba9875abcbcce02baf16d0d82c3799faf87196"
CANDIDATE_IMAGE = "sha256:be08f3cb7796c2abefa7c823f0d3e7a1300d95f1cd3c1876628123afb07e5f81"
CANDIDATE_COMMIT = "f5390dd15784a204049ec6a25b9f60001fc23a08"
SDK_VERSION = "0.3.3"
SDK_SHA256 = "5db5a43d6f54fd674e3b5230a1d3a05abd61feda59722188b92f559bd5238b57"
SDK_COMMIT = "77184ebb255b02c72617ad3c282e9f0c17b3108b"
FALLBACK_SDK_VERSION = retained_rc23.SDK_VERSION
FALLBACK_SDK_SHA256 = retained_rc23.SDK_SHA256
SKILL_VERSION = "0.1.7"
FALLBACK_VERSION = retained_rc23.SKILL_VERSION
SKILL_SHA256 = "88fd90635d329b6a5b58e6a787c7975f7a932d07d9403d840618bd46793b3a45"
FALLBACK_SKILL_SHA256 = retained_rc23.SKILL_SHA256
SKILL_COMMIT = "9d3657da26d18ebebab226941c6c28c72221d156"


PROGRESSION_VERSION = "0.2.0"

# Compare the actual files inherited from the immutable public image. The
# owner seal already verified the published wheel; this probe is a separate
# offline readback, not a second download or a package installation.
PROGRESSION_PROBE = """
from importlib.metadata import distribution
from pathlib import Path
from hashlib import sha256
import json

dist = distribution("gamerhq-skill-xp-progression")
if dist.version != "0.2.0":
    raise ValueError("Progression version mismatch")
prefix = "gamerhq_skill_xp_progression/"
meta = "gamerhq_skill_xp_progression-0.2.0.dist-info/"
package = Path(dist.locate_file(prefix))
files = [p for p in package.rglob("*")
         if p.is_file() and "__pycache__" not in p.parts and p.suffix != ".pyc"]
names = {prefix + p.relative_to(package).as_posix() for p in files}
recorded = {str(f) for f in dist.files if str(f).startswith(prefix)
            and "__pycache__" not in f.parts and f.suffix != ".pyc"}
if names != recorded or names != {prefix + "__init__.py", prefix + "progression.py"}:
    raise ValueError("Progression file set mismatch")
names |= {meta + "METADATA", meta + "entry_points.txt"}
print(json.dumps({n: sha256(Path(dist.locate_file(n)).read_bytes()).hexdigest()
                  for n in sorted(names)}, sort_keys=True))
"""


def progression_payload(backend, image):
    require_staging(backend)
    if image not in (PUBLIC_IMAGE, CANDIDATE_IMAGE, BASELINE_IMAGE):
        raise Denied("IMMUTABLE_RELEASE_CHANGED")
    argv = ["docker", "run", "--rm", "--pull", "never", "--network", "none",
            "--read-only", "--no-healthcheck", "--log-driver", "none",
            "--cap-drop", "ALL", "--security-opt", "no-new-privileges:true",
            "--user", "10001:10001", "--memory", "128m", "--pids-limit", "32",
            "--entrypoint", "python", image, "-I", "-B", "-c", PROGRESSION_PROBE]
    try:
        proof = json.loads(backend.run(argv, timeout=60))
        if (not isinstance(proof, dict) or len(proof) != 4
                or "gamerhq_skill_xp_progression/__init__.py" not in proof
                or "gamerhq_skill_xp_progression/progression.py" not in proof
                or "gamerhq_skill_xp_progression-0.2.0.dist-info/METADATA" not in proof
                or "gamerhq_skill_xp_progression-0.2.0.dist-info/entry_points.txt" not in proof
                or any(not isinstance(value, str) or not re.fullmatch("[0-9a-f]{64}", value)
                       for value in proof.values())):
            raise ValueError("Invalid payload proof")
    except (ValueError, TypeError):
        raise Denied("OFFLINE_PROBE_FAILED") from None
    return proof


def require_inventory_delta(before, after):
    """No package or entry-point delta is permitted, even equal unknown inventories."""
    expected = _expected(SDK_VERSION, SKILL_VERSION)
    if before != expected or after != expected:
        raise Denied("IMMUTABLE_RELEASE_CHANGED")


def require_staging(backend):
    if backend.profile.get("environment") != "staging":
        raise Denied("OPERATION_NOT_ALLOWED")


def require_retained_release(release, installed_version):
    """RC23 retained the original reviewed 0.1.4 descriptor on disk."""
    from .shallow_packages import require_retained_release as historical_release
    historical_release(release, "0.1.4")
    if installed_version != FALLBACK_VERSION:
        raise Denied("VERSION_REQUIRES_OWNER")


def inventory(backend, image):
    argv = ["docker", "run", "--rm", "--pull", "never", "--network", "none",
            "--read-only", "--no-healthcheck", "--log-driver", "none", "--cap-drop", "ALL",
            "--security-opt", "no-new-privileges:true", "--user", "10001:10001",
            "--memory", "128m", "--pids-limit", "32", "--entrypoint", "python",
            image, "-m", "tools.production_reviewed_update", "inventory"]
    return json.loads(backend.run(argv, timeout=60))


def verify_candidate_sdk(backend, image):
    require_staging(backend)
    if image != CANDIDATE_IMAGE:
        raise Denied("IMMUTABLE_RELEASE_CHANGED")
    probe = SDK_PROBE.replace("print('PASS')", "from skill_runtime import SkillContext\nif 'management_authority' not in SkillContext.__dataclass_fields__:\n    raise ValueError('SDK authority contract missing')\nprint('PASS')")
    argv = ["docker", "run", "--rm", "--pull", "never", "--network", "none",
            "--read-only", "--no-healthcheck", "--log-driver", "none", "--cap-drop", "ALL",
            "--security-opt", "no-new-privileges:true", "--user", "10001:10001",
            "--memory", "128m", "--pids-limit", "32", "--entrypoint", "python",
            image, "-I", "-B", "-c", probe,
            "/opt/skill-release/gamerhq_skill_sdk-0.3.3-py3-none-any.whl",
            SDK_VERSION, SDK_SHA256]
    if backend.run(argv, timeout=60).strip() != "PASS":
        raise Denied("OFFLINE_PROBE_FAILED")


def verify_candidate_image(backend):
    require_staging(backend)
    public = inspect_image(backend, PUBLIC_IMAGE, CANDIDATE_COMMIT)
    candidate = inspect_image(backend, CANDIDATE_IMAGE, CANDIDATE_COMMIT, final=True)
    if len(public) != 18 or len(candidate) != 21 or candidate[:18] != public:
        raise Denied("OFFLINE_PROBE_FAILED")
    verify_candidate_sdk(backend, CANDIDATE_IMAGE)
    argv = ["docker", "run", "--rm", "--pull", "never", "--network", "none",
            "--read-only", "--no-healthcheck", "--log-driver", "none", "--cap-drop", "ALL",
            "--security-opt", "no-new-privileges:true", "--user", "10001:10001",
            "--memory", "128m", "--pids-limit", "32",
            "--tmpfs", "/tmp:rw,noexec,nosuid,size=32m", "--entrypoint", "python",
            CANDIDATE_IMAGE, "-m", "tools.skill_image_probe", "--skill-id", "event-manager",
            "--distribution", "gamerhq-skill-event-manager", "--version", SKILL_VERSION,
            "--sha256", SKILL_SHA256, "--wheel",
            "/opt/skill-release/gamerhq_skill_event_manager-0.1.7-py3-none-any.whl"]
    result = json.loads(backend.run(argv, timeout=60))
    if result != {"healthy": True, "gatewayStarted": False, "artifactSha256": SKILL_SHA256,
                  "runtimeApi": "1", "capabilities": list(CAPABILITIES)}:
        raise Denied("OFFLINE_PROBE_FAILED")
    if progression_payload(backend, PUBLIC_IMAGE) != progression_payload(backend, CANDIDATE_IMAGE):
        raise Denied("OFFLINE_PROBE_FAILED")
    return candidate


def verify_pair(backend):
    require_staging(backend)
    retained_rc23.verify_candidate_image(backend)
    layers = verify_candidate_image(backend)
    if progression_payload(backend, BASELINE_IMAGE) != progression_payload(backend, CANDIDATE_IMAGE):
        raise Denied("OFFLINE_PROBE_FAILED")
    require_inventory_delta(inventory(backend, BASELINE_IMAGE), inventory(backend, CANDIDATE_IMAGE))
    return {"state": "RC24_PAIR_VERIFIED", "candidateImage": CANDIDATE_IMAGE,
            "fallbackImage": BASELINE_IMAGE, "candidateCommit": CANDIDATE_COMMIT,
            "candidateLayers": len(layers), "sdkVersion": SDK_VERSION, "sdkSha256": SDK_SHA256,
            "fallbackSdkVersion": FALLBACK_SDK_VERSION, "fallbackSdkSha256": FALLBACK_SDK_SHA256,
            "candidateVersion": SKILL_VERSION, "fallbackVersion": FALLBACK_VERSION,
            "skillSha256": SKILL_SHA256, "fallbackSkillSha256": FALLBACK_SKILL_SHA256,
            "progressionVersion": PROGRESSION_VERSION, "progressionPayloadUnchanged": True,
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
        retained_rc23.verify_candidate_image(backend)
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
            or proof != {"state": "RC24_PAIR_VERIFIED", "candidateImage": CANDIDATE_IMAGE,
                "fallbackImage": BASELINE_IMAGE, "candidateCommit": CANDIDATE_COMMIT,
                "candidateLayers": proof["candidateLayers"], "sdkVersion": SDK_VERSION,
                "sdkSha256": SDK_SHA256, "fallbackSdkVersion": FALLBACK_SDK_VERSION,
                "fallbackSdkSha256": FALLBACK_SDK_SHA256, "candidateVersion": SKILL_VERSION,
                "fallbackVersion": FALLBACK_VERSION, "skillSha256": SKILL_SHA256,
                "fallbackSkillSha256": FALLBACK_SKILL_SHA256,
                "progressionVersion": PROGRESSION_VERSION, "progressionPayloadUnchanged": True,
            "gatewayStarted": False, "activationAuthorized": False}):
        raise Denied("PILOT_CHECKPOINT_REJECTED")


def require_prestart_rollback(record, current):
    """RC24 cannot automatically downgrade after any possible candidate start.

    Even unchanged SQLite content cannot prove absence of remote Discord effects.
    Caller must stop any running candidate and retain the recovery latch and
    checkpoints before invoking this guard; it performs no mutation itself.
    """
    if (record.get('candidateMayHaveStarted') is not False
            or record.get('phase') not in {'STOPPING', 'CHECKPOINTED', 'ROLLING_BACK'}
            or not isinstance(current, dict) or current.get('Image') != BASELINE_IMAGE
            or current.get('State', {}).get('Running') is not False):
        raise Denied('RECOVERY_REQUIRES_OWNER')
