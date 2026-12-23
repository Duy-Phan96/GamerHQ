#!/usr/bin/env bash
# Private connection between the Staging bot and the Staging website.
# Run as root on the server:
#
#   bash bot-api-staging.sh status    only look
#   bash bot-api-staging.sh enable    switch the read-only public API on (restarts the Staging bot once)
#   bash bot-api-staging.sh disable   switch it off again (restarts the Staging bot once)
#
# Adds a small Compose override to the Staging bot, and a second one with the Discord
# application ID once sign-in.sh stored it. The automatic Staging update
# reuses the bot's own Compose files, so the setting survives every update. The
# existing Staging files and Production are not changed. The secret is never printed.
set -euo pipefail
umask 077
export LC_ALL=C

ACCOUNT=gamerhq-staging-bridge
STATE=/var/lib/gamerhq-staging-auto-deploy
UPDATER=/usr/local/lib/gamerhq-staging-auto-deploy/staging_auto_deploy.py
FOLDER=/etc/gamerhq-web-staging
OVERRIDE=$FOLDER/bot-override.json
ACCESS=$FOLDER/bot-api.env

fail() { echo "STAGING_API_FAILED: $*" >&2; exit 1; }
[[ $# == 1 && "$1" =~ ^(status|enable|disable)$ ]] || fail 'usage: bot-api-staging.sh status|enable|disable'
[[ "$(id -u)" == 0 ]] || fail 'run as root'
id "$ACCOUNT" >/dev/null 2>&1 || fail "account $ACCOUNT missing"
[[ -f "$UPDATER" ]] || fail 'the automatic Staging update is not installed'
UID_NUM="$(id -u "$ACCOUNT")"
GID_NUM="$(id -g "$ACCOUNT")"
PYTHON=/opt/gamerhq-staging/deployment-worker/.venv/bin/python
[[ -x "$PYTHON" ]] || PYTHON="$(command -v python3.12 || command -v python3)"

if [[ "$1" == enable && ! -f "$OVERRIDE" ]]; then
    install -d -o root -g "$GID_NUM" -m 750 "$FOLDER"
    SECRET="$(python3 -c 'import secrets; print(secrets.token_hex(32))')"
    printf 'GAMERHQ_PUBLIC_API_URL=http://gamerhq-staging-bot:8081\nGAMERHQ_PUBLIC_API_SECRET=%s\n' "$SECRET" > "$ACCESS"
    printf '{"services": {"gamerhq-staging": {"environment": {"GAMERHQ_PUBLIC_API_ENABLED": "true", "GAMERHQ_PUBLIC_API_HOST": "0.0.0.0", "GAMERHQ_PUBLIC_API_PORT": "8081", "GAMERHQ_PUBLIC_API_SECRET": "%s"}}}}\n' "$SECRET" > "$OVERRIDE"
    chown root:"$GID_NUM" "$ACCESS" "$OVERRIDE"
    chmod 640 "$ACCESS" "$OVERRIDE"
fi

SIGN_IN=
if [[ "$1" == enable && -f "$FOLDER/site.env" ]]; then
    CLIENT_ID="$(sed -n 's/^DISCORD_CLIENT_ID=//p' "$FOLDER/site.env")"
    if [[ -n "$CLIENT_ID" ]]; then
        [[ "$CLIENT_ID" =~ ^[0-9]{17,20}$ ]] || fail 'the stored application ID is not valid'
        EDIT=false
        ! grep -qx 'GAMERHQ_MEMBER_EDIT_ENABLED=true' "$FOLDER/site.env" || EDIT=true
        # Both values are part of the name, so going back to the previous files also restores them.
        SIGN_IN="$FOLDER/bot-sign-in-$CLIENT_ID-edit-$EDIT.json"
        printf '{"services": {"gamerhq-staging": {"environment": {"GAMERHQ_PUBLIC_API_CLIENT_ID": "%s", "GAMERHQ_PUBLIC_API_MEMBER_WRITES": "%s"}}}}\n' "$CLIENT_ID" "$EDIT" > "$SIGN_IN"
        chown root:"$GID_NUM" "$SIGN_IN"
        chmod 640 "$SIGN_IN"
    fi
fi

RESULT=0
runuser -u "$ACCOUNT" -- env -i PATH=/usr/local/bin:/usr/bin:/bin HOME="$STATE" \
    XDG_RUNTIME_DIR="/run/user/$UID_NUM" DOCKER_HOST="unix:///run/user/$UID_NUM/docker.sock" \
    DOCKER_CONFIG="$STATE/docker-config" "$PYTHON" -I -B - "$1" "$UPDATER" "$OVERRIDE" "$ACCESS" "$SIGN_IN" <<'PY' || RESULT=$?
import fcntl, importlib.util, json, sys
from pathlib import Path

operation, updater_path, override, access, sign_in = sys.argv[1:]
spec = importlib.util.spec_from_file_location("staging_auto_deploy", updater_path)
auto = importlib.util.module_from_spec(spec)
spec.loader.exec_module(auto)
config = json.loads(auto.CONFIG.read_text())
updater = auto.Updater(config)
name = config["container"]

PROBE = '''
import json, os, sys, time, urllib.error, urllib.request
url = os.environ["GAMERHQ_PUBLIC_API_URL"] + "/public/v1/games"
def ask(secret):
    request = urllib.request.Request(url, headers={"Authorization": "Bearer " + secret})
    try:
        with urllib.request.urlopen(request, timeout=5) as answer:
            return answer.status, answer.read()
    except urllib.error.HTTPError as error:
        return error.code, b""
    except OSError:
        return 0, b""
for _ in range(30):
    status, body = ask(os.environ["GAMERHQ_PUBLIC_API_SECRET"])
    if status == 200:
        break
    time.sleep(2)
else:
    sys.exit("no answer from the bot API (last status %s)" % status)
if ask("wrong")[0] != 401:
    sys.exit("the bot API accepted a wrong secret")
print("STAGING_API_ANSWERS games=%d" % len(json.loads(body)["games"]))
'''

def is_sign_in(path):
    return path.startswith(str(Path(override).with_name("bot-sign-in-")))

def facts():
    return auto.container_facts(updater.docker.inspect(name))

def probe(image):
    result = updater.docker("run", "--rm", "--pull", "never", "--network", "gamerhq-staging-private",
                            "--read-only", "--cap-drop", "ALL", "--env-file", access, "--entrypoint", "python",
                            image, "-I", "-c", PROBE, check=False)
    print((result.stdout + result.stderr).strip()[-300:])
    return result.returncode == 0

def report(current):
    files = current["composeFiles"]
    print("STAGING_API_STATUS api=%s signIn=%s bot=%s" % (
        "on" if override in files else "off", "on" if any(map(is_sign_in, files)) else "off", current["health"]))

with open(Path(config["stateDir"]) / "lock", "a") as lock:
    fcntl.flock(lock, fcntl.LOCK_EX)  # waits for a running automatic update
    before = facts()
    if operation == "status":
        report(before)
        raise SystemExit(0 if override not in before["composeFiles"] or probe(before["image"]) else 1)
    if before["health"] != "healthy":
        raise SystemExit("the Staging bot is not healthy; nothing changed")
    if operation == "enable" and not updater.docker("exec", name, "test", "-f", "/app/hosts/gamerhq/public_api.py", check=False).returncode == 0:
        raise SystemExit("this Staging version has no public API yet; nothing changed")
    files = [item for item in before["composeFiles"] if item != override and not is_sign_in(item)]
    if operation == "enable":
        files += [override] + ([sign_in] if sign_in else [])
    wanted = {**before, "composeFiles": files}
    print("Restarting the Staging bot once (up to 5 minutes) ...", flush=True)
    if updater.start(wanted, before["image"]) and (operation == "disable" or probe(before["image"])):
        report(facts())
        raise SystemExit(0)
    restored = updater.start(before, before["image"])
    print("STAGING_API_ROLLED_BACK" if restored else "STAGING_API_RECOVERY_REQUIRED", flush=True)
    raise SystemExit(1)
PY
[[ $RESULT == 0 ]] || fail 'see the line above'
if [[ "$1" == disable ]]; then rm -f "$OVERRIDE" "$ACCESS" "$FOLDER"/bot-sign-in-*.json; fi
[[ "$1" == status ]] || echo "STAGING_API_${1^^}D"
