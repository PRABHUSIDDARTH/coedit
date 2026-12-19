"""The example monitoring files stay valid, and nothing publishes a metrics port."""

import unittest
from pathlib import Path

import yaml

PROD = Path(__file__).resolve().parents[1]


class ObservabilityFiles(unittest.TestCase):
    def test_alert_rules_parse_and_have_unique_names(self) -> None:
        rules = yaml.safe_load((PROD / "observability" / "alerts.yml").read_text())
        names = [r["alert"] for g in rules["groups"] for r in g["rules"]]
        self.assertEqual(len(names), len(set(names)))
        self.assertIn("ApiHighErrorRate", names)
        for g in rules["groups"]:
            for r in g["rules"]:
                self.assertTrue(r["expr"].strip() and r["labels"]["severity"])

    def test_scrape_config_names_the_three_services(self) -> None:
        scrape = yaml.safe_load((PROD / "observability" / "prometheus.example.yml").read_text())
        self.assertEqual(
            {j["job_name"] for j in scrape["scrape_configs"]},
            {"coedit-api", "coedit-worker", "coedit-sync"},
        )

    def test_compose_publishes_no_metrics_port(self) -> None:
        compose = yaml.safe_load((PROD / "docker-compose.prod.yml").read_text())
        for name in ("api", "worker", "sync"):
            self.assertFalse(compose["services"][name].get("ports"), name)
        self.assertEqual(compose["services"]["worker"]["environment"]["WORKER_METRICS_PORT"], "9101")
        self.assertEqual(compose["services"]["sync"]["environment"]["METRICS_PORT"], "9102")


if __name__ == "__main__":
    unittest.main()
