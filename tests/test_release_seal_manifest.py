"""Synthetic expected inputs only, no real server or release operations."""
import copy
import json

import pytest

from tools import release_seal_manifest as seal


def d(ch):
    return "sha256:" + ch * 64


def manifest():
    return {
        "schema": 1, "profile": seal.PROFILE,
        "implementation_sha256": seal.file_digest(),
        "candidate": dict(repo=seal.HOST, commit="a" * 40,
                          version="1.0.0-beta.2-rc27", ref="release/qualification-example",
                          base="docker.io/library/python@" + d("1")),
        "fallback": dict(commit="b" * 40, version="1.0.0-beta.2-rc26", image=d("2")),
        "production": dict(commit="c" * 40, version="1.0.0-beta.2-rc24", image=d("3")),
        "host_runs": dict(full=101, shallow=102, export=103),
        "export": dict(public_image=d("4"), config_digest=d("5"),
                       source_archive_sha256=d("6"), image_archive_sha256=d("7"),
                       image_archive_bytes=1000,
                       artifacts={"shallow-host-proof": dict(id=201, digest=d("8"), size=100),
                                  "shallow-host-public-image": dict(id=202, digest=d("9"), size=900)},
                       locks={"requirements.lock": d("a"), "requirements-skills.lock": d("b")},
                       base_layers=4, public_layers=18, sealed_layers=21,
                       max_final_layers=32, platform="linux/amd64"),
        "overlay": {
            "sdk": dict(version="0.3.3", source_sha256=d("c")),
            "event": dict(version="0.1.10", fallback_version="0.1.9", source_sha256=d("d"),
                          tag_commit="d" * 40, pr_commit="e" * 40,
                          pr_runs=dict(portable=104, host_pair=105, official_pair=106),
                          main_run=107, tag_run=108, capabilities=sorted(seal.EVENT_CAPS)),
            "progression": dict(tag_commit="f" * 40, capabilities=sorted(seal.XP_CAPS)),
        },
        "public_packages": {
            "gamerhq-skill-xp-progression": dict(version="0.3.0", source_sha256=d("e")),
            "gamerhq-skill-recurring-posts": dict(version="1.2.3", source_sha256=d("f")),
            "gamerhq-skill-awin-affiliate": dict(version="0.9.3", source_sha256=d("0")),
        },
    }


def validate(m, expected=None, implementation=None, raw=None):
    data = seal.canonical(m)
    return seal.validate(data if raw is None else raw,
                         expected_manifest_sha256=seal.sha256(data) if expected is None else expected,
                         expected_implementation_sha256=seal.file_digest() if implementation is None else implementation)


def assert_never_authorizes(result):
    assert result["authorization"] is False
    assert result["deploymentReady"] is False
    assert len(result["operational_gates"]) == 11
    assert set(result["operational_gates"].values()) == {"NOT_RUN"}


def test_consistency_is_not_authorization():
    m = manifest()
    before = copy.deepcopy(m)
    result = validate(m)
    assert m == before
    assert result["state"] == "MANIFEST_CONSISTENT / NOT AUTHORIZATION"
    assert result["manifest_sha256"] == seal.sha256(seal.canonical(m))
    assert_never_authorizes(result)
    assert validate(m, raw=json.dumps(m, indent=4).encode()) == result


def test_same_production_and_fallback_allowed():
    m = manifest()
    m["production"] = copy.deepcopy(m["fallback"])
    assert validate(m)["state"] == "MANIFEST_CONSISTENT / NOT AUTHORIZATION"


@pytest.mark.parametrize("path,value", [
    (("schema",), True), (("profile",), "generic"),
    (("candidate", "repo"), "other/repo"),
    (("candidate", "commit"), "bad"),
    (("candidate", "ref"), "release/../bad"),
    (("candidate", "ref"), "release/example.lock"),
    (("candidate", "base"), "python:latest"),
    (("candidate", "version"), "1.0.0-beta.2-rc26"),
    (("candidate", "commit"), "b" * 40),
    (("production", "version"), "1.0.0-beta.2-rc28"),
    (("production", "image"), d("2")),
    (("host_runs", "export"), True), (("host_runs", "export"), 101),
    (("host_runs", "export"), 2**64),
    (("export", "config_digest"), d("4")),
    (("export", "public_image"), d("2")),
    (("export", "source_archive_sha256"), "bad"),
    (("export", "image_archive_bytes"), 0),
    (("export", "image_archive_bytes"), 1024**3 + 1),
    (("export", "platform"), "linux/arm64"),
    (("export", "base_layers"), 5),
    (("export", "public_layers"), 19),
    (("export", "sealed_layers"), 22),
    (("export", "max_final_layers"), 100),
    (("export", "artifacts", "shallow-host-proof", "id"), 202),
    (("export", "artifacts", "shallow-host-proof", "digest"), d("9")),
    (("export", "artifacts", "shallow-host-proof", "size"), False),
    (("export", "locks", "requirements.lock"), "bad"),
    (("overlay", "sdk", "version"), "latest"),
    (("overlay", "event", "fallback_version"), "0.1.10"),
    (("overlay", "event", "version"), "0.1.8"),
    (("overlay", "event", "tag_commit"), "bad"),
    (("overlay", "event", "pr_commit"), "bad"),
    (("overlay", "event", "tag_run"), 103),
    (("overlay", "event", "pr_runs", "official_pair"), 105),
    (("overlay", "event", "capabilities"), ["admin"]),
    (("overlay", "progression", "capabilities"), sorted(seal.XP_CAPS) + ["audit.write"]),
    (("overlay", "progression", "tag_commit"), "bad"),
    (("public_packages", "gamerhq-skill-awin-affiliate", "version"), "latest"),
])
def test_bad_expected_values_fail_even_if_repinned(path, value):
    m = manifest()
    parent = m
    for key in path[:-1]:
        parent = parent[key]
    parent[path[-1]] = value
    result = validate(m)
    assert result["state"] == "MANIFEST_BLOCKED"
    assert_never_authorizes(result)


@pytest.mark.parametrize("key", ["command", "path", "environment", "url", "gate_overrides",
                                  "activationAuthorized", "receipt", "observations"])
def test_unknown_executable_or_observation_fields_rejected(key):
    m = manifest()
    m[key] = "SECRET"
    result = validate(m)
    assert result["state"] == "MANIFEST_BLOCKED"
    assert "SECRET" not in str(result)
    assert_never_authorizes(result)


@pytest.mark.parametrize("path,key", [
    ((), "production"), (("host_runs",), "full"),
    (("export", "artifacts"), "shallow-host-proof"),
    (("overlay", "event", "pr_runs"), "official_pair"),
    (("public_packages",), "gamerhq-skill-recurring-posts"),
])
def test_missing_expected_inputs(path, key):
    m = manifest()
    parent = m
    for part in path:
        parent = parent[part]
    del parent[key]
    result = validate(m)
    assert result["state"] == "MANIFEST_BLOCKED"
    assert_never_authorizes(result)


def test_independent_pins_detect_valid_shape_mutation():
    m = manifest()
    pin = seal.sha256(seal.canonical(m))
    for section, key, value in [
        ("candidate", "commit", "0" * 40), ("host_runs", "full", 999),
        ("export", "image_archive_sha256", d("0")), ("production", "image", d("0")),
    ]:
        changed = copy.deepcopy(m)
        changed[section][key] = value
        assert validate(changed)["state"] == "MANIFEST_CONSISTENT / NOT AUTHORIZATION"
        result = validate(changed, expected=pin)
        assert result["reason"] == "MANIFEST_DIGEST_MISMATCH"
        assert_never_authorizes(result)


def test_implementation_binding():
    m = manifest()
    assert validate(m, implementation=d("0"))["reason"] == "IMPLEMENTATION_DIGEST_MISMATCH"
    m["implementation_sha256"] = d("0")
    assert validate(m)["reason"] == "IMPLEMENTATION_DIGEST_MISMATCH"


@pytest.mark.parametrize("raw", [
    b"", b"x" * (seal.MAX_BYTES + 1), b"\xff", b"{",
    b'{"a":1,"a":2}', b'{"nested":{"a":1,"a":2}}',
    b'{"a":NaN}', b'{"a":Infinity}', b"[" * 2000 + b"]" * 2000,
])
def test_parse_fail_closed(raw):
    result = validate(manifest(), raw=raw)
    assert result["state"] == "MANIFEST_BLOCKED"
    assert_never_authorizes(result)


def test_cli_read_only_and_exit_codes(tmp_path, capsys):
    m = manifest()
    path = tmp_path / "manifest.json"
    raw = seal.canonical(m)
    path.write_bytes(raw)
    argv = [str(path), "--expected-manifest-sha256", seal.sha256(raw),
            "--expected-implementation-sha256", seal.file_digest()]
    assert seal.main(argv) == 0
    assert_never_authorizes(json.loads(capsys.readouterr().out))
    assert path.read_bytes() == raw
    assert list(tmp_path.iterdir()) == [path]
    argv[2] = d("0")
    assert seal.main(argv) == 2
    assert_never_authorizes(json.loads(capsys.readouterr().out))
    path.unlink()
    assert seal.main(argv) == 2
    assert_never_authorizes(json.loads(capsys.readouterr().out))
