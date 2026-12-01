"""offsite.py: signing, the S3 client, the encrypted archive and retention. The bucket is a
mock on loopback (mock_s3.py); gpg is the real local one. Nothing leaves this machine.

    python3 -m unittest discover -s deploy/prod/tests -p 'test_*.py'
"""

import contextlib
import hashlib
import io
import json
import os
import shutil
import stat
import subprocess
import sys
import tarfile
import tempfile
import unittest
from datetime import UTC, datetime, timedelta
from pathlib import Path
from unittest import mock

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE), str(HERE.parent / "scripts")]
import offsite  # noqa: E402
from mock_s3 import BUCKET, KEY_ID, REGION, SECRET, MockS3  # noqa: E402

PASSPHRASE = "backup-passphrase-SENTINEL-0123456789abcdef"
STAMP = "20261201T021700Z"
BLOB_A, BLOB_B = "a1" + "0" * 62, "b2" + "1" * 62


def uploads_tar(files: dict[str, bytes], links: dict[str, str] | None = None) -> io.BytesIO:
    """What `tar -C /data/blobs -cf - .` writes."""
    out = io.BytesIO()
    with tarfile.open(fileobj=out, mode="w") as tar:
        for name, data in files.items():
            info = tarfile.TarInfo("./" + name)
            info.size = len(data)
            tar.addfile(info, io.BytesIO(data))
        for name, target in (links or {}).items():
            info = tarfile.TarInfo("./" + name)
            info.type, info.linkname = tarfile.SYMTYPE, target
            tar.addfile(info)
    out.seek(0)
    return out


class Signing(unittest.TestCase):
    """AWS's published SigV4 examples for S3 ("Signature Calculations ... Authorization
    Header"): the keys are the documentation's own example keys."""

    KEY = "AKIAIOSFODNN7EXAMPLE"  # fake-secret-ok
    SECRET = "wJalrXUtnFEMI/K7MDENG/bPxRfiCYEXAMPLEKEY"  # fake-secret-ok
    EMPTY = "e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855"
    WHEN = datetime(2013, 5, 24, tzinfo=UTC)

    def signature(self, method, path, query, headers, payload) -> str:
        signed = offsite.sign(
            method, "examplebucket.s3.amazonaws.com", path, query, headers, payload,
            self.WHEN, "us-east-1", self.KEY, self.SECRET,
        )
        return signed["Authorization"].rsplit("Signature=", 1)[1]

    def test_get_object(self) -> None:
        self.assertEqual(
            self.signature("GET", "/test.txt", {}, {"Range": "bytes=0-9"}, self.EMPTY),
            "f0e8bdb87c964420e857bd35b5d6ed310bd44f0170aba48dd91039c6036bdb41",
        )

    def test_list_objects(self) -> None:
        self.assertEqual(
            self.signature("GET", "/", {"max-keys": "2", "prefix": "J"}, {}, self.EMPTY),
            "34b48302e7b5fa45bde8084f4b7868a86f0a534bc59db6670ed5711ef69dc6f7",
        )

    def test_bucket_lifecycle(self) -> None:
        self.assertEqual(
            self.signature("GET", "/", {"lifecycle": ""}, {}, self.EMPTY),
            "fea454ca298b7da1c68078a5d1bdbfbbe0d65c699e0f91ac7a200a0136783543",
        )


class Case(unittest.TestCase):
    def setUp(self) -> None:
        self.dir = Path(tempfile.mkdtemp(prefix="offsite-test-"))
        self.addCleanup(shutil.rmtree, self.dir)
        self.bucket = MockS3(page_size=2).start()
        self.addCleanup(self.bucket.server_close)
        self.addCleanup(self.bucket.shutdown)
        self.env = {
            "BACKUP_S3_ENDPOINT": self.bucket.endpoint,
            "BACKUP_S3_BUCKET": BUCKET,
            "BACKUP_S3_REGION": REGION,
            "BACKUP_S3_ACCESS_KEY_ID": KEY_ID,
            "BACKUP_S3_SECRET_ACCESS_KEY": SECRET,
            "BACKUP_ENCRYPTION_KEY": PASSPHRASE,
        }
        self.dump = self.dir / f"coedit-{STAMP}.dump"
        self.dump.write_bytes(b"PGDMP-PLAINTEXT-MARKER " * 50)
        self.blobs = {f"a1/{BLOB_A}": b"UPLOAD-PLAINTEXT-MARKER " * 99, f"b2/{BLOB_B}": b"\0\xff"}

    def run_cli(self, *args: str, stdin: io.BytesIO | None = None, **env: str) -> tuple[int, str]:
        out = io.StringIO()
        settings = {**self.env, **env}
        with mock.patch.dict(os.environ, {k: v for k, v in settings.items() if v}, clear=False):
            for name, value in settings.items():
                if not value:
                    os.environ.pop(name, None)
            with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
                code = offsite.main(list(args), stdin=stdin)
        text = out.getvalue()
        for secret in (PASSPHRASE, SECRET, "Signature=", env.get("BACKUP_ENCRYPTION_KEY") or "∅"):
            self.assertNotIn(secret, text, "a secret was printed")
        return code, text

    def pack(self, required: list[str] | None = None, stdin: io.BytesIO | None = None, **env):
        keys = self.dir / "keys.txt"
        keys.write_text("".join(f"{k}\n" for k in (required or [BLOB_A, BLOB_B])))
        archive = self.dir / "archive.tar.gpg"
        code, text = self.run_cli(
            "pack", "--out", str(archive), "--stamp", STAMP, "--require", str(keys),
            str(self.dump), stdin=stdin or uploads_tar(self.blobs), **env,
        )
        return code, text, archive


class Settings(Case):
    def test_every_setting_is_required_and_named(self) -> None:
        for name in self.env:
            if name == "BACKUP_S3_REGION":
                continue
            with self.subTest(name=name):
                code, text = self.run_cli("check", **{name: ""})
                self.assertEqual(code, 1)
                self.assertIn(name, text)

    def test_a_short_key_or_one_with_a_line_break_is_refused(self) -> None:
        for bad in ("short-key-0123", "x" * 20 + "\n" + "y" * 40):
            code, text = self.run_cli("check", BACKUP_ENCRYPTION_KEY=bad)
            self.assertEqual(code, 1)
            self.assertIn("BACKUP_ENCRYPTION_KEY", text)

    def test_plain_http_is_refused_except_on_loopback(self) -> None:
        for endpoint in ("http://bucket.example.com", "ftp://x", "https://user:pw@x.example.com"):
            code, text = self.run_cli("check", BACKUP_S3_ENDPOINT=endpoint)
            self.assertEqual(code, 1, endpoint)
        self.assertEqual(self.run_cli("check")[0], 0)

    def test_retention_must_be_positive_numbers(self) -> None:
        for bad in ("0", "-1", "seven"):
            self.assertEqual(self.run_cli("check", BACKUP_REMOTE_KEEP_DAYS=bad)[0], 1)
            self.assertEqual(self.run_cli("check", BACKUP_REMOTE_KEEP_MIN=bad)[0], 1)


class Archive(Case):
    def opened(self, archive: Path, **env: str) -> tuple[int, str, Path]:
        into = self.dir / "restored"
        code, text = self.run_cli("open", str(archive), str(into), **env)
        return code, text, into

    def test_round_trip_and_nothing_readable_in_the_archive(self) -> None:
        code, text, archive = self.pack()
        self.assertEqual(code, 0, text)
        raw = archive.read_bytes()
        for marker in (b"PLAINTEXT-MARKER", BLOB_A.encode(), b"coedit-2026", b"manifest"):
            self.assertNotIn(marker, raw)
        self.assertEqual(stat.S_IMODE(archive.stat().st_mode), 0o600)
        code, text, into = self.opened(archive)
        self.assertEqual(code, 0, text)
        self.assertEqual((into / "db" / self.dump.name).read_bytes(), self.dump.read_bytes())
        found = {
            str(p.relative_to(into / "uploads")): p.read_bytes()
            for p in (into / "uploads").rglob("*") if p.is_file()
        }
        self.assertEqual(found, self.blobs)
        self.assertEqual(json.loads((into / "manifest.json").read_text())["uploads"], 2)

    def test_half_written_uploads_and_links_are_left_out(self) -> None:
        stream = uploads_tar({**self.blobs, "tmp/abc": b"partial"}, {"a1/link": "/etc/passwd"})
        code, text, archive = self.pack(stdin=stream)
        self.assertEqual(code, 0, text)
        _, _, into = self.opened(archive)
        self.assertEqual(sum(p.is_file() for p in (into / "uploads").rglob("*")), 2)
        self.assertFalse((into / "uploads" / "a1" / "link").exists())

    def test_an_upload_the_database_knows_but_the_archive_lacks_fails_the_backup(self) -> None:
        del self.blobs[f"b2/{BLOB_B}"]
        code, text, archive = self.pack()
        self.assertEqual(code, 1)
        self.assertIn("missing", text)
        self.assertFalse(archive.exists())

    def assert_unusable(self, archive: Path, **env: str) -> None:
        code, text, into = self.opened(archive, **env)
        self.assertEqual(code, 1, text)
        self.assertFalse(into.exists(), "something was left behind")
        self.assertEqual([p.name for p in self.dir.glob("restored*")], [])

    def test_the_wrong_key_opens_nothing(self) -> None:
        archive = self.pack()[2]
        self.assert_unusable(archive, BACKUP_ENCRYPTION_KEY="another-key-" + "z" * 40)

    def test_a_right_key_is_not_remembered_for_a_wrong_one(self) -> None:
        archive = self.pack()[2]
        self.assertEqual(self.opened(archive)[0], 0)
        shutil.rmtree(self.dir / "restored")
        self.assert_unusable(archive, BACKUP_ENCRYPTION_KEY="another-key-" + "z" * 40)

    def test_a_changed_or_cut_archive_opens_nothing(self) -> None:
        archive = self.pack()[2]
        raw = bytearray(archive.read_bytes())
        raw[len(raw) // 2] ^= 1
        (self.dir / "changed").write_bytes(raw)
        self.assert_unusable(self.dir / "changed")
        (self.dir / "cut").write_bytes(archive.read_bytes()[: len(raw) // 2])
        self.assert_unusable(self.dir / "cut")

    def test_a_well_formed_backup_that_was_never_encrypted_is_refused(self) -> None:
        """Whoever can write to the bucket must not be able to plant a "backup". gpg "decrypts"
        a message that holds no encryption without any key, and exits successfully."""
        dump = b"planted dump"
        manifest = {
            "stamp": STAMP,
            "uploads": 0,
            "databases": {self.dump.name: hashlib.sha256(dump).hexdigest()},
        }
        inner = self.dir / "inner.tar"
        with tarfile.open(inner, mode="w") as tar:
            for name, data in (
                (f"db/{self.dump.name}", dump),
                ("manifest.json", json.dumps(manifest).encode()),
            ):
                info = tarfile.TarInfo(name)
                info.size = len(data)
                tar.addfile(info, io.BytesIO(data))
        planted = self.dir / "planted"
        subprocess.run(
            ["gpg", "--batch", "--homedir", str(self.dir), "--store", "-o", str(planted),
             str(inner)], check=True, capture_output=True,
        )
        self.assert_unusable(planted)
        self.assert_unusable(inner)  # nor a bare tar

    def test_hostile_names_inside_a_validly_encrypted_archive_are_refused(self) -> None:
        for name in ("../escape", "/tmp/escape", "uploads/../../escape", "db/other.sh"):
            with self.subTest(name=name):
                inner = io.BytesIO()
                with tarfile.open(fileobj=inner, mode="w") as tar:
                    info = tarfile.TarInfo(name)
                    info.size = 1
                    tar.addfile(info, io.BytesIO(b"x"))
                archive = self.dir / "hostile.gpg"
                with mock.patch.dict(os.environ, self.env):
                    with offsite.gpg_encrypt(PASSPHRASE, archive) as sink:
                        sink.write(inner.getvalue())
                self.assert_unusable(archive)
                self.assertFalse((self.dir / "escape").exists())

    def test_it_will_not_open_into_a_directory_that_has_files(self) -> None:
        archive = self.pack()[2]
        (self.dir / "restored").mkdir()
        (self.dir / "restored" / "keep").write_text("mine")
        self.assertEqual(self.opened(archive)[0], 1)
        self.assertEqual((self.dir / "restored" / "keep").read_text(), "mine")

    def test_gpg_gets_the_key_by_pipe_not_in_its_arguments_or_environment(self) -> None:
        spy, seen = self.dir / "gpg-spy", self.dir / "seen"
        spy.write_text(f'#!/bin/sh\n{{ echo "$@"; env; }} >> "{seen}"\nexec gpg "$@"\n')
        spy.chmod(0o700)
        code, text, archive = self.pack(GPG=str(spy))
        self.assertEqual(code, 0, text)
        self.assertEqual(self.opened(archive, GPG=str(spy))[0], 0)
        record = seen.read_text()
        self.assertIn("--passphrase-fd", record)
        self.assertNotIn(PASSPHRASE, record)
        self.assertNotIn(SECRET, record)


class Bucket(Case):
    def name(self, days_old: int) -> str:
        when = datetime.now(UTC) - timedelta(days=days_old)
        return f"coedit/coedit-backup-{when:%Y%m%dT%H%M%SZ}.tar.gpg"

    def ship(self, **env: str) -> tuple[int, str]:
        archive = self.dir / "archive.tar.gpg"
        archive.write_bytes(b"encrypted bytes " * 1000)
        stamp = f"{datetime.now(UTC):%Y%m%dT%H%M%SZ}"
        return self.run_cli("ship", str(archive), "--stamp", stamp, **env)

    def test_upload_is_signed_stored_and_checked(self) -> None:
        code, text = self.ship()
        self.assertEqual(code, 0, text)
        ((key, data),) = self.bucket.objects.items()
        self.assertRegex(key, r"^coedit/coedit-backup-\d{8}T\d{6}Z\.tar\.gpg$")
        self.assertEqual(data, b"encrypted bytes " * 1000)
        self.assertIn("HEAD", [method for method, _ in self.bucket.log])

    def test_retention_removes_old_backups_only_and_follows_pages(self) -> None:
        old = [self.name(d) for d in (8, 9, 30, 400)]
        recent = [self.name(d) for d in (1, 2, 6)]
        others = ["coedit/notes.txt", "other/" + self.name(99).split("/")[1], "coedit/x.tar.gpg"]
        self.bucket.objects.update({k: b"x" for k in old + recent + others})
        code, text = self.ship(BACKUP_REMOTE_KEEP_DAYS="7", BACKUP_REMOTE_KEEP_MIN="1")
        self.assertEqual(code, 0, text)
        self.assertEqual(len(self.bucket.objects), len(recent) + len(others) + 1)
        self.assertTrue(set(recent + others) <= set(self.bucket.objects))

    def test_the_newest_few_are_kept_however_old(self) -> None:
        old = [self.name(d) for d in (20, 30, 40, 50)]
        self.bucket.objects.update({k: b"x" for k in old})
        self.assertEqual(self.ship(BACKUP_REMOTE_KEEP_MIN="3")[0], 0)
        self.assertEqual(sorted(k for k in self.bucket.objects if k in old), sorted(old[:2]))

    def test_a_listing_that_never_ends_stops_with_an_error(self) -> None:
        self.bucket.stuck_listing = True
        self.bucket.objects.update({self.name(d): b"x" for d in (1, 2, 3)})
        code, text = self.run_cli("list")
        self.assertEqual(code, 1, text)
        self.assertIn("listing", text)
        self.assertLess(len(self.bucket.log), 10)

    def test_a_failed_upload_deletes_nothing(self) -> None:
        old = self.name(400)
        self.bucket.objects[old] = b"x"
        self.bucket.fail["PUT"] = 500
        with mock.patch.object(offsite, "RETRY_SECONDS", 0):
            code, text = self.ship(BACKUP_REMOTE_KEEP_MIN="1")
        self.assertEqual(code, 1)
        self.assertIn("500", text)
        self.assertEqual(list(self.bucket.objects), [old])
        self.assertNotIn("DELETE", [method for method, _ in self.bucket.log])

    def test_a_refusal_reports_status_and_code_but_none_of_the_reply(self) -> None:
        code, text = self.ship(BACKUP_S3_SECRET_ACCESS_KEY="a-different-secret-value-123456")
        self.assertEqual(code, 1)
        self.assertIn("403 SignatureDoesNotMatch", text)
        self.assertNotIn("Credential", text)

    def test_an_archive_too_large_for_one_upload_is_refused_before_sending(self) -> None:
        with mock.patch.object(offsite, "MAX_PUT_BYTES", 100):
            code, text = self.ship()
        self.assertEqual(code, 1)
        self.assertIn("too large", text)
        self.assertEqual(self.bucket.log, [])

    def test_list_and_fetch_the_latest(self) -> None:
        older, newer = self.name(2), self.name(1)
        self.bucket.objects.update({older: b"old", newer: b"new", "coedit/notes.txt": b"n"})
        code, text = self.run_cli("list")
        self.assertEqual(code, 0, text)
        self.assertEqual([ln.split()[0] for ln in text.splitlines()],
                         [older.split("/")[1], newer.split("/")[1]])
        target = self.dir / "fetched"
        self.assertEqual(self.run_cli("fetch", "latest", str(target))[0], 0)
        self.assertEqual(target.read_bytes(), b"new")
        self.assertEqual(self.run_cli("fetch", older.split("/")[1], str(self.dir / "o"))[0], 0)
        self.assertEqual((self.dir / "o").read_bytes(), b"old")
        self.assertEqual(self.run_cli("fetch", "../../etc/passwd", str(self.dir / "p"))[0], 1)


if __name__ == "__main__":
    unittest.main()
