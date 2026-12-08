#!/usr/bin/env bash
# Disposable GitHub-hosted runner only. Never run on a GamerHQ VPS.
set -euo pipefail
umask 077
[[ "${GITHUB_ACTIONS:-}" == true && "${RUNNER_ENVIRONMENT:-}" == github-hosted ]]
case "${1:-}" in success|quiesced|activation) mode="$1";; *) exit 2;; esac
target=db67394c74fdf44ad3c1402be9c58bb64542d54d
base=659f4f85a318e738e47d9c9d01946be55b86370a
root=/opt/gamerhq
app="$root/app"
origin=/opt/gamerhq-fixture-origin.git
[[ ! -e "$root" && ! -e "$origin" ]]
! getent passwd gamerhq >/dev/null
! getent passwd 10001 >/dev/null
! getent group 10001 >/dev/null
! sudo docker container inspect gamerhq-bot >/dev/null 2>&1
! sudo docker image inspect gamerhq-bot:local >/dev/null 2>&1
git merge-base --is-ancestor "$base" "$target"
git diff --quiet "$base" "$target" -- compose.yaml
lab="$(mktemp -d)"
trap 'sudo docker rm -f gamerhq-bot >/dev/null 2>&1 || true; sudo rm -rf -- "$lab"' EXIT
mkdir -p "$lab/image/tools" "$lab/image/skill_runtime/runtime" "$lab/image/database"
git show "$target:scripts/update-reviewed-image.sh" > "$lab/update.sh"
for f in production_reviewed_update production_preflight backup_database; do
    git show "$target:tools/$f.py" > "$lab/image/tools/$f.py"
done
mv "$lab/image/tools/backup_database.py" "$lab/image/tools/_real_backup_database.py"
cat > "$lab/image/tools/backup_database.py" <<'PY'
# Fault injection only; normal backup delegates to the exact reviewed SQLite code.
import sys
from pathlib import Path
from tools._real_backup_database import main
if Path('/app/failure').read_text().strip() == 'quiesced' and any(
    'gamerhq-update-cutover-' in arg for arg in sys.argv[1:]
):
    sys.exit(71)
sys.exit(main())
PY
cat > "$lab/image/tools/container_health.py" <<'PY'
import sqlite3
from pathlib import Path
import sys
if Path('/app/failure').read_text().strip() == 'activation':
    sys.exit(72)
with sqlite3.connect('file:/app/runtime/data/gamerhq.db?mode=ro', uri=True) as db:
    assert db.execute('SELECT name FROM games').fetchall() == [('fixture',)]
PY
cat > "$lab/image/bot.py" <<'PY'
# No Discord client, networking, token use, or live application startup.
import time
while True:
    time.sleep(1)
PY
cat > "$lab/image/database/db.py" <<'PY'
# Synthetic migration fixture. Real RC13 migration separately qualified on VPS.
import sqlite3
DB_PATH = None
def connect():
    return sqlite3.connect(DB_PATH)
def init_db():
    with connect() as db:
        db.execute('CREATE TABLE IF NOT EXISTS fixture_migration (id INTEGER)')
def seed_catalog():
    with connect() as db:
        db.execute('INSERT INTO fixture_migration VALUES (1)')
PY
printf 'def load_dotenv(*args, **kwargs): return False\n' > "$lab/image/dotenv.py"
cat > "$lab/image/skill_runtime/runtime/packages.py" <<'PY'
from types import SimpleNamespace
def discover_installed_skills(ids):
    return [SimpleNamespace(entry_point=i, skill=SimpleNamespace(version='1.0.0')) for i in ids]
PY
printf 'def validate_skill_implementation(skill): return skill\n' > "$lab/image/skill_runtime/devtools.py"
cat > "$lab/image/metadata_fixture.py" <<'PY'
from pathlib import Path
import sysconfig
root = Path(sysconfig.get_paths()['purelib'])
for name in ('recurring-posts', 'progression', 'awin-affiliate', 'event-manager'):
    package = 'gamerhq-skill-' + name
    d = root / (package.replace('-', '_') + '-1.0.0.dist-info')
    d.mkdir()
    (d / 'METADATA').write_text('Metadata-Version: 2.1\nName: ' + package + '\nVersion: 1.0.0\n')
    (d / 'entry_points.txt').write_text('[gamerhq.skills]\n' + name + ' = fixture:create\n')
PY
cat > "$lab/image/Dockerfile" <<'DOCKER'
FROM python:3.12-slim@sha256:5b5fe805d367f8f5a359ded6ab2652b7f9a206453ee6ee789c0045ba6ec15016
ENV PYTHONDONTWRITEBYTECODE=1 PIP_NO_CACHE_DIR=1
WORKDIR /app
COPY --chown=10001:10001 . /app/
ARG BUILD_COMMIT
ARG BUILD_VERSION
ARG FAIL_MODE=none
RUN printf '%s\n' "$BUILD_COMMIT" > BUILD_COMMIT && printf '%s\n' "$BUILD_VERSION" > VERSION && printf '%s\n' "$FAIL_MODE" > failure && python metadata_fixture.py
USER 10001:10001
HEALTHCHECK --interval=1s --timeout=3s --retries=3 CMD ["python","-m","tools.container_health"]
CMD ["python","bot.py"]
DOCKER
# Real Git history, local bare origin. Only the exact fetch operation is redirected.
git clone --bare --no-hardlinks "$GITHUB_WORKSPACE" "$lab/origin.git"
git -C "$lab/origin.git" update-ref refs/heads/main "$target"
sudo groupadd --gid 10001 gamerhq
sudo useradd --uid 10001 --gid 10001 --create-home gamerhq
sudo mv "$lab/origin.git" "$origin"
sudo chown -R gamerhq:gamerhq "$origin"
sudo install -d -m 755 "$root"
sudo runuser -u gamerhq -- true
sudo install -d -o gamerhq -g gamerhq -m 755 "$app"
sudo runuser -u gamerhq -- /usr/bin/git clone --no-hardlinks --branch main "$origin" "$app"
sudo runuser -u gamerhq -- /usr/bin/git -C "$app" reset --hard "$base"
sudo runuser -u gamerhq -- /usr/bin/git -C "$app" remote set-url origin https://github.com/Duy-Phan96/GamerHQ.git
# The reviewed script insists on the production URL and origin/main. Keep all Git
# operations real, but substitute the disposable local origin for that one fetch.
[[ ! -e /usr/local/bin/git ]]
cat > "$lab/git" <<'SH'
#!/bin/bash
if [[ "$#" == 5 && "$1" == -C && "$2" == /opt/gamerhq/app && "$3" == fetch && "$4" == origin && "$5" == main ]]; then
    exec /usr/bin/git -C "$2" fetch /opt/gamerhq-fixture-origin.git main:refs/remotes/origin/main
fi
exec /usr/bin/git "$@"
SH
sudo install -m 755 "$lab/git" /usr/local/bin/git
[[ "$(sudo runuser -u gamerhq -- which git)" == /usr/local/bin/git ]]
sudo install -d -m 700 -o 10001 -g 10001 "$root/data" "$root/backups"
# Synthetic configuration, no repository secrets are read.
{
    printf 'DISCORD_TOKEN='
    printf '%048d\n' 0
    printf 'GUILD_ID=1\nCHOOSE_GAMES_CHANNEL_ID=2\nGAMERHQ_EXTERNAL_SKILLS=event-manager\n'
} | sudo tee "$root/.env" >/dev/null
sudo chmod 600 "$root/.env"
sudo python3 - "$root/data/gamerhq.db" <<'PY'
import sqlite3, sys, os
with sqlite3.connect(sys.argv[1]) as db:
    db.execute('CREATE TABLE games (name TEXT)')
    db.execute("INSERT INTO games VALUES ('fixture')")
os.chown(sys.argv[1], 10001, 10001)
os.chmod(sys.argv[1], 0o600)
PY
old_fail=none
new_fail=none
[[ "$mode" != quiesced ]] || old_fail=quiesced
[[ "$mode" != activation ]] || new_fail=activation
sudo docker build -q --build-arg BUILD_COMMIT="$base" --build-arg BUILD_VERSION="$(git show "$base:VERSION")" --build-arg FAIL_MODE="$old_fail" -t gamerhq-bot:local "$lab/image"
sudo docker build -q --build-arg BUILD_COMMIT="$target" --build-arg BUILD_VERSION="$(git show "$target:VERSION")" --build-arg FAIL_MODE="$new_fail" -t gamerhq-fixture:next "$lab/image"
old="$(sudo docker image inspect gamerhq-bot:local --format '{{.Id}}')"
new="$(sudo docker image inspect gamerhq-fixture:next --format '{{.Id}}')"
[[ "$old" != "$new" ]]
sudo docker compose --file "$app/compose.yaml" up -d --no-build --pull never --wait --wait-timeout 30 gamerhq
before="$(sudo docker inspect gamerhq-bot --format '{{.Id}}')"
dbhash="$(sudo sha256sum "$root/data/gamerhq.db" | cut -d' ' -f1)"
set +e
sudo bash "$lab/update.sh" "$target" "$new" > "$lab/update.log" 2>&1
rc=$?
set -e
# No private values in this fixture; retain script output for failure evidence.
cat "$lab/update.log"
receipt="$(sudo find "$root" -maxdepth 1 -type d -name 'reviewed-update.*')"
[[ -n "$receipt" ]]
[[ "$(sudo cat "$receipt/previous-image")" == "$old" ]]
[[ "$(sudo cat "$receipt/approved-image")" == "$new" ]]
[[ "$(sudo cat "$receipt/previous-commit")" == "$base" ]]
[[ "$(sudo cat "$receipt/approved-main")" == "$target" ]]
[[ "$(sudo sha256sum "$root/data/gamerhq.db" | cut -d' ' -f1)" == "$dbhash" ]]
sudo test ! -e "$receipt/running-env.json"
rollback="$(sudo docker image ls --format '{{.Repository}}:{{.Tag}}' | grep '^gamerhq-bot:reviewed-rollback-')"
[[ "$(sudo docker image inspect "$rollback" --format '{{.Id}}')" == "$old" ]]
sudo python3 - "$root/backups" "$mode" <<'PY'
from pathlib import Path
import sqlite3, sys
files = sorted(Path(sys.argv[1]).glob('gamerhq-update-*.db'))
assert len(files) == (1 if sys.argv[2] == 'quiesced' else 2)
for path in files:
    with sqlite3.connect(path.as_uri() + '?mode=ro', uri=True) as db:
        assert db.execute('PRAGMA integrity_check').fetchall() == [('ok',)]
        assert db.execute('SELECT name FROM games').fetchall() == [('fixture',)]
PY
case "$mode" in
success)
    [[ "$rc" == 0 ]]
    [[ "$(sudo cat "$receipt/result")" == REVIEWED_IMAGE_ACTIVE ]]
    [[ "$(sudo docker inspect gamerhq-bot --format '{{.Image}}')" == "$new" ]]
    [[ "$(sudo docker inspect gamerhq-bot --format '{{.State.Health.Status}}')" == healthy ]]
    [[ "$(sudo docker inspect gamerhq-bot --format '{{.Id}}')" != "$before" ]]
    [[ "$(sudo runuser -u gamerhq -- /usr/bin/git -C "$app" rev-parse HEAD)" == "$target" ]]
    ;;
quiesced)
    [[ "$rc" != 0 ]]
    grep -q 'REVIEWED_UPDATE_PAUSED phase=quiesced_backup' "$lab/update.log"
    [[ "$(sudo docker inspect gamerhq-bot --format '{{.Id}}')" == "$before" ]]
    [[ "$(sudo docker inspect gamerhq-bot --format '{{.State.Running}}')" == false ]]
    [[ "$(sudo docker image inspect gamerhq-bot:local --format '{{.Id}}')" == "$old" ]]
    [[ "$(sudo runuser -u gamerhq -- /usr/bin/git -C "$app" rev-parse HEAD)" == "$base" ]]
    ;;
activation)
    [[ "$rc" != 0 ]]
    grep -q 'REVIEWED_UPDATE_PAUSED phase=activate' "$lab/update.log"
    [[ "$(sudo docker inspect gamerhq-bot --format '{{.Image}}')" == "$new" ]]
    [[ "$(sudo docker image inspect gamerhq-bot:local --format '{{.Id}}')" == "$new" ]]
    [[ "$(sudo runuser -u gamerhq -- /usr/bin/git -C "$app" rev-parse HEAD)" == "$target" ]]
    ;;
esac
printf 'DISPOSABLE_REVIEWED_UPDATE_PASS mode=%s target=%s synthetic_gateway=true synthetic_skills=true synthetic_migration=true\n' "$mode" "$target"
