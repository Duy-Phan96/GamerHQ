#!/usr/bin/env python3
"""Short read-only weekly check of the VPS (#446). Run as root: python3 -I weekly_check.py [disk % of last week]

Ends with ERGEBNIS: ALLES_OK or ERGEBNIS: PRUEFEN and the reasons. It changes
nothing and prints no log texts, environment values, tokens or addresses.
Needs only Python 3.9 of AlmaLinux 9.
"""
import glob
import json
import os
import re
import shutil
import sqlite3
import subprocess
import sys
import time
from datetime import datetime, timedelta, timezone

BRIDGE = ['runuser', '-u', 'gamerhq-staging-bridge', '--', 'env',
          'DOCKER_HOST=unix:///run/user/1002/docker.sock', 'docker']
STAGING_CGROUP = '/sys/fs/cgroup/user.slice/user-1002.slice/user@1002.service/'
BACKUPS = '/opt/gamerhq/backups/gamerhq-daily-*.db'
AWIN_LIVE = 'awin-affiliate-live-bot-1'
AWIN_BACKUPS = '/opt/awin-affiliate-bot/live/backups/awin-????-??-??.sqlite'
DAY = 86400
DAYS = 7  # Errors, restarts and backups are checked back to the last weekly run.
# name: must it run? Everything else that is found is checked when it is running.
EXPECTED = {'gamerhq-bot': True, 'amazon-affiliate-bot-1': True, 'gamerhq-staging-bot': True,
            'gamerhq-web-staging': True, 'gamerhq-web': True, 'gamerhq-web-caddy': True,
            'n8n-n8n-1': True, 'n8n-runners-1': True, 'awin-affiliate-test-bot-1': True,
            AWIN_LIVE: True, 'gamerhq-translator': True,
            'amazon-affiliate-staging-bot-1': False}
# These must be running as soon as they exist, whatever their exact name is.
STRICT = re.compile(r'awin-|n8n')
# Every error of these bots counts; for the others only a flood does.
WATCHED = ('gamerhq-bot', 'gamerhq-staging-bot')
# Known noise per week: missing channel rights on the Staging server (24.12.2026: 30 a day).
KNOWN_ERRORS = {('gamerhq-staging-bot', 'discord.errors.Forbidden'): 60 * DAYS}
FLOOD = 20 * DAYS
DISK_LIMIT, DISK_GROWTH = 85, 10  # Percent used, and percentage points per week.
KNOWN_FAILED_UNITS = ('cloud-init',)  # Harmless boot command of the provider image.
OPEN_SERVICES = {'ssh', 'dhcpv6-client'}
ERROR_TYPE = re.compile(r'^([A-Za-z_][\w.]*(?:Error|Exception|Forbidden|NotFound|Timeout|InvalidData))(?::|$)')

problems, hints = [], []


def run(*args, timeout=90):
    """(exit code, stdout+stderr); never raises for a missing or slow program."""
    try:
        done = subprocess.run(args, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL,
                              timeout=timeout, env={**os.environ, 'LC_ALL': 'C'}, cwd='/', check=False)
        return done.returncode, done.stdout.decode(errors='replace').strip()
    except (OSError, subprocess.TimeoutExpired):
        return 127, ''


def age(stamp):
    """Seconds since an RFC 3339 UTC time such as Docker or the updater prints."""
    moment = datetime.strptime(stamp[:19], '%Y-%m-%dT%H:%M:%S').replace(tzinfo=timezone.utc)
    return time.time() - moment.timestamp()


def containers():
    found = {}
    for docker, place in ((['docker'], ''), (BRIDGE, ' (Staging)')):
        code, listed = run(*docker, 'ps', '-a', '--format', '{{.Names}}')
        if code:
            problems.append('Docker%s antwortet nicht' % place)
            continue
        for name in listed.split():
            code, raw = run(*docker, 'inspect', name)
            if not code:
                found[name] = (json.loads(raw)[0], docker)
    for name, required in EXPECTED.items():
        if name not in found:
            (problems if required else hints).append('%s fehlt' % name)
    for name, (data, docker) in sorted(found.items()):
        state = data['State']
        health = (state.get('Health') or {}).get('Status', '-')
        restarts = data.get('RestartCount', 0)
        running = state.get('Status') == 'running'
        print('  %-32s %s %s, Neustarts %s, seit %s' % (
            name, state.get('Status'), health, restarts, state.get('StartedAt', '')[:16]))
        if not running:
            (problems if EXPECTED.get(name) or STRICT.search(name) else hints).append('%s laeuft nicht' % name)
            continue
        if name.startswith('awin-') and health == '-':
            problems.append('%s hat keinen Healthcheck' % name)
        if health == 'unhealthy' or (health == 'starting' and age(state['StartedAt']) > 600):
            problems.append('%s ist %s' % (name, health))
        if restarts and age(state['StartedAt']) < DAYS * DAY:
            problems.append('%s wurde neu gestartet (%s)' % (name, restarts))
        errors(name, docker)
    return found


def errors(name, docker):
    _, text = run(*docker, 'logs', '--since', '%dh' % (24 * DAYS), name)
    kinds = {}
    for line in text.splitlines():
        match = ERROR_TYPE.match(line)
        if match:
            kinds[match.group(1)] = kinds.get(match.group(1), 0) + 1
    count = len(re.findall(r'\b(?:ERROR|CRITICAL)\b', text))
    if count or kinds:
        top = sorted(kinds.items(), key=lambda item: -item[1])[:4]
        parts = ['%d x %s' % (number, kind) for kind, number in top] + (['%d ERROR-Zeilen' % count] if count else [])
        print('    Fehler in %d Tagen: %s' % (DAYS, ', '.join(parts)))
        known = sum(number for kind, number in kinds.items() if number <= KNOWN_ERRORS.get((name, kind), 0))
        rest = max(count, sum(kinds.values()) - known)
        if rest > (0 if name in WATCHED else FLOOD):
            problems.append('Fehler im Log von %s' % name)
        else:
            hints.append('%s im Log von %s' % ('Fehler' if rest else 'nur bekannte Fehler', name))


def quick_check(path):
    try:
        link = sqlite3.connect('file:%s?mode=ro&immutable=1' % path, uri=True)
        state = link.execute('pragma quick_check').fetchone()[0]
        link.close()
        return state
    except sqlite3.Error:
        return 'FEHLER'


def gaps(files, name):
    """Report days without a backup since the last check; the newest file is judged on its own."""
    days = {match.group() for match in (re.search(r'\d{4}-\d\d-\d\d', os.path.basename(path)) for path in files) if match}
    today = datetime.now(timezone.utc)
    wanted = [(today - timedelta(days=back)).strftime('%Y-%m-%d') for back in range(1, DAYS)]
    missing = sorted(day for day in wanted if day not in days and days and day > min(days))
    if missing:
        problems.append('%s: Backup fehlt vom %s' % (name, ', '.join(missing)))


def awin_backup(found):
    """One file per UTC day, checked only once the live bot exists."""
    if AWIN_LIVE not in found:
        return  # Already reported as missing.
    files = sorted(glob.glob(AWIN_BACKUPS))
    if not files:
        # The first file can take a moment after the very first start.
        young = age(found[AWIN_LIVE][0]['Created']) < DAY
        (hints if young else problems).append('Awin: noch kein Backup')
        return
    newest, state, now = files[-1], quick_check(files[-1]), datetime.now(timezone.utc)
    day = os.path.basename(newest)[5:15]
    print('  Awin: neuestes vom %s, Pruefung %s, %d Dateien' % (day, state, len(files)))
    # Shortly after midnight UTC yesterday's file is still fine.
    if day < (now - timedelta(hours=2)).strftime('%Y-%m-%d'):
        problems.append('Awin: Backup von heute fehlt')
    if state != 'ok':
        problems.append('Awin: Backup ist nicht lesbar')
    gaps(files, 'Awin')


def backup():
    files = sorted(glob.glob(BACKUPS), key=os.path.getmtime)
    if not files:
        problems.append('kein Backup gefunden')
        return
    newest = files[-1]
    hours = (time.time() - os.path.getmtime(newest)) / 3600
    state = quick_check(newest)
    print('  GamerHQ: neuestes vor %.0f h, %.1f MB, Pruefung %s, %d Dateien' % (
        hours, os.path.getsize(newest) / 1e6, state, len(files)))
    if hours > 26:
        problems.append('Backup ist aelter als ein Tag')
    if state != 'ok':
        problems.append('Backup ist nicht lesbar')
    gaps(files, 'GamerHQ')
    if 'Result=success' not in run('systemctl', 'show', '-p', 'Result', 'gamerhq-backup.service')[1]:
        problems.append('Backup-Dienst meldet einen Fehler')


def staging_updates():
    code, raw = run('gamerhq-staging-auto-deploy', 'status')
    try:
        status = json.loads(raw)
    except ValueError:
        problems.append('Staging-Automatik antwortet nicht')
        return
    last = status.get('lastRun') or {}
    print('  %s, letzter Lauf %s, Stand %s' % (
        last.get('state'), str(last.get('time'))[:16], str(status.get('deployedCommit'))[:7]))
    if status.get('recoveryRequired'):
        problems.append('Staging-Automatik braucht Hilfe (recoveryRequired)')
    if status.get('failedCommit'):
        problems.append('Staging-Update fehlgeschlagen')
    if status.get('paused'):
        hints.append('Staging-Automatik ist pausiert')
    elif not last.get('time') or age(last['time']) > 3600:
        problems.append('Staging-Automatik lief seit einer Stunde nicht')


def numbers(path):
    try:
        with open(path) as source:
            return {row[0].rstrip(':'): int(row[1]) for row in map(str.split, source)
                    if len(row) > 1 and row[1].isdigit()}
    except OSError:
        return {}


def disk_growth(used):
    """Compare with last week's value from the command line, so that nothing is stored on the server."""
    if len(sys.argv) < 2 or not sys.argv[1].isdigit():
        hints.append('Plattenwert der Vorwoche fehlt')
        return
    before = int(sys.argv[1])
    grown = used - before
    print('  Platte: Vorwoche %d %%, jetzt %.0f %%' % (before, used))
    if grown > DISK_GROWTH:
        hints.append('Platte waechst stark: %d auf %.0f %%' % (before, used))
        if used <= DISK_LIMIT < used + grown:
            problems.append('Platte waere bei diesem Tempo in einer Woche fast voll')


def resources():
    memory, load, cores = numbers('/proc/meminfo'), os.getloadavg(), os.cpu_count()
    free, disk = memory['MemAvailable'] // 1024, shutil.disk_usage('/')
    used = 100 * disk.used / (disk.used + disk.free)
    print('  Last %.2f/%.2f/%.2f bei %d Kernen, RAM frei nutzbar %d MB, Platte %.0f %% belegt (%d GB frei)' % (
        *load, cores, free, used, disk.free // 1024 ** 3))
    if load[2] > cores:
        problems.append('Last zu hoch')
    if free < 800:
        problems.append('RAM knapp')
    if used > DISK_LIMIT:
        problems.append('Platte fast voll')
    disk_growth(used)
    stat, events = numbers(STAGING_CGROUP + 'memory.stat'), numbers(STAGING_CGROUP + 'memory.events')
    if not stat:
        hints.append('Speicherwerte von Staging nicht lesbar')
    else:
        anon, kills = stat.get('anon', 0) // 1024 ** 2, events.get('oom_kill', 0)
        print('  Staging: anon %d MB von 1024, oom_kill %d seit dem Start' % (anon, kills))
        if anon > 850:
            problems.append('Speicher von Staging knapp')
        if kills:
            hints.append('oom_kill bei Staging seit dem Start: %d' % kills)
    _, kernel = run('journalctl', '-k', '--since', '-%d days' % DAYS, '--no-pager')
    if re.search(r'out of memory|oom-kill', kernel, re.I):
        problems.append('Speicher ging in den letzten %d Tagen aus (OOM)' % DAYS)


def system(found):
    code, listed = run('systemctl', '--failed', '--no-legend', '--plain')
    failed = [line.split()[0] for line in listed.splitlines() if line.strip()] if not code else ['Abfrage']
    failed = [unit for unit in failed if not unit.startswith(KNOWN_FAILED_UNITS)]
    if failed:
        problems.append('Dienst fehlgeschlagen: ' + ', '.join(failed))
    ssh = run('sshd', '-T')[1]
    if 'passwordauthentication no' not in ssh:
        problems.append('SSH erlaubt Passwoerter')
    for unit in ('fail2ban', 'firewalld'):
        if run('systemctl', 'is-active', unit)[1] != 'active':
            problems.append('%s laeuft nicht' % unit)
    public = 'gamerhq-web-caddy' in found
    allowed = OPEN_SERVICES | ({'http', 'https', 'http3'} if public else set())
    extra = set(run('firewall-cmd', '--list-services')[1].split()) - allowed
    ports = set(run('firewall-cmd', '--list-ports')[1].split())
    # Ports published by Docker bypass firewalld, so look at the listeners too.
    for line in run('ss', '-tulnpH')[1].splitlines():
        row = line.split()
        if len(row) < 7 or not re.search(r'docker-proxy|rootlesskit|slirp4netns|rootlessport', row[6]):
            continue
        address, port = row[4].rsplit(':', 1)
        if not address.strip('[]').startswith(('127.', '::1')):
            ports.add('%s/%s' % (port, row[0]))
    web = ports & {'80/tcp', '443/tcp', '443/udp'} if public else set()
    ports -= web
    if extra or ports:
        problems.append('unerwartet offen: ' + ', '.join(sorted(extra | ports)))
    if run('getenforce')[1] != 'Enforcing':
        problems.append('SELinux ist nicht aktiv')
    if run('timedatectl', 'show', '-p', 'NTPSynchronized', '--value')[1] != 'yes':
        problems.append('Uhrzeit nicht synchron')
    print('  SSH nur mit Schluessel: %s, von aussen offen: %s' % (
        'ja' if 'passwordauthentication no' in ssh else 'NEIN', ', '.join(sorted({'ssh'} | web | extra | ports))))
    code, advisories = run('dnf', '-q', 'updateinfo', 'list', '--security', timeout=120)
    if code:
        hints.append('Updates konnten nicht abgefragt werden')
    else:
        packages = {line.split()[-1] for line in advisories.splitlines() if len(line.split()) >= 3}
        print('  Sicherheitsupdates offen: %d' % len(packages))
        if packages:
            hints.append('%d Sicherheitsupdates offen' % len(packages))
    with open('/proc/uptime') as source:
        if float(source.read().split()[0]) < DAYS * DAY:
            hints.append('Server wurde in den letzten %d Tagen neu gestartet' % DAYS)


def section(name, action, *args):
    """One failing section is itself a finding and never hides the others."""
    print(name)
    try:
        return action(*args)
    except Exception as error:
        problems.append('%s nicht pruefbar (%s)' % (name.capitalize(), type(error).__name__))
        return None


def main():
    if os.geteuid():
        raise SystemExit('Bitte als root ausfuehren.')
    print('== WOCHEN-CHECK %s' % time.strftime('%d.%m.%Y %H:%M %Z'))
    found = section('CONTAINER', containers) or {}
    section('BACKUP', backup)
    section('BACKUP AWIN', awin_backup, found)
    section('STAGING-AUTOMATIK', staging_updates)
    section('AUSLASTUNG', resources)
    section('SYSTEM', system, found)
    print('HINWEISE: ' + ('; '.join(hints) or 'keine'))
    print('ERGEBNIS: ' + ('PRUEFEN: ' + '; '.join(problems) if problems else 'ALLES_OK'))


if __name__ == '__main__':
    main()
