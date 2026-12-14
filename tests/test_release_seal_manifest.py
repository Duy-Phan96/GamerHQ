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


# Historical expected-input projections, not observed receipts or live data.
# RC26: 280f64d246b9dd610511354f697b11af13be821e (seal helper).
# RC27: fdf91f6d2e3b003d41943a9b46de4120ce63fc9b (seal helper).
# VERSION files checked at the exact candidate/fallback/production commits.
# No source shell is executed. No runtime data, credentials or archive bytes.
# host_pair denotes phase5-completion-pair.yml, official_pair official-pair.yml.
_HISTORICAL = json.loads(r'''[
  {
    "candidate": {
      "repo": "Duy-Phan96/GamerHQ",
      "commit": "f90e9542f3a3da74f6467a06abc5af64c0afc617",
      "version": "1.0.0-beta.2-rc26",
      "ref": "release/qualification-update2-rc26",
      "base": "docker.io/library/python@sha256:5b5fe805d367f8f5a359ded6ab2652b7f9a206453ee6ee789c0045ba6ec15016"
    },
    "fallback": {
      "commit": "fbce14385ac3c88399fa4b47016057ed0498c2b2",
      "version": "1.0.0-beta.2-rc25",
      "image": "sha256:7a0ba9a96831ae34edf9ac6523ba9dbae761c85ec6b30e1be87d0562e087e4ce"
    },
    "production": {
      "commit": "cb47da077e8cac7fec8b6a1ea973a9ba3565f2ce",
      "version": "1.0.0-beta.2-rc24",
      "image": "sha256:be08f3cb7796c2abefa7c823f0d3e7a1300d95f1cd3c1876628123afb07e5f81"
    },
    "host_runs": {
      "full": 48955442901,
      "shallow": 48955442910,
      "export": 48959164957
    },
    "export": {
      "public_image": "sha256:731094f2f2194d3bde598a801fcaeeec1b7ec96bd889771955e7a0f1a083be68",
      "config_digest": "sha256:2cb9dafef624adc7a682946fa7e2277cdf776ec0bfcdb47fa748a18557f64374",
      "source_archive_sha256": "sha256:694b371934c48333b5818b734d7e314c28ec8ec71ce3157bac24a0a196979598",
      "image_archive_sha256": "sha256:998cf797e700020d55f07bf7807de136202ff928f3d4957b294b2e7d55cf6206",
      "image_archive_bytes": 57272832,
      "artifacts": {
        "shallow-host-proof": {
          "id": 16610546178,
          "digest": "sha256:6ce92c30b927318c57ca9728833c6a81b37009a1cb1262b3a145e2c56cea2236",
          "size": 1102
        },
        "shallow-host-public-image": {
          "id": 16610805315,
          "digest": "sha256:b37348774ebcf74128f854c175c6ac4e2a51b1b9c9ccdd72cb5572dc06c1af79",
          "size": 56908758
        }
      },
      "locks": {
        "requirements.lock": "sha256:2fa2ebbca458198d91faa8e50cd3a2c10700677691397f4efdfb0be385c3314d",
        "requirements-skills.lock": "sha256:99d89d7e0294851692f5c7a10f7fbefb4a296a17bb03e76f27f7bc9cd0bbfa7a"
      },
      "base_layers": 4,
      "public_layers": 18,
      "sealed_layers": 21,
      "max_final_layers": 32,
      "platform": "linux/amd64"
    },
    "overlay": {
      "sdk": {
        "version": "0.3.3",
        "source_sha256": "sha256:5db5a43d6f54fd674e3b5230a1d3a05abd61feda59722188b92f559bd5238b57"
      },
      "event": {
        "version": "0.1.9",
        "fallback_version": "0.1.8",
        "source_sha256": "sha256:d3b7a9bb63b4df770062d8267b3e97e5c82c8077cfe101e1f8fc8a250333bcc6",
        "tag_commit": "994b2037b551789986488d9f660e39c63b7e50f9",
        "pr_commit": "dbec8f2ece7e9439fc628e9d60c58f9b49312dcd",
        "pr_runs": {
          "portable": 48955868580,
          "host_pair": 48955868697,
          "official_pair": 48955868679
        },
        "main_run": 48956872364,
        "tag_run": 48957639370,
        "capabilities": [
          "discord.resources.manage",
          "scheduler.jobs",
          "storage.atomic",
          "storage.skill"
        ]
      },
      "progression": {
        "tag_commit": "fa5b21ecb904fe0da0b5361720d34547d99de8f8",
        "capabilities": [
          "audit.write",
          "discord.channels.read",
          "discord.members.read",
          "discord.messages.send",
          "discord.roles.manage",
          "storage.atomic",
          "storage.skill"
        ]
      }
    },
    "public_packages": {
      "gamerhq-skill-xp-progression": {
        "version": "0.3.0",
        "source_sha256": "sha256:e07c16b28aa975d3032166c8e51088d1bbf876607e7fab2bfda9af64659aca9d"
      },
      "gamerhq-skill-recurring-posts": {
        "version": "1.2.3",
        "source_sha256": "sha256:a99d775e41ada2a130c7b3dc50759d944c56e953ab0cfc5a39ce84e799777548"
      },
      "gamerhq-skill-awin-affiliate": {
        "version": "0.9.3",
        "source_sha256": "sha256:4f42f6515e21b6a7d29c7a82cb0c5e8069131c9d57e3cc68f395316d81f3668d"
      }
    }
  },
  {
    "candidate": {
      "repo": "Duy-Phan96/GamerHQ",
      "commit": "4d77c086342ebd1bd1d06f8652f0cd2572775b9f",
      "version": "1.0.0-beta.2-rc27",
      "ref": "release/qualification-rc27-event-mapping",
      "base": "docker.io/library/python@sha256:5b5fe805d367f8f5a359ded6ab2652b7f9a206453ee6ee789c0045ba6ec15016"
    },
    "fallback": {
      "commit": "f90e9542f3a3da74f6467a06abc5af64c0afc617",
      "version": "1.0.0-beta.2-rc26",
      "image": "sha256:c04dadeb2b324415c6e97cbe3af30c89a77ec71494faa46c90a6ba22e785042e"
    },
    "production": {
      "commit": "cb47da077e8cac7fec8b6a1ea973a9ba3565f2ce",
      "version": "1.0.0-beta.2-rc24",
      "image": "sha256:be08f3cb7796c2abefa7c823f0d3e7a1300d95f1cd3c1876628123afb07e5f81"
    },
    "host_runs": {
      "full": 48972107385,
      "shallow": 48972107272,
      "export": 48972344078
    },
    "export": {
      "public_image": "sha256:5f331af22e1d0c36041cb5c5f5eaaed88e2f5c3347bb19383a46212eef16ef27",
      "config_digest": "sha256:0392022fc899e70186a323486b606087bef78a0ff3e1ddcfd02c9687e43493e1",
      "source_archive_sha256": "sha256:a630c50a36a148380880a9383c37757c9de4904f95e1218d837fb2cf1efa633f",
      "image_archive_sha256": "sha256:674b4ca2076fdbc6db5d2067162e5a3e9a0c8cd581052f4e30e5fad4d9fdbf47",
      "image_archive_bytes": 57273856,
      "artifacts": {
        "shallow-host-proof": {
          "id": 16615861877,
          "digest": "sha256:f963bbfb21c3d45080606d4bc7c1988d0fb42b8d829463bdfcb1e6bcdd44dd70",
          "size": 1103
        },
        "shallow-host-public-image": {
          "id": 16616180919,
          "digest": "sha256:caaadbf8919efe49f1ae6d3d641bddf7f05965e7916bb2451d617180ad47117e",
          "size": 56908409
        }
      },
      "locks": {
        "requirements.lock": "sha256:2fa2ebbca458198d91faa8e50cd3a2c10700677691397f4efdfb0be385c3314d",
        "requirements-skills.lock": "sha256:99d89d7e0294851692f5c7a10f7fbefb4a296a17bb03e76f27f7bc9cd0bbfa7a"
      },
      "base_layers": 4,
      "public_layers": 18,
      "sealed_layers": 21,
      "max_final_layers": 32,
      "platform": "linux/amd64"
    },
    "overlay": {
      "sdk": {
        "version": "0.3.3",
        "source_sha256": "sha256:5db5a43d6f54fd674e3b5230a1d3a05abd61feda59722188b92f559bd5238b57"
      },
      "event": {
        "version": "0.1.10",
        "fallback_version": "0.1.9",
        "source_sha256": "sha256:2245eaa07a96d929248a256aef43022c01041177d7922e2fc3dbf95ef4108293",
        "tag_commit": "e82636645706390d79f3251ab9aee509093fdbed",
        "pr_commit": "e68d528ca48d4b92ef5859cc9b017e1f3e160603",
        "pr_runs": {
          "portable": 48971177927,
          "host_pair": 48971177994,
          "official_pair": 48971177922
        },
        "main_run": 48971551062,
        "tag_run": 48971829175,
        "capabilities": [
          "discord.resources.manage",
          "scheduler.jobs",
          "storage.atomic",
          "storage.skill"
        ]
      },
      "progression": {
        "tag_commit": "fa5b21ecb904fe0da0b5361720d34547d99de8f8",
        "capabilities": [
          "audit.write",
          "discord.channels.read",
          "discord.members.read",
          "discord.messages.send",
          "discord.roles.manage",
          "storage.atomic",
          "storage.skill"
        ]
      }
    },
    "public_packages": {
      "gamerhq-skill-xp-progression": {
        "version": "0.3.0",
        "source_sha256": "sha256:e07c16b28aa975d3032166c8e51088d1bbf876607e7fab2bfda9af64659aca9d"
      },
      "gamerhq-skill-recurring-posts": {
        "version": "1.2.3",
        "source_sha256": "sha256:a99d775e41ada2a130c7b3dc50759d944c56e953ab0cfc5a39ce84e799777548"
      },
      "gamerhq-skill-awin-affiliate": {
        "version": "0.9.3",
        "source_sha256": "sha256:4f42f6515e21b6a7d29c7a82cb0c5e8069131c9d57e3cc68f395316d81f3668d"
      }
    }
  }
]''')


def historical(index):
    m = copy.deepcopy(_HISTORICAL[index])
    m.update(schema=1, profile=seal.PROFILE, implementation_sha256=seal.file_digest())
    return m


@pytest.mark.parametrize("index", [0, 1], ids=["rc26", "rc27"])
def test_historical_seal_expectations(index):
    m = historical(index)
    result = validate(m)
    assert result["state"] == "MANIFEST_CONSISTENT / NOT AUTHORIZATION"
    assert_never_authorizes(result)
    assert result["manifest_sha256"] == seal.sha256(seal.canonical(m))


def test_historical_common_profile_and_release_transition():
    a, b = historical(0), historical(1)
    assert a["production"] == b["production"]
    assert a["candidate"]["commit"] == b["fallback"]["commit"]
    assert a["candidate"]["version"] == b["fallback"]["version"]
    assert a["overlay"]["event"]["version"] == b["overlay"]["event"]["fallback_version"]
    assert a["public_packages"] == b["public_packages"]
    assert a["overlay"]["sdk"] == b["overlay"]["sdk"]
    assert a["overlay"]["progression"] == b["overlay"]["progression"]
    assert a["export"]["locks"] == b["export"]["locks"]
    for key in ("base_layers", "public_layers", "sealed_layers", "max_final_layers", "platform"):
        assert a["export"][key] == b["export"][key]
    assert set(a["host_runs"].values()).isdisjoint(b["host_runs"].values())


@pytest.mark.parametrize("section,key", [
    ("candidate", "commit"), ("host_runs", "export"),
    ("export", "config_digest"), ("fallback", "image"),
])
def test_historical_cross_release_pin_substitution(section, key):
    a, b = historical(0), historical(1)
    pin = seal.sha256(seal.canonical(b))
    b[section][key] = a[section][key]
    result = validate(b, expected=pin)
    assert result["state"] == "MANIFEST_BLOCKED"
    assert_never_authorizes(result)


# RC28 expected inputs mapped from immutable seal helper
# e5b0f3835d795e00ec7a0d5e6f97fa154d43c8d1; no shell executed.
# Independent fallback package expectations come from the RC27 projection.
_RC28 = json.loads(r'''{
  "candidate": {
    "repo": "Duy-Phan96/GamerHQ",
    "commit": "3ecc098ea77df43877cc94308e2ba596e3d5b2c7",
    "version": "1.0.0-beta.2-rc28",
    "ref": "release/qualification-rc28-moderator-startup",
    "base": "docker.io/library/python@sha256:5b5fe805d367f8f5a359ded6ab2652b7f9a206453ee6ee789c0045ba6ec15016"
  },
  "fallback": {
    "commit": "4d77c086342ebd1bd1d06f8652f0cd2572775b9f",
    "version": "1.0.0-beta.2-rc27",
    "image": "sha256:89db3dc59f31d1d4ba9136d785c4fa9ee862c2e2a138178fb8379739b4b80c19"
  },
  "production": {
    "commit": "cb47da077e8cac7fec8b6a1ea973a9ba3565f2ce",
    "version": "1.0.0-beta.2-rc24",
    "image": "sha256:be08f3cb7796c2abefa7c823f0d3e7a1300d95f1cd3c1876628123afb07e5f81"
  },
  "host_runs": {
    "full": 48992231374,
    "shallow": 48992231277,
    "export": 48992487382
  },
  "export": {
    "public_image": "sha256:ec7b0ba84330f4de6356143d64a5418286aedf674b0af2a31168673ba4a961ff",
    "config_digest": "sha256:32886341d1f917a245ccacdd01df101b57a245b36c7cba4a77c1fd7914ad7a26",
    "source_archive_sha256": "sha256:a864e7dac04790d580ca0304e78a8074ac992130ebe95491fe12dfaa4b496ccf",
    "image_archive_sha256": "sha256:591c9ea6e37ff8ff96a0fd666f7b064677ec116a33b2e51c9daa967aa11a68ad",
    "image_archive_bytes": 57274368,
    "artifacts": {
      "shallow-host-proof": {
        "id": 16624580533,
        "digest": "sha256:7392952c6bd0497cf19dfea4b9a2446aa6c6a0f15000c145c21f38d10e2b18ad",
        "size": 1104
      },
      "shallow-host-public-image": {
        "id": 16623814063,
        "digest": "sha256:f377f4be2e288413cfcce17b79d1c1be77c531ecfec7fef81e53f3499ec3e19e",
        "size": 56908150
      }
    },
    "locks": {
      "requirements.lock": "sha256:2fa2ebbca458198d91faa8e50cd3a2c10700677691397f4efdfb0be385c3314d",
      "requirements-skills.lock": "sha256:99d89d7e0294851692f5c7a10f7fbefb4a296a17bb03e76f27f7bc9cd0bbfa7a"
    },
    "base_layers": 4,
    "public_layers": 18,
    "sealed_layers": 21,
    "max_final_layers": 32,
    "platform": "linux/amd64"
  },
  "overlay": {
    "sdk": {
      "version": "0.3.3",
      "source_sha256": "sha256:5db5a43d6f54fd674e3b5230a1d3a05abd61feda59722188b92f559bd5238b57"
    },
    "event": {
      "version": "0.1.10",
      "fallback_version": "0.1.10",
      "source_sha256": "sha256:2245eaa07a96d929248a256aef43022c01041177d7922e2fc3dbf95ef4108293",
      "tag_commit": "e82636645706390d79f3251ab9aee509093fdbed",
      "pr_commit": "e68d528ca48d4b92ef5859cc9b017e1f3e160603",
      "pr_runs": {
        "portable": 48971177927,
        "host_pair": 48971177994,
        "official_pair": 48971177922
      },
      "main_run": 48971551062,
      "tag_run": 48971829175,
      "capabilities": [
        "discord.resources.manage",
        "scheduler.jobs",
        "storage.atomic",
        "storage.skill"
      ]
    },
    "progression": {
      "tag_commit": "fa5b21ecb904fe0da0b5361720d34547d99de8f8",
      "capabilities": [
        "audit.write",
        "discord.channels.read",
        "discord.members.read",
        "discord.messages.send",
        "discord.roles.manage",
        "storage.atomic",
        "storage.skill"
      ]
    }
  },
  "public_packages": {
    "gamerhq-skill-xp-progression": {
      "version": "0.3.0",
      "source_sha256": "sha256:e07c16b28aa975d3032166c8e51088d1bbf876607e7fab2bfda9af64659aca9d"
    },
    "gamerhq-skill-recurring-posts": {
      "version": "1.2.3",
      "source_sha256": "sha256:a99d775e41ada2a130c7b3dc50759d944c56e953ab0cfc5a39ce84e799777548"
    },
    "gamerhq-skill-awin-affiliate": {
      "version": "0.9.3",
      "source_sha256": "sha256:4f42f6515e21b6a7d29c7a82cb0c5e8069131c9d57e3cc68f395316d81f3668d"
    }
  }
}''')


def expected_packages(m):
    result = copy.deepcopy(m["public_packages"])
    result["gamerhq-skill-sdk"] = copy.deepcopy(m["overlay"]["sdk"])
    event = m["overlay"]["event"]
    result["gamerhq-skill-event-manager"] = {
        "version": event["version"], "source_sha256": event["source_sha256"],
    }
    return result


def host_only():
    m = copy.deepcopy(_RC28)
    m.update(schema=1, profile=seal.HOST_ONLY_PROFILE,
             implementation_sha256=seal.file_digest(),
             fallback_packages=expected_packages(historical(1)))
    return m


def test_host_only_historical_projection():
    m = host_only()
    before = copy.deepcopy(m)
    result = validate(m)
    assert result["state"] == "MANIFEST_CONSISTENT / NOT AUTHORIZATION"
    assert result["profile"] == seal.HOST_ONLY_PROFILE
    assert result["host_only_checks"] == {
        "fallback_sdk_installed_bytes": "NOT_RUN",
        "fallback_candidate_event_probe_equality": "NOT_RUN",
        "exact_unchanged_skill_inventory": "NOT_RUN",
    }
    assert_never_authorizes(result)
    assert m == before
    assert validate(m, raw=json.dumps(m, indent=2).encode()) == result


def test_host_only_retains_skill_provenance_and_new_host_runs():
    prior, current = historical(1), host_only()
    assert prior["candidate"]["commit"] == current["fallback"]["commit"]
    assert prior["candidate"]["version"] == current["fallback"]["version"]
    assert prior["production"] == current["production"]
    assert expected_packages(prior) == expected_packages(current) == current["fallback_packages"]
    for key in ("tag_commit", "pr_commit", "pr_runs", "main_run", "tag_run", "capabilities"):
        assert prior["overlay"]["event"][key] == current["overlay"]["event"][key]
    assert prior["overlay"]["progression"] == current["overlay"]["progression"]
    assert prior["export"]["locks"] == current["export"]["locks"]
    assert set(prior["host_runs"].values()).isdisjoint(current["host_runs"].values())


@pytest.mark.parametrize("name", [
    "gamerhq-skill-sdk", "gamerhq-skill-event-manager",
    "gamerhq-skill-xp-progression", "gamerhq-skill-recurring-posts",
    "gamerhq-skill-awin-affiliate",
])
@pytest.mark.parametrize("field,value", [("version", "9.9.9"), ("source_sha256", d("0"))])
def test_host_only_rejects_changed_fallback_package(name, field, value):
    m = host_only()
    m["fallback_packages"][name][field] = value
    result = validate(m)
    assert result["reason"] == "HOST_ONLY_INVENTORY_MISMATCH"
    assert_never_authorizes(result)


@pytest.mark.parametrize("key", ["gamerhq-skill-sdk", "gamerhq-skill-event-manager",
                                "gamerhq-skill-xp-progression"])
def test_host_only_rejects_missing_inventory(key):
    m = host_only()
    del m["fallback_packages"][key]
    assert validate(m)["state"] == "MANIFEST_BLOCKED"


def test_host_only_rejects_extra_inventory():
    m = host_only()
    m["fallback_packages"]["gamerhq-skill-extra"] = dict(version="1.0.0", source_sha256=d("a"))
    assert validate(m)["state"] == "MANIFEST_BLOCKED"


@pytest.mark.parametrize("version", ["0.1.9", "0.1.11"])
def test_host_only_rejects_upgrade_or_downgrade(version):
    m = host_only()
    m["overlay"]["event"]["version"] = version
    m["fallback_packages"]["gamerhq-skill-event-manager"]["version"] = version
    assert validate(m)["reason"] == "HOST_ONLY_EVENT_VERSION_CHANGED"


def test_host_only_requires_separate_reviewed_profile_pin():
    old = historical(1)
    pin = seal.sha256(seal.canonical(old))
    m = host_only()
    assert validate(m, expected=pin)["reason"] == "MANIFEST_DIGEST_MISMATCH"
    m["profile"] = seal.PROFILE
    assert validate(m)["state"] == "MANIFEST_BLOCKED"
    del m["fallback_packages"]
    assert validate(m)["reason"] == "INVALID_EVENT_UPGRADE"
    old["profile"] = seal.HOST_ONLY_PROFILE
    old["fallback_packages"] = expected_packages(old)
    assert validate(old)["reason"] == "HOST_ONLY_EVENT_VERSION_CHANGED"


@pytest.mark.parametrize("section,key,value", [
    ("overlay", "sdk", dict(version="0.3.4", source_sha256=d("a"))),
    ("public_packages", "gamerhq-skill-xp-progression", dict(version="0.3.1", source_sha256=d("a"))),
    ("public_packages", "gamerhq-skill-awin-affiliate", dict(version="0.9.4", source_sha256=d("a"))),
    ("public_packages", "gamerhq-skill-recurring-posts", dict(version="1.2.4", source_sha256=d("a"))),
])
def test_host_only_rejects_changed_candidate_package(section, key, value):
    m = host_only()
    m[section][key] = value
    assert validate(m)["reason"] == "HOST_ONLY_INVENTORY_MISMATCH"


@pytest.mark.parametrize("field", ["fallback_sdk_installed_bytes", "host_only_checks",
                                   "expectedSkillInventoryUnchanged", "observations"])
def test_host_only_rejects_self_attested_checks(field):
    m = host_only()
    m[field] = True
    assert validate(m)["state"] == "MANIFEST_BLOCKED"


def test_host_only_coordinated_package_mutation_requires_new_independent_pin():
    m = host_only()
    pin = seal.sha256(seal.canonical(m))
    m["overlay"]["sdk"]["source_sha256"] = d("a")
    m["fallback_packages"]["gamerhq-skill-sdk"]["source_sha256"] = d("a")
    assert validate(m)["state"] == "MANIFEST_CONSISTENT / NOT AUTHORIZATION"
    result = validate(m, expected=pin)
    assert result["reason"] == "MANIFEST_DIGEST_MISMATCH"
    assert_never_authorizes(result)
