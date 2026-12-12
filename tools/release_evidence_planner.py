"""Offline consistency report for supplied release metadata; never an authority gate."""
import argparse
import json
import re
from datetime import datetime, timezone
from pathlib import Path

HOST = "Duy-Phan96/GamerHQ"
SHA = r"[0-9a-f]{40}"
DIGEST = r"sha256:[0-9a-f]{64}"
RC = r"1\.0\.0-beta\.[0-9]+-rc[1-9][0-9]*"
SEMVER = r"[0-9]+\.[0-9]+\.[0-9]+"
REF = r"release/[A-Za-z0-9][A-Za-z0-9._/-]{0,150}"
REPO = r"Duy-Phan96/gamerhq-skill-[a-z0-9-]{1,60}"
WORKFLOW = r"\.github/workflows/[a-zA-Z0-9_-]+\.ya?ml"
MAX_BYTES = 256 * 1024
HOST_RUNS = {
    "full": (".github/workflows/tests.yml", "pull_request",
             {"staging-access", "staging-web", "staging-rhel", "test (3.12)", "test (3.14)"}),
    "shallow": (".github/workflows/shallow-host-qualification.yml", "pull_request", {"qualify"}),
    "export": (".github/workflows/shallow-host-qualification.yml", "workflow_dispatch", {"qualify"}),
}
STATES = {"queued", "in_progress", "pending", "waiting", "requested", "completed"}
CONCLUSIONS = {"success", "failure", "cancelled", "skipped", "timed_out",
               "action_required", "neutral", "stale", "startup_failure"}
ARTIFACTS = ("shallow-host-proof", "shallow-host-public-image")


def matches(value, pattern):
    return type(value) is str and re.fullmatch(pattern, value) is not None


def positive(value):
    return type(value) is int and 0 < value <= 2**63 - 1


def utc(value):
    if not matches(value, r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ"):
        raise ValueError("invalid UTC timestamp")
    return datetime.fromisoformat(value[:-1] + "+00:00")


def unique_object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("duplicate JSON key")
        result[key] = value
    return result


class Review:
    def __init__(self):
        self.errors = []
        self.missing = []
        self.runs = set()
        self.artifacts = set()

    def require(self, value, label):
        if not value:
            self.errors.append(label)
        return bool(value)

    def shape(self, value, keys, label):
        if type(value) is not dict:
            self.errors.append(label + ": invalid object")
            return False
        # Do not echo arbitrary keys or values from untrusted input.
        if set(value) - set(keys):
            self.errors.append(label + ": unknown fields")
            return False
        absent = set(keys) - set(value)
        if absent:
            self.missing.append(label + ": missing required fields")
            return False
        return True

    def identifier(self, value, seen, label):
        if self.require(positive(value), label + ": invalid ID"):
            self.require(value not in seen, label + ": duplicate ID")
            seen.add(value)

    def run(self, value, label, repo, sha, ref, workflow, event, jobs):
        if value is None:
            self.missing.append(label + ": run evidence missing")
            return
        if not self.shape(value, ("id", "repo", "sha", "ref", "workflow", "event",
                                  "status", "conclusion", "jobs"), label):
            return
        self.identifier(value["id"], self.runs, label)
        for key, expected in (("repo", repo), ("sha", sha), ("ref", ref),
                              ("workflow", workflow), ("event", event)):
            self.require(value[key] == expected, label + ": " + key + " mismatch")
        if type(value["status"]) is not str or value["status"] not in STATES:
            self.errors.append(label + ": invalid status")
        elif value["status"] != "completed":
            self.missing.append(label + ": run not terminal")
            self.require(value["conclusion"] is None, label + ": premature conclusion")
        elif type(value["conclusion"]) is not str or value["conclusion"] not in CONCLUSIONS:
            self.errors.append(label + ": invalid conclusion")
        else:
            self.require(value["conclusion"] == "success", label + ": run not successful")
        actual = value["jobs"]
        if type(actual) is not dict:
            self.errors.append(label + ": invalid job map")
            return
        self.require(set(actual) <= jobs, label + ": unexpected job")
        for job in sorted(jobs):
            if job not in actual or actual[job] is None:
                self.missing.append(label + ": required job evidence missing")
            else:
                self.require(actual[job] == "success", label + ": required job not successful")

    def report(self):
        state = ("EVIDENCE_MISMATCH" if self.errors else "EVIDENCE_INCOMPLETE"
                 if self.missing else "METADATA_CONSISTENT / NOT AUTHORIZATION")
        return {
            "state": state,
            "mismatches": sorted(set(self.errors)),
            "missing": sorted(set(self.missing)),
            "next": [
                "Verify source and required CI in the canonical release workflow.",
                "Verify actual exported artifact and released package bytes; seal privately.",
                "Use the existing protected restore, capacity, enrollment and acceptance gates.",
                "Obtain separate owner approval for activation and Production.",
            ],
            "authorization": False,
            "scope": "Supplied metadata consistency only; no authenticity or byte verification.",
        }


def review(packet, *, now):
    """Validate an explicit packet, with a caller-supplied UTC clock for reproducibility."""
    if not isinstance(now, datetime) or now.tzinfo is None or now.utcoffset() is None:
        raise ValueError("timezone-aware review time required")
    r = Review()
    if not r.shape(packet, ("schema", "candidate", "predecessor", "runs",
                            "export", "skill_plan", "skill_evidence", "seal"), "packet"):
        return r.report()
    r.require(type(packet["schema"]) is int and packet["schema"] == 1, "unsupported schema")
    c, p = packet["candidate"], packet["predecessor"]
    if not r.shape(c, ("repo", "sha", "ref", "version", "base"), "candidate"):
        return r.report()
    if not r.shape(p, ("sha", "version", "image"), "predecessor"):
        return r.report()
    r.require(c["repo"] == HOST, "candidate repository mismatch")
    for item, name in ((c, "candidate"), (p, "predecessor")):
        r.require(matches(item["sha"], SHA), name + ": invalid SHA")
        r.require(matches(item["version"], RC), name + ": invalid version")
    r.require(c["sha"] != p["sha"] and c["version"] != p["version"], "candidate equals predecessor")
    r.require(matches(c["ref"], REF) and ".." not in c["ref"], "invalid candidate ref")
    r.require(matches(c["base"], r"docker\.io/library/python@" + DIGEST), "invalid reviewed base")
    r.require(matches(p["image"], DIGEST), "invalid predecessor image")
    if r.errors:
        return r.report()
    runs = packet["runs"]
    if r.shape(runs, HOST_RUNS, "Host runs"):
        for role, (workflow, event, jobs) in HOST_RUNS.items():
            r.run(runs[role], "Host " + role, HOST, c["sha"], c["ref"], workflow, event, jobs)
    export = packet["export"]
    if export is None:
        r.missing.append("public export metadata missing")
    elif r.shape(export, ("base", "image", "artifacts"), "public export"):
        r.require(export["base"] == c["base"], "export base mismatch")
        r.require(matches(export["image"], DIGEST), "invalid public image digest")
        r.require(export["image"] != p["image"], "public image equals predecessor")
        artifacts = export["artifacts"]
        if r.shape(artifacts, ARTIFACTS, "export artifacts"):
            for name in ARTIFACTS:
                a = artifacts[name]
                if a is None:
                    r.missing.append(name + ": artifact missing")
                    continue
                if not r.shape(a, ("id", "run_id", "sha", "digest", "size", "expired",
                                   "expires_at"), name):
                    continue
                r.identifier(a["id"], r.artifacts, name)
                run = runs.get("export") if type(runs) is dict else None
                if type(run) is dict and positive(run.get("id")):
                    r.require(a["run_id"] == run["id"] and positive(a["run_id"]),
                              name + ": run binding mismatch")
                else:
                    r.missing.append(name + ": export run binding missing")
                r.require(a["sha"] == c["sha"], name + ": SHA mismatch")
                r.require(matches(a["digest"], DIGEST) and positive(a["size"]),
                          name + ": invalid digest or size")
                r.require(a["expired"] is False, name + ": expired or invalid expiry flag")
                try:
                    r.require(utc(a["expires_at"]) > now, name + ": artifact expired")
                except ValueError:
                    r.errors.append(name + ": invalid expiry time")
    plan, evidence = packet["skill_plan"], packet["skill_evidence"]
    if type(plan) is not list or type(evidence) is not dict or len(plan) > 20:
        r.errors.append("invalid independent Skill plan/evidence")
    else:
        expected = set()
        for index, skill in enumerate(plan):
            label = "Skill " + str(index + 1)
            if not r.shape(skill, ("repo", "version", "sha", "wheel_digest", "workflow",
                                   "jobs"), label + " plan"):
                continue
            repo, ver, sha, digest, workflow, jobs = (
                skill[k] for k in ("repo", "version", "sha", "wheel_digest", "workflow", "jobs"))
            if not r.require(matches(repo, REPO) and matches(ver, SEMVER) and matches(sha, SHA)
                             and matches(digest, DIGEST) and matches(workflow, WORKFLOW)
                             and type(jobs) is list and bool(jobs) and len(jobs) <= 30
                             and all(matches(j, r"[A-Za-z0-9 ()_.-]{1,80}") for j in jobs),
                             label + ": invalid expected release metadata"):
                continue
            r.require(repo not in expected and len(set(jobs)) == len(jobs),
                      label + ": duplicate planned repo or job")
            expected.add(repo)
            observed = evidence.get(repo)
            if observed is None:
                r.missing.append(label + ": released evidence missing")
                continue
            if not r.shape(observed, ("tag", "tag_sha", "wheel_digest", "release_run"), label):
                continue
            r.require(observed["tag"] == "v" + ver and observed["tag_sha"] == sha,
                      label + ": release tag binding mismatch")
            r.require(observed["wheel_digest"] == digest, label + ": released wheel digest mismatch")
            r.run(observed["release_run"], label + " release", repo, sha, "v" + ver,
                  workflow, "push", set(jobs))
        r.require(set(evidence) <= expected, "unplanned Skill evidence")
    seal = packet["seal"]
    if seal is None:
        r.missing.append("local seal receipt not supplied")
    elif r.shape(seal, ("sha", "public_image", "candidate_image", "fallback_image",
                         "receipt_digest", "gateway_started", "activation_authorized"), "local seal"):
        r.require(seal["sha"] == c["sha"] and seal["fallback_image"] == p["image"],
                  "local seal source/fallback mismatch")
        if type(export) is dict and matches(export.get("image"), DIGEST):
            r.require(seal["public_image"] == export["image"], "local seal public image mismatch")
        else:
            r.missing.append("local seal public image binding missing")
        r.require(matches(seal["candidate_image"], DIGEST)
                  and seal["candidate_image"] not in (p["image"], seal["public_image"])
                  and matches(seal["receipt_digest"], DIGEST), "invalid local seal identity")
        r.require(seal["gateway_started"] is False and seal["activation_authorized"] is False,
                  "local seal must not start or authorize activation")
    return r.report()


def load_packet(path):
    with Path(path).open("rb") as file:
        data = file.read(MAX_BYTES + 1)
    if len(data) > MAX_BYTES:
        raise ValueError("packet exceeds size limit")
    return json.loads(data, object_pairs_hook=unique_object,
                      parse_constant=lambda _: (_ for _ in ()).throw(ValueError("invalid constant")))


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("packet")
    parser.add_argument("--as-of", help="UTC review time, YYYY-MM-DDTHH:MM:SSZ")
    args = parser.parse_args(argv)
    try:
        now = utc(args.as_of) if args.as_of else datetime.now(timezone.utc)
        result = review(load_packet(args.packet), now=now)
    except (OSError, ValueError, UnicodeError, RecursionError):
        invalid = Review()
        invalid.errors.append("invalid or unreadable evidence packet")
        result = invalid.report()
    print(json.dumps(result, indent=2, sort_keys=True))
    return {"EVIDENCE_MISMATCH": 2, "EVIDENCE_INCOMPLETE": 1}.get(result["state"], 0)


if __name__ == "__main__":
    raise SystemExit(main())
