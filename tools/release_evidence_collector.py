"""Read-only, non-authorizing GitHub metadata collector for release planner R1.

Explicit reviewed expectations are inputs, never inferred from successful runs.
No artifact downloads, dispatches, tags, local receipts or deployment actions.
"""
from __future__ import annotations

import argparse
import base64
import hashlib
import json
import os
import re
from datetime import datetime, timezone
from urllib.error import HTTPError, URLError
from urllib.request import HTTPRedirectHandler, Request, build_opener

from tools import release_evidence_planner as planner

API = "https://api.github.com"
MAX_RESPONSE = 1024 * 1024
MAX_REQUESTS = 128
REPO_PATTERN = r"Duy-Phan96/(?:GamerHQ|gamerhq-skill-[a-z0-9-]{1,60})"
PATH_PATTERN = (
    r"/repos/" + REPO_PATTERN
    + r"(?:/git/ref/(?:heads/release/[A-Za-z0-9._/-]{1,151}|tags/v[0-9]+\.[0-9]+\.[0-9]+)"
    + r"|/contents/VERSION\?ref=[a-f0-9]{40}"
    + r"|/actions/runs/[1-9][0-9]*(?:/attempts/[1-9][0-9]*/jobs\?per_page=100&page=1"
    + r"|/artifacts\?per_page=100&page=1)?"
    + r"|/releases/tags/v[0-9]+\.[0-9]+\.[0-9]+)?"
)


class CollectionError(ValueError):
    """Fixed diagnostic only; never include response bodies or credentials."""


def require(condition, message):
    if not condition:
        raise CollectionError(message)


def exact(value, keys):
    require(type(value) is dict and set(value) == set(keys), "invalid expected specification")
    return value


def positive(value):
    return planner.positive(value)


def digest(value):
    return planner.matches(value, planner.DIGEST)


def text_matches(value, pattern):
    return planner.matches(value, pattern)


def same_id(value, expected):
    return positive(value) and value == expected


def canonical(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=True).encode("ascii")


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        raise CollectionError("redirect refused")


class GithubGet:
    """Bounded GET-only transport, no response-driven URLs or redirects."""
    def __init__(self, token=None):
        self.token = token
        self.opener = build_opener(NoRedirect())
        self.requests = 0

    def __call__(self, path):
        require(type(path) is str and re.fullmatch(PATH_PATTERN, path) is not None
                and ".." not in path, "endpoint refused")
        self.requests += 1
        require(self.requests <= MAX_REQUESTS, "request budget exceeded")
        headers = {"Accept": "application/vnd.github+json",
                   "User-Agent": "GamerHQ-Release-Evidence-Collector",
                   "X-GitHub-Api-Version": "2022-11-28"}
        req = Request(API + path, headers=headers, method="GET")
        if self.token:
            req.add_unredirected_header("Authorization", "Bearer " + self.token)
        try:
            with self.opener.open(req, timeout=15) as response:
                data = response.read(MAX_RESPONSE + 1)
            require(len(data) <= MAX_RESPONSE, "response too large")
            return json.loads(data, object_pairs_hook=planner.unique_object,
                              parse_constant=lambda _: (_ for _ in ()).throw(ValueError()))
        except CollectionError:
            raise
        except (HTTPError, URLError, OSError, ValueError, UnicodeError, RecursionError):
            raise CollectionError("GitHub metadata unavailable or invalid") from None


def validate_spec(spec):
    exact(spec, ("candidate", "predecessor", "host_repo_id", "run_ids",
                 "export", "skills"))
    c = exact(spec["candidate"], ("repo", "sha", "ref", "version", "base"))
    p = exact(spec["predecessor"], ("sha", "version", "image"))
    require(c["repo"] == planner.HOST and text_matches(c["sha"], planner.SHA)
            and text_matches(c["ref"], planner.REF) and ".." not in c["ref"]
            and text_matches(c["version"], planner.RC)
            and text_matches(c["base"], r"docker\.io/library/python@" + planner.DIGEST)
            and text_matches(p["sha"], planner.SHA) and text_matches(p["version"], planner.RC)
            and digest(p["image"]) and c["sha"] != p["sha"] and c["version"] != p["version"]
            and positive(spec["host_repo_id"]), "invalid candidate or predecessor")
    runs = exact(spec["run_ids"], planner.HOST_RUNS)
    require(all(positive(v) for v in runs.values()), "invalid Host run IDs")
    export = exact(spec["export"], ("image", "artifacts"))
    require(digest(export["image"]) and export["image"] != p["image"], "invalid export expectation")
    artifacts = exact(export["artifacts"], planner.ARTIFACTS)
    for artifact in artifacts.values():
        exact(artifact, ("id", "digest", "size"))
        require(positive(artifact["id"]) and digest(artifact["digest"])
                and positive(artifact["size"]), "invalid artifact expectation")
    require(len({a["id"] for a in artifacts.values()}) == len(artifacts),
            "duplicate expected artifact")
    require(type(spec["skills"]) is list and len(spec["skills"]) <= 10,
            "invalid Skill expectations")
    repos, ids = set(), list(runs.values())
    for s in spec["skills"]:
        exact(s, ("repo", "repo_id", "version", "sha", "wheel_digest", "workflow",
                  "jobs", "run_id", "asset_id", "wheel_name", "prerelease"))
        require(text_matches(s["repo"], planner.REPO) and positive(s["repo_id"])
                and text_matches(s["version"], planner.SEMVER)
                and text_matches(s["sha"], planner.SHA) and digest(s["wheel_digest"])
                and text_matches(s["workflow"], planner.WORKFLOW)
                and type(s["jobs"]) is list and 0 < len(s["jobs"]) <= 30
                and all(text_matches(j, r"[A-Za-z0-9 ()_.-]{1,80}") for j in s["jobs"])
                and len(set(s["jobs"])) == len(s["jobs"])
                and positive(s["run_id"]) and positive(s["asset_id"])
                and type(s["prerelease"]) is bool, "invalid Skill expectation")
        wheel = s["repo"].split("/")[1].replace("-", "_") + "-" + s["version"] + "-py3-none-any.whl"
        require(s["wheel_name"] == wheel and s["repo"] not in repos, "invalid or duplicate Skill wheel")
        repos.add(s["repo"])
        ids.append(s["run_id"])
    require(len(set(ids)) == len(ids), "duplicate expected run")


def repo_check(read, repo, repo_id):
    x = read("/repos/" + repo)
    require(x["full_name"] == repo and same_id(x["id"], repo_id), "repository identity mismatch")


def ref_check(read, repo, kind, ref, sha):
    x = read("/repos/" + repo + "/git/ref/" + kind + "/" + ref)
    require(x["ref"] == "refs/" + kind + "/" + ref
            and x["object"]["type"] == "commit" and x["object"]["sha"] == sha,
            "ref or tag changed or unsupported")


def version_check(read, c):
    x = read("/repos/" + c["repo"] + "/contents/VERSION?ref=" + c["sha"])
    require(x["type"] == "file" and x["path"] == "VERSION" and x["encoding"] == "base64"
            and type(x["content"]) is str and len(x["content"]) <= 1024,
            "candidate VERSION unavailable")
    raw = base64.b64decode("".join(x["content"].splitlines()), validate=True)
    require(len(raw) <= 256 and raw.decode("ascii").strip() == c["version"],
            "candidate VERSION mismatch")


def complete_page(response, key):
    rows = response[key]
    require(type(rows) is list and len(rows) <= 100
            and type(response["total_count"]) is int and response["total_count"] == len(rows),
            "incomplete or oversized collection page")
    return rows


def collect_run(read, *, repo, repo_id, sha, ref, workflow, event, jobs, run_id):
    path = "/repos/" + repo + "/actions/runs/" + str(run_id)

    def verify(x):
        require(same_id(x["id"], run_id) and x["repository"]["full_name"] == repo
                and same_id(x["repository"]["id"], repo_id)
                and x["head_repository"]["full_name"] == repo
                and same_id(x["head_repository"]["id"], repo_id)
                and x["head_sha"] == sha and x["head_branch"] == ref
                and x["path"] == workflow and x["event"] == event
                and positive(x["run_attempt"]), "run identity mismatch")
        require(x["status"] == "completed" and x["conclusion"] == "success",
                "run not terminal successful")

    run = read(path)
    verify(run)
    attempt = run["run_attempt"]
    rows = complete_page(read(path + "/attempts/" + str(attempt) + "/jobs?per_page=100&page=1"), "jobs")
    observed, ids = {}, set()
    for j in rows:
        name = j["name"]
        require(type(name) is str and name in jobs and name not in observed
                and positive(j["id"]) and j["id"] not in ids
                and same_id(j["run_id"], run_id) and same_id(j["run_attempt"], attempt)
                and j["head_sha"] == sha and j["status"] == "completed"
                and j["conclusion"] == "success", "job identity or conclusion mismatch")
        observed[name] = "success"
        ids.add(j["id"])
    require(set(observed) == set(jobs), "required job missing")
    again = read(path)
    verify(again)
    require(again["run_attempt"] == attempt, "run attempt changed")
    return (dict(id=run_id, repo=repo, sha=sha, ref=ref, workflow=workflow,
                 event=event, status="completed", conclusion="success", jobs=observed), attempt)


def collect_artifacts(read, c, repo_id, run_id, attempt, expected, now):
    # GitHub's artifact workflow_run projection lacks attempt identity.
    require(attempt == 1, "export rerun requires manual artifact provenance review")
    path = "/repos/" + c["repo"] + "/actions/runs/" + str(run_id)
    rows = complete_page(read(path + "/artifacts?per_page=100&page=1"), "artifacts")
    result = {}
    for a in rows:
        name = a["name"]
        require(type(name) is str and name in expected and name not in result,
                "unexpected or duplicate artifact")
        e, w = expected[name], a["workflow_run"]
        require(same_id(a["id"], e["id"]) and a["digest"] == e["digest"]
                and same_id(a["size_in_bytes"], e["size"])
                and same_id(w["id"], run_id) and same_id(w["repository_id"], repo_id)
                and same_id(w["head_repository_id"], repo_id)
                and w["head_sha"] == c["sha"] and w["head_branch"] == c["ref"],
                "artifact identity or digest mismatch")
        require(a["expired"] is False and planner.utc(a["expires_at"]) > now, "artifact expired")
        result[name] = dict(id=a["id"], run_id=run_id, sha=w["head_sha"], digest=a["digest"],
                            size=a["size_in_bytes"], expired=False, expires_at=a["expires_at"])
    require(set(result) == set(expected), "required artifact missing")
    run = read(path)
    require(same_id(run["id"], run_id) and same_id(run["run_attempt"], 1)
            and run["head_sha"] == c["sha"] and run["status"] == "completed"
            and run["conclusion"] == "success", "export changed during artifact read")
    return result


def skill_release(read, s):
    tag = "v" + s["version"]
    root = "/repos/" + s["repo"]
    repo_check(read, s["repo"], s["repo_id"])
    ref_check(read, s["repo"], "tags", tag, s["sha"])
    release = read(root + "/releases/tags/" + tag)
    require(release["tag_name"] == tag and release["draft"] is False
            and release["prerelease"] is s["prerelease"] and positive(release["id"]),
            "release tag or policy mismatch")
    assets = release["assets"]
    require(type(assets) is list and len(assets) < 30, "release asset inventory incomplete")
    wheels = [a for a in assets if a["name"] == s["wheel_name"]]
    require(len(wheels) == 1, "wheel missing or ambiguous")
    wheel = wheels[0]
    require(same_id(wheel["id"], s["asset_id"]) and wheel["digest"] == s["wheel_digest"]
            and wheel["state"] == "uploaded" and positive(wheel["size"])
            and wheel["browser_download_url"] == "https://github.com/" + s["repo"]
            + "/releases/download/" + tag + "/" + s["wheel_name"], "wheel identity mismatch")
    run, attempt = collect_run(read, repo=s["repo"], repo_id=s["repo_id"], sha=s["sha"],
                               ref=tag, workflow=s["workflow"], event="push",
                               jobs=s["jobs"], run_id=s["run_id"])
    ref_check(read, s["repo"], "tags", tag, s["sha"])
    again = read(root + "/releases/tags/" + tag)
    require(again["id"] == release["id"] and again["tag_name"] == tag
            and again["draft"] is False and again["prerelease"] is s["prerelease"]
            and again["assets"] == assets, "release changed during collection")
    return dict(tag=tag, tag_sha=s["sha"], wheel_digest=wheel["digest"], release_run=run), attempt


def collect(spec, *, read, now):
    """Return a successful metadata snapshot or a fixed failure, never approval."""
    try:
        validate_spec(spec)
        require(isinstance(now, datetime) and now.tzinfo is not None
                and now.utcoffset() is not None, "invalid collection time")
        c = spec["candidate"]
        repo_id = spec["host_repo_id"]
        repo_check(read, c["repo"], repo_id)
        ref_check(read, c["repo"], "heads", c["ref"], c["sha"])
        version_check(read, c)
        runs, attempts = {}, {}
        for role, (workflow, event, jobs) in planner.HOST_RUNS.items():
            runs[role], attempts[role] = collect_run(
                read, repo=c["repo"], repo_id=repo_id, sha=c["sha"], ref=c["ref"],
                workflow=workflow, event=event, jobs=jobs, run_id=spec["run_ids"][role])
        artifacts = collect_artifacts(read, c, repo_id, spec["run_ids"]["export"],
                                      attempts["export"], spec["export"]["artifacts"], now)
        plans, evidence, skill_attempts = [], {}, {}
        for s in spec["skills"]:
            plans.append({k: s[k] for k in ("repo", "version", "sha", "wheel_digest", "workflow", "jobs")})
            evidence[s["repo"]], skill_attempts[s["repo"]] = skill_release(read, s)
        ref_check(read, c["repo"], "heads", c["ref"], c["sha"])
        for s in spec["skills"]:
            ref_check(read, s["repo"], "tags", "v" + s["version"], s["sha"])
        # End-of-collection readback catches attempt changes after earlier reads.
        for run, attempt in [(runs[k], attempts[k]) for k in runs] + [
                (evidence[k]["release_run"], skill_attempts[k]) for k in evidence]:
            x = read("/repos/" + run["repo"] + "/actions/runs/" + str(run["id"]))
            require(same_id(x["id"], run["id"]) and same_id(x["run_attempt"], attempt)
                    and x["head_sha"] == run["sha"] and x["status"] == "completed"
                    and x["conclusion"] == "success", "run changed before final snapshot")
        packet = dict(schema=1, candidate=dict(c), predecessor=dict(spec["predecessor"]),
                      runs=runs, export=dict(base=c["base"], image=spec["export"]["image"],
                                             artifacts=artifacts),
                      skill_plan=plans, skill_evidence=evidence, seal=None)
        report = planner.review(packet, now=now)
        require(report["state"] == "EVIDENCE_INCOMPLETE" and not report["mismatches"]
                and report["missing"] == ["local seal receipt not supplied"],
                "normalized evidence inconsistent")
        envelope = dict(schema=1, state="METADATA_COLLECTED / NOT AUTHORIZATION",
                        observed_at=now.astimezone(timezone.utc).isoformat(),
                        expected_sha256=hashlib.sha256(canonical(spec)).hexdigest(),
                        attempts=dict(host=attempts, skills=skill_attempts),
                        packet=packet, planner=report, authorization=False,
                        scope="Metadata only; base, OCI image and predecessor are caller expectations. "
                              "No bytes, local seal, inventory, pair CI, backup or approval verified.")
        envelope["snapshot_sha256"] = hashlib.sha256(canonical(envelope)).hexdigest()
        return envelope
    except CollectionError as exc:
        # Only messages raised by this module are fixed and safe. A supplied
        # transport is trusted code; its arbitrary errors are not displayed by CLI.
        raise CollectionError(str(exc)) from None
    except (KeyError, TypeError, ValueError, AttributeError, OSError, OverflowError, RecursionError):
        raise CollectionError("malformed or unavailable metadata") from None


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("spec", help="Reviewed expected JSON; never discovered automatically")
    args = parser.parse_args(argv)
    try:
        spec = planner.load_packet(args.spec)
        result = collect(spec, read=GithubGet(os.environ.get("GITHUB_TOKEN")),
                         now=datetime.now(timezone.utc))
    except (CollectionError, OSError, ValueError, UnicodeError, RecursionError):
        result = dict(state="COLLECTION_BLOCKED", authorization=False,
                      reason="Metadata unavailable, incomplete, changed or inconsistent; review inputs and canonical evidence.")
        print(json.dumps(result, sort_keys=True, indent=2))
        return 2
    print(json.dumps(result, sort_keys=True, indent=2))
    return 0  # Successful collection only, NEVER deployment authorization.


if __name__ == "__main__":
    raise SystemExit(main())
