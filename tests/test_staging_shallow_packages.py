import hashlib
import io
import json
import tarfile
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

from tools.staging_automation import shallow_packages as shallow
from tools.staging_automation.policy import Denied


def fixture(tmp_path, *, tags=None):
    config = b'{"fixture":true}'
    image = "sha256:" + hashlib.sha256(config).hexdigest()
    archive = tmp_path / "input.tar"
    manifest = [{"Config": "config.json", "RepoTags": tags, "Layers": ["layer.tar"]}]
    with tarfile.open(archive, "w") as tar:
        for name, value in (("manifest.json", json.dumps(manifest).encode()),
                            ("config.json", config), ("layer.tar", b"fixture")):
            item = tarfile.TarInfo(name)
            item.size = len(value)
            tar.addfile(item, io.BytesIO(value))
    pin = {"commit": "a" * 40, "base": shallow.BASE, "image": image,
           "archiveSha256": hashlib.sha256(archive.read_bytes()).hexdigest(),
           "archiveBytes": archive.stat().st_size, "sourceArchiveSha256": "b" * 64,
           "configSha256": hashlib.sha256(config).hexdigest(),
           "layerCount": 1}
    proof = {"state": "PUBLIC_HOST_BASE_QUALIFIED", "commit": pin["commit"],
             "base": pin["base"], "image": image, "sourceArchiveSha256": pin["sourceArchiveSha256"],
             "layerCount": 1, "maxFinalLayers": 32, "imageArchiveSha256": pin["archiveSha256"],
             "imageArchiveBytes": pin["archiveBytes"], "privatePackagesQualified": False,
             "gatewayStarted": False, "activationAuthorized": False}
    raw = json.dumps(proof).encode()
    pin["proofSha256"] = hashlib.sha256(raw).hexdigest()
    return archive, pin, raw


def test_sealed_proof_and_single_untagged_archive(tmp_path):
    archive, pin, raw = fixture(tmp_path)
    assert shallow.verify_public_proof(raw, pin)["image"] == pin["image"]
    copy = tmp_path / "verified.tar"
    shallow.checked_copy(archive, copy, pin)
    assert archive.read_bytes() == copy.read_bytes()


@pytest.mark.parametrize("change", [{"layerCount": 497}, {"base": "python:3.12-slim"},
    {"archiveBytes": 600 * 1024 * 1024}, {"image": shallow.BASELINE_IMAGE}])
def test_bad_pin_rejected(tmp_path, change):
    _, pin, _ = fixture(tmp_path)
    with pytest.raises(Denied):
        shallow.check_pin({**pin, **change})


def test_tampered_proof_or_archive_rejected(tmp_path):
    archive, pin, raw = fixture(tmp_path)
    with pytest.raises(Denied):
        shallow.verify_public_proof(raw + b" ", pin)
    content = bytearray(archive.read_bytes())
    content[-1] ^= 1
    archive.write_bytes(content)
    with pytest.raises(Denied):
        shallow.checked_copy(archive, tmp_path / "verified.tar", pin)


def test_archive_cannot_replace_live_tags(tmp_path):
    archive, pin, _ = fixture(tmp_path, tags=["gamerhq-bot:local"])
    with pytest.raises(Denied):
        shallow.checked_copy(archive, tmp_path / "verified.tar", pin)


@pytest.mark.parametrize("field,value", [("environment", "production"), ("environment", "test")])
def test_no_intake_outside_staging(tmp_path, field, value):
    _, pin, _ = fixture(tmp_path)
    backend = SimpleNamespace(profile={field: value}, inspect=MagicMock(), run=MagicMock())
    with pytest.raises(Denied):
        shallow.stage_shallow_packages(backend, pin)
    backend.inspect.assert_not_called()
    backend.run.assert_not_called()


def test_wrong_baseline_never_loads_image(tmp_path):
    _, pin, _ = fixture(tmp_path)
    backend = SimpleNamespace(profile={"environment": "staging"},
        inspect=MagicMock(return_value={"Image": pin["image"]}), run=MagicMock())
    with pytest.raises(Denied):
        shallow.stage_shallow_packages(backend, pin)
    backend.run.assert_not_called()


@pytest.mark.parametrize("layers,user,final", [(18, "gamerhq", False), (21, "10001:10001", True)])
def test_inspect_valid_config(monkeypatch, tmp_path, layers, user, final):
    _, pin, _ = fixture(tmp_path)
    row = {"Id": pin["image"], "Os": "linux", "Architecture": "amd64",
           "RootFS": {"Layers": ["sha256:" + "c" * 64] * layers},
           "Config": {"User": user, "WorkingDir": "/app", "Cmd": ["python", "bot.py"],
                      "Labels": {"org.opencontainers.image.revision": pin["commit"]},
                      "Healthcheck": {"Test": ["CMD", "python", "-m", "tools.container_health"]}}}
    backend = SimpleNamespace(run=MagicMock(return_value=json.dumps([row])))
    monkeypatch.setattr(shallow, "source_commit", lambda *args: pin["commit"])
    assert len(shallow.inspect_image(backend, pin["image"], pin["commit"], final=final)) == layers
    row["RootFS"]["Layers"] *= 30
    backend.run.return_value = json.dumps([row])
    with pytest.raises(Denied):
        shallow.inspect_image(backend, pin["image"], pin["commit"], final=final)


def test_separate_image_identity_and_config_digest(tmp_path):
    archive, pin, _ = fixture(tmp_path)
    # OCI image identity need not equal config hash; both are reviewed pins.
    pin["image"] = "sha256:" + "d" * 64
    shallow.checked_copy(archive, tmp_path / "verified.tar", pin)
    pin["configSha256"] = "e" * 64
    with pytest.raises(Denied):
        shallow.checked_copy(archive, tmp_path / "rejected.tar", pin)


def package_proof():
    candidate = "sha256:" + "f" * 64
    pin = shallow.PUBLIC_PIN
    return {"candidateImage": candidate, "packageQualification": {
        "state": "SHALLOW_PACKAGES_OFFLINE_VERIFIED", "candidateImage": candidate,
        "candidateCommit": pin["commit"], "publicImage": pin["image"],
        "publicLayers": pin["layerCount"], "candidateLayers": pin["layerCount"] + 3,
        "sdkVersion": shallow.SDK_VERSION, "sdkSha256": shallow.SDK_SHA256,
        "skillVersion": shallow.SKILL_VERSION, "skillSha256": shallow.SKILL_SHA256,
        "gatewayStarted": False, "activationAuthorized": False}}


@pytest.mark.parametrize("change", [{"candidateLayers": 497}, {"candidateLayers": True},
    {"candidateCommit": "d" * 40}, {"skillVersion": "0.1.2"}, {"gatewayStarted": True},
    {"publicImage": shallow.BASELINE_IMAGE}, {"activationAuthorized": True}])
def test_prepared_proof_rejects_wrong_pins(change):
    prepared = package_proof()
    shallow.verify_prepared_packages(prepared)
    prepared["packageQualification"].update(change)
    with pytest.raises(Denied):
        shallow.verify_prepared_packages(prepared)


def test_rc11_fallback_uses_accepted_rc10_version(monkeypatch):
    from tools.staging_automation import rc10_packages
    probe = MagicMock(return_value={"state": "PASS"})
    monkeypatch.setattr(rc10_packages, "_rehearse_restored_tenants", probe)
    backend, preview, candidate = object(), {}, package_proof()["candidateImage"]
    shallow.rehearse_restored_tenants(backend, candidate, shallow.BASELINE_IMAGE, preview)
    probe.assert_called_once_with(backend, candidate, shallow.BASELINE_IMAGE, preview,
        expected_fallback=shallow.BASELINE_IMAGE, fallback_version="0.1.4", run=None)


def test_restore_proof_rejects_rc9_fallback():
    prepared = package_proof()
    prepared["preview"] = {"backupReceiptSha256": "b" * 64}
    prepared["restoreStartupRehearsal"] = {
        "state": "DUAL_TENANT_SKILL_RESTORE_PASS",
        "candidateImage": prepared["candidateImage"], "fallbackImage": shallow.BASELINE_IMAGE,
        "backupReceiptSha256": "b" * 64, "tenantCount": 2,
        "candidateVersion": "0.1.4", "fallbackVersion": "0.1.4",
        "gatewayStarted": False, "schedulerStarted": False}
    shallow.verify_restore_rehearsal(prepared)
    prepared["restoreStartupRehearsal"]["fallbackVersion"] = "0.1.2"
    with pytest.raises(Denied):
        shallow.verify_restore_rehearsal(prepared)
