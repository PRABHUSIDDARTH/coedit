#!/usr/bin/env python3
"""The off-VM copy of a backup: one encrypted archive (database dumps and uploaded files) in an
S3-compatible bucket such as Cloudflare R2 or Backblaze B2. Standard library and gpg only.
backup.sh and restore.sh call it; you normally do not.

  offsite.py check                 are the settings complete?
  offsite.py pack --out A --stamp S --require KEYS DUMP...   < tar of the uploads directory
  offsite.py ship A --stamp S      upload, verify the size, then apply the retention
  offsite.py list                  the backups in the bucket
  offsite.py fetch NAME|latest FILE
  offsite.py open A NEW_DIR        decrypt and unpack into a new directory

Settings come from the environment (deploy/prod/backup.env.example). The encryption key and the
S3 secret are never printed, never passed as arguments and never put in a child's environment.
The archive does NOT contain deploy/prod/.env.
"""

from __future__ import annotations

import argparse
import contextlib
import hashlib
import hmac
import http.client
import io
import json
import os
import re
import shutil
import subprocess
import sys
import tarfile
import tempfile
import time
import xml.etree.ElementTree as ET
from collections.abc import Iterator
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import IO
from urllib.parse import quote, urlsplit

#: one PUT only: R2 and B2 take about 5 GB in a single upload, and multipart is not implemented
MAX_PUT_BYTES = 4_900_000_000
ATTEMPTS = 3
RETRY_SECONDS = 10
CHUNK = 1024 * 1024
MIN_KEY_CHARS = 32

_NAME = re.compile(r"coedit-backup-(\d{8}T\d{6}Z)\.tar\.gpg")
_STAMP = re.compile(r"\d{8}T\d{6}Z")
_UPLOAD = re.compile(r"([0-9a-f]{2})/(\1[0-9a-f]{62})")
_DUMP = re.compile(r"(coedit|nexuscloud)-\d{8}T\d{6}Z\.dump")


class OffsiteError(Exception):
    """The message is safe to print: it never holds a key, a signature or a server's reply."""


# --- settings -------------------------------------------------------------------------------


@dataclass(frozen=True, repr=False)  # repr=False: printing one must not print the secrets
class Config:
    endpoint: str
    bucket: str
    region: str
    prefix: str
    key_id: str
    secret: str
    passphrase: str
    keep_days: int
    keep_min: int


def _positive(name: str, default: str) -> int:
    raw = os.environ.get(name) or default
    if not raw.isdigit() or int(raw) < 1:
        raise OffsiteError(f"{name} must be a whole number, 1 or more")
    return int(raw)


def passphrase_from_env() -> str:
    value = os.environ.get("BACKUP_ENCRYPTION_KEY", "")
    # gpg reads one line: a line break would silently shorten the key
    if len(value) < MIN_KEY_CHARS or "\n" in value or "\r" in value:
        raise OffsiteError(
            f"BACKUP_ENCRYPTION_KEY must be set: at least {MIN_KEY_CHARS} characters on one line"
        )
    return value


def load_config() -> Config:
    names = ("ENDPOINT", "BUCKET", "ACCESS_KEY_ID", "SECRET_ACCESS_KEY")
    missing = [f"BACKUP_S3_{n}" for n in names if not os.environ.get(f"BACKUP_S3_{n}")]
    if missing:
        raise OffsiteError(f"not set: {', '.join(missing)}")
    endpoint = os.environ["BACKUP_S3_ENDPOINT"].rstrip("/")
    parts = urlsplit(endpoint)
    loopback = parts.hostname in ("127.0.0.1", "localhost", "::1")
    if (
        not parts.hostname
        or parts.username
        or parts.path
        or parts.query
        or not (parts.scheme == "https" or (parts.scheme == "http" and loopback))
    ):
        raise OffsiteError("BACKUP_S3_ENDPOINT must be https://host, with no path or login")
    prefix = os.environ.get("BACKUP_S3_PREFIX", "coedit/")
    if not re.fullmatch(r"[A-Za-z0-9._/-]*", prefix):
        raise OffsiteError("BACKUP_S3_PREFIX may hold letters, digits, '.', '_', '-' and '/'")
    return Config(
        endpoint=endpoint,
        bucket=os.environ["BACKUP_S3_BUCKET"],
        region=os.environ.get("BACKUP_S3_REGION") or "auto",
        prefix=prefix,
        key_id=os.environ["BACKUP_S3_ACCESS_KEY_ID"],
        secret=os.environ["BACKUP_S3_SECRET_ACCESS_KEY"],
        passphrase=passphrase_from_env(),
        keep_days=_positive("BACKUP_REMOTE_KEEP_DAYS", "7"),
        keep_min=_positive("BACKUP_REMOTE_KEEP_MIN", "3"),
    )


# --- S3 (AWS Signature Version 4) -----------------------------------------------------------


def sign(
    method: str,
    host: str,
    path: str,
    query: dict[str, str],
    headers: dict[str, str],
    payload_sha256: str,
    when: datetime,
    region: str,
    key_id: str,
    secret: str,
) -> dict[str, str]:
    """`headers` plus those that make the request a signed one."""
    stamp = when.strftime("%Y%m%dT%H%M%SZ")
    day = stamp[:8]
    added = {"x-amz-content-sha256": payload_sha256, "x-amz-date": stamp}
    signed = {k.lower(): v.strip() for k, v in {**headers, **added, "host": host}.items()}
    names = ";".join(sorted(signed))
    request = "\n".join(
        [
            method,
            quote(path, safe="/-_.~"),
            "&".join(
                f"{quote(k, safe='-_.~')}={quote(v, safe='-_.~')}" for k, v in sorted(query.items())
            ),
            "".join(f"{k}:{signed[k]}\n" for k in sorted(signed)),
            names,
            payload_sha256,
        ]
    )
    scope = f"{day}/{region}/s3/aws4_request"
    to_sign = "\n".join(
        ["AWS4-HMAC-SHA256", stamp, scope, hashlib.sha256(request.encode()).hexdigest()]
    )
    key = ("AWS4" + secret).encode()
    for part in (day, region, "s3", "aws4_request"):
        key = hmac.new(key, part.encode(), hashlib.sha256).digest()
    signature = hmac.new(key, to_sign.encode(), hashlib.sha256).hexdigest()
    return {
        **headers,
        **added,
        "Authorization": f"AWS4-HMAC-SHA256 Credential={key_id}/{scope},"
        f"SignedHeaders={names},Signature={signature}",
    }


class Bucket:
    """The few calls needed, path style (https://host/bucket/key). Redirects are not followed:
    one could carry the signed headers elsewhere."""

    def __init__(self, config: Config) -> None:
        self.c = config

    def _once(self, method, key, query, body_path, sink) -> tuple[int, dict, bytes]:
        parts = urlsplit(self.c.endpoint)
        path = f"/{self.c.bucket}/{key}" if key else f"/{self.c.bucket}"
        digest, size = hashlib.sha256(), 0
        if body_path:
            with open(body_path, "rb") as handle:
                while chunk := handle.read(CHUNK):
                    digest.update(chunk)
                    size += len(chunk)
        headers = sign(
            method, parts.netloc, path, query, {}, digest.hexdigest(), datetime.now(UTC),
            self.c.region, self.c.key_id, self.c.secret,
        )
        headers["Host"] = parts.netloc
        if method == "PUT":
            headers["Content-Length"] = str(size)
        url = quote(path, safe="/-_.~")
        if query:
            url += "?" + "&".join(
                f"{quote(k, safe='-_.~')}={quote(v, safe='-_.~')}" for k, v in sorted(query.items())
            )
        kind = http.client.HTTPSConnection if parts.scheme == "https" else http.client.HTTPConnection
        connection = kind(parts.netloc, timeout=300)
        try:
            with open(body_path, "rb") if body_path else contextlib.nullcontext() as body:
                connection.request(method, url, body=body, headers=headers)
            response = connection.getresponse()
            found = {k.lower(): v for k, v in response.getheaders()}
            if sink and response.status == 200:
                with open(sink, "wb") as out:
                    shutil.copyfileobj(response, out, CHUNK)
                if str(os.path.getsize(sink)) != found.get("content-length"):
                    raise OSError("short download")
                return response.status, found, b""
            data = b"" if method == "HEAD" else response.read(10_000_000)
            return response.status, found, data
        finally:
            connection.close()

    def call(self, method, key="", *, query=None, body_path=None, sink=None, what="request"):
        for attempt in range(1, ATTEMPTS + 1):
            try:
                status, headers, data = self._once(method, key, query or {}, body_path, sink)
            except (OSError, http.client.HTTPException) as exc:
                problem = f"{what} failed ({type(exc).__name__})"
            else:
                if 200 <= status < 300:
                    return headers, data
                # the status and the service's short error code, never the rest of its reply
                code = re.search(rb"<Code>([A-Za-z0-9]{1,60})</Code>", data)
                problem = f"{what} refused: {status} {code[1].decode() if code else ''}".rstrip()
                if status < 500:
                    break
            if attempt < ATTEMPTS:
                time.sleep(RETRY_SECONDS)
        raise OffsiteError(problem)

    def backups(self) -> list[tuple[str, datetime, int]]:
        """(name, time taken, size) of our archives under the prefix, oldest first."""
        found, token, asked = [], "", set()
        while True:
            query = {"list-type": "2", "prefix": f"{self.c.prefix}coedit-backup-"}
            if token:
                query["continuation-token"] = token
            _, data = self.call("GET", query=query, what="listing the bucket")
            root = ET.fromstring(data)  # noqa: S314  (the bucket's own reply; no DTD is used)
            space = root.tag.partition("}")[0] + "}" if root.tag.startswith("{") else ""
            for item in root.iter(f"{space}Contents"):
                name = item.findtext(f"{space}Key", "").removeprefix(self.c.prefix)
                if match := _NAME.fullmatch(name):
                    taken = datetime.strptime(match[1], "%Y%m%dT%H%M%SZ").replace(tzinfo=UTC)
                    found.append((name, taken, int(item.findtext(f"{space}Size", "0"))))
            if root.findtext(f"{space}IsTruncated") != "true":
                return sorted(found, key=lambda b: b[1])
            token = root.findtext(f"{space}NextContinuationToken", "")
            if not token or token in asked:  # no way on, or round in a circle
                raise OffsiteError("the bucket's listing was cut off or does not end")
            asked.add(token)


# --- encryption (gpg, symmetric AES-256) ----------------------------------------------------


@contextlib.contextmanager
def _gpg(passphrase: str, args: list[str], **streams: object) -> Iterator[subprocess.Popen]:
    """gpg with the key on a pipe, its own empty home and none of our settings."""
    with tempfile.TemporaryDirectory(prefix="coedit-gpg-") as home:
        read_end, write_end = os.pipe()
        os.write(write_end, passphrase.encode() + b"\n")
        os.close(write_end)
        env = {k: v for k, v in os.environ.items() if not k.startswith("BACKUP_")}
        command = [
            os.environ.get("GPG", "gpg"), "--batch", "--no-tty", "--quiet", "--homedir", home,
            "--pinentry-mode", "loopback", "--passphrase-fd", str(read_end),
            # without this the agent could answer a later, wrong key with a remembered right one
            "--no-symkey-cache", *args,
        ]
        try:
            process = subprocess.Popen(  # noqa: S603
                command, env=env, pass_fds=(read_end,), stderr=subprocess.DEVNULL, **streams
            )
        finally:
            os.close(read_end)
        try:
            yield process
        finally:
            if process.poll() is None:
                process.kill()
                process.wait()
            subprocess.run(  # noqa: S603
                ["gpgconf", "--homedir", home, "--kill", "all"],  # noqa: S607
                env=env, capture_output=True, check=False,
            )


@contextlib.contextmanager
def gpg_encrypt(passphrase: str, target: Path) -> Iterator[IO[bytes]]:
    """A stream; what is written to it lands in `target`, encrypted."""
    args = ["--symmetric", "--cipher-algo", "AES256", "--s2k-digest-algo", "SHA512",
            "--s2k-mode", "3", "--compress-algo", "none"]
    descriptor = os.open(target, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(descriptor, "wb") as out:
        with _gpg(passphrase, args, stdin=subprocess.PIPE, stdout=out) as process:
            yield process.stdin
            process.stdin.close()
            if process.wait() != 0:
                raise OffsiteError("gpg could not encrypt the archive")


# --- the archive ----------------------------------------------------------------------------


class _Hashing(io.RawIOBase):
    def __init__(self, inner: IO[bytes]) -> None:
        self.inner, self.sha256 = inner, hashlib.sha256()

    def read(self, size: int = -1) -> bytes:
        data = self.inner.read(size)
        self.sha256.update(data)
        return data


def pack(
    out: Path, stamp: str, required: set[str], dumps: list[Path], uploads: IO[bytes],
    passphrase: str,
) -> dict:
    """Write the encrypted archive: db/, uploads/ and a manifest, which comes last and so says
    that the archive is whole. `uploads` is a tar stream of the uploads directory; no
    unencrypted copy of it is written anywhere. `required` are the upload keys the database
    referred to before the stream was read: all of them must be in it."""
    seen: set[str] = set()
    skipped = 0
    manifest: dict = {"stamp": stamp, "databases": {}}
    try:
        with gpg_encrypt(passphrase, out) as sink, tarfile.open(fileobj=sink, mode="w|") as tar:
            for dump in dumps:
                if not _DUMP.fullmatch(dump.name):
                    raise OffsiteError(f"not a dump written by backup.sh: {dump.name}")
                with dump.open("rb") as handle:
                    hashing = _Hashing(handle)
                    info = tarfile.TarInfo(f"db/{dump.name}")
                    info.size, info.mode = dump.stat().st_size, 0o600
                    tar.addfile(info, hashing)
                manifest["databases"][dump.name] = hashing.sha256.hexdigest()
            with tarfile.open(fileobj=uploads, mode="r|") as source:
                for member in source:
                    name = member.name.removeprefix("./")
                    if member.isdir() or name.startswith("tmp/"):  # tmp/: uploads in progress
                        continue
                    match = _UPLOAD.fullmatch(name)
                    if not (member.isfile() and match):
                        skipped += 1
                        continue
                    info = tarfile.TarInfo(f"uploads/{name}")
                    info.size, info.mode, info.mtime = member.size, 0o644, member.mtime
                    tar.addfile(info, source.extractfile(member))
                    seen.add(match[2])
            while uploads.read(CHUNK):  # the tar writing the stream must be able to finish
                pass
            if missing := required - seen:
                raise OffsiteError(
                    f"{len(missing)} uploaded file(s) that the database refers to are missing "
                    f"from the uploads directory: no off-VM copy was made"
                )
            manifest["uploads"] = len(seen)
            body = json.dumps(manifest).encode()
            info = tarfile.TarInfo("manifest.json")
            info.size = len(body)
            tar.addfile(info, io.BytesIO(body))
    except BaseException:
        out.unlink(missing_ok=True)
        raise
    return {"uploads": len(seen), "skipped": skipped}


def _allowed(name: str) -> bool:
    if name == "manifest.json":
        return True
    folder, _, rest = name.partition("/")
    pattern = {"db": _DUMP, "uploads": _UPLOAD}.get(folder)
    return bool(pattern and pattern.fullmatch(rest))


def open_archive(archive: Path, into: Path, passphrase: str) -> dict:
    """Decrypt and unpack into the new directory `into`. Nothing appears there unless gpg says
    the whole archive was encrypted with this key and is unchanged."""
    if into.exists() and (not into.is_dir() or any(into.iterdir())):
        raise OffsiteError(f"{into} exists and is not empty: choose a new directory")
    staging = Path(tempfile.mkdtemp(prefix=f".{into.name}.partial-", dir=into.parent))
    bad = "cannot open the archive: wrong key, or it is damaged or not one of ours"
    try:
        with tempfile.TemporaryDirectory(prefix="coedit-status-") as notes:
            status = Path(notes) / "status"
            args = ["--status-file", str(status), "--decrypt", str(archive)]
            with _gpg(passphrase, args, stdout=subprocess.PIPE) as process:
                try:
                    with tarfile.open(fileobj=process.stdout, mode="r|") as tar:
                        for member in tar:
                            if not (member.isfile() and _allowed(member.name)):
                                raise OffsiteError(f"{bad} (unexpected entry)")
                            target = staging / member.name
                            target.parent.mkdir(parents=True, exist_ok=True)
                            with target.open("xb") as handle:
                                shutil.copyfileobj(tar.extractfile(member), handle, CHUNK)
                    while process.stdout.read(CHUNK):
                        pass
                except tarfile.TarError:
                    raise OffsiteError(bad) from None
                finished = process.wait()
            words = status.read_text(errors="replace") if status.exists() else ""
        # gpg also "decrypts" a message that was never encrypted: ask for both of these
        if finished != 0 or "DECRYPTION_OKAY" not in words or "GOODMDC" not in words:
            raise OffsiteError(bad)
        try:
            manifest = json.loads((staging / "manifest.json").read_text())
            for name, wanted in manifest["databases"].items():
                data = (staging / "db" / name).read_bytes()
                if hashlib.sha256(data).hexdigest() != wanted:
                    raise OffsiteError(f"{bad} (a dump does not match)")
            count = sum(p.is_file() for p in (staging / "uploads").rglob("*"))
            if count != manifest["uploads"]:
                raise OffsiteError(f"{bad} (uploads are missing)")
        except (OSError, ValueError, KeyError, TypeError):
            raise OffsiteError(f"{bad} (no complete manifest)") from None
        (staging / "uploads").mkdir(exist_ok=True)
        if into.exists():
            into.rmdir()
        staging.rename(into)
        return manifest
    finally:
        shutil.rmtree(staging, ignore_errors=True)


# --- upload and retention -------------------------------------------------------------------


def ship(config: Config, archive: Path, stamp: str) -> None:
    if not _STAMP.fullmatch(stamp):
        raise OffsiteError("--stamp must look like 20261201T021700Z")
    size = archive.stat().st_size
    if size > MAX_PUT_BYTES:
        raise OffsiteError(
            f"the archive is too large for one upload ({size} bytes, limit {MAX_PUT_BYTES}): "
            "no off-VM copy was made"
        )
    bucket = Bucket(config)
    name = f"coedit-backup-{stamp}.tar.gpg"
    bucket.call("PUT", config.prefix + name, body_path=archive, what="upload")
    headers, _ = bucket.call("HEAD", config.prefix + name, what="checking the upload")
    if headers.get("content-length") != str(size):
        raise OffsiteError("the bucket holds a different size than was sent")
    print(f"offsite: uploaded {name} ({size} bytes)")
    prune(bucket, name)


def prune(bucket: Bucket, just_uploaded: str) -> None:
    """Only after a good upload. The newest `keep_min` stay however old they are, so a job that
    stopped working for weeks does not leave an empty bucket."""
    found = bucket.backups()
    if just_uploaded not in [name for name, _, _ in found]:
        raise OffsiteError("the new backup is not in the bucket's listing: nothing was removed")
    cutoff = datetime.now(UTC) - timedelta(days=bucket.c.keep_days)
    for name, taken, _ in found[: -bucket.c.keep_min]:
        if taken < cutoff and name != just_uploaded:
            bucket.call("DELETE", bucket.c.prefix + name, what="removing an old backup")
            print(f"offsite: removed {name} (older than {bucket.c.keep_days} days)")


def main(argv: list[str] | None = None, stdin: IO[bytes] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="offsite.py", description=__doc__.splitlines()[0])
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("check")
    packing = commands.add_parser("pack")
    packing.add_argument("--out", type=Path, required=True)
    packing.add_argument("--stamp", required=True)
    packing.add_argument("--require", type=Path, required=True)
    packing.add_argument("dumps", type=Path, nargs="+")
    shipping = commands.add_parser("ship")
    shipping.add_argument("archive", type=Path)
    shipping.add_argument("--stamp", required=True)
    commands.add_parser("list")
    fetching = commands.add_parser("fetch")
    fetching.add_argument("name")
    fetching.add_argument("file", type=Path)
    opening = commands.add_parser("open")
    opening.add_argument("archive", type=Path)
    opening.add_argument("into", type=Path)
    args = parser.parse_args(argv)
    try:
        if args.command == "open":  # needs the key only: restoring must not need the bucket
            manifest = open_archive(args.archive, args.into, passphrase_from_env())
            print(f"offsite: opened into {args.into}: {len(manifest['databases'])} dump(s), "
                  f"{manifest['uploads']} upload(s), taken {manifest['stamp']}")
            return 0
        config = load_config()
        if args.command == "check":
            if not shutil.which(os.environ.get("GPG", "gpg")):
                raise OffsiteError("gpg is not installed")
        elif args.command == "pack":
            required = set(args.require.read_text().split())
            got = pack(args.out, args.stamp, required, args.dumps,
                       stdin or sys.stdin.buffer, config.passphrase)
            print(f"offsite: encrypted {len(args.dumps)} dump(s) and {got['uploads']} upload(s)")
            if got["skipped"]:
                print(f"offsite: WARNING: left out {got['skipped']} entry(ies) that are not "
                      "uploaded files")
        elif args.command == "ship":
            ship(config, args.archive, args.stamp)
        elif args.command == "list":
            for name, _, size in Bucket(config).backups():
                print(f"{name} {size}")
        else:
            bucket = Bucket(config)
            name = args.name
            if name == "latest":
                found = bucket.backups()
                if not found:
                    raise OffsiteError("the bucket holds no backup under this prefix")
                name = found[-1][0]
            if not _NAME.fullmatch(name):
                raise OffsiteError("not a backup name (see: offsite.py list)")
            if args.file.exists():
                raise OffsiteError(f"{args.file} already exists")
            partial = args.file.with_name(args.file.name + ".partial")
            try:
                os.close(os.open(partial, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600))
                bucket.call("GET", config.prefix + name, sink=partial, what="download")
                partial.rename(args.file)
            finally:
                partial.unlink(missing_ok=True)
            print(f"offsite: fetched {name}")
        return 0
    except OffsiteError as exc:
        print(f"offsite: {exc}", file=sys.stderr)
    except Exception as exc:  # noqa: BLE001  (a message or traceback could quote a secret)
        print(f"offsite: unexpected error ({type(exc).__name__})", file=sys.stderr)
    return 1


if __name__ == "__main__":
    sys.exit(main())
