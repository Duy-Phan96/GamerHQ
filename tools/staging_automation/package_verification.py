"""Read-only image evidence; no release, permission or recovery authority.

The probe is supplied by the reviewing worker, not loaded from the image.
All image execution is isolated; immutable source/image references remain
the responsibility of the existing protected caller.
"""
from dataclasses import asdict
import hashlib
from importlib import metadata
import json
import os
import shutil
import tempfile
from pathlib import Path, PurePosixPath
import re
import sys
import time
from zipfile import ZipFile


BUNDLED_ENTRIES = frozenset(("recurring-posts", "progression", "awin-affiliate"))
SDK = "gamerhq-skill-sdk"


def digest(path):
    if path.is_symlink() or not path.is_file():
        raise ValueError("Invalid evidence file.")
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def file_tree(root):
    """Fingerprint the entire effective application tree, including directories."""
    root = Path(root)
    if root.is_symlink() or not root.is_dir():
        raise ValueError("Invalid application root.")
    result = {}
    total = 0
    pending = [root]
    while pending:
        for path in sorted(pending.pop().iterdir()):
            name = path.relative_to(root).as_posix()
            if path.is_symlink():
                raise ValueError("Application link is not reviewed.")
            if path.is_dir():
                result[name + "/"] = "directory"
                pending.append(path)
            else:
                if not path.is_file():
                    raise ValueError("Application special file is not reviewed.")
                total += path.stat().st_size
                result[name] = digest(path)
            if len(result) > 4096 or total > 64 * 1024 * 1024:
                raise ValueError("Application evidence exceeds its bound.")
    return result


def require_copy_compatible(before, after):
    """COPY is not a deletion or rename mechanism."""
    from tools.staging_automation.policy import Denied
    if not set(before) <= set(after):
        raise Denied("MIGRATION_REQUIRES_OWNER")


def require_tree(expected, observed):
    from tools.staging_automation.policy import Denied
    if not isinstance(observed, dict) or observed != expected:
        raise Denied("IMMUTABLE_RELEASE_CHANGED")


def normalized(name):
    if not isinstance(name, str) or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]*", name):
        raise ValueError("Invalid distribution identity.")
    return re.sub(r"[-_.]+", "-", name).lower()


def locked_sources(text):
    """Read immutable bundled source pins from the independently pinned Git tree."""
    result = {}
    for line in text.splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        match = re.fullmatch(
            r"(gamerhq-skill-[a-z0-9-]+) @ (https://github\.com/[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+/archive/[0-9a-f]{40}\.zip)", line)
        if not match or match[1] in result:
            raise ValueError("Unreviewed bundled package source.")
        result[match[1]] = match[2]
    if not result:
        raise ValueError("Missing bundled package sources.")
    return result


def installed_inventory(source_pins, *, distributions=None, entry_points=None, prefix=None):
    """Hash actual installed files, not self-reported version or RECORD alone."""
    prefix = Path(prefix or sys.prefix).resolve()
    packages = {}
    selected = {}
    total = 0
    for dist in metadata.distributions() if distributions is None else distributions:
        name = normalized(dist.metadata["Name"])
        if not name.startswith("gamerhq-skill-"):
            continue
        if name in packages or not dist.files or not isinstance(dist.version, str) or not dist.version:
            raise ValueError("Missing or duplicate Skill distribution.")
        files = {}
        for record in dist.files:
            path = Path(dist.locate_file(record))
            actual = path.resolve(strict=True)
            if path.is_symlink() or not actual.is_relative_to(prefix):
                raise ValueError("Installed package file escapes its prefix.")
            relative = actual.relative_to(prefix).as_posix()
            if relative in files:
                raise ValueError("Duplicate installed package file.")
            size = actual.stat().st_size
            total += size
            if total > 128 * 1024 * 1024 or len(files) >= 4096:
                raise ValueError("Package evidence exceeds its bound.")
            files[relative] = digest(actual)
        if name in source_pins:
            source = json.loads(dist.read_text("direct_url.json") or "null")
            if not isinstance(source, dict) or source.get("url") != source_pins[name]:
                raise ValueError("Installed package source differs from the reviewed pin.")
        packages[name] = {"version": dist.version, "filesSha256": hashlib.sha256(
            json.dumps(files, sort_keys=True, separators=(",", ":")).encode()).hexdigest()}
        selected[name] = dist
    if not set(source_pins) <= set(packages):
        raise ValueError("A reviewed distribution is missing.")
    entries = {}
    for entry in metadata.entry_points(group="gamerhq.skills") if entry_points is None else entry_points:
        if entry.name in entries or entry.dist is None:
            raise ValueError("Ambiguous Skill entry point.")
        name = normalized(entry.dist.name)
        if name not in packages or name == SDK or not isinstance(entry.value, str) or not entry.value:
            raise ValueError("Unreviewed Skill entry point.")
        entries[entry.name] = [name, packages[name]["version"], entry.value]
    if not BUNDLED_ENTRIES <= set(entries) or {value[0] for value in entries.values()} != set(packages) - {SDK}:
        raise ValueError("Incomplete Skill entry point inventory.")
    return {"packages": packages, "entries": entries}, selected


def installed_wheel(dist, path, expected):
    """Bind the retained wheel's exact bytes to the actual installed payload.

    Wheel RECORD is rewritten by pip. All other archive file members must
    match installed bytes. Unsupported relocation layouts fail closed.
    """
    if dist.version != expected["version"] or normalized(dist.name) != expected["distribution"]:
        raise ValueError("Installed wheel identity changed.")
    path = Path(path)
    if path.stat().st_size > 20 * 1024 * 1024 or digest(path) != expected["sha256"]:
        raise ValueError("Retained wheel bytes changed.")
    with ZipFile(path) as wheel:
        members = wheel.infolist()
        names = [item.filename for item in members]
        if (len(names) != len(set(names)) or len(names) > 2000
                or sum(item.file_size for item in members) > 50 * 1024 * 1024):
            raise ValueError("Invalid retained wheel inventory.")
        installed = {str(record) for record in dist.files}
        for item in members:
            name = item.filename
            parts = PurePosixPath(name).parts
            if (not parts or name.startswith("/") or "\\" in name or ":" in name or ".." in parts
                    or any(part.endswith(".data") for part in parts)):
                raise ValueError("Unsupported wheel layout.")
            if item.is_dir() or name.endswith(".dist-info/RECORD"):
                continue
            if name not in installed:
                raise ValueError("Reviewed wheel payload is missing.")
            actual = Path(dist.locate_file(name))
            if digest(actual) != hashlib.sha256(wheel.read(item)).hexdigest():
                raise ValueError("Installed wheel payload differs from reviewed bytes.")


def runtime_contracts(entries):
    """Use the existing Runtime discovery and public conformance validator."""
    sys.path.insert(0, "/app")
    from skill_runtime.runtime.packages import discover_installed_skills
    from skill_runtime.devtools import validate_skill_implementation
    result = {}
    for package in discover_installed_skills(tuple(sorted(entries))):
        report = validate_skill_implementation(package.skill)
        entry = entries[package.entry_point]
        if (report.skill_id != package.entry_point or report.version != entry[1]
                or normalized(package.distribution) != entry[0] or report.runtime_api_version != "1"):
            raise ValueError("Skill Runtime contract differs from installed inventory.")
        result[package.entry_point] = asdict(package.skill.manifest)
    if set(result) != set(entries):
        raise ValueError("Incomplete Runtime contract inventory.")
    return result


def probe(spec):
    application = file_tree(Path("/app"))
    inventory, selected = installed_inventory(spec["sources"])
    for expected in spec["wheels"]:
        name = expected["distribution"]
        if name not in selected:
            raise ValueError("Reviewed wheel distribution is absent.")
        filename = name.replace("-", "_") + "-" + expected["version"] + "-py3-none-any.whl"
        installed_wheel(selected[name], Path("/opt/skill-release") / filename, expected)
    contracts = runtime_contracts(inventory["entries"])
    result = {"application": application, **inventory, "contracts": contracts}
    if spec["permissions"]:
        from services.discord_permissions import CORE_FEATURE_PERMISSIONS
        result["core"] = {name: list(dict.fromkeys(flags)) for name, flags in CORE_FEATURE_PERMISSIONS.items()}
    return result


def image_evidence(backend, image, sources, *, wheels=(), permissions=False):
    from hosts.gamerhq.skill_deployment_docker import IMAGE
    from tools.staging_automation.policy import Denied
    if not isinstance(image, str) or not IMAGE.fullmatch(image):
        raise Denied("IMMUTABLE_RELEASE_CHANGED")
    script = Path(__file__).read_text(encoding="utf-8")
    spec = json.dumps({"sources": sources, "wheels": list(wheels), "permissions": permissions}, sort_keys=True)
    try:
        output = backend.run(["docker", "run", "--rm", "--pull", "never", "--network", "none",
            "--read-only", "--cap-drop", "ALL", "--security-opt", "no-new-privileges:true",
            "--user", "10001:10001", "--memory", "256m", "--cpus", "0.5", "--pids-limit", "32",
            "--entrypoint", "python", image, "-I", "-B", "-c", script, spec], timeout=120)
        result = json.loads(output)
        fields = {"application", "packages", "entries", "contracts"} | ({"core"} if permissions else set())
        if not isinstance(result, dict) or set(result) != fields or any(not isinstance(result[key], dict) for key in fields):
            raise ValueError("Invalid image evidence.")
        entries, packages = result["entries"], result["packages"]
        if (not BUNDLED_ENTRIES <= set(entries) or set(entries) != set(result["contracts"])
                or not set(sources) <= set(packages)
                or any(not isinstance(row, list) or len(row) != 3 or row[0] not in packages
                       or not isinstance(packages[row[0]], dict)
                       or packages[row[0]].get("version") != row[1] for row in entries.values())
                or {row[0] for row in entries.values()} != set(packages) - {SDK}
                or any(not isinstance(row, dict) or not isinstance(row.get("filesSha256"), str)
                       or not re.fullmatch(r"[0-9a-f]{64}", row["filesSha256"]) for row in packages.values())
                or any(pin["distribution"] not in packages
                       or packages[pin["distribution"]].get("version") != pin["version"] for pin in wheels)):
            raise ValueError("Incomplete image package evidence.")
        return result
    except (OSError, ValueError, TypeError):
        raise Denied("OFFLINE_PROBE_FAILED") from None


def require_package_preservation(before, after):
    from tools.staging_automation.policy import Denied
    if any(not isinstance(before.get(field), dict) or before[field] != after.get(field)
           for field in ("packages", "entries", "contracts")):
        raise Denied("IMMUTABLE_RELEASE_CHANGED")


def require_single_layer(backend, baseline, candidate):
    from hosts.gamerhq.skill_deployment_docker import IMAGE
    from tools.staging_automation.policy import Denied
    try:
        def layers(image):
            if (not isinstance(image, str) or not IMAGE.fullmatch(image)
                    or backend.run(["docker", "image", "inspect", "--format", "{{.Id}}", image]) != image):
                raise ValueError
            result = json.loads(backend.run(["docker", "image", "inspect", "--format", "{{json .RootFS.Layers}}", image]))
            if not isinstance(result, list) or not result or any(not isinstance(x, str) or not IMAGE.fullmatch(x) for x in result):
                raise ValueError
            return result
        old, new = layers(baseline), layers(candidate)
        if len(new) != len(old) + 1 or new[:-1] != old or baseline == candidate:
            raise ValueError
    except (ValueError, TypeError):
        raise Denied("IMMUTABLE_RELEASE_CHANGED") from None


def protected_wheels(profile):
    """Reuse the protected publisher/immutable-tag/checksum verifier.

    Only disposable copies of previously verified artifacts are supplied to
    fetch_release; no artifact-cache mutation or new publisher trust.
    """
    from hosts.gamerhq.skill_staging import verify_local_artifacts
    from hosts.gamerhq.skill_release_artifacts import fetch_release
    verify_local_artifacts(profile)
    result = []
    with tempfile.TemporaryDirectory(prefix="package-evidence-", dir=profile["workRoot"]) as scratch:
        for key in ("releaseFile", "sdkReleaseFile"):
            descriptor = json.loads(Path(profile[key]).read_text(encoding="utf-8"))
            filename = descriptor["distribution"].replace("-", "_") + "-" + descriptor["version"] + "-py3-none-any.whl"
            source = Path(profile["artifactRoot"]) / filename
            if source.is_symlink() or not source.is_file():
                raise ValueError("Missing protected wheel.")
            target = Path(scratch) / filename
            with source.open("rb") as incoming, target.open("xb") as output:
                shutil.copyfileobj(incoming, output)
            # A pre-existing temporary target makes the existing verifier
            # validate publication, tag, checksums and bytes without a download.
            if fetch_release(descriptor, artifact_root=scratch,
                    trusted_repositories=profile["trustedRepositories"],
                    token=os.environ.get(profile["releaseTokenEnv"])) != target:
                raise ValueError("Reviewed wheel path differs.")
            result.append({field: descriptor[field] for field in ("distribution", "version", "sha256")})
    return result


def candidate_requirements(evidence):
    """Never use a candidate report to widen the trusted Core contract."""
    from services.discord_permissions import CORE_FEATURE_PERMISSIONS, CORE_INSTALL
    from skill_runtime.contracts.capabilities import KNOWN_DISCORD_GUILD_PERMISSIONS
    from tools.staging_automation.policy import Denied
    core = evidence.get("core")
    if (not isinstance(core, dict) or set(core) != set(CORE_FEATURE_PERMISSIONS)
            or any(not isinstance(flags, list) or not flags
                   or any(not isinstance(flag, str) for flag in flags)
                   or len(set(flags)) != len(flags) or not set(flags) <= set(CORE_FEATURE_PERMISSIONS[name])
                   for name, flags in core.items())):
        raise Denied("PRIVILEGE_EXPANSION_REQUIRES_OWNER")
    required = set(CORE_INSTALL)
    contracts = evidence.get("contracts")
    if not isinstance(contracts, dict) or not BUNDLED_ENTRIES <= set(contracts):
        raise Denied("OFFLINE_PROBE_FAILED")
    for manifest in contracts.values():
        if not isinstance(manifest, dict):
            raise Denied("OFFLINE_PROBE_FAILED")
        flags = manifest.get("discord_guild_permissions")
        if (not isinstance(flags, list) or any(not isinstance(flag, str) for flag in flags)
                or len(set(flags)) != len(flags) or not set(flags) <= KNOWN_DISCORD_GUILD_PERMISSIONS):
            raise Denied("PRIVILEGE_EXPANSION_REQUIRES_OWNER")
        required.update(flags)
    return frozenset(required)


def require_guild_requirements(profile, cohort, observed, required):
    """Compose the existing authenticated identity/Core check with extra flags."""
    import discord
    from hosts.gamerhq.skill_staging import category_permissions
    from services.discord_permissions import missing
    from services.tenant_routing import verify_guild_permissions
    from tools.staging_automation.policy import Denied
    bot = profile["stagingBotId"]
    if len(cohort) != 2 or len(set(cohort)) != 2:
        raise Denied("OFFLINE_PROBE_FAILED")
    for guild in cohort:
        path = "/guilds/" + str(guild)
        try:
            info, member, roles = (observed[key] for key in (path, path + "/members/" + bot, path + "/roles"))
            verify_guild_permissions(guild, int(bot), info, member, roles)
            # No channel overrides here: these are additional guild-level
            # prerequisites. verify_remote retains its existing category gates.
            granted = discord.Permissions(category_permissions(guild, bot, member, roles, {}))
            if missing(granted, required):
                raise Denied("PRIVILEGE_EXPANSION_REQUIRES_OWNER")
        except (KeyError, TypeError, ValueError):
            raise Denied("OFFLINE_PROBE_FAILED") from None


def verify_candidate_permissions(profile, cohort, required, *, read=None):
    from hosts.gamerhq.skill_staging import discord_read, fingerprint, verify_remote
    from tools.staging_automation.policy import Denied
    read = read or discord_read
    observed = {}
    bot = profile["stagingBotId"]
    paths = {path for guild in cohort for path in (
        "/guilds/" + str(guild), "/guilds/" + str(guild) + "/members/" + bot,
        "/guilds/" + str(guild) + "/roles")}
    def collect(path, token):
        result = read(path, token)
        if path in paths:
            if path in observed:
                raise ValueError("Duplicate identity evidence.")
            observed[path] = result
        return result
    proof = verify_remote(profile, read=collect, approved_pilot=cohort, read_only_artifacts=True, probe_storage=False)
    stamp = proof.get("verifiedAt")
    if (set(observed) != paths or proof.get("schemaVersion") != 1 or proof.get("kind") != "live"
            or proof.get("verified") is not True or proof.get("gatewayStarted") is not False
            or proof.get("fingerprint") != fingerprint(profile) or type(stamp) is not int
            or not 0 <= time.time() - stamp <= 3600):
        raise Denied("OFFLINE_PROBE_FAILED")
    require_guild_requirements(profile, cohort, observed, required)


if __name__ == "__main__":
    try:
        print(json.dumps(probe(json.loads(sys.argv[1])), sort_keys=True, separators=(",", ":")))
    except Exception:
        # Never emit package tracebacks, environment or private paths.
        print("IMAGE_EVIDENCE_REJECTED", file=sys.stderr)
        raise SystemExit(1) from None
