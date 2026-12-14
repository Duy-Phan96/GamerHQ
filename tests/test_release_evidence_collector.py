"""Offline collector tests: synthetic GitHub responses, no network or credentials."""
import base64
import copy
import hashlib
from datetime import datetime, timezone

import pytest

from tools import release_evidence_collector as collector
from tools import release_evidence_planner as planner

NOW = datetime(2030, 1, 1, tzinfo=timezone.utc)
HOST, SKILL = planner.HOST, "Duy-Phan96/gamerhq-skill-example"
SHA, PREV, SSHA = "a" * 40, "b" * 40, "c" * 40
REF = "release/qualification-example"
TAG = "v0.1.10"
WHEEL = "gamerhq_skill_example-0.1.10-py3-none-any.whl"


def d(ch):
    return "sha256:" + ch * 64


def fixture():
    spec = dict(candidate=dict(repo=HOST, sha=SHA, ref=REF, version="1.0.0-beta.2-rc28",
                               base="docker.io/library/python@" + d("1")),
                predecessor=dict(sha=PREV, version="1.0.0-beta.2-rc27", image=d("2")),
                host_repo_id=10, run_ids=dict(full=11, shallow=12, export=13),
                export=dict(image=d("3"), artifacts={
                    name: dict(id=i, digest=d(str(i)), size=100)
                    for i, name in enumerate(planner.ARTIFACTS, 4)}),
                skills=[dict(repo=SKILL, repo_id=20, version="0.1.10", sha=SSHA,
                             wheel_digest=d("6"), workflow=".github/workflows/ci.yml",
                             jobs=["release"], run_id=21, asset_id=22,
                             wheel_name=WHEEL, prerelease=True)])
    db = {}

    def add_repo(repo, id_, kind, ref, sha):
        root = "/repos/" + repo
        db[root] = dict(full_name=repo, id=id_)
        db[root + "/git/ref/" + kind + "/" + ref] = dict(
            ref="refs/" + kind + "/" + ref, object=dict(type="commit", sha=sha))

    def add_run(repo, id_, sha, ref, workflow, event, jobs, run_id):
        root = "/repos/" + repo + "/actions/runs/" + str(run_id)
        identity = dict(full_name=repo, id=id_)
        db[root] = dict(id=run_id, repository=identity, head_repository=identity.copy(),
                        head_sha=sha, head_branch=ref, path=workflow, event=event,
                        run_attempt=1, status="completed", conclusion="success")
        db[root + "/attempts/1/jobs?per_page=100&page=1"] = dict(
            total_count=len(jobs), jobs=[dict(id=run_id * 100 + i, name=name,
                run_id=run_id, run_attempt=1, head_sha=sha, status="completed",
                conclusion="success") for i, name in enumerate(sorted(jobs), 1)])

    add_repo(HOST, 10, "heads", REF, SHA)
    add_repo(SKILL, 20, "tags", TAG, SSHA)
    db["/repos/" + HOST + "/contents/VERSION?ref=" + SHA] = dict(
        type="file", path="VERSION", encoding="base64",
        content=base64.b64encode(b"1.0.0-beta.2-rc28\n").decode())
    for role, (workflow, event, jobs) in planner.HOST_RUNS.items():
        add_run(HOST, 10, SHA, REF, workflow, event, jobs, spec["run_ids"][role])
    add_run(SKILL, 20, SSHA, TAG, ".github/workflows/ci.yml", "push", ["release"], 21)
    db["/repos/" + HOST + "/actions/runs/13/artifacts?per_page=100&page=1"] = dict(
        total_count=2, artifacts=[dict(name=name, id=a["id"], digest=a["digest"],
            size_in_bytes=a["size"], expired=False, expires_at="2030-01-02T00:00:00Z",
            workflow_run=dict(id=13, repository_id=10, head_repository_id=10,
                              head_sha=SHA, head_branch=REF))
            for name, a in spec["export"]["artifacts"].items()])
    db["/repos/" + SKILL + "/releases/tags/" + TAG] = dict(
        id=23, tag_name=TAG, draft=False, prerelease=True,
        assets=[dict(id=22, name=WHEEL, digest=d("6"), state="uploaded", size=100,
                     browser_download_url="https://github.com/" + SKILL + "/releases/download/" + TAG + "/" + WHEEL)])
    return spec, db


def read_from(db):
    def read(path):
        assert collector.re.fullmatch(collector.PATH_PATTERN, path)
        return copy.deepcopy(db[path])
    return read


def test_collect_and_planner_integration():
    spec, db = fixture()
    before = copy.deepcopy((spec, db))
    result = collector.collect(spec, read=read_from(db), now=NOW)
    assert (spec, db) == before
    assert result["authorization"] is False
    assert result["state"] == "METADATA_COLLECTED / NOT AUTHORIZATION"
    assert result["attempts"]["host"] == dict(full=1, shallow=1, export=1)
    assert result["packet"]["seal"] is None
    assert result["planner"]["missing"] == ["local seal receipt not supplied"]
    assert result["planner"] == planner.review(result["packet"], now=NOW)
    assert result["expected_sha256"] == hashlib.sha256(collector.canonical(spec)).hexdigest()
    snapshot = result.pop("snapshot_sha256")
    assert snapshot == hashlib.sha256(collector.canonical(result)).hexdigest()
    assert snapshot == collector.collect(spec, read=read_from(db), now=NOW)["snapshot_sha256"]


RUN = "/repos/" + HOST + "/actions/runs/11"
JOBS = RUN + "/attempts/1/jobs?per_page=100&page=1"
ARTS = "/repos/" + HOST + "/actions/runs/13/artifacts?per_page=100&page=1"
REL = "/repos/" + SKILL + "/releases/tags/" + TAG
SKILL_REF = "/repos/" + SKILL + "/git/ref/tags/" + TAG


@pytest.mark.parametrize("path,key,value", [
    (RUN, "head_sha", PREV), (RUN, "head_branch", "release/other"),
    (RUN, "event", "push"), (RUN, "path", ".github/workflows/other.yml"),
    (RUN, "conclusion", "failure"), (RUN, "status", "in_progress"),
    (RUN, "id", True), (RUN, "head_repository", dict(id=99, full_name=HOST)),
    (JOBS, "total_count", 6), (JOBS, "jobs", []),
    (ARTS, "total_count", 3), (ARTS, "artifacts", []),
    (REL, "draft", True), (REL, "prerelease", False), (REL, "tag_name", "v0.1.9"),
    (SKILL_REF, "object", dict(type="tag", sha=SSHA)),
])
def test_bad_response(path, key, value):
    spec, db = fixture()
    db[path][key] = value
    with pytest.raises(collector.CollectionError):
        collector.collect(spec, read=read_from(db), now=NOW)


@pytest.mark.parametrize("key,value", [
    ("name", "unexpected"), ("run_id", 99), ("run_attempt", 2),
    ("head_sha", PREV), ("conclusion", "failure"), ("status", "queued"),
])
def test_bad_job(key, value):
    spec, db = fixture()
    db[JOBS]["jobs"][0][key] = value
    with pytest.raises(collector.CollectionError):
        collector.collect(spec, read=read_from(db), now=NOW)


@pytest.mark.parametrize("key,value", [
    ("id", 100), ("digest", d("9")), ("size_in_bytes", 101), ("expired", True),
    ("expires_at", "2029-12-31T23:59:59Z"), ("workflow_run", dict(id=13)),
])
def test_bad_artifact(key, value):
    spec, db = fixture()
    db[ARTS]["artifacts"][0][key] = value
    with pytest.raises(collector.CollectionError):
        collector.collect(spec, read=read_from(db), now=NOW)


@pytest.mark.parametrize("key,value", [
    ("id", 99), ("digest", d("9")), ("state", "new"), ("size", 0),
    ("browser_download_url", "https://example.invalid/other"),
])
def test_bad_wheel(key, value):
    spec, db = fixture()
    db[REL]["assets"][0][key] = value
    with pytest.raises(collector.CollectionError):
        collector.collect(spec, read=read_from(db), now=NOW)


def test_duplicate_jobs_artifacts_and_wheels():
    for path, key in [(JOBS, "jobs"), (ARTS, "artifacts"), (REL, "assets")]:
        spec, db = fixture()
        rows = db[path][key]
        rows.append(copy.deepcopy(rows[0]))
        if "total_count" in db[path]:
            db[path]["total_count"] = len(rows)
        with pytest.raises(collector.CollectionError):
            collector.collect(spec, read=read_from(db), now=NOW)


def test_export_rerun_refused_even_when_successful():
    spec, db = fixture()
    path = "/repos/" + HOST + "/actions/runs/13"
    db[path]["run_attempt"] = 2
    jobs = db.pop(path + "/attempts/1/jobs?per_page=100&page=1")
    for j in jobs["jobs"]:
        j["run_attempt"] = 2
    db[path + "/attempts/2/jobs?per_page=100&page=1"] = jobs
    with pytest.raises(collector.CollectionError, match="manual artifact provenance"):
        collector.collect(spec, read=read_from(db), now=NOW)


def test_run_changes_after_collection():
    spec, db = fixture()
    seen = 0

    def read(path):
        nonlocal seen
        value = read_from(db)(path)
        if path == RUN:
            seen += 1
            if seen == 3:
                value["run_attempt"] = 2
        return value

    with pytest.raises(collector.CollectionError, match="final snapshot"):
        collector.collect(spec, read=read, now=NOW)


def test_ref_moves():
    spec, db = fixture()
    seen = 0

    def read(path):
        nonlocal seen
        value = read_from(db)(path)
        if path == "/repos/" + HOST + "/git/ref/heads/" + REF:
            seen += 1
            if seen == 2:
                value["object"]["sha"] = PREV
        return value

    with pytest.raises(collector.CollectionError, match="ref or tag changed"):
        collector.collect(spec, read=read, now=NOW)


def test_invalid_expectations_before_network():
    for mutate in [
        lambda s: s.update(extra="SECRET"),
        lambda s: s["candidate"].update(repo="other/repo"),
        lambda s: s["run_ids"].update(shallow=11),
        lambda s: s["skills"][0].update(prerelease=1),
        lambda s: s["skills"][0].update(wheel_name="../file"),
    ]:
        spec, _ = fixture()
        mutate(spec)
        with pytest.raises(collector.CollectionError) as error:
            collector.collect(spec, read=lambda _: pytest.fail("unexpected read"), now=NOW)
        assert "SECRET" not in str(error.value)


@pytest.mark.parametrize("path", [
    "https://example.invalid", "/repos/other/repo", "/repos/" + HOST + "/actions/workflows/x/dispatches",
    "/repos/" + HOST + "/actions/artifacts/123/zip", "/repos/" + HOST + "/releases/latest",
    "/repos/" + HOST + "/git/ref/heads/release/../other", "/repos/" + HOST + "/actions/runs/1?secret=x",
])
def test_transport_rejects_unapproved_paths(path):
    transport = collector.GithubGet("fake-token")
    with pytest.raises(collector.CollectionError, match="endpoint refused"):
        transport(path)
    assert transport.requests == 0


def test_transport_get_and_redirect_refusal(monkeypatch):
    transport = collector.GithubGet("fake-token")
    seen = []

    class Response:
        def __enter__(self):
            return self

        def __exit__(self, *args):
            pass

        def read(self, size):
            assert size == collector.MAX_RESPONSE + 1
            return b'{"ok":true}'

    def fake_open(req, timeout):
        seen.append((req.get_method(), req.full_url, timeout))
        assert req.get_header("Authorization") == "Bearer fake-token"
        return Response()

    monkeypatch.setattr(transport.opener, "open", fake_open)
    assert transport("/repos/" + HOST) == {"ok": True}
    assert seen == [("GET", "https://api.github.com/repos/" + HOST, 15)]
    with pytest.raises(collector.CollectionError, match="redirect refused"):
        collector.NoRedirect().redirect_request(None, None, 302, "", {}, "https://evil.invalid")


def test_transport_response_bound_and_redaction(monkeypatch):
    transport = collector.GithubGet("fake-token")

    class Response:
        def __enter__(self):
            return self

        def __exit__(self, *args):
            pass

        def read(self, size):
            return b"x" * size

    monkeypatch.setattr(transport.opener, "open", lambda *a, **k: Response())
    with pytest.raises(collector.CollectionError, match="response too large"):
        transport("/repos/" + HOST)

    def fail(*a, **k):
        raise OSError("SECRET")

    monkeypatch.setattr(transport.opener, "open", fail)
    with pytest.raises(collector.CollectionError) as error:
        transport("/repos/" + HOST)
    assert "SECRET" not in str(error.value)


def test_cli_fail_closed_and_redacted(tmp_path, capsys):
    path = tmp_path / "input.json"
    path.write_text('{"unknown":"SECRET"}')
    assert collector.main([str(path)]) == 2
    output = capsys.readouterr().out
    assert "COLLECTION_BLOCKED" in output and '"authorization": false' in output
    assert "SECRET" not in output
