#!/usr/bin/env bash
set -euo pipefail
umask 077
test "$(id -u)" = 0
repo=Duy-Phan96/GamerHQ
commit=24cd87a970870076402d337a421e723ca6cf80b6
run=49092273912
public=sha256:074e91866fb6ff1b66d8927d51f4af1619cc7053c20dec593f831a078a83a6bf
fallback=sha256:2c20ed09a4c3a201e93b162cf62da5b63e6937fcd1590776dd54215bfdda9c89
production=sha256:be08f3cb7796c2abefa7c823f0d3e7a1300d95f1cd3c1876628123afb07e5f81
sdk=gamerhq_skill_sdk-0.3.3-py3-none-any.whl
event=gamerhq_skill_event_manager-0.1.10-py3-none-any.whl
sdksha=5db5a43d6f54fd674e3b5230a1d3a05abd61feda59722188b92f559bd5238b57
eventsha=2245eaa07a96d929248a256aef43022c01041177d7922e2fc3dbf95ef4108293
xp=gamerhq_skill_xp_progression-0.3.0-py3-none-any.whl
xpsha=e07c16b28aa975d3032166c8e51088d1bbf876607e7fab2bfda9af64659aca9d
eventrepo=Duy-Phan96/gamerhq-skill-event-manager
xprepo=Duy-Phan96/gamerhq-skill-xp-progression
# Do not even load an image while the full candidate matrix is incomplete.
for check in 49091599610 49091599612 49092273912; do
  test "$(gh api "repos/$repo/actions/runs/$check" --jq '.head_sha+" "+.conclusion')" = "$commit success"
done
test "$(gh api "repos/$repo/git/ref/heads/release/qualification-rc31-native-admin-refresh-lifecycle" --jq '.object.sha')" = "$commit"
test "$(gh api "repos/$eventrepo/git/ref/tags/v0.1.10" --jq '.object.sha')" = e82636645706390d79f3251ab9aee509093fdbed
test "$(gh api "repos/$xprepo/git/ref/tags/v0.3.0" --jq '.object.sha')" = fa5b21ecb904fe0da0b5361720d34547d99de8f8
for check in 48971177927 48971177922 48971177994; do
  test "$(gh api "repos/$eventrepo/actions/runs/$check" --jq '.head_sha+" "+.conclusion')" = "e68d528ca48d4b92ef5859cc9b017e1f3e160603 success"
done
for check in 48971551062 48971829175; do
  test "$(gh api "repos/$eventrepo/actions/runs/$check" --jq '.head_sha+" "+.conclusion')" = "e82636645706390d79f3251ab9aee509093fdbed success"
done
cd /
unset DOCKER_CONTEXT
export DOCKER_HOST=unix:///run/docker.sock
exec 9>/opt/gamerhq/.maintenance.lock
flock -n 9
test "$(git -C /opt/gamerhq/app rev-parse HEAD)" = cb47da077e8cac7fec8b6a1ea973a9ba3565f2ce
work="$(mktemp -d /root/gamerhq-rc31-seal.XXXXXXXX)"
input="$work"
account=gamerhq-staging-bridge
uid_num="$(id -u "$account")"
sdocker() {
  runuser -u "$account" -- env XDG_RUNTIME_DIR="/run/user/$uid_num" DOCKER_HOST="unix:///run/user/$uid_num/docker.sock" docker "$@"
}
offline() {
  sdocker run --rm -i --pull never --network none --read-only --no-healthcheck --log-driver none --cap-drop ALL --security-opt no-new-privileges:true --user 10001:10001 --memory 128m --pids-limit 32 --tmpfs /tmp:rw,noexec,nosuid,size=32m --entrypoint python "$@"
}
snapshot() {
  sdocker ps -aq | sort | while read -r id; do
    sdocker inspect --format '{{.Id}} {{.Image}} {{.State.Running}} {{.State.StartedAt}}' "$id"
  done
}
test "$(docker inspect --format '{{.Image}} {{.State.Running}} {{.State.Health.Status}}' gamerhq-bot)" = "$production true healthy"
docker inspect --format '{{.Id}} {{.Image}} {{.State.Running}} {{.State.StartedAt}}' gamerhq-bot > "$work/production-before"
snapshot > "$work/staging-before"
grep -F " $fallback true " "$work/staging-before" >/dev/null
test "$(offline "$fallback" -I -B -c 'from pathlib import Path; print(Path("/app/BUILD_COMMIT").read_text().strip())')" = a0b6cbca22b26045f4de15e6326aedaa02bb0ff0
test "$(gh api "repos/$repo/actions/runs/$run" --jq '.head_sha+" "+.conclusion+" "+.event+" "+.head_branch')" = "$commit success workflow_dispatch release/qualification-rc31-native-admin-refresh-lifecycle"
gh api "repos/$repo/actions/runs/$run/artifacts" > "$work/artifacts.json"
python3 -I - "$work/artifacts.json" "$run" "$commit" <<'PY_METADATA'
import json,sys
from pathlib import Path
artifacts=json.loads(Path(sys.argv[1]).read_text())['artifacts']
expected={
 'shallow-host-proof':(16667465379,'sha256:0983df4f0af3e6c0ca783ee0621488bf7203d1c58e9ca6ced0cc35897f04dcc6',1104),
 'shallow-host-public-image':(16666853064,'sha256:6a3a7ecd3cc44f61d4114c250225d09b262c22966b8f905d1081c70e1d397fdb',56910546)}
assert len(artifacts)==2
for artifact in artifacts:
    assert (artifact['id'],artifact['digest'],artifact['size_in_bytes'])==expected.pop(artifact['name'])
    assert artifact['expired'] is False
    assert artifact['workflow_run']['id']==int(sys.argv[2])
    assert artifact['workflow_run']['head_sha']==sys.argv[3]
assert not expected
PY_METADATA
gh api "repos/$repo/actions/artifacts/16667465379/zip" > "$input/proof.zip"
gh api "repos/$repo/actions/artifacts/16666853064/zip" > "$input/image.zip"
printf '%s  %s\n' 0983df4f0af3e6c0ca783ee0621488bf7203d1c58e9ca6ced0cc35897f04dcc6 "$input/proof.zip" 6a3a7ecd3cc44f61d4114c250225d09b262c22966b8f905d1081c70e1d397fdb "$input/image.zip" | sha256sum --check --strict
python3 -I - "$input" "$commit" "$public" "$work" <<'PY_ARTIFACT'
import json, sys, tarfile, zipfile, shutil, hashlib
from pathlib import Path
w=Path(sys.argv[1])
with zipfile.ZipFile(w/'proof.zip') as z:
    assert z.namelist()==['shallow-host-proof.json']
    assert z.getinfo('shallow-host-proof.json').file_size < 65536
    proof=json.loads(z.read('shallow-host-proof.json'))
assert proof['state']=='PUBLIC_HOST_BASE_QUALIFIED'
assert proof['commit']==sys.argv[2] and proof['image']==sys.argv[3]
assert proof['layerCount']==18 and proof['baseLayerCount']==4
assert proof['base']=='docker.io/library/python@sha256:5b5fe805d367f8f5a359ded6ab2652b7f9a206453ee6ee789c0045ba6ec15016'
assert proof['packages']['gamerhq-skill-xp-progression']=={'version':'0.3.0','sourceSha256':'e07c16b28aa975d3032166c8e51088d1bbf876607e7fab2bfda9af64659aca9d'}
assert proof['packages']['gamerhq-skill-recurring-posts']=={'version':'1.2.3','sourceSha256':'a99d775e41ada2a130c7b3dc50759d944c56e953ab0cfc5a39ce84e799777548'}
assert proof['packages']['gamerhq-skill-awin-affiliate']=={'version':'0.9.3','sourceSha256':'4f42f6515e21b6a7d29c7a82cb0c5e8069131c9d57e3cc68f395316d81f3668d'}
assert proof['maxFinalLayers']==32
assert proof['privatePackagesQualified'] is False
assert proof['gatewayStarted'] is False and proof['activationAuthorized'] is False
assert proof['imageArchiveBytes']==57275904
assert proof['sourceArchiveSha256']=='8d885042d4e87000e5cce4ca6182adcee1cbb4a051094c7b55fe6916d58b0345'
assert proof['imageArchiveSha256']=='d972996f7256665ea824672d46ae6493b7cef7fffaeeca94ea0c6a3dfa935ff5'
assert proof['lockSha256']=={'requirements-skills.lock':'99d89d7e0294851692f5c7a10f7fbefb4a296a17bb03e76f27f7bc9cd0bbfa7a','requirements.lock':'2fa2ebbca458198d91faa8e50cd3a2c10700677691397f4efdfb0be385c3314d'}
with zipfile.ZipFile(w/'image.zip') as z:
    assert z.namelist()==['shallow-host-image.tar']
    assert z.getinfo('shallow-host-image.tar').file_size==57275904
    with z.open('shallow-host-image.tar') as src, (w/'image.tar').open('xb') as dst:
        shutil.copyfileobj(src,dst,1024*1024)
assert (w/'image.tar').stat().st_size==proof['imageArchiveBytes']
assert hashlib.sha256((w/'image.tar').read_bytes()).hexdigest()==proof['imageArchiveSha256']
with tarfile.open(w/'image.tar') as t:
    manifest=json.load(t.extractfile('manifest.json'))
    assert len(manifest)==1 and not manifest[0].get('RepoTags')
    # The CI Docker ID is an OCI index digest, not a config digest.
    # Keep both identities pinned and verify every referenced blob.
    import re
    from collections import Counter
    expected_config='sha256:97d75925abd7325b8376fc0ad375d349bd8478fb3861220fd20ad3fc839d165f'
    counts=Counter(t.getnames())
    def member(name):
        assert counts[name]==1, 'Missing or duplicate archive member'
        info=t.getmember(name)
        assert info.isfile(), 'Nonregular archive member'
        return info
    def read(name):
        return t.extractfile(member(name)).read()
    def blob(desc, *, document=False):
        digest=desc['digest']
        assert re.fullmatch(r'sha256:[0-9a-f]{64}',digest), 'Invalid descriptor'
        name='blobs/sha256/'+digest[7:]
        info=member(name)
        assert type(desc['size']) is int and info.size==desc['size'], 'Descriptor size mismatch'
        sha=hashlib.sha256()
        with t.extractfile(info) as src:
            for chunk in iter(lambda:src.read(1024*1024),b''):
                sha.update(chunk)
        assert 'sha256:'+sha.hexdigest()==digest, 'Descriptor digest mismatch'
        if document:
            assert info.size<=1024*1024, 'Oversized OCI metadata'
            return json.loads(read(name))
    index_types={'application/vnd.oci.image.index.v1+json','application/vnd.docker.distribution.manifest.list.v2+json'}
    image_types={'application/vnd.oci.image.manifest.v1+json','application/vnd.docker.distribution.manifest.v2+json'}
    top=json.loads(read('index.json'))
    assert top['schemaVersion']==2 and top['mediaType'] in index_types
    root,=top['manifests']
    assert root['digest']==sys.argv[3] and root['mediaType'] in index_types
    selected=[]
    def visit(desc, depth=0):
        assert depth<=4, 'Unexpected index nesting'
        node=blob(desc,document=True)
        assert node['schemaVersion']==2
        kind=desc['mediaType']
        assert node.get('mediaType',kind)==kind
        if kind in index_types:
            assert 0<len(node['manifests'])<=16
            for child in node['manifests']:
                visit(child,depth+1)
        elif kind in image_types:
            cfg=blob(node['config'],document=True)
            for layer in node['layers']:
                blob(layer)
            platform=desc.get('platform',{})
            if cfg.get('os')=='linux' and cfg.get('architecture')=='amd64':
                assert not platform or (platform.get('os')=='linux' and platform.get('architecture')=='amd64')
                selected.append((node,cfg))
            else:
                # A non-runtime attestation is allowed, but never a second
                # runnable image/platform.
                assert platform.get('os')=='unknown' and platform.get('architecture')=='unknown'
                assert desc.get('annotations',{}).get('vnd.docker.reference.type')=='attestation-manifest'
        else:
            raise ValueError('Unsupported OCI descriptor')
    visit(root)
    node,cfg=selected[0] if len(selected)==1 else (None,None)
    assert node is not None, 'Expected exactly one linux/amd64 runtime manifest'
    assert node['config']['digest']==expected_config
    assert manifest[0]['Config']=='blobs/sha256/'+expected_config[7:]
    assert hashlib.sha256(read(manifest[0]['Config'])).hexdigest()==expected_config[7:]
    diff_ids=cfg['rootfs']['diff_ids']
    assert len(node['layers'])==len(diff_ids)==18
    assert all(re.fullmatch(r'sha256:[0-9a-f]{64}',v) for v in diff_ids)
    assert cfg['config']['Labels']['org.opencontainers.image.revision']==sys.argv[2]
    Path(sys.argv[4],'verified-diffids.json').write_text(json.dumps(diff_ids))
    print('RC31_OCI_INDEX_CONFIG_CHAIN_PASS')
print('RC31_ARTIFACT_INTEGRITY_PASS')
PY_ARTIFACT
sdocker load < "$input/image.tar"
test "$(sdocker image inspect --format '{{.Id}}' "$public")" = "$public"
sdocker image inspect "$public" > "$work/public-inspect.json"
python3 -I - "$work" "$public" "$commit" <<'PY_PUBLIC'
import json,sys
from pathlib import Path
w=Path(sys.argv[1])
row,=json.loads((w/'public-inspect.json').read_text())
cfg=row['Config']
assert row['Id']==sys.argv[2] and row['Os']=='linux' and row['Architecture']=='amd64'
assert row['RootFS']['Layers']==json.loads((w/'verified-diffids.json').read_text())
assert cfg['User']=='gamerhq' and cfg['WorkingDir']=='/app' and cfg['Cmd']==['python','bot.py']
assert not any(cfg.get(k) for k in ('Entrypoint','Volumes','ExposedPorts'))
assert cfg['Labels']['org.opencontainers.image.revision']==sys.argv[3]
assert cfg['Healthcheck']['Test']==['CMD','python','-m','tools.container_health']
print('RC31_IMPORTED_IDENTITY_PASS')
PY_PUBLIC
test "$(offline "$public" -I -B -c 'from pathlib import Path; print(Path("/app/BUILD_COMMIT").read_text().strip())')" = "$commit"
echo RC31_PUBLIC_IMAGE_INTAKE_PASS
mkdir "$work/wheels"
offline "$fallback" -I -B -c 'import sys; from pathlib import Path; sys.stdout.buffer.write(Path(sys.argv[1]).read_bytes())' "/opt/skill-release/$sdk" > "$work/wheels/$sdk"
gh release download v0.1.10 --repo "$eventrepo" --dir "$work/wheels" --pattern "$event"
gh release download v0.1.10 --repo "$eventrepo" --dir "$work" --pattern SHA256SUMS
python3 -I - "$work/SHA256SUMS" "$event" "$eventsha" <<'PY_PUBLISHED'
import sys,re
from pathlib import Path
p=Path(sys.argv[1])
assert p.stat().st_size<=65536
lines=[m.group(1) for row in p.read_text().splitlines() if (m:=re.fullmatch(r"([0-9a-f]{64}) [ *]"+re.escape(sys.argv[2]),row))]
assert lines==[sys.argv[3]], "Published wheel checksum mismatch"
print("RC31_PUBLISHED_CHECKSUM_PASS")
PY_PUBLISHED
gh release download v0.3.0 --repo "$xprepo" --dir "$work/wheels" --pattern "$xp"
printf '%s  %s\n' "$sdksha" "$work/wheels/$sdk" "$eventsha" "$work/wheels/$event" "$xpsha" "$work/wheels/$xp" | sha256sum --check --strict
base_tag="gamerhq-rc31-public:$(basename "$work")"
final_tag="gamerhq-rc31-sealed:$(basename "$work")"
sdocker tag "$public" "$base_tag"
mkdir "$work/context"
cp -r "$work/wheels" "$work/context/"
cat > "$work/context/Dockerfile" <<DOCKER
FROM $base_tag
USER root
COPY --chown=10001:10001 wheels/$sdk /opt/skill-release/$sdk
COPY --chown=10001:10001 wheels/$event wheels/$xp /opt/skill-release/
RUN chmod 0444 /opt/skill-release/*.whl && python -m pip install --no-index --no-deps --no-cache-dir /opt/skill-release/$sdk /opt/skill-release/$event && python -m pip check
USER 10001:10001
DOCKER
tar -C "$work/context" -cf - Dockerfile wheels | sdocker build --network none --pull=false --no-cache -t "$final_tag" -
final="$(sdocker image inspect --format '{{.Id}}' "$final_tag")"
sdocker image inspect "$public" "$final" > "$work/images.json"
python3 -I - "$work/images.json" "$public" "$final" "$commit" <<'PY_IMAGE'
import json, sys, re
from pathlib import Path
p,c=json.loads(Path(sys.argv[1]).read_text())
for row,identity,user in [(p,sys.argv[2],'gamerhq'),(c,sys.argv[3],'10001:10001')]:
    cfg=row['Config']
    assert row['Id']==identity and row['Os']=='linux' and row['Architecture']=='amd64'
    assert cfg['User']==user and cfg['WorkingDir']=='/app' and cfg['Cmd']==['python','bot.py']
    assert not any(cfg.get(k) for k in ('Entrypoint','Volumes','ExposedPorts'))
    assert cfg['Labels']['org.opencontainers.image.revision']==sys.argv[4]
    assert cfg['Healthcheck']['Test']==['CMD','python','-m','tools.container_health']
    assert all(re.fullmatch('sha256:[0-9a-f]{64}',l) for l in row['RootFS']['Layers'])
a,b=p['RootFS']['Layers'],c['RootFS']['Layers']
assert len(a)==18 and len(b)==21 and b[:18]==a
print('RC31_LAYER_ANCESTRY_PASS')
PY_IMAGE
test "$(offline "$final" -I -B -c 'from pathlib import Path; print(Path("/app/BUILD_COMMIT").read_text().strip())')" = "$commit"
offline "$final" -m pip check
cat > "$work/sdk.py" <<'PY_SDK'
from importlib.metadata import distribution
from pathlib import Path
from zipfile import ZipFile
from hashlib import sha256
import sys
wheel = Path(sys.argv[1])
dist = distribution('gamerhq-skill-sdk')
if dist.version != sys.argv[2] or sha256(wheel.read_bytes()).hexdigest() != sys.argv[3]:
    raise ValueError('SDK identity mismatch')
with ZipFile(wheel) as archive:
    for name in archive.namelist():
        if name.endswith('/') or name.endswith('.dist-info/RECORD'):
            continue
        path = dist.locate_file(name)
        if not path.is_file() or path.read_bytes() != archive.read(name):
            raise ValueError('SDK installed bytes mismatch')
from skill_runtime import SkillContext
assert 'management_authority' in SkillContext.__dataclass_fields__
print('PASS')
PY_SDK
offline "$fallback" -I -B -c "$(cat "$work/sdk.py")" "/opt/skill-release/$sdk" 0.3.3 "$sdksha"
offline "$final" -I -B -c "$(cat "$work/sdk.py")" "/opt/skill-release/$sdk" 0.3.3 "$sdksha"
echo RC31_SDK_INSTALLED_BYTES_PASS
offline "$fallback" -m tools.skill_image_probe --skill-id event-manager --distribution gamerhq-skill-event-manager --version 0.1.10 --sha256 "$eventsha" --wheel "/opt/skill-release/$event" > "$work/event-fallback.json"
offline "$final" -m tools.skill_image_probe --skill-id event-manager --distribution gamerhq-skill-event-manager --version 0.1.10 --sha256 "$eventsha" --wheel "/opt/skill-release/$event" > "$work/event.json"
cmp "$work/event-fallback.json" "$work/event.json"
python3 -I - "$work/event.json" "$eventsha" <<'PY_EVENT'
import json, sys
from pathlib import Path
p=json.loads(Path(sys.argv[1]).read_text())
assert p['healthy'] is True and p['gatewayStarted'] is False
assert p['artifactSha256']==sys.argv[2] and p['runtimeApi']=='1'
assert set(p['capabilities'])=={'storage.skill','storage.atomic','scheduler.jobs','discord.resources.manage'}
print('RC31_EVENT_MANAGER_PASS')
PY_EVENT
# Verify the installed released XP payload on the sealed image, without reinstall.
offline "$final" -m tools.skill_image_probe --skill-id progression --distribution gamerhq-skill-xp-progression --version 0.3.0 --sha256 "$xpsha" --wheel "/opt/skill-release/$xp" > "$work/xp.json"
python3 -I - "$work/xp.json" "$xpsha" <<'PY_XP'
import json,sys
from pathlib import Path
p=json.loads(Path(sys.argv[1]).read_text())
assert p['healthy'] is True and p['gatewayStarted'] is False
assert p['artifactSha256']==sys.argv[2] and p['runtimeApi']=='1'
assert set(p['capabilities'])=={'storage.skill','storage.atomic','audit.write','discord.messages.send','discord.channels.read','discord.members.read','discord.roles.manage'}
print('RC31_PROGRESSION_RELEASE_BYTES_PASS')
PY_XP
# Independently verify all shipped XP payload bytes were already present in the
# public image and remain identical after the overlay, including direct_url.
cat > "$work/progression.py" <<'PY_PAYLOAD'
from importlib.metadata import distribution
from pathlib import Path
from hashlib import sha256
import json,sys
dist=distribution('gamerhq-skill-xp-progression')
assert dist.version=='0.3.0'
prefix='gamerhq_skill_xp_progression/'
meta='gamerhq_skill_xp_progression-0.3.0.dist-info/'
package=Path(dist.locate_file(prefix))
names={prefix+p.relative_to(package).as_posix() for p in package.rglob('*') if p.is_file() and '__pycache__' not in p.parts and p.suffix!='.pyc'}
assert names=={prefix+'__init__.py',prefix+'progression.py'}
names|={meta+'METADATA',meta+'entry_points.txt',meta+'WHEEL',meta+'direct_url.json'}
direct=json.loads(dist.read_text('direct_url.json'))
assert direct['url']=='https://github.com/Duy-Phan96/gamerhq-skill-xp-progression/releases/download/v0.3.0/gamerhq_skill_xp_progression-0.3.0-py3-none-any.whl'
assert direct['archive_info']['hashes']['sha256']==sys.argv[1]
print(json.dumps({n:sha256(Path(dist.locate_file(n)).read_bytes()).hexdigest() for n in sorted(names)},sort_keys=True))
PY_PAYLOAD
for image in "$fallback" "$public" "$final"; do
  offline "$image" -I -B -c "$(cat "$work/progression.py")" "$xpsha" > "$work/progression-$image.json"
done
cmp "$work/progression-$fallback.json" "$work/progression-$public.json"
cmp "$work/progression-$public.json" "$work/progression-$final.json"
echo RC31_PROGRESSION_PUBLIC_PAYLOAD_PRESERVED
# The overlay must not change installed payloads of either unrelated public Skill.
cat > "$work/unrelated.py" <<'PY_UNRELATED'
from importlib.metadata import distribution
from pathlib import Path
from hashlib import sha256
import json
result={}
for name,version in [('gamerhq-skill-recurring-posts','1.2.3'),('gamerhq-skill-awin-affiliate','0.9.3')]:
    dist=distribution(name)
    assert dist.version==version
    prefix=name.replace('-','_')+'/'
    pkg=Path(dist.locate_file(prefix))
    files={prefix+p.relative_to(pkg).as_posix() for p in pkg.rglob('*') if p.is_file() and '__pycache__' not in p.parts and p.suffix!='.pyc'}
    assert files and files=={str(f) for f in dist.files if str(f).startswith(prefix) and '__pycache__' not in f.parts and f.suffix!='.pyc'}
    result[name]={n:sha256(Path(dist.locate_file(n)).read_bytes()).hexdigest() for n in sorted(files)}
print(json.dumps(result,sort_keys=True))
PY_UNRELATED
for image in "$fallback" "$public" "$final"; do
  offline "$image" -I -B -c "$(cat "$work/unrelated.py")" > "$work/unrelated-$image.json"
done
cmp "$work/unrelated-$fallback.json" "$work/unrelated-$public.json"
cmp "$work/unrelated-$public.json" "$work/unrelated-$final.json"
echo RC31_UNRELATED_SKILL_PAYLOADS_PRESERVED
for image in "$fallback" "$final"; do
  offline "$image" -m tools.production_reviewed_update inventory > "$work/inventory-$image.json"
done
python3 -I - "$work/inventory-$fallback.json" "$work/inventory-$final.json" <<'PY_INVENTORY'
import json,sys
from pathlib import Path
def expected(event,xp):
    entries={
      'awin-affiliate':['gamerhq-skill-awin-affiliate','0.9.3','gamerhq_skill_awin_affiliate:create_skill'],
      'event-manager':['gamerhq-skill-event-manager',event,'gamerhq_skill_event_manager:create_skill'],
      'progression':['gamerhq-skill-xp-progression',xp,'gamerhq_skill_xp_progression:create_skill'],
      'recurring-posts':['gamerhq-skill-recurring-posts','1.2.3','gamerhq_skill_recurring_posts:create_skill']}
    packages={v[0]:v[1] for v in entries.values()}
    packages['gamerhq-skill-sdk']='0.3.3'
    return {'entries':entries,'packages':packages}
assert json.loads(Path(sys.argv[1]).read_text())==expected('0.1.10','0.3.0')
assert json.loads(Path(sys.argv[2]).read_text())==expected('0.1.10','0.3.0')
print('RC31_EXPECTED_SKILL_INVENTORY_UNCHANGED_PASS')
PY_INVENTORY
snapshot > "$work/staging-after"
docker inspect --format '{{.Id}} {{.Image}} {{.State.Running}} {{.State.StartedAt}}' gamerhq-bot > "$work/production-after"
cmp "$work/staging-before" "$work/staging-after"
cmp "$work/production-before" "$work/production-after"
python3 -I - "$work" "$public" "$final" "$fallback" "$commit" <<'PY_RECEIPT' | tee "$work/sealed-result.json"
import json,sys
print(json.dumps(dict(state='RC31_SEALED_IMAGE_PASS',workDirectory=sys.argv[1],publicImage=sys.argv[2],candidateImage=sys.argv[3],fallbackImage=sys.argv[4],commit=sys.argv[5],publicLayers=18,candidateLayers=21,sdkVersion='0.3.3',eventManagerVersion='0.1.10',progressionVersion='0.3.0',progressionPublicPayloadPreserved=True,unrelatedSkillPayloadsPreserved=True,expectedSkillInventoryUnchanged=True,capabilitiesChanged=False,eventCompletionCutoverChanged=False,stagingContainerUnchanged=True,productionContainerUnchanged=True,gatewayStarted=False,activationAuthorized=False,productionChanged=False),indent=2))
PY_RECEIPT
