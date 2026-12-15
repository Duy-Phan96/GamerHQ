"""Synthetic negative evidence; no network, installed runtime or deployment."""
import hashlib
import json
from pathlib import Path
from types import SimpleNamespace
from zipfile import ZipFile

import pytest

from tools.staging_automation import package_verification as evidence
from tools.staging_automation.policy import Denied


def test_effective_application_tree_rejects_unexpected_or_changed_bytes(tmp_path):
    (tmp_path / "module.py").write_text("reviewed")
    expected = evidence.file_tree(tmp_path)
    (tmp_path / "module.py").write_text("different")
    with pytest.raises(Denied, match="IMMUTABLE_RELEASE_CHANGED"):
        evidence.require_tree(expected, evidence.file_tree(tmp_path))
    (tmp_path / "module.py").write_text("reviewed")
    (tmp_path / "old.py").write_text("stale")
    with pytest.raises(Denied, match="IMMUTABLE_RELEASE_CHANGED"):
        evidence.require_tree(expected, evidence.file_tree(tmp_path))


@pytest.mark.parametrize("kind", ["short", "prefix", "extra", "wrong_id", "ok"])
def test_exact_image_layer_ancestry(kind):
    baseline, candidate, first, second, third = ["sha256:" + char * 64 for char in "abcde"]
    expected = [first, second]
    layers = {"short": [first], "prefix": [second, first, third],
              "extra": [first, second, third, first], "wrong_id": [first, second, third],
              "ok": [first, second, third]}[kind]
    def run(args):
        image = args[-1]
        if args[-2] == "{{.Id}}":
            return baseline if kind == "wrong_id" else image
        return json.dumps(expected if image == baseline else layers)
    backend = SimpleNamespace(run=run)
    if kind == "ok":
        evidence.require_single_layer(backend, baseline, candidate)
    else:
        with pytest.raises(Denied, match="IMMUTABLE_RELEASE_CHANGED"):
            evidence.require_single_layer(backend, baseline, candidate)


class Distribution:
    def __init__(self, root, name, version, source):
        self.root, self.name, self.version, self.source = root, name, version, source
        self.metadata = {"Name": name}
        self.files = [name + ".py"]
        (root / self.files[0]).write_text(name + " reviewed bytes")

    def locate_file(self, record):
        return self.root / str(record)

    def read_text(self, name):
        assert name == "direct_url.json"
        return json.dumps({"url": self.source})


@pytest.fixture
def inventory(tmp_path):
    packages = []
    entries = []
    sources = {}
    for skill in sorted(evidence.BUNDLED_ENTRIES):
        name = "gamerhq-skill-" + skill
        url = "https://github.com/example/" + skill + "/archive/" + "a" * 40 + ".zip"
        dist = Distribution(tmp_path, name, "1.0.0", url)
        packages.append(dist)
        entries.append(SimpleNamespace(name=skill, dist=dist, value=skill + ":factory"))
        sources[name] = url
    return packages, entries, sources


@pytest.mark.parametrize("change", ["bytes", "entry", "duplicate", "missing", "source", "ok"])
def test_inventory_uses_independent_source_and_real_bytes(tmp_path, inventory, change):
    packages, entries, sources = inventory
    def read():
        return evidence.installed_inventory(sources, distributions=packages, entry_points=entries, prefix=tmp_path)[0]
    before = {**read(), "contracts": {"fixture": {"version": "1.0.0"}}}
    if change == "bytes":
        packages[0].locate_file(packages[0].files[0]).write_text("changed at same version")
    elif change == "entry":
        entries[0].value = "different:factory"
    elif change == "duplicate":
        entries.append(entries[0])
    elif change == "missing":
        packages.pop()
    elif change == "source":
        packages[0].source = "https://example.invalid/unreviewed"
    if change in {"duplicate", "missing", "source"}:
        with pytest.raises(ValueError):
            read()
        return
    after = {**read(), "contracts": before["contracts"]}
    if change == "ok":
        evidence.require_package_preservation(before, after)
    else:
        with pytest.raises(Denied, match="IMMUTABLE_RELEASE_CHANGED"):
            evidence.require_package_preservation(before, after)


@pytest.mark.parametrize("change", ["wheel", "installed", "missing", "version", "ok"])
def test_wheel_and_installed_payload_are_separately_bound(tmp_path, change):
    dist = Distribution(tmp_path, "gamerhq-skill-fixture", "1.0.0", None)
    filename = dist.files[0]
    wheel = tmp_path / "fixture.whl"
    with ZipFile(wheel, "w") as archive:
        archive.writestr(filename, dist.locate_file(filename).read_bytes())
        archive.writestr("fixture-1.0.0.dist-info/RECORD", "")
    pin = {"distribution": dist.name, "version": dist.version, "sha256": evidence.digest(wheel)}
    if change == "wheel":
        with wheel.open("ab") as stream:
            stream.write(b"changed")
    elif change == "installed":
        dist.locate_file(filename).write_text("changed")
    elif change == "missing":
        dist.files.clear()
    elif change == "version":
        dist.version = "1.0.1"
    if change == "ok":
        evidence.installed_wheel(dist, wheel, pin)
    else:
        with pytest.raises(ValueError):
            evidence.installed_wheel(dist, wheel, pin)


def test_runtime_contract_change_is_not_hidden_by_equal_packages():
    before = {"packages": {}, "entries": {}, "contracts": {"x": {"runtime_api_version": "1"}}}
    with pytest.raises(Denied, match="IMMUTABLE_RELEASE_CHANGED"):
        evidence.require_package_preservation(before, {**before, "contracts": {"x": {"runtime_api_version": "2"}}})


def test_candidate_requirements_never_expand_trusted_core():
    from services.discord_permissions import CORE_FEATURE_PERMISSIONS, CORE_INSTALL
    report = {
        "core": {name: list(dict.fromkeys(flags)) for name, flags in CORE_FEATURE_PERMISSIONS.items()},
        "contracts": {name: {"discord_guild_permissions": ["create_events"]} for name in evidence.BUNDLED_ENTRIES},
    }
    assert evidence.candidate_requirements(report) == frozenset((*CORE_INSTALL, "create_events"))
    with pytest.raises(Denied, match="PRIVILEGE_EXPANSION_REQUIRES_OWNER"):
        evidence.candidate_requirements({**report, "core": {"unreviewed": ["administrator"]}})
    with pytest.raises(Denied, match="OFFLINE_PROBE_FAILED"):
        evidence.candidate_requirements({**report, "contracts": {}})


@pytest.mark.parametrize("missing_guild", [None, 1, 2])
def test_candidate_requirement_is_checked_for_both_authenticated_tenants(missing_guild):
    import discord
    from services.discord_permissions import CORE_INSTALL

    observed = {}
    for guild in (1, 2):
        flags = set(CORE_INSTALL) | ({"create_events"} if guild != missing_guild else set())
        path = "/guilds/" + str(guild)
        observed[path] = {"id": str(guild), "owner_id": "99"}
        observed[path + "/members/90"] = {"user": {"id": "90"}, "roles": []}
        observed[path + "/roles"] = [{"id": str(guild), "permissions": str(discord.Permissions(**dict.fromkeys(flags, True)).value)}]
    if missing_guild is None:
        evidence.require_guild_requirements({"stagingBotId": "90"}, (1, 2), observed, frozenset(("create_events",)))
    else:
        with pytest.raises(Denied, match="PRIVILEGE_EXPANSION_REQUIRES_OWNER"):
            evidence.require_guild_requirements({"stagingBotId": "90"}, (1, 2), observed, frozenset(("create_events",)))


def test_mixed_versions_preserve_independently_pinned_synthetic_sources(tmp_path, inventory):
    packages, entries, sources = inventory
    for index, dist in enumerate(packages):
        dist.version = f"1.{index}.0"
    before, _ = evidence.installed_inventory(sources, distributions=packages, entry_points=entries, prefix=tmp_path)
    assert len({row["version"] for row in before["packages"].values()}) == 3
    after, _ = evidence.installed_inventory(sources, distributions=packages, entry_points=entries, prefix=tmp_path)
    evidence.require_package_preservation({**before, "contracts": {}}, {**after, "contracts": {}})
    # A same-version republished source is still not the independent pin.
    packages[0].source = packages[0].source.replace("a" * 40, "b" * 40)
    with pytest.raises(ValueError):
        evidence.installed_inventory(sources, distributions=packages, entry_points=entries, prefix=tmp_path)


@pytest.mark.parametrize("change", ["expired", "future", "fingerprint", "missing", "ok"])
def test_authenticated_permission_evidence_is_fresh_and_complete(monkeypatch, change):
    from hosts.gamerhq import skill_staging
    monkeypatch.setattr(evidence.time, "time", lambda: 10000)
    profile = {"stagingBotId": "90"}
    cohort = (1, 2)
    seen = []
    def verify(profile, *, read, **kwargs):
        assert kwargs == {"approved_pilot": cohort, "read_only_artifacts": True, "probe_storage": False}
        for guild in cohort:
            for suffix in ("", "/members/90", "/roles"):
                if change == "missing" and guild == 2 and suffix == "/roles":
                    continue
                read("/guilds/" + str(guild) + suffix, "synthetic-token")
        return {"schemaVersion": 1, "kind": "live", "verified": True, "gatewayStarted": False,
                "fingerprint": "bad" if change == "fingerprint" else "profile",
                "verifiedAt": {"expired": 6399, "future": 10001}.get(change, 10000)}
    monkeypatch.setattr(skill_staging, "verify_remote", verify)
    monkeypatch.setattr(skill_staging, "fingerprint", lambda _: "profile")
    monkeypatch.setattr(evidence, "require_guild_requirements", lambda *args: seen.append(args))
    read = lambda path, token: {"fixture": path}
    if change == "ok":
        evidence.verify_candidate_permissions(profile, cohort, frozenset(), read=read)
        assert len(seen) == 1 and len(seen[0][2]) == 6
    else:
        with pytest.raises(Denied, match="OFFLINE_PROBE_FAILED"):
            evidence.verify_candidate_permissions(profile, cohort, frozenset(), read=read)
        assert not seen
