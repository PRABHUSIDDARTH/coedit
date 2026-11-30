"""Contract driver for NexusCloud on the local scratch stack (deploy/nexus-integration).

Each case gets a new NexusCloud user with one "aws" connection to its own new MinIO bucket. No
cloud account is involved: the stack points NexusCloud's S3 client at MinIO. Test secrets are
read from the stack's env file and never printed.
"""

import asyncio
import json
import os
import secrets
import subprocess
from datetime import UTC, datetime
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

import httpx

from app.services.nexuscloud import NexusCloudBackend

API = "http://127.0.0.1:18575"
MINIO = "http://127.0.0.1:18900"
REPO = Path(__file__).resolve().parents[3]
COMPOSE_FILE = REPO / "deploy" / "nexus-integration" / "docker-compose.yml"

# Runs inside the NexusCloud container (it has boto3); arguments arrive on stdin.
S3_ADMIN = """
import boto3, json, sys
user, password, action, bucket = json.load(sys.stdin)
s3 = boto3.client("s3", aws_access_key_id=user, aws_secret_access_key=password,
                  region_name="us-east-1")
if action == "create":
    s3.create_bucket(Bucket=bucket)
elif action == "remove":
    s3.delete_bucket(Bucket=bucket)
elif action == "count":
    pages = s3.get_paginator("list_objects_v2").paginate(Bucket=bucket)
    print(sum(page.get("KeyCount", 0) for page in pages))
"""


def stack_configured() -> bool:
    return bool(os.environ.get("STORAGE_CONTRACT_STACK"))


class NexusCloudDriver:
    large_bytes = int(os.environ.get("STORAGE_CONTRACT_LARGE_MIB", "256")) * 1024 * 1024

    def __init__(self) -> None:
        env_file = Path(os.environ["STORAGE_CONTRACT_STACK"]).expanduser()
        self._env_file = str(env_file)
        values = dict(line.split("=", 1) for line in env_file.read_text().split())
        self._minio = (values["MINIO_ROOT_USER"], values["MINIO_ROOT_PASSWORD"])
        self._tokens: list[str] = []
        self._buckets: list[str] = []
        self._connections: dict[str, str] = {}  # connection id -> bucket
        self._down = False

    # --- the stack -----------------------------------------------------------------------------

    def _compose(self, *args: str, stdin: str | None = None) -> str:
        command = ["docker", "compose", "-f", str(COMPOSE_FILE), "--env-file", self._env_file]
        done = subprocess.run(  # noqa: S603  (fixed command, no shell; checked below)
            [*command, *args],
            check=False,
            input=stdin,
            capture_output=True,
            text=True,
            timeout=120,
        )
        if done.returncode:
            raise RuntimeError(f"compose {args[0]} failed: {done.stderr[-300:]}")
        return done.stdout

    async def _s3(self, action: str, bucket: str) -> str:
        payload = json.dumps([*self._minio, action, bucket])
        return await asyncio.to_thread(
            self._compose, "exec", "-T", "nc-api", "python", "-c", S3_ADMIN, stdin=payload
        )

    async def _call(self, method: str, path: str, token: str | None = None, **kwargs):
        headers = kwargs.pop("headers", {})
        if token:
            headers["Authorization"] = f"Bearer {token}"
        async with httpx.AsyncClient(timeout=30) as client:
            return await client.request(method, API + path, headers=headers, **kwargs)

    async def _new_user(self) -> str:
        """Register and log in a new user; returns an access token."""
        email = f"contract-{secrets.token_hex(8)}@example.com"
        password = secrets.token_urlsafe(24)
        # NexusCloud limits sign-ups to 10 a minute per address and trusts X-Forwarded-For from
        # 127.0.0.1 by default, so each scratch user gets its own made-up documentation address.
        headers = {"X-Forwarded-For": f"2001:db8::{secrets.token_hex(2)}:{secrets.token_hex(2)}"}
        body = {"first_name": "Contract", "last_name": "Test", "email": email}
        registered = await self._call(
            "POST", "/api/v1/auth/register", json={**body, "password": password}, headers=headers
        )
        assert registered.status_code == 201, f"register: {registered.status_code}"
        login = await self._call(
            "POST",
            "/api/v1/auth/login",
            json={"email": email, "password": password},
            headers=headers,
        )
        assert login.status_code == 200, f"login: {login.status_code}"
        token = login.json()["access_token"]
        self._tokens.append(token)
        return token

    async def _connect(self, token: str) -> str:
        bucket = f"contract-{secrets.token_hex(8)}"
        await self._s3("create", bucket)
        response = await self._call(
            "POST",
            "/api/v1/connections",
            token,
            json={
                "provider": "aws",
                "display_name": bucket,
                "bucket_name": bucket,
                "region": "us-east-1",
                "credentials": {
                    "aws_access_key_id": self._minio[0],
                    "aws_secret_access_key": self._minio[1],
                },
            },
        )
        assert response.status_code == 201, f"connect: {response.status_code}"
        self._connections[response.json()["id"]] = bucket
        return bucket

    async def start(self) -> None:
        self._token = await self._new_user()
        self._buckets = [await self._connect(self._token)]

    async def close(self) -> None:
        if self._down:
            await self.provider_up()

    def note(self, text: str) -> None:
        print(f"NOTE nexuscloud: {text}")

    # --- callers -------------------------------------------------------------------------------

    def _backend(self, token: str) -> NexusCloudBackend:
        # allow_private: the scratch stack is plain http on loopback.
        return NexusCloudBackend(API, token, allow_private=True, timeout=30.0)

    def adapter(self) -> NexusCloudBackend:
        return self._backend(self._token)

    async def intruder(self) -> NexusCloudBackend:
        token = await self._new_user()
        await self._connect(token)
        return self._backend(token)

    def bad_credential(self) -> NexusCloudBackend:
        return self._backend("not-a-valid-token")

    def secrets(self) -> list[str]:
        return [*self._tokens, self._minio[1]]

    # --- share links ---------------------------------------------------------------------------

    def now(self) -> datetime:
        return datetime.now(UTC)

    async def wait(self, seconds: float) -> None:
        await asyncio.sleep(seconds)

    async def fetch(self, url: str) -> tuple[int, bytes]:
        async with httpx.AsyncClient(timeout=30) as client:
            response = await client.get(url)
        return response.status_code, response.content

    def extend_expiry(self, url: str) -> str:
        seconds = parse_qs(urlsplit(url).query)["X-Amz-Expires"][0]
        return url.replace(f"X-Amz-Expires={seconds}", f"X-Amz-Expires={int(seconds) + 86400}")

    # --- quota and failure injection -----------------------------------------------------------

    async def fill_quota(self) -> None:
        """Reserve all but 1 MiB of the free plan, without sending those bytes."""
        quota = (await self._call("GET", "/api/v1/quota/summary", self._token)).json()
        response = await self._call(
            "POST",
            "/api/v1/files/upload-request",
            self._token,
            json={
                "original_name": "reservation",
                "size_bytes": quota["total_free_bytes"] - 1024 * 1024,
                "mime_type": "application/octet-stream",
            },
        )
        assert response.status_code == 200, f"reservation: {response.status_code}"

    async def provider_down(self) -> None:
        """Stop MinIO: connections to it are refused. Its data is on a volume and survives."""
        self._down = True
        await asyncio.to_thread(self._compose, "stop", "-t", "5", "minio")

    async def provider_up(self) -> None:
        await asyncio.to_thread(self._compose, "start", "minio")
        for _ in range(100):
            try:
                if (await self.fetch(f"{MINIO}/minio/health/live"))[0] == 200:
                    self._down = False
                    return
            except httpx.HTTPError:
                pass
            await asyncio.sleep(0.2)
        raise RuntimeError("MinIO did not come back")

    async def break_preferred_provider(self, size: int) -> None:
        """Add a second connection, then delete the bucket the router would pick for `size`."""
        self._buckets.append(await self._connect(self._token))
        preview = await self._call(
            "POST", "/api/v1/files/route-preview", self._token, json={"size_bytes": size}
        )
        broken = self._connections[preview.json()["selected_connection_id"]]
        await self._s3("remove", broken)
        self._buckets.remove(broken)
        self.note("router's preferred connection broken; one healthy connection remains")

    async def provider_object_count(self) -> int:
        return sum([int(await self._s3("count", bucket)) for bucket in self._buckets])
