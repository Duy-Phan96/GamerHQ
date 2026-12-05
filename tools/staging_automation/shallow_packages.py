"""Offline shallow-image intake and package staging for the next pilot.

Only a future protected caller may supply the immutable reviewed pin. This
module does not enroll a generation, change profiles, start a Gateway, or
authorize a cutover. Private wheels stay in the existing protected artifact root.
"""
import hashlib
import json
from pathlib import Path
import re
import tarfile
import tempfile

from hosts.gamerhq.skill_deployment_docker import DockerSkillDeployment, IMAGE

from .host_promotion import source_commit
from .policy import Denied
from .rc10_packages import (
    CAPABILITIES, SDK_VERSION, SDK_SHA256, SDK_FILENAME,
    SKILL_VERSION, SKILL_SHA256, SKILL_COMMIT, SKILL_FILENAME,
    package_paths, verify_candidate_sdk,
)

HEX = re.compile(r"[0-9a-f]{64}")
COMMIT = re.compile(r"[0-9a-f]{40}")
BASE = "docker.io/library/python@sha256:5b5fe805d367f8f5a359ded6ab2652b7f9a206453ee6ee789c0045ba6ec15016"
MAX_ARCHIVE_BYTES = 512 * 1024 * 1024
MAX_PUBLIC_LAYERS = 28
MAX_LAYERS = 32
BASELINE_IMAGE = "sha256:b8b6bc2a2366411e31307d02a3aa80c867cfd467fbabe3058a62677b2fcaa9e7"
BASELINE_COMMIT = "bfd25676fd04c16fdaa213f5a935caf88cf2c7d2"
# Exact candidate PR #400, public qualification run 47550984183.
# CI independently checks the canonical proof hash against downloaded bytes.
PUBLIC_RUN = 47550984183
PUBLIC_PROOF_ARTIFACT = 15945942043
PUBLIC_IMAGE_ARTIFACT = 15945268866
PUBLIC_PIN = {
    "commit": "51649ca374875bd0349ec0ab1059691aded2d341",
    "base": BASE,
    "image": "sha256:471c58138ebb967f0cd35468f53c9c8444b68115b7cc1627e37f729d379f6c0d",
    "archiveSha256": "5cb421d29a7ce70ef49baf8c4a608f3c92750289ac80515975c434caec6bdbff",
    "archiveBytes": 57162752,
    # Observed independently from exact archive manifest in run 47552320022.
    "configSha256": "ed7e4fb794ea0a5119235e0d0b1a7832fb366ad8bc1abf374727680ae994bb44",
    "proofSha256": "a7dc4b3423e2beed21bb6f2beec134ae350a476bd11f1fc80a2b04ea6b79990c",
    "sourceArchiveSha256": "df088f52df19b7555b11328f0911b3329cf287c19af77035396d108d0fa502d0",
    "layerCount": 18,
}



def check_pin(pin):
    if (not isinstance(pin, dict) or set(pin) != {
            "commit", "base", "image", "archiveSha256", "archiveBytes",
            "proofSha256", "sourceArchiveSha256", "configSha256", "layerCount"}
            or not COMMIT.fullmatch(str(pin["commit"]))
            or pin["base"] != BASE
            or not IMAGE.fullmatch(str(pin["image"]))
            or pin["image"] == BASELINE_IMAGE
            or any(not HEX.fullmatch(str(pin[field])) for field in
                   ("archiveSha256", "proofSha256", "sourceArchiveSha256", "configSha256"))
            or type(pin["archiveBytes"]) is not int
            or not 0 < pin["archiveBytes"] <= MAX_ARCHIVE_BYTES
            or type(pin["layerCount"]) is not int
            or not 1 <= pin["layerCount"] <= MAX_PUBLIC_LAYERS):
        raise Denied("IMMUTABLE_RELEASE_CHANGED")


def verify_public_proof(raw, pin):
    check_pin(pin)
    if len(raw) > 65536 or hashlib.sha256(raw).hexdigest() != pin["proofSha256"]:
        raise Denied("IMMUTABLE_RELEASE_CHANGED")
    try:
        proof = json.loads(raw)
    except (ValueError, TypeError):
        raise Denied("IMMUTABLE_RELEASE_CHANGED") from None
    if not isinstance(proof, dict) or any(proof.get(key) != value for key, value in {
            "state": "PUBLIC_HOST_BASE_QUALIFIED",
            "commit": pin["commit"], "base": pin["base"], "image": pin["image"],
            "sourceArchiveSha256": pin["sourceArchiveSha256"],
            "layerCount": pin["layerCount"], "maxFinalLayers": MAX_LAYERS,
            "imageArchiveSha256": pin["archiveSha256"], "imageArchiveBytes": pin["archiveBytes"],
            "privatePackagesQualified": False, "gatewayStarted": False,
            "activationAuthorized": False}.items()):
        raise Denied("IMMUTABLE_RELEASE_CHANGED")
    return proof


def checked_copy(source, destination, pin):
    """Seal the bytes in the private work directory before Docker sees them."""
    if source.is_symlink() or not source.is_file() or source.stat().st_size != pin["archiveBytes"]:
        raise Denied("IMMUTABLE_RELEASE_CHANGED")
    digest = hashlib.sha256()
    size = 0
    with source.open("rb") as incoming, destination.open("xb") as outgoing:
        while chunk := incoming.read(1024 * 1024):
            size += len(chunk)
            if size > pin["archiveBytes"]:
                raise Denied("IMMUTABLE_RELEASE_CHANGED")
            digest.update(chunk)
            outgoing.write(chunk)
    if size != pin["archiveBytes"] or digest.hexdigest() != pin["archiveSha256"]:
        raise Denied("IMMUTABLE_RELEASE_CHANGED")
    # Docker save of a single image ID must not replace any existing tags.
    try:
        with tarfile.open(destination, "r:") as archive:
            rows = archive.getmembers()
            manifests = [entry for entry in rows if entry.name == "manifest.json"]
            if len(manifests) != 1 or not manifests[0].isfile() or manifests[0].size > 65536:
                raise ValueError()
            manifest = json.load(archive.extractfile(manifests[0]))
            if (not isinstance(manifest, list) or len(manifest) != 1
                    or manifest[0].get("RepoTags") not in (None, [])
                    or len(manifest[0]["Layers"]) != pin["layerCount"]):
                raise ValueError()
            config = archive.getmember(manifest[0]["Config"])
            if not config.isfile() or config.size > 65536:
                raise ValueError()
            # The save format can identify the image by an OCI manifest/index
            # digest rather than its config blob. Bind both independently.
            if hashlib.sha256(archive.extractfile(config).read()).hexdigest() != pin["configSha256"]:
                raise ValueError()
            if config.name.startswith("blobs/sha256/") and config.name != "blobs/sha256/" + pin["configSha256"]:
                raise ValueError()
            # Exact Docker image ID, layer count and BUILD_COMMIT are also
            # independently verified after load; this is not an alias fallback.
    except (KeyError, ValueError, TypeError, AttributeError, tarfile.TarError):
        raise Denied("IMMUTABLE_RELEASE_CHANGED") from None


def inspect_image(backend, image, commit, *, final=False):
    if not IMAGE.fullmatch(image):
        raise Denied("IMMUTABLE_RELEASE_CHANGED")
    try:
        row, = json.loads(backend.run(["docker", "image", "inspect", image]))
        cfg = row["Config"]
        layers = row["RootFS"]["Layers"]
        if (row["Id"] != image or row["Os"] != "linux" or row["Architecture"] != "amd64"
                or not isinstance(layers, list) or not 1 <= len(layers) <= (MAX_LAYERS if final else MAX_PUBLIC_LAYERS)
                or not all(IMAGE.fullmatch(layer) for layer in layers)
                or cfg["User"] != ("10001:10001" if final else "gamerhq")
                or cfg["WorkingDir"] != "/app" or cfg["Cmd"] != ["python", "bot.py"]
                or cfg.get("Entrypoint") or cfg.get("Volumes") or cfg.get("ExposedPorts")
                or cfg["Labels"]["org.opencontainers.image.revision"] != commit
                or cfg["Healthcheck"]["Test"] != ["CMD", "python", "-m", "tools.container_health"]):
            raise ValueError()
    except (ValueError, TypeError, KeyError, AttributeError):
        raise Denied("OFFLINE_PROBE_FAILED") from None
    if source_commit(backend, image) != commit:
        raise Denied("IMMUTABLE_RELEASE_CHANGED")
    return layers


def verify_skill_image(backend, image):
    verify_candidate_sdk(backend, image)
    argv = ["docker", "run", "--rm", "--network", "none", "--read-only",
            "--cap-drop", "ALL", "--security-opt", "no-new-privileges:true",
            "--user", "10001:10001", "--memory", "128m", "--pids-limit", "32",
            "--tmpfs", "/tmp:rw,noexec,nosuid,size=32m", "--entrypoint", "python",
            image, "-m", "tools.skill_image_probe", "--skill-id", "event-manager",
            "--distribution", "gamerhq-skill-event-manager", "--version", SKILL_VERSION,
            "--sha256", SKILL_SHA256, "--wheel", "/opt/skill-release/" + SKILL_FILENAME]
    try:
        result = json.loads(backend.run(argv, timeout=60))
        if (result["healthy"] is not True or result["gatewayStarted"] is not False
                or result["artifactSha256"] != SKILL_SHA256 or result["runtimeApi"] != "1"
                or sorted(result["capabilities"]) != sorted(CAPABILITIES)):
            raise ValueError()
    except (KeyError, ValueError, TypeError):
        raise Denied("OFFLINE_PROBE_FAILED") from None


def preflight_public_inputs(backend, pin):
    """Check all sealed inputs before allocating a new tenant backup."""
    check_pin(pin)
    profile = backend.profile
    if profile.get("environment") != "staging" or pin != PUBLIC_PIN:
        raise Denied("OPERATION_NOT_ALLOWED")
    package_paths(profile)
    root = Path(profile["artifactRoot"])
    proof = root / "shallow-host-proof.json"
    if root.is_symlink() or not root.is_dir() or proof.is_symlink() or not proof.is_file() or proof.stat().st_size > 65536:
        raise Denied("IMMUTABLE_RELEASE_CHANGED")
    verify_public_proof(proof.read_bytes(), pin)
    with tempfile.TemporaryDirectory(dir=profile["workRoot"], prefix="shallow-preflight-") as directory:
        checked_copy(root / "shallow-host-image.tar", Path(directory) / "image.tar", pin)


def import_public_image(backend, pin):
    """Load exact sealed public bytes in a Staging/isolated Docker daemon only."""
    check_pin(pin)
    profile = backend.profile
    if profile.get("environment") != "staging":
        raise Denied("OPERATION_NOT_ALLOWED")
    root = Path(profile["artifactRoot"])
    if root.is_symlink() or not root.is_dir():
        raise Denied("IMMUTABLE_RELEASE_CHANGED")
    proof_path = root / "shallow-host-proof.json"
    if proof_path.is_symlink() or not proof_path.is_file() or proof_path.stat().st_size > 65536:
        raise Denied("IMMUTABLE_RELEASE_CHANGED")
    verify_public_proof(proof_path.read_bytes(), pin)
    with tempfile.TemporaryDirectory(dir=profile["workRoot"], prefix="shallow-intake-") as directory:
        archive = Path(directory) / "image.tar"
        checked_copy(root / "shallow-host-image.tar", archive, pin)
        backend.run(["docker", "image", "load", "--input", str(archive)], timeout=600)
    public_layers = inspect_image(backend, pin["image"], pin["commit"])
    if len(public_layers) != pin["layerCount"]:
        raise Denied("IMMUTABLE_RELEASE_CHANGED")
    return public_layers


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


def require_retained_release(release, installed_version):
    """RC11 retains the already accepted RC10 package, not the RC9 descriptor."""
    if (release.get("version") != SKILL_VERSION or release.get("reviewedCommit") != SKILL_COMMIT
            or release.get("sha256") != SKILL_SHA256 or installed_version != SKILL_VERSION):
        raise Denied("VERSION_REQUIRES_OWNER")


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
    """RC11 uses the same sealed-copy checks, with RC10 as the fixed fallback."""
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
        # Exact immutable RC10 fallback has the same reviewed package bytes.
        if source_commit(backend, image) != BASELINE_COMMIT:
            raise Denied("IMMUTABLE_RELEASE_CHANGED")
        verify_skill_image(backend, image)
    else:
        raise Denied("IMMUTABLE_RELEASE_CHANGED")
    if runtime.get("version") != SKILL_VERSION:
        raise Denied("VERSION_REQUIRES_OWNER")
    require_runtime_lifecycle(retained, runtime)
