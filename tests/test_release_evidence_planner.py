"""Synthetic fixtures only: planner has no access to live systems."""
import copy
import json
import tempfile
import unittest
from contextlib import redirect_stdout
from datetime import datetime, timezone
from io import StringIO
from pathlib import Path

from tools import release_evidence_planner as planner

NOW = datetime(2030, 1, 1, tzinfo=timezone.utc)
SHA = "a" * 40
PREV = "b" * 40
SKILL = "c" * 40
D = lambda n: "sha256:" + n * 64
REF = "release/qualification-example"
REPO = "Duy-Phan96/gamerhq-skill-example"


def run(id_, repo, sha, ref, workflow, event, jobs):
    return dict(id=id_, repo=repo, sha=sha, ref=ref, workflow=workflow,
                event=event, status="completed", conclusion="success",
                jobs={job: "success" for job in jobs})


def packet():
    base = "docker.io/library/python@" + D("1")
    result = dict(schema=1, candidate=dict(repo=planner.HOST, sha=SHA, ref=REF,
                  version="1.0.0-beta.2-rc28", base=base),
                  predecessor=dict(sha=PREV, version="1.0.0-beta.2-rc27", image=D("2")))
    result["runs"] = {role: run(i, planner.HOST, SHA, REF, workflow, event, jobs)
                      for i, (role, (workflow, event, jobs)) in enumerate(planner.HOST_RUNS.items(), 1)}
    result["export"] = dict(base=base, image=D("3"), artifacts={
        name: dict(id=i, run_id=3, sha=SHA, digest=D(str(i)), size=100,
                   expired=False, expires_at="2030-01-02T00:00:00Z")
        for i, name in enumerate(planner.ARTIFACTS, 4)})
    result["skill_plan"] = [dict(repo=REPO, version="0.1.10", sha=SKILL,
                                 wheel_digest=D("6"), workflow=".github/workflows/ci.yml",
                                 jobs=["release"])]
    result["skill_evidence"] = {REPO: dict(tag="v0.1.10", tag_sha=SKILL, wheel_digest=D("6"),
        release_run=run(6, REPO, SKILL, "v0.1.10", ".github/workflows/ci.yml", "push", ["release"]))}
    result["seal"] = dict(sha=SHA, public_image=D("3"), candidate_image=D("7"),
                          fallback_image=D("2"), receipt_digest=D("8"),
                          gateway_started=False, activation_authorized=False)
    return result


class EvidencePlannerTests(unittest.TestCase):
    def assert_state(self, p, expected):
        before = copy.deepcopy(p)
        result = planner.review(p, now=NOW)
        self.assertEqual(p, before)
        self.assertEqual(result["state"], expected)
        self.assertIs(result["authorization"], False)
        return result

    def test_complete_metadata_is_not_authorization(self):
        p = packet()
        a = self.assert_state(p, "METADATA_CONSISTENT / NOT AUTHORIZATION")
        self.assertEqual(a, planner.review(p, now=NOW))
        self.assertNotIn("READY_FOR_DEPLOYMENT", json.dumps(a))

    def test_missing_and_nonterminal(self):
        for key in ("export", "seal"):
            with self.subTest(key=key):
                p = packet()
                p[key] = None
                self.assert_state(p, "EVIDENCE_INCOMPLETE")
        p = packet()
        p["runs"]["full"].update(status="in_progress", conclusion=None)
        p["runs"]["full"]["jobs"]["test (3.12)"] = None
        self.assert_state(p, "EVIDENCE_INCOMPLETE")
        p = packet()
        p["skill_evidence"] = {}
        self.assert_state(p, "EVIDENCE_INCOMPLETE")

    def test_run_mismatches(self):
        for key, value in (("sha", PREV), ("ref", "release/other"),
                           ("event", "push"), ("workflow", ".github/workflows/other.yml"),
                           ("repo", REPO), ("conclusion", "cancelled"), ("id", True)):
            with self.subTest(key=key):
                p = packet()
                p["runs"]["full"][key] = value
                self.assert_state(p, "EVIDENCE_MISMATCH")
        p = packet()
        p["runs"]["shallow"]["id"] = 1
        self.assert_state(p, "EVIDENCE_MISMATCH")
        p = packet()
        p["runs"]["full"]["jobs"]["test (3.14)"] = "failure"
        self.assert_state(p, "EVIDENCE_MISMATCH")

    def test_artifact_mismatches(self):
        for key, value in (("sha", PREV), ("run_id", 1), ("digest", "bad"),
                           ("size", 0), ("expired", True),
                           ("expires_at", "2029-12-31T23:59:59Z"), ("expires_at", [])):
            with self.subTest(key=key):
                p = packet()
                p["export"]["artifacts"][planner.ARTIFACTS[0]][key] = value
                self.assert_state(p, "EVIDENCE_MISMATCH")
        p = packet()
        p["export"]["artifacts"][planner.ARTIFACTS[1]]["id"] = 4
        self.assert_state(p, "EVIDENCE_MISMATCH")

    def test_skill_and_seal_mismatches(self):
        for key, value in (("tag", "v0.1.9"), ("tag_sha", PREV), ("wheel_digest", D("9"))):
            p = packet()
            p["skill_evidence"][REPO][key] = value
            self.assert_state(p, "EVIDENCE_MISMATCH")
        for key, value in (("fallback_image", D("9")), ("public_image", D("9")),
                           ("gateway_started", True), ("activation_authorized", True)):
            p = packet()
            p["seal"][key] = value
            self.assert_state(p, "EVIDENCE_MISMATCH")

    def test_malformed_and_redacted(self):
        for p in ([], {"token-SECRET": "SECRET"}, dict(packet(), extra="SECRET")):
            result = self.assert_state(p, "EVIDENCE_MISMATCH")
            self.assertNotIn("SECRET", json.dumps(result))
        p = packet()
        p["candidate"]["sha"] = "SECRET"
        self.assertNotIn("SECRET", json.dumps(self.assert_state(p, "EVIDENCE_MISMATCH")))

    def test_cli_duplicate_keys_and_invalid_input(self):
        with tempfile.TemporaryDirectory() as root:
            path = Path(root) / "fixture.json"
            for data in ('{"schema":1,"schema":1}', '{"secret":NaN}', 'x'):
                path.write_text(data, encoding="utf-8")
                with redirect_stdout(StringIO()) as output:
                    self.assertEqual(planner.main([str(path), "--as-of", "2030-01-01T00:00:00Z"]), 2)
                self.assertFalse(json.loads(output.getvalue())["authorization"])
            path.write_text(json.dumps(packet()), encoding="utf-8")
            with redirect_stdout(StringIO()) as output:
                self.assertEqual(planner.main([str(path), "--as-of", "2030-01-01T00:00:00Z"]), 0)
            self.assertIn("NOT AUTHORIZATION", output.getvalue())
