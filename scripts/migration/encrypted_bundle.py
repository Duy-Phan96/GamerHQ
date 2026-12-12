#!/usr/bin/env python3
"""Explicit verified-file encrypted bundle rehearsal, not a live-service exporter."""
import argparse
import getpass
import hashlib
import io
import json
import os
from pathlib import Path
import re
import shutil
import stat
import subprocess
import tarfile
import tempfile

ROOT=Path("/root/gamerhq-migration")
NAME=re.compile(r"[a-zA-Z0-9][a-zA-Z0-9_.-]{0,100}")
HASH=re.compile(r"[a-f0-9]{64}")

def digest(stream):
    h=hashlib.sha256()
    for chunk in iter(lambda:stream.read(1024*1024),b""):
        h.update(chunk)
    return h.hexdigest()

def filehash(path):
    with path.open("rb") as f:
        return digest(f)

def regular(path):
    s=path.lstat()
    if not stat.S_ISREG(s.st_mode):
        raise ValueError("not a regular file")
    return s

def safe_dir():
    s=ROOT.lstat()
    if not stat.S_ISDIR(s.st_mode) or s.st_uid!=0 or stat.S_IMODE(s.st_mode)!=0o700:
        raise ValueError("unsafe private directory")

def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--file",nargs=3,action="append",required=True,
                        metavar=("BUNDLE_NAME","SOURCE","EXPECTED_SHA256"))
    args=parser.parse_args()
    os.umask(0o077)
    phase="preflight"
    if os.geteuid()!=0:
        return 2
    try:
        safe_dir()
        gpg=shutil.which("gpg")
        if not gpg:
            raise ValueError("gpg missing")
        entries={}
        total=0
        for name,source,expected in args.file:
            if not NAME.fullmatch(name) or name=="manifest.json" or name in entries or not HASH.fullmatch(expected):
                raise ValueError("invalid or duplicate entry")
            path=Path(source)
            if not path.is_absolute():
                raise ValueError("absolute path required")
            resolved=path.resolve(strict=True)
            if resolved!=path or not any(p in resolved.parents for p in (ROOT,Path("/opt/gamerhq/backups"))):
                raise ValueError("source outside approved roots or symlinked")
            s=regular(path)
            total+=s.st_size
            entries[name]=(path,expected,s.st_size)
        if shutil.disk_usage(ROOT).free < max(256*1024*1024,total*4+32*1024*1024):
            raise ValueError("insufficient free space")
        phase="passphrase"
        pw=getpass.getpass("Bundle passphrase (keep it separately, do not paste into chat): ")
        if len(pw)<16 or "\n" in pw or "\r" in pw or pw!=getpass.getpass("Repeat passphrase: "):
            raise ValueError("passphrase mismatch or too short")
        password=(pw+"\n").encode()
        del pw
        # The plaintext archive is temporary, root-private, and never sent off-host.
        # This is not a secure erase guarantee; snapshots themselves remain on disk.
        phase="archive"
        with tempfile.TemporaryDirectory(prefix="bundle-work-",dir=ROOT) as td:
            work=Path(td)
            home=work/"gnupg"
            home.mkdir(mode=0o700)
            plain=work/"bundle.tar"
            manifest={"schemaVersion":1,"purpose":"preliminary-rehearsal",
                      "finalExport":False,"files":{}}
            with tarfile.open(plain,"w") as tar:
                for name,(path,expected,size) in sorted(entries.items()):
                    with path.open("rb") as f:
                        if digest(f)!=expected or os.fstat(f.fileno()).st_size!=size:
                            raise ValueError("source digest mismatch")
                        f.seek(0)
                        ti=tarfile.TarInfo(name)
                        ti.size=size
                        ti.mode=0o600
                        tar.addfile(ti,f)
                    manifest["files"][name]={"sha256":expected,"bytes":size}
                raw=(json.dumps(manifest,sort_keys=True,indent=2)+"\n").encode()
                ti=tarfile.TarInfo("manifest.json")
                ti.size=len(raw)
                ti.mode=0o600
                tar.addfile(ti,io.BytesIO(raw))
            phase="encrypt"
            encrypted=work/"bundle.tar.gpg"
            common=[gpg,"--no-options","--homedir",str(home),"--batch","--no-tty",
                    "--pinentry-mode","loopback","--passphrase-fd","0"]
            subprocess.run(common+["--symmetric","--cipher-algo","AES256",
                           "--compress-algo","none","--output",str(encrypted),str(plain)],
                           input=password,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,check=True,timeout=300)
            phase="decrypt_verify"
            restored=work/"restored.tar"
            subprocess.run(common+["--output",str(restored),"--decrypt",str(encrypted)],
                           input=password,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,check=True,timeout=300)
            del password
            if filehash(plain)!=filehash(restored):
                raise ValueError("archive round-trip mismatch")
            with tarfile.open(restored,"r:") as tar:
                members=tar.getmembers()
                if len(members)!=len(entries)+1 or {m.name for m in members}!=set(entries)|{"manifest.json"}:
                    raise ValueError("unexpected archive inventory")
                if any(not m.isfile() for m in members):
                    raise ValueError("unexpected archive member type")
                if json.load(tar.extractfile("manifest.json"))!=manifest:
                    raise ValueError("manifest mismatch")
                for name,(_,expected,size) in entries.items():
                    m=tar.getmember(name)
                    if m.size!=size or digest(tar.extractfile(m))!=expected:
                        raise ValueError("payload digest mismatch")
            phase="publish_local"
            # New file only; no replacement and no external transfer.
            fd,out=tempfile.mkstemp(prefix="verified-rehearsal-",suffix=".tar.gpg",dir=ROOT)
            try:
                with os.fdopen(fd,"wb") as target, encrypted.open("rb") as source:
                    shutil.copyfileobj(source,target)
                    target.flush()
                    os.fsync(target.fileno())
                if filehash(Path(out))!=filehash(encrypted):
                    raise ValueError("ciphertext copy mismatch")
            except Exception:
                Path(out).unlink(missing_ok=True)
                raise
            print(json.dumps({"state":"ENCRYPTED_REHEARSAL_BUNDLE_PASS","file":out,
                              "sha256":filehash(Path(out)),"bytes":Path(out).stat().st_size,
                              "payloadFiles":len(entries),"encryption":"OpenPGP AES256",
                              "archiveRoundTrip":"PASS","manifestPayloadParity":"PASS",
                              "offHostVerified":False,"finalExport":False,"exportReady":False,
                              "productionChanged":False},indent=2))
        return 0
    except (OSError,ValueError,TypeError,tarfile.TarError,subprocess.SubprocessError,EOFError):
        print(json.dumps({"state":"ENCRYPTED_REHEARSAL_INCOMPLETE","phase":phase,
                          "exportReady":False,"productionChanged":False}))
        return 1

if __name__=="__main__":
    raise SystemExit(main())
