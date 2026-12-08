"""RC13-specific protected intake and package proof; RC12 remains immutable.

Reuse the established sealed archive, image inspection and package checks.
No generation enrollment, Gateway, profile mutation or activation here.
"""
from pathlib import Path
from types import SimpleNamespace
import tempfile

from .shallow_packages import (
    BASE, MAX_LAYERS, IMAGE, DockerSkillDeployment, Denied,
    CAPABILITIES, SDK_VERSION, SDK_SHA256, SKILL_VERSION, SKILL_SHA256,
    SKILL_COMMIT, package_paths, source_commit, inspect_image, verify_skill_image,
    verify_public_proof, checked_copy, require_retained_release,
    check_pin as _check_pin, import_public_image as _import_public_image,
)

BASELINE_IMAGE = "sha256:f582804c375c36f5b014f786b9766d40b15019959f3e31594686fc015249fdd7"
BASELINE_COMMIT = "fb273085a728e80c5010f26311f18f914b6e3fb0"
# Exact frozen RC13 PR #412, build 48020703326. Pins derived from the
# completed build log; independent downloaded-byte verification is a CI gate.
PUBLIC_RUN = 48020703326
PUBLIC_PROOF_ARTIFACT = 16149772477
PUBLIC_IMAGE_ARTIFACT = 16149249738
PUBLIC_PIN = {
    "commit": "db67394c74fdf44ad3c1402be9c58bb64542d54d",
    "base": BASE,
    "image": "sha256:5a8d92f860a21cff3fbb9a673e25ee0801c2745f146354bc2fc5d8e444e572ba",
    "archiveSha256": "ffe9f45f747b1c4ead926f3a90babc3d228bce105a051e1689a7d5afb14d0e59",
    "archiveBytes": 57170944,
    "configSha256": "f663743da7f4fb4f1b51a528d122afbef1bfe5b6ebfbf4ec45dd8348230d3a7a",
    "proofSha256": "a12adf649c12051001bb689a7d5ca426b72ab78e848498cc36d4a6e88a4499be",
    "sourceArchiveSha256": "ee7cb7b52ae71db392297040ebb5340fff62169e85e94429369182bccf00ad0c",
    "layerCount": 18,
}


def check_pin(pin):
    _check_pin(pin)
    if pin != PUBLIC_PIN or pin["image"] == BASELINE_IMAGE:
        raise Denied("IMMUTABLE_RELEASE_CHANGED")


def public_root(profile):
    root = Path(profile["artifactRoot"])
    target = root / "rc13-public"
    if root.is_symlink() or not root.is_dir() or target.is_symlink() or not target.is_dir():
        raise Denied("IMMUTABLE_RELEASE_CHANGED")
    return target


def import_public_image(backend, pin):
    check_pin(pin)
    if backend.profile.get("environment") != "staging":
        raise Denied("OPERATION_NOT_ALLOWED")
    adapter = SimpleNamespace(profile={**backend.profile, "artifactRoot": str(public_root(backend.profile))},
                              run=backend.run)
    return _import_public_image(adapter, pin)


def preflight_public_inputs(backend, pin):
    """Check all sealed inputs before allocating a new tenant backup."""
    check_pin(pin)
    profile = backend.profile
    if profile.get("environment") != "staging" or pin != PUBLIC_PIN:
        raise Denied("OPERATION_NOT_ALLOWED")
    package_paths(profile)
    root = public_root(profile)
    proof = root / "shallow-host-proof.json"
    if root.is_symlink() or not root.is_dir() or proof.is_symlink() or not proof.is_file() or proof.stat().st_size > 65536:
        raise Denied("IMMUTABLE_RELEASE_CHANGED")
    verify_public_proof(proof.read_bytes(), pin)
    with tempfile.TemporaryDirectory(dir=profile["workRoot"], prefix="shallow-preflight-") as directory:
        checked_copy(root / "shallow-host-image.tar", Path(directory) / "image.tar", pin)


def stage_shallow_packages(backend, pin):
    """Local offline intake; immutable pin must come from reviewed policy code."""
    check_pin(pin)
    profile = backend.profile
    if (profile.get("environment") != "staging" or backend.inspect()["Image"] != BASELINE_IMAGE
            or source_commit(backend, BASELINE_IMAGE) != BASELINE_COMMIT):
        raise Denied("PILOT_BASELINE_CHANGED")
    sdk, skill = package_paths(profile)
    public_layers = import_public_image(backend, pin)
    release = {"skillId": "event-manager", "distribution": "gamerhq-skill-event-manager",
               "version": SKILL_VERSION, "sha256": SKILL_SHA256,
               "reviewedCommit": SKILL_COMMIT, "capabilities": list(CAPABILITIES)}
    docker = DockerSkillDeployment(base_image=pin["image"], sdk_wheel=sdk, sdk_version=SDK_VERSION,
        sdk_sha256=SDK_SHA256, compose_file=profile["composeFile"], service=profile["service"],
        container=profile["container"], work_root=profile["workRoot"],
        run=lambda args: backend.run(args, timeout=600))
    staged = docker.stage(release=release, wheel=skill, deployment_id="shallow-package-qualification")
    image = staged.get("image", "")
    if (staged.get("healthy") is not True or staged.get("isolated") is not True
            or staged.get("gatewayStarted") is not False):
        raise Denied("OFFLINE_PROBE_FAILED")
    final_layers = inspect_image(backend, image, pin["commit"], final=True)
    if final_layers[:len(public_layers)] != public_layers or not 1 <= len(final_layers)-len(public_layers) <= 4:
        raise Denied("OFFLINE_PROBE_FAILED")
    verify_skill_image(backend, image)
    return {"state": "SHALLOW_PACKAGES_OFFLINE_VERIFIED", "candidateImage": image,
            "candidateCommit": pin["commit"], "publicImage": pin["image"],
            "publicLayers": len(public_layers), "candidateLayers": len(final_layers),
            "sdkVersion": SDK_VERSION, "sdkSha256": SDK_SHA256,
            "skillVersion": SKILL_VERSION, "skillSha256": SKILL_SHA256,
            "gatewayStarted": False, "activationAuthorized": False}


def verify_prepared_packages(prepared):
    proof = prepared.get("packageQualification")
    candidate = prepared.get("candidateImage")
    if (not isinstance(proof, dict) or not isinstance(candidate, str) or not IMAGE.fullmatch(candidate)
            or candidate in (BASELINE_IMAGE, PUBLIC_PIN["image"])
            or type(proof.get("candidateLayers")) is not int
            or not PUBLIC_PIN["layerCount"] < proof["candidateLayers"] <= min(MAX_LAYERS, PUBLIC_PIN["layerCount"] + 4)
            or proof != {"state": "SHALLOW_PACKAGES_OFFLINE_VERIFIED", "candidateImage": candidate,
                         "candidateCommit": PUBLIC_PIN["commit"], "publicImage": PUBLIC_PIN["image"],
                         "publicLayers": PUBLIC_PIN["layerCount"], "candidateLayers": proof["candidateLayers"],
                         "sdkVersion": SDK_VERSION, "sdkSha256": SDK_SHA256,
                         "skillVersion": SKILL_VERSION, "skillSha256": SKILL_SHA256,
                         "gatewayStarted": False, "activationAuthorized": False}):
        raise Denied("PILOT_CHECKPOINT_REJECTED")


def verify_candidate_image(backend, prepared):
    verify_prepared_packages(prepared)
    if backend.profile.get("environment") != "staging":
        raise Denied("OPERATION_NOT_ALLOWED")
    public = inspect_image(backend, PUBLIC_PIN["image"], PUBLIC_PIN["commit"])
    candidate = prepared["candidateImage"]
    layers = inspect_image(backend, candidate, PUBLIC_PIN["commit"], final=True)
    if (len(public) != PUBLIC_PIN["layerCount"]
            or len(layers) != prepared["packageQualification"]["candidateLayers"]
            or layers[:len(public)] != public):
        raise Denied("OFFLINE_PROBE_FAILED")
    verify_skill_image(backend, candidate)


def rehearse_restored_tenants(backend, candidate, fallback, preview, *, run=None):
    """RC13 uses the same sealed-copy checks, with RC12 as the fixed fallback."""
    from .rc10_packages import _rehearse_restored_tenants
    return _rehearse_restored_tenants(backend, candidate, fallback, preview,
        expected_fallback=BASELINE_IMAGE, fallback_version=SKILL_VERSION, run=run)


def verify_restore_rehearsal(prepared):
    from .rc10_packages import _verify_restore_rehearsal
    _verify_restore_rehearsal(prepared, expected_fallback=BASELINE_IMAGE, fallback_version=SKILL_VERSION)


def require_runtime_package(backend, image, prepared, retained, runtime):
    from .host_promotion import require_runtime_lifecycle
    verify_prepared_packages(prepared)
    if image == prepared["candidateImage"]:
        verify_candidate_image(backend, prepared)
    elif image == BASELINE_IMAGE:
        # Exact immutable RC12 fallback has the same reviewed package bytes.
        if source_commit(backend, image) != BASELINE_COMMIT:
            raise Denied("IMMUTABLE_RELEASE_CHANGED")
        verify_skill_image(backend, image)
    else:
        raise Denied("IMMUTABLE_RELEASE_CHANGED")
    if runtime.get("version") != SKILL_VERSION:
        raise Denied("VERSION_REQUIRES_OWNER")
    require_runtime_lifecycle(retained, runtime)
