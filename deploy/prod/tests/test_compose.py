"""What the production compose file resolves to. Runs `docker compose config` only: it reads
files and starts nothing. Skipped where Docker Compose is not installed.

    python3 -m unittest discover -s deploy/prod/tests -p 'test_*.py'
"""

import json
import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

COMPOSE = Path(__file__).resolve().parents[1] / "docker-compose.prod.yml"
#: obviously fake values for the required settings
REQUIRED = {
    "SITE_DOMAIN": "coedit.example.com",
    "ACME_EMAIL": "ops@example.com",
    "NEXUSCLOUD_SRC": "/nonexistent/nexuscloud",
    **{
        name: f"fake-{name.lower()}-0123456789abcdef0123456789"
        for name in (
            "POSTGRES_PASSWORD",
            "NEXUS_DB_PASSWORD",
            "APP_SECRET",
            "WS_TICKET_SECRET",
            "KEY_ENCRYPTION_KEY",
            "NEXUS_SECRET_KEY",
            "NEXUS_ENCRYPTION_KEY",
        )
    },
}


def available() -> bool:
    return bool(shutil.which("docker")) and (
        subprocess.run(["docker", "compose", "version"], capture_output=True).returncode == 0
    )


def resolve(**extra: str) -> subprocess.CompletedProcess:
    with tempfile.NamedTemporaryFile("w", suffix=".env") as env:
        env.write("".join(f"{k}={v}\n" for k, v in {**REQUIRED, **extra}.items()))
        env.flush()
        # nothing from the caller's environment may fill in or override a value
        return subprocess.run(
            ["docker", "compose", "-f", str(COMPOSE), "--env-file", env.name, "config",
             "--format", "json"],
            capture_output=True,
            text=True,
            # HOME stays: Compose can be a plugin installed under it
            env={k: os.environ[k] for k in ("PATH", "HOME", "DOCKER_CONFIG") if k in os.environ},
        )


@unittest.skipUnless(available(), "Docker Compose is not installed")
class ProductionCompose(unittest.TestCase):
    def services(self, **extra: str) -> dict:
        done = resolve(**extra)
        self.assertEqual(done.returncode, 0, done.stderr)
        return json.loads(done.stdout)["services"]

    def test_only_caddy_publishes_and_only_80_and_443(self) -> None:
        published = {
            name: sorted(p["published"] for p in service["ports"])
            for name, service in self.services().items()
            if service.get("ports")
        }
        self.assertEqual(published, {"caddy": ["443", "80"]})

    def test_on_a_vm_the_ports_are_public_https_and_no_proxy_is_trusted(self) -> None:
        caddy = self.services()["caddy"]
        self.assertEqual([p.get("host_ip") for p in caddy["ports"]], ["0.0.0.0", "0.0.0.0"])  # noqa: S104
        env = caddy["environment"]
        self.assertEqual(env["SITE_ADDRESS"], "coedit.example.com")
        self.assertEqual(env["CADDY_TRUSTED_PROXIES"], "192.0.2.1/32")  # nobody's address

    def test_behind_a_tunnel_nothing_is_published_beyond_loopback(self) -> None:
        caddy = self.services(
            PUBLISH_ADDR="127.0.0.1",
            SITE_ADDRESS="http://coedit.example.com",
            CADDY_TRUSTED_PROXIES="172.28.11.1/32",
        )["caddy"]
        self.assertEqual([p["host_ip"] for p in caddy["ports"]], ["127.0.0.1", "127.0.0.1"])
        self.assertEqual(caddy["environment"]["SITE_ADDRESS"], "http://coedit.example.com")
        self.assertEqual(caddy["environment"]["CADDY_TRUSTED_PROXIES"], "172.28.11.1/32")

    def test_the_safety_settings_of_a_public_host(self) -> None:
        services = self.services()
        api = services["api"]["environment"]
        expected = {
            "APP_ENV": "production",
            "REGISTRATION": "closed",
            "REGISTRATION_INVITE_CODES": "",
            "REGISTRATION_ALLOWLIST": "",
            "COUNCIL_FAKE": "0",
            "COUNCIL_ALLOW_LOCAL_PROVIDERS": "0",
            "NEXUSCLOUD_ALLOW_PRIVATE": "0",
            "DOCLM_FALLBACK": "none",
            "STORAGE_BACKEND": "local",
            "STORAGE_USER_QUOTA_BYTES": str(500 * 1024 * 1024),
            "STORAGE_TOTAL_QUOTA_BYTES": str(4 * 1024 * 1024 * 1024),
            "RATE_LIMIT_IP_MAX": "30",
            "RATE_LIMIT_EMAIL_MAX": "8",
            "RATE_LIMIT_REGISTER_IP_MAX": "10",
        }
        self.assertEqual({k: api.get(k) for k in expected}, expected)
        self.assertEqual(services["web"]["build"]["args"]["NEXT_PUBLIC_ADMIN_PREVIEW"], "0")

    def test_fixed_settings_cannot_be_changed_from_the_env_file(self) -> None:
        api = self.services(
            APP_ENV="development", COUNCIL_ALLOW_LOCAL_PROVIDERS="1", NEXUSCLOUD_ALLOW_PRIVATE="1"
        )["api"]["environment"]
        self.assertEqual(
            (api["APP_ENV"], api["COUNCIL_ALLOW_LOCAL_PROVIDERS"], api["NEXUSCLOUD_ALLOW_PRIVATE"]),
            ("production", "0", "0"),
        )

    def test_every_required_value_is_enforced(self) -> None:
        for name in REQUIRED:
            with self.subTest(name=name):
                done = resolve(**{name: ""})
                self.assertNotEqual(done.returncode, 0)
                self.assertIn(name, done.stderr)


if __name__ == "__main__":
    unittest.main()
