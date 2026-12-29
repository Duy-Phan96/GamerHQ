"""Fresh public Host image qualification (issue #395).

No live deployment, private wheels, tenant DBs, or Gateway. The result is a
public Host base, not an activation receipt. A protected caller must separately
pin and verify the private SDK/Skill overlay and dual-tenant restore proofs.
"""
import argparse
import hashlib
import json
from pathlib import Path
import re
import subprocess
import tarfile
import tempfile

IMAGE = re.compile(r"sha256:[0-9a-f]{64}")
COMMIT = re.compile(r"[0-9a-f]{40}")
BASE = re.compile(r"docker\.io/library/python@sha256:[0-9a-f]{64}")
MAX_LAYERS = 32
# Reserve room for the reviewed SDK/Skill overlay.
MAX_PUBLIC_LAYERS = MAX_LAYERS - 4
ROOT = Path(__file__).resolve().parents[1]
SKILLS = {
    "gamerhq-skill-recurring-posts": "1.2.3",
    "gamerhq-skill-xp-progression": "0.8.0",
    "gamerhq-skill-awin-affiliate": "0.9.3",
    "gamerhq-skill-translator": "0.1.0",
}
# Only these reviewed release wheels are admitted by the public image gate: URL and SHA-256.
WHEELS = {
    "gamerhq-skill-xp-progression": (
        "https://github.com/Duy-Phan96/gamerhq-skill-xp-progression/releases/download/v0.8.0/gamerhq_skill_xp_progression-0.8.0-py3-none-any.whl",
        "8b09dad3b0f40a087cc81f54820ca450f10f6d78758d993bd2482bfebcf9a448"),
    "gamerhq-skill-translator": (
        "https://github.com/Duy-Phan96/gamerhq-skill-translator/releases/download/v0.1.0/gamerhq_skill_translator-0.1.0-py3-none-any.whl",
        "6950bbe30f6afbb3aec4bceea096cc10390bb68bd719239740d4086926677c35"),
}
WHEEL_PINS = {f"{name} @ {url}#sha256={digest}": name for name, (url, digest) in WHEELS.items()}
PROBE = """
from importlib.metadata import distribution
from pathlib import Path
import hashlib, json, os, sys
assert sys.version_info[:2] == (3, 12) and os.getuid() == os.getgid() == 10001
expected = json.loads(sys.argv[1])
assert Path('/app/BUILD_COMMIT').read_text().strip() == expected['commit']
for filename, digest in expected['locks'].items():
    assert hashlib.sha256(Path('/app', filename).read_bytes()).hexdigest() == digest
inventory = {}
for name, version in expected['versions'].items():
    installed = distribution(name)
    assert installed.version == version, name
    row = {'version': installed.version}
    if name in expected['urls']:
        provenance = json.loads(installed.read_text('direct_url.json'))
        assert provenance['url'] == expected['urls'][name], name
        digest = provenance['archive_info']['hashes']['sha256']
        assert len(digest) == 64 and all(c in '0123456789abcdef' for c in digest)
        if name in expected['wheelHashes']:
            assert digest == expected['wheelHashes'][name], name
        row['sourceSha256'] = digest
    inventory[name] = row
print(json.dumps(inventory, sort_keys=True))
"""


def run(args, *, timeout=60, cwd=ROOT):
    return subprocess.check_output(args, cwd=cwd, text=True, timeout=timeout).strip()


def sha(path):
    digest = hashlib.sha256()
    with Path(path).open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def locked_packages(source):
    versions, urls = {}, {}
    for line in (source / "requirements.lock").read_text().splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        if line == 'audioop-lts==0.2.2; python_version >= "3.13"':
            continue  # This image is explicitly Python 3.12.
        match = re.fullmatch(r"([A-Za-z0-9_.-]+)==([A-Za-z0-9_.+-]+)", line)
        if not match or match[1] in versions:
            raise ValueError("Unsupported or duplicate requirement lock entry.")
        versions[match[1]] = match[2]
    for line in (source / "requirements-skills.lock").read_text().splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        if line in WHEEL_PINS:
            name = WHEEL_PINS[line]
            if name in urls:
                raise ValueError("Unexpected external Skill lock entry.")
            urls[name] = WHEELS[name][0]
            continue
        match = re.fullmatch(r"([a-z0-9-]+) @ (https://github\.com/Duy-Phan96/([a-z0-9-]+)/archive/[0-9a-f]{40}\.zip)", line)
        if (not match or match[1] != match[3] or match[1] not in SKILLS or match[1] in urls
                or match[1] in WHEELS):
            raise ValueError("Unexpected external Skill lock entry.")
        urls[match[1]] = match[2]
    if set(urls) != set(SKILLS):
        raise ValueError("External Skill inventory changed; review qualification.")
    return {**versions, **SKILLS}, urls


def reviewed_dockerfile(source, base):
    if not BASE.fullmatch(base):
        raise ValueError("An exact official Python base digest is required.")
    original = (source / "Dockerfile").read_text()
    if not original.startswith("FROM python:3.12-slim\n") or len(re.findall(r"(?im)^FROM\s", original)) != 1:
        raise ValueError("Host Dockerfile changed; review the fresh build.")
    return original.replace("FROM python:3.12-slim\n", f"FROM {base}\n", 1)


def verify_image(row, commit, *, limit=MAX_PUBLIC_LAYERS):
    layers = row.get("RootFS", {}).get("Layers")
    cfg = row.get("Config", {})
    if (not IMAGE.fullmatch(row.get("Id", "")) or row.get("Os") != "linux" or row.get("Architecture") != "amd64"
            or not isinstance(layers, list) or not 1 <= len(layers) <= limit
            or not all(IMAGE.fullmatch(x) for x in layers)):
        raise ValueError("Image identity, platform or layer budget rejected.")
    if (cfg.get("User") != "gamerhq" or cfg.get("WorkingDir") != "/app"
            or cfg.get("Cmd") != ["python", "bot.py"] or cfg.get("Entrypoint")
            or cfg.get("Volumes") or cfg.get("ExposedPorts")
            or cfg.get("Labels", {}).get("org.opencontainers.image.revision") != commit
            or cfg.get("Healthcheck", {}).get("Test") != ["CMD", "python", "-m", "tools.container_health"]):
        raise ValueError("Image runtime configuration rejected.")
    return len(layers)


def verify_base_prefix(base_row, image_row):
    layers = base_row.get("RootFS", {}).get("Layers")
    actual = image_row["RootFS"]["Layers"]
    if (base_row.get("Os") != "linux" or base_row.get("Architecture") != "amd64"
            or not IMAGE.fullmatch(base_row.get("Id", "")) or not isinstance(layers, list)
            or not layers or not all(IMAGE.fullmatch(x) for x in layers)
            or len(actual) <= len(layers) or actual[:len(layers)] != layers):
        raise ValueError("Image does not descend from the pinned Python base.")
    return len(layers)


def qualify(commit, base, *, output, image_archive=None):
    if not COMMIT.fullmatch(commit) or not BASE.fullmatch(base):
        raise ValueError("Immutable source and official base digest required.")
    if run(["git", "rev-parse", commit]) != commit:
        raise ValueError("Source commit mismatch.")
    with tempfile.TemporaryDirectory(prefix="shallow-host-") as work:
        root = Path(work)
        archive = root / "source.tar"
        run(["git", "archive", "--format=tar", "--output=" + str(archive), commit])
        context = root / "context"
        context.mkdir()
        with tarfile.open(archive) as source:
            if any(not (entry.isfile() or entry.isdir()) for entry in source.getmembers()):
                raise ValueError("Unexpected link or special file in source archive.")
            source.extractall(context, filter="data")
        dockerfile = reviewed_dockerfile(context, base)
        (context / "Dockerfile").write_text(dockerfile)
        versions, urls = locked_packages(context)
        locks = {name: sha(context / name) for name in ("requirements.lock", "requirements-skills.lock")}
        run(["docker", "pull", "--platform", "linux/amd64", base], timeout=300)
        base_row, = json.loads(run(["docker", "image", "inspect", base]))
        iid = root / "image-id"
        # Public dependencies only; Dockerfile and .dockerignore come from the
        # exact git archive, not local working files or private release inputs.
        run(["docker", "build", "--platform", "linux/amd64", "--no-cache",
             "--iidfile", str(iid), "--build-arg", "VCS_REF=" + commit,
             "--label", "org.opencontainers.image.revision=" + commit, str(context)], timeout=900)
        image = iid.read_text().strip()
        if not IMAGE.fullmatch(image):
            raise ValueError("Build did not return an immutable image ID.")
        row, = json.loads(run(["docker", "image", "inspect", image]))
        count = verify_image(row, commit)
        base_count = verify_base_prefix(base_row, row)
        if row["Id"] != image:
            raise ValueError("Image ID changed.")
        probe = ["docker", "run", "--rm", "--network", "none", "--read-only",
                 "--cap-drop", "ALL", "--security-opt", "no-new-privileges:true",
                 "--user", "10001:10001", "--memory", "128m", "--pids-limit", "32",
                 "--entrypoint", "python", image]
        run(probe + ["-I", "-B", "-m", "pip", "check"])
        inventory = json.loads(run(probe + ["-I", "-B", "-c", PROBE,
            json.dumps({"commit": commit, "versions": versions, "urls": urls, "locks": locks,
                        "wheelHashes": {name: digest for name, (_, digest) in WHEELS.items()}})]))
        if set(inventory) != set(versions):
            raise ValueError("Package inventory incomplete.")
        proof = {"state": "PUBLIC_HOST_BASE_QUALIFIED", "commit": commit, "base": base,
                 "sourceArchiveSha256": sha(archive), "image": image, "layerCount": count,
                 "baseImage": base_row["Id"], "baseLayerCount": base_count,
                 "maxFinalLayers": MAX_LAYERS, "lockSha256": locks, "packages": inventory,
                 "gatewayStarted": False, "privatePackagesQualified": False,
                 "activationAuthorized": False}
        if image_archive is not None:
            archive_path = Path(image_archive).absolute()
            if archive_path.exists() or archive_path.is_symlink():
                raise ValueError("Image archive destination already exists.")
            run(["docker", "image", "save", "--output", str(archive_path), image], timeout=300)
            proof["imageArchiveSha256"] = sha(archive_path)
            proof["imageArchiveBytes"] = archive_path.stat().st_size
        Path(output).write_text(json.dumps(proof, indent=2, sort_keys=True) + "\n")
        return proof


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--commit", required=True)
    parser.add_argument("--base", required=True)
    parser.add_argument("--output", required=True)
    parser.add_argument("--image-archive", help="Export exact public image; protected intake is separate.")
    args = parser.parse_args()
    print(json.dumps(qualify(args.commit, args.base, output=args.output, image_archive=args.image_archive), sort_keys=True))


if __name__ == "__main__":
    main()
