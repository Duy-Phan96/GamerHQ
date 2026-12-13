"""Immutable RC32 event-scoped temporary voice correction package qualification, without activation.

RC31 remains the exact fallback. This module has no Docker build, stop,
start, profile mutation, or Gateway operation. Protected enrollment and
cutover must call these checks; a successful probe is not authorization.
"""
import json
import re

from .policy import Denied
from .shallow_packages import inspect_image
from . import rc31_packages as retained_rc31
from .rc21_inventory import _expected
from .rc10_packages import (
    CAPABILITIES, SDK_PROBE,
)

BASELINE_IMAGE = retained_rc31.CANDIDATE_IMAGE
BASELINE_COMMIT = retained_rc31.CANDIDATE_COMMIT
# Actual rootless Docker image ID, independently read back on the VPS.
# Owner-reported RC32_SEALED_IMAGE_PASS.
PUBLIC_IMAGE = "sha256:f704fe0e5ad293d1e86bad54c95b0c2c83654c4f39adce2afcbeee5d8c0775cf"
CANDIDATE_IMAGE = "sha256:08a95a4d8616aba58c8020acc6fc598b1fa7188f9d3264a6b04f7f19b1af34b7"
CANDIDATE_COMMIT = "160c112c66f92a86803da0819d8d2bc590bb8ea4"
SDK_VERSION = "0.3.3"
SDK_SHA256 = "5db5a43d6f54fd674e3b5230a1d3a05abd61feda59722188b92f559bd5238b57"
SDK_COMMIT = "77184ebb255b02c72617ad3c282e9f0c17b3108b"
FALLBACK_SDK_VERSION = retained_rc31.SDK_VERSION
FALLBACK_SDK_SHA256 = retained_rc31.SDK_SHA256
SKILL_VERSION = "0.1.11"
FALLBACK_VERSION = retained_rc31.SKILL_VERSION
SKILL_SHA256 = "66a11b0d338c9d9f15b3484ac13018ff8848993a27f8de05aa17ed76958641e3"
FALLBACK_SKILL_SHA256 = retained_rc31.SKILL_SHA256
SKILL_COMMIT = "38f5dc00953dcdbb4a0c302118d4bba8e987cfb1"


PROGRESSION_VERSION = "0.3.0"
FALLBACK_PROGRESSION_VERSION = retained_rc31.PROGRESSION_VERSION
PROGRESSION_SHA256 = "e07c16b28aa975d3032166c8e51088d1bbf876607e7fab2bfda9af64659aca9d"
PROGRESSION_COMMIT = "fa5b21ecb904fe0da0b5361720d34547d99de8f8"
PROGRESSION_URL = "https://github.com/Duy-Phan96/gamerhq-skill-xp-progression/releases/download/v0.3.0/gamerhq_skill_xp_progression-0.3.0-py3-none-any.whl"
PROGRESSION_CAPABILITIES = frozenset({
    "storage.skill", "storage.atomic", "audit.write", "discord.messages.send",
    "discord.channels.read", "discord.members.read", "discord.roles.manage",
})

# Compare the actual files inherited from the immutable public image. The
# owner seal already verified the published wheel; this probe is a separate
# offline readback, not a second download or a package installation.
PROGRESSION_PROBE = """
from importlib.metadata import distribution
from pathlib import Path
from hashlib import sha256
import json

dist = distribution("gamerhq-skill-xp-progression")
if dist.version != "0.3.0":
    raise ValueError("Progression version mismatch")
prefix = "gamerhq_skill_xp_progression/"
meta = "gamerhq_skill_xp_progression-0.3.0.dist-info/"
package = Path(dist.locate_file(prefix))
files = [p for p in package.rglob("*")
         if p.is_file() and "__pycache__" not in p.parts and p.suffix != ".pyc"]
names = {prefix + p.relative_to(package).as_posix() for p in files}
recorded = {str(f) for f in dist.files if str(f).startswith(prefix)
            and "__pycache__" not in f.parts and f.suffix != ".pyc"}
if names != recorded or names != {prefix + "__init__.py", prefix + "progression.py"}:
    raise ValueError("Progression file set mismatch")
names |= {meta + "METADATA", meta + "entry_points.txt", meta + "WHEEL", meta + "direct_url.json"}
import sys
direct = json.loads(dist.read_text("direct_url.json"))
if (direct.get("url") != sys.argv[1]
        or direct.get("archive_info", {}).get("hashes", {}).get("sha256") != sys.argv[2]):
    raise ValueError("Progression published wheel provenance mismatch")
print(json.dumps({n: sha256(Path(dist.locate_file(n)).read_bytes()).hexdigest()
                  for n in sorted(names)}, sort_keys=True))
"""


def progression_payload(backend, image):
    require_staging(backend)
    if image not in (BASELINE_IMAGE, PUBLIC_IMAGE, CANDIDATE_IMAGE):
        raise Denied("IMMUTABLE_RELEASE_CHANGED")
    argv = ["docker", "run", "--rm", "--pull", "never", "--network", "none",
            "--read-only", "--no-healthcheck", "--log-driver", "none",
            "--cap-drop", "ALL", "--security-opt", "no-new-privileges:true",
            "--user", "10001:10001", "--memory", "128m", "--pids-limit", "32",
            "--entrypoint", "python", image, "-I", "-B", "-c", PROGRESSION_PROBE, PROGRESSION_URL, PROGRESSION_SHA256]
    try:
        proof = json.loads(backend.run(argv, timeout=60))
        expected = {"gamerhq_skill_xp_progression/__init__.py",
                    "gamerhq_skill_xp_progression/progression.py"}
        expected |= {"gamerhq_skill_xp_progression-0.3.0.dist-info/" + name
                     for name in ("METADATA", "entry_points.txt", "WHEEL", "direct_url.json")}
        if (not isinstance(proof, dict) or set(proof) != expected
                or any(not isinstance(value, str) or not re.fullmatch("[0-9a-f]{64}", value)
                       for value in proof.values())):
            raise ValueError("Invalid payload proof")
    except (ValueError, TypeError):
        raise Denied("OFFLINE_PROBE_FAILED") from None
    return proof


UNRELATED_PROBE = """
from importlib.metadata import distribution
from pathlib import Path
from hashlib import sha256
import json
result = {}
for name, version in (('gamerhq-skill-recurring-posts', '1.2.3'), ('gamerhq-skill-awin-affiliate', '0.9.3')):
    dist = distribution(name)
    if dist.version != version:
        raise ValueError('Unrelated Skill version mismatch')
    prefix = name.replace('-', '_') + '/'
    package = Path(dist.locate_file(prefix))
    files = {prefix + p.relative_to(package).as_posix() for p in package.rglob('*')
             if p.is_file() and '__pycache__' not in p.parts and p.suffix != '.pyc'}
    recorded = {str(f) for f in dist.files if str(f).startswith(prefix)
                and '__pycache__' not in f.parts and f.suffix != '.pyc'}
    if not files or files != recorded:
        raise ValueError('Unrelated Skill file set mismatch')
    result[name] = {n: sha256(Path(dist.locate_file(n)).read_bytes()).hexdigest() for n in sorted(files)}
print(json.dumps(result, sort_keys=True))
"""


def unrelated_payload(backend, image):
    require_staging(backend)
    if image not in (BASELINE_IMAGE, PUBLIC_IMAGE, CANDIDATE_IMAGE):
        raise Denied("IMMUTABLE_RELEASE_CHANGED")
    argv = ["docker", "run", "--rm", "--pull", "never", "--network", "none",
            "--read-only", "--no-healthcheck", "--log-driver", "none",
            "--cap-drop", "ALL", "--security-opt", "no-new-privileges:true",
            "--user", "10001:10001", "--memory", "128m", "--pids-limit", "32",
            "--entrypoint", "python", image, "-I", "-B", "-c", UNRELATED_PROBE]
    try:
        raw = backend.run(argv, timeout=60)
        if len(raw) > 65536:
            raise ValueError("Oversized proof")
        proof = json.loads(raw)
        if not isinstance(proof, dict) or set(proof) != {"gamerhq-skill-recurring-posts", "gamerhq-skill-awin-affiliate"}:
            raise ValueError("Unrelated Skill inventory mismatch")
        for name, files in proof.items():
            prefix = name.replace("-", "_") + "/"
            if not isinstance(files, dict) or not 1 <= len(files) <= 512:
                raise ValueError("Invalid file set")
            if any(not key.startswith(prefix) or ".." in key.split("/") or
                   not isinstance(value, str) or not re.fullmatch("[0-9a-f]{64}", value)
                   for key, value in files.items()):
                raise ValueError("Invalid payload digest")
    except (ValueError, TypeError, AttributeError):
        raise Denied("OFFLINE_PROBE_FAILED") from None
    return proof


def expected_inventory():
    expected = _expected(SDK_VERSION, SKILL_VERSION)
    expected["entries"]["progression"][1] = PROGRESSION_VERSION
    expected["packages"]["gamerhq-skill-xp-progression"] = PROGRESSION_VERSION
    return expected


def require_inventory_delta(before, after):
    """Only the exact reviewed Event Manager version may change; entry points and all other packages remain unchanged."""
    if before != retained_rc31.expected_inventory() or after != expected_inventory():
        raise Denied("IMMUTABLE_RELEASE_CHANGED")


def require_staging(backend):
    if backend.profile.get("environment") != "staging":
        raise Denied("OPERATION_NOT_ALLOWED")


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


def verify_skill_wheel(backend, skill_id, distribution, version, digest, filename, capabilities):
    require_staging(backend)
    argv = ["docker", "run", "--rm", "--pull", "never", "--network", "none",
            "--read-only", "--no-healthcheck", "--log-driver", "none", "--cap-drop", "ALL",
            "--security-opt", "no-new-privileges:true", "--user", "10001:10001",
            "--memory", "128m", "--pids-limit", "32", "--tmpfs", "/tmp:rw,noexec,nosuid,size=32m",
            "--entrypoint", "python", CANDIDATE_IMAGE, "-m", "tools.skill_image_probe",
            "--skill-id", skill_id, "--distribution", distribution, "--version", version,
            "--sha256", digest, "--wheel", "/opt/skill-release/" + filename]
    try:
        result = json.loads(backend.run(argv, timeout=60))
        actual = result.pop("capabilities")
        if (not isinstance(actual, list) or sorted(actual) != sorted(capabilities)
                or result != {"healthy": True, "gatewayStarted": False,
                              "artifactSha256": digest, "runtimeApi": "1"}
                or result["healthy"] is not True or result["gatewayStarted"] is not False):
            raise ValueError("Invalid Skill probe")
    except (ValueError, TypeError, KeyError, AttributeError):
        raise Denied("OFFLINE_PROBE_FAILED") from None


def verify_candidate_image(backend):
    require_staging(backend)
    public = inspect_image(backend, PUBLIC_IMAGE, CANDIDATE_COMMIT)
    candidate = inspect_image(backend, CANDIDATE_IMAGE, CANDIDATE_COMMIT, final=True)
    if len(public) != 18 or len(candidate) != 21 or candidate[:18] != public:
        raise Denied("OFFLINE_PROBE_FAILED")
    verify_candidate_sdk(backend, CANDIDATE_IMAGE)
    verify_skill_wheel(backend, "event-manager", "gamerhq-skill-event-manager",
                       SKILL_VERSION, SKILL_SHA256,
                       "gamerhq_skill_event_manager-0.1.11-py3-none-any.whl", CAPABILITIES)
    verify_skill_wheel(backend, "progression", "gamerhq-skill-xp-progression",
                       PROGRESSION_VERSION, PROGRESSION_SHA256,
                       "gamerhq_skill_xp_progression-0.3.0-py3-none-any.whl", PROGRESSION_CAPABILITIES)
    if progression_payload(backend, PUBLIC_IMAGE) != progression_payload(backend, CANDIDATE_IMAGE):
        raise Denied("OFFLINE_PROBE_FAILED")
    return candidate


def pair_receipt():
    return {"state": "RC32_PAIR_VERIFIED", "candidateImage": CANDIDATE_IMAGE,
            "fallbackImage": BASELINE_IMAGE, "candidateCommit": CANDIDATE_COMMIT,
            "candidateLayers": 21, "sdkVersion": SDK_VERSION, "sdkSha256": SDK_SHA256,
            "fallbackSdkVersion": FALLBACK_SDK_VERSION, "fallbackSdkSha256": FALLBACK_SDK_SHA256,
            "candidateVersion": SKILL_VERSION, "fallbackVersion": FALLBACK_VERSION,
            "skillSha256": SKILL_SHA256, "fallbackSkillSha256": FALLBACK_SKILL_SHA256,
            "progressionVersion": PROGRESSION_VERSION, "fallbackProgressionVersion": FALLBACK_PROGRESSION_VERSION,
            "progressionSha256": PROGRESSION_SHA256, "progressionPublicPayloadPreserved": True,
            "progressionFallbackPayloadPreserved": True,
            "unrelatedSkillPayloadsPreserved": True,
            "expectedSkillInventoryDeltaVerified": True,
            "gatewayStarted": False, "activationAuthorized": False}


def verify_pair(backend):
    require_staging(backend)
    retained_rc31.verify_candidate_image(backend)
    layers = verify_candidate_image(backend)
    if len(layers) != 21:
        raise Denied("OFFLINE_PROBE_FAILED")
    if progression_payload(backend, BASELINE_IMAGE) != progression_payload(backend, CANDIDATE_IMAGE):
        raise Denied("OFFLINE_PROBE_FAILED")
    baseline = unrelated_payload(backend, BASELINE_IMAGE)
    if baseline != unrelated_payload(backend, PUBLIC_IMAGE) or baseline != unrelated_payload(backend, CANDIDATE_IMAGE):
        raise Denied("OFFLINE_PROBE_FAILED")
    require_inventory_delta(inventory(backend, BASELINE_IMAGE), inventory(backend, CANDIDATE_IMAGE))
    return pair_receipt()


def verify_prepared_packages(prepared):
    proof = prepared.get("packageQualification")
    if (prepared.get("candidateImage") != CANDIDATE_IMAGE
            or not isinstance(proof, dict) or type(proof.get("candidateLayers")) is not int
            or proof != pair_receipt()
            or any(proof.get(key) is not value for key, value in pair_receipt().items()
                   if isinstance(value, bool))):
        raise Denied("PILOT_CHECKPOINT_REJECTED")


def require_prestart_rollback(record, current):
    """RC32 cannot automatically downgrade after any possible candidate start.

    Even unchanged SQLite content cannot prove absence of remote Discord effects.
    Caller must stop any running candidate and retain the recovery latch and
    checkpoints before invoking this guard; it performs no mutation itself.
    """
    if (record.get('candidateMayHaveStarted') is not False
            or record.get('phase') not in {'STOPPING', 'CHECKPOINTED', 'ROLLING_BACK'}
            or not isinstance(current, dict) or current.get('Image') != BASELINE_IMAGE
            or current.get('State', {}).get('Running') is not False):
        raise Denied('RECOVERY_REQUIRES_OWNER')

def require_retained_release(release, installed_version):
    """Keep the historical descriptor, but require the actual RC31 runtime."""
    from .shallow_packages import require_retained_release as historical_release
    historical_release(release, '0.1.4')
    if installed_version != FALLBACK_VERSION:
        raise Denied('VERSION_REQUIRES_OWNER')


def require_runtime_package(backend, image, retained, runtime):
    from .host_promotion import require_runtime_lifecycle
    require_staging(backend)
    if image == CANDIDATE_IMAGE:
        version = SKILL_VERSION
        verify_candidate_image(backend)
        if inventory(backend, image) != expected_inventory():
            raise Denied("IMMUTABLE_RELEASE_CHANGED")
    elif image == BASELINE_IMAGE:
        return retained_rc31.require_runtime_package(backend, image, retained, runtime)
    else:
        raise Denied("IMMUTABLE_RELEASE_CHANGED")
    if runtime.get("version") != version:
        raise Denied("VERSION_REQUIRES_OWNER")
    require_runtime_lifecycle(retained, runtime)
