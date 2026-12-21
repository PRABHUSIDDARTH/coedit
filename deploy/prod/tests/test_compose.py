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
            "COEDIT_APP_DB_PASSWORD",
            "NEXUS_DB_PASSWORD",
            "APP_SECRET",
            "WS_TICKET_SECRET",
            "KEY_ENCRYPTION_KEY",
            "NEXUS_SECRET_KEY",
            "NEXUS_ENCRYPTION_KEY",
        )
    },
}

#: how Coedit's API reaches the NexusCloud beside it: fixed in the compose file
NEXUS_LINK = {
    "NEXUSCLOUD_BASE_URL": "http://nexus-api:7575",
    "NEXUSCLOUD_INTERNAL_HOST": "nexus-api:7575",
    "NEXUSCLOUD_ALLOW_PRIVATE": "0",
}
#: the NexusCloud services that load the free-tier guard's limits
LIMITED = ("nexus-api", "nexus-worker", "nexus-beat")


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

    def test_mail_settings_reach_the_api_and_default_to_no_mailer(self) -> None:
        """Without them in the env file the API has no mailer, so the verified-email rule stays off
        rather than locking out people who could never receive the link."""
        api = self.services()["api"]["environment"]
        self.assertEqual(api["MAIL_BACKEND"], "outbox")
        self.assertEqual(api["REQUIRE_VERIFIED_EMAIL"], "")
        mailed = self.services(
            MAIL_BACKEND="smtp", SMTP_HOST="smtp.example.com", MAIL_FROM="Coedit <no-reply@example.com>",
            SMTP_USERNAME="u", SMTP_PASSWORD="p", SMTP_PORT="2587",
        )["api"]["environment"]
        self.assertEqual(mailed["MAIL_BACKEND"], "smtp")
        self.assertEqual(mailed["SMTP_HOST"], "smtp.example.com")
        self.assertEqual(mailed["SMTP_PORT"], "2587")
        self.assertEqual(mailed["SMTP_STARTTLS"], "1")

    def test_fixed_settings_cannot_be_changed_from_the_env_file(self) -> None:
        api = self.services(
            APP_ENV="development", COUNCIL_ALLOW_LOCAL_PROVIDERS="1", NEXUSCLOUD_ALLOW_PRIVATE="1"
        )["api"]["environment"]
        self.assertEqual(
            (api["APP_ENV"], api["COUNCIL_ALLOW_LOCAL_PROVIDERS"], api["NEXUSCLOUD_ALLOW_PRIVATE"]),
            ("production", "0", "0"),
        )

    def test_selecting_nexuscloud_takes_one_setting_and_a_token(self) -> None:
        api = self.services()["api"]["environment"]
        self.assertEqual((api["STORAGE_BACKEND"], api["NEXUSCLOUD_TOKEN"]), ("local", ""))
        api = self.services(STORAGE_BACKEND="nexuscloud", NEXUSCLOUD_TOKEN="fake-token")["api"][
            "environment"
        ]
        self.assertEqual(
            {k: api[k] for k in NEXUS_LINK} | {"STORAGE_BACKEND": api["STORAGE_BACKEND"]},
            NEXUS_LINK | {"STORAGE_BACKEND": "nexuscloud"},
        )

    def test_the_env_file_cannot_point_or_widen_the_internal_exception(self) -> None:
        api = self.services(
            NEXUSCLOUD_INTERNAL_HOST="db:5432",
            NEXUSCLOUD_BASE_URL="http://db:5432",
            NEXUSCLOUD_ALLOW_PRIVATE="1",
        )["api"]["environment"]
        self.assertEqual({k: api[k] for k in NEXUS_LINK}, NEXUS_LINK)

    def test_only_coedits_api_gets_the_internal_exception_and_the_key(self) -> None:
        for name, service in self.services(NEXUSCLOUD_TOKEN="fake-token").items():
            if name == "api":
                continue
            with self.subTest(service=name):
                env = service.get("environment") or {}
                self.assertFalse([k for k in env if k.startswith("NEXUSCLOUD_")])

    def test_the_api_runs_as_a_role_that_owns_nothing_and_only_migrations_use_the_owner(self) -> None:
        services = self.services()
        env = services["api"]["environment"]
        self.assertTrue(env["DATABASE_URL"].startswith("postgresql+asyncpg://coedit_app:"))
        self.assertTrue(env["MIGRATION_DATABASE_URL"].startswith("postgresql+asyncpg://coedit:"))
        for name, service in services.items():
            if name != "api":
                with self.subTest(service=name):
                    self.assertNotIn("MIGRATION_DATABASE_URL", service.get("environment") or {})

    def test_nexuscloud_stays_private_and_the_api_reaches_it_internally(self) -> None:
        done = resolve()
        self.assertEqual(done.returncode, 0, done.stderr)
        config = json.loads(done.stdout)
        services, networks = config["services"], config["networks"]
        for name in ("nexus-api", "nexus-worker", "nexus-beat", "nexus-migrate", "redis"):
            with self.subTest(service=name):
                self.assertFalse(services[name].get("ports"))
                self.assertNotIn("network_mode", services[name])
                self.assertFalse({"edge", "front"} & set(services[name]["networks"]))
        shared = set(services["api"]["networks"]) & set(services["nexus-api"]["networks"])
        self.assertTrue(any(networks[n].get("internal") for n in shared), shared)
        self.assertNotIn("nexus", services["api"]["networks"])  # Redis has no password

    def test_no_limits_file_is_loaded_until_one_is_named(self) -> None:
        services = self.services()
        for name in LIMITED:
            with self.subTest(service=name):
                self.assertEqual(services[name]["environment"]["BACKEND_LIMITS_FILE"], "")
        self.assertEqual(services["nexus-api"]["environment"]["ADMIN_USER_IDS"], "")

    def test_the_limits_file_reaches_all_three_that_enforce_or_count(self) -> None:
        path = "/etc/nexus-limits/limits.toml"
        services = self.services(
            NEXUS_BACKEND_LIMITS_FILE=path, NEXUS_ADMIN_USER_IDS="fake-user-id"
        )
        for name in LIMITED:
            with self.subTest(service=name):
                self.assertEqual(services[name]["environment"]["BACKEND_LIMITS_FILE"], path)
                [mount] = [
                    v for v in services[name]["volumes"] if v["target"] == "/etc/nexus-limits"
                ]
                self.assertEqual(Path(mount["source"]), COMPOSE.parent / "nexus-limits")
                self.assertTrue(mount["read_only"])
        self.assertEqual(services["nexus-api"]["environment"]["ADMIN_USER_IDS"], "fake-user-id")

    def test_the_free_plan_limits_default_to_6_connections_and_40_gib(self) -> None:
        services = self.services()
        for name in (*LIMITED, "nexus-migrate"):
            with self.subTest(service=name):
                env = services[name]["environment"]
                self.assertEqual(env["FREE_PLAN_MAX_CONNECTIONS"], "6")
                self.assertEqual(env["FREE_PLAN_MAX_BYTES"], str(40 * 1024**3))

    def test_the_free_plan_limits_can_be_set_in_the_env_file(self) -> None:
        services = self.services(FREE_PLAN_MAX_CONNECTIONS="3", FREE_PLAN_MAX_BYTES="12345678")
        for name in (*LIMITED, "nexus-migrate"):
            with self.subTest(service=name):
                env = services[name]["environment"]
                self.assertEqual(env["FREE_PLAN_MAX_CONNECTIONS"], "3")
                self.assertEqual(env["FREE_PLAN_MAX_BYTES"], "12345678")

    def test_coedit_is_told_the_limits_file_nexuscloud_loads(self) -> None:
        # one variable feeds both, so Coedit cannot be told "guarded" while NexusCloud has no file
        self.assertEqual(self.services()["api"]["environment"]["NEXUSCLOUD_LIMITS_FILE"], "")
        path = "/etc/nexus-limits/limits.toml"
        services = self.services(NEXUS_BACKEND_LIMITS_FILE=path)
        self.assertEqual(services["api"]["environment"]["NEXUSCLOUD_LIMITS_FILE"], path)
        for name in LIMITED:
            self.assertEqual(services[name]["environment"]["BACKEND_LIMITS_FILE"], path)

    def test_every_required_value_is_enforced(self) -> None:
        for name in REQUIRED:
            with self.subTest(name=name):
                done = resolve(**{name: ""})
                self.assertNotEqual(done.returncode, 0)
                self.assertIn(name, done.stderr)


if __name__ == "__main__":
    unittest.main()
