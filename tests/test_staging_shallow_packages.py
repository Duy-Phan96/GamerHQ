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
