#!/usr/bin/env bash
set -euo pipefail
umask 077
[[ "$EUID" == 0 ]] || { echo 'ROOT_REQUIRED' >&2; exit 1; }
account=gamerhq-staging-bridge
uid=$(id -u "$account")
home=/var/lib/gamerhq-staging-bridge
socket="/run/user/$uid/docker.sock"
[[ -S "$socket" ]]
runuser -u "$account" -- mkdir -p "$home/rc18-buildx"
sdocker() {
  runuser -u "$account" -- env -i PATH=/usr/bin:/bin HOME="$home" DOCKER_HOST="unix://$socket" DOCKER_CONFIG=/etc/gamerhq-staging/docker-client BUILDX_CONFIG="$home/rc18-buildx" /usr/bin/docker "$@"
}
offline() {
  sdocker run --rm --pull never --network none --read-only --log-driver none --cap-drop ALL --security-opt no-new-privileges:true --user 10001:10001 --memory 128m --pids-limit 32 --tmpfs /tmp:rw,noexec,nosuid,size=32m --entrypoint python "$@"
}
commit=1528c31c8d16e85d43cf85c7bfe454f657e2eea4
public=sha256:87a4c5db36a20e22e22e737d8b63faf43fdff88e8664b419e5f344f1a47a6379
baseline=sha256:a22f28b09be0f33ec04fdc4ed1a4e58e2692986ed32d2b516650abb0bf44c1e2
container=gamerhq-staging-bot
sdk=gamerhq_skill_sdk-0.3.2-py3-none-any.whl
event=gamerhq_skill_event_manager-0.1.5-py3-none-any.whl
sdk_sha=afd992d56d81eccea2db35ea2fd3e7650842e0c13ce1b3999b2e2e2f235f2f9f
event_sha=ae384e1acb648b70517fd9d4cb40c25067a84ad0a1856a2479f50cf89fe9ca49
snapshot() { sdocker inspect --format '{{.Id}} {{.Image}} {{.State.Running}} {{.State.StartedAt}}' "$container"; }
before=$(snapshot)
[[ $(sdocker inspect --format '{{.Image}}' "$container") == "$baseline" ]]
[[ $(sdocker inspect --format '{{.State.Running}}' "$container") == true ]]
[[ $(sdocker image inspect --format '{{.Id}}' "$public") == "$public" ]]
[[ $(sdocker image inspect --format '{{len .RootFS.Layers}}' "$public") == 18 ]]
work=$(mktemp -d /root/gamerhq-rc18-overlay.XXXXXXXX)
echo "Work directory: $work"
mkdir "$work/build"
for wheel in "$sdk" "$event"; do
  offline "$baseline" -B -c 'import sys; sys.stdout.buffer.write(open(sys.argv[1], "rb").read())' "/opt/skill-release/$wheel" > "$work/build/$wheel"
done
printf '%s  %s\n' "$sdk_sha" "$work/build/$sdk" "$event_sha" "$work/build/$event" | sha256sum -c -
echo RC18_RETAINED_WHEELS_PASS
suffix=${work##*.}
public_tag="gamerhq-rc18-public:$suffix"
sealed_tag="gamerhq-rc18-sealed:$suffix"
sdocker image tag "$public" "$public_tag"
cat > "$work/build/Dockerfile" <<EOF
FROM $public_tag
USER root
COPY --chown=0:10001 $sdk /opt/skill-release/$sdk
COPY --chown=0:10001 $event /opt/skill-release/$event
RUN chown 0:10001 /opt/skill-release /opt/skill-release/$sdk /opt/skill-release/$event && chmod 0750 /opt/skill-release && chmod 0440 /opt/skill-release/$sdk /opt/skill-release/$event && python -m pip install --no-index --no-deps --no-cache-dir --force-reinstall /opt/skill-release/$sdk /opt/skill-release/$event
USER 10001:10001
EOF
tar -C "$work/build" -cf - . | sdocker build --network none --pull=false --no-cache --tag "$sealed_tag" -
candidate=$(sdocker image inspect --format '{{.Id}}' "$sealed_tag")
[[ "$candidate" =~ ^sha256:[0-9a-f]{64}$ && "$candidate" != "$public" && "$candidate" != "$baseline" ]]
sdocker image inspect "$public" "$candidate" > "$work/images.json"
python3 -I - "$work/images.json" "$commit" "$public" "$candidate" <<'PY'
import json, sys
p, c = json.load(open(sys.argv[1]))
assert p['Id'] == sys.argv[3] and c['Id'] == sys.argv[4]
assert c['Os'] == 'linux' and c['Architecture'] == 'amd64'
base, layers = p['RootFS']['Layers'], c['RootFS']['Layers']
assert len(base) == 18 and len(layers) == 21 and layers[:18] == base
cfg = c['Config']
assert cfg['User'] == '10001:10001' and cfg['WorkingDir'] == '/app'
assert cfg['Cmd'] == ['python', 'bot.py']
assert not any(cfg.get(k) for k in ('Entrypoint', 'Volumes', 'ExposedPorts'))
assert cfg['Labels']['org.opencontainers.image.revision'] == sys.argv[2]
assert cfg['Healthcheck']['Test'] == ['CMD', 'python', '-m', 'tools.container_health']
print('RC18_IMAGE_METADATA_PASS')
PY
[[ $(offline "$candidate" -B -c 'from pathlib import Path; print(Path("/app/BUILD_COMMIT").read_text().strip())') == "$commit" ]]
[[ $(offline "$candidate" -B -c 'from pathlib import Path; print(Path("/app/VERSION").read_text().strip())') == 1.0.0-beta.2-rc18 ]]
# Inspect directory traversal and actual read access as the intended runtime UID.
offline "$candidate" -I -B -c '
import hashlib, os, stat, sys
from pathlib import Path
print("Runtime UID:GID = %d:%d" % (os.getuid(), os.getgid()), flush=True)
assert (os.getuid(), os.getgid()) == (10001, 10001)
for name in ("/opt", "/opt/skill-release", sys.argv[1], sys.argv[3]):
    p = Path(name)
    info = p.stat()
    print("%s mode=%04o uid=%d gid=%d" % (p, stat.S_IMODE(info.st_mode), info.st_uid, info.st_gid), flush=True)
for name, expected in ((sys.argv[1], sys.argv[2]), (sys.argv[3], sys.argv[4])):
    assert hashlib.sha256(Path(name).read_bytes()).hexdigest() == expected
print("RC18_RUNTIME_WHEEL_ACCESS_PASS")
' "/opt/skill-release/$sdk" "$sdk_sha" "/opt/skill-release/$event" "$event_sha"
offline "$candidate" -m pip --no-cache-dir check
offline "$candidate" -I -B -c '
from importlib.metadata import distribution
from pathlib import Path
from zipfile import ZipFile
from hashlib import sha256
import sys
wheel = Path(sys.argv[1])
dist = distribution("gamerhq-skill-sdk")
assert dist.version == "0.3.2"
assert sha256(wheel.read_bytes()).hexdigest() == sys.argv[2]
with ZipFile(wheel) as archive:
    for name in archive.namelist():
        if name.endswith("/") or name.endswith(".dist-info/RECORD"):
            continue
        path = dist.locate_file(name)
        assert path.is_file() and path.read_bytes() == archive.read(name)
print("RC18_SDK_INSTALLED_BYTES_PASS")
' "/opt/skill-release/$sdk" "$sdk_sha"
offline "$candidate" -m tools.skill_image_probe --skill-id event-manager --distribution gamerhq-skill-event-manager --version 0.1.5 --sha256 "$event_sha" --wheel "/opt/skill-release/$event" > "$work/event-probe.json"
offline "$baseline" -m tools.production_reviewed_update inventory > "$work/baseline-inventory.json"
offline "$candidate" -m tools.production_reviewed_update inventory > "$work/candidate-inventory.json"
python3 -I - "$work" "$event_sha" <<'PY'
import json, sys
from pathlib import Path
root = Path(sys.argv[1])
r = json.loads((root / 'event-probe.json').read_text())
assert r['healthy'] is True and r['gatewayStarted'] is False
assert r['artifactSha256'] == sys.argv[2] and r['runtimeApi'] == '1'
assert set(r['capabilities']) == {'storage.skill', 'storage.atomic', 'scheduler.jobs', 'discord.resources.manage'}
print('RC18_EVENT_MANAGER_PASS')
entries = {
    'awin-affiliate': ['gamerhq-skill-awin-affiliate', '0.9.3', 'gamerhq_skill_awin_affiliate:create_skill'],
    'event-manager': ['gamerhq-skill-event-manager', '0.1.5', 'gamerhq_skill_event_manager:create_skill'],
    'progression': ['gamerhq-skill-xp-progression', '0.2.0', 'gamerhq_skill_xp_progression:create_skill'],
    'recurring-posts': ['gamerhq-skill-recurring-posts', '1.2.3', 'gamerhq_skill_recurring_posts:create_skill'],
}
packages = {v[0]: v[1] for v in entries.values()}
packages['gamerhq-skill-sdk'] = '0.3.2'
expected = {'entries': entries, 'packages': packages}
assert json.loads((root / 'baseline-inventory.json').read_text()) == expected
assert json.loads((root / 'candidate-inventory.json').read_text()) == expected
print('RC18_SKILL_INVENTORY_UNCHANGED')
PY
[[ $(snapshot) == "$before" ]]
python3 -I - "$commit" "$public" "$candidate" "$work" <<'PY'
import json, sys
from pathlib import Path
result = dict(state='RC18_SEALED_IMAGE_PASS', commit=sys.argv[1], publicImage=sys.argv[2], candidateImage=sys.argv[3], workDirectory=sys.argv[4], publicLayers=18, candidateLayers=21, runtimeUser='10001:10001', sdkVerified=True, eventManagerVerified=True, skillInventoryUnchanged=True, pipCheck='PASS', stagingContainerUnchanged=True, gatewayStarted=False, activationAuthorized=False, productionChanged=False)
body = json.dumps(result, indent=2)
(Path(sys.argv[4]) / 'sealed-result.json').write_text(body + '\n')
print(body)
PY
