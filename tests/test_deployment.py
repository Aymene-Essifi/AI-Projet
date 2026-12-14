from __future__ import annotations

import unittest
from pathlib import Path

import yaml


ROOT = Path(__file__).resolve().parents[1]


class DeploymentConfigurationTests(unittest.TestCase):
    def test_caddy_is_the_only_published_https_entrypoint(self) -> None:
        compose = yaml.safe_load(
            (ROOT / "docker-compose.yml").read_text(encoding="utf-8")
        )
        services = compose["services"]

        self.assertNotIn("ports", services["app"])
        caddy = services["caddy"]
        self.assertEqual(caddy["ports"], ["127.0.0.1:8443:8443"])
        self.assertEqual(
            caddy["depends_on"]["app"]["condition"],
            "service_healthy",
        )
        self.assertEqual(caddy["security_opt"], ["no-new-privileges:true"])
        self.assertEqual(caddy["cap_drop"], ["ALL"])

    def test_caddyfile_uses_local_internal_tls_and_proxies_to_app(self) -> None:
        caddyfile = (ROOT / "Caddyfile").read_text(encoding="utf-8")

        self.assertIn("https://localhost:8443", caddyfile)
        self.assertIn("tls internal", caddyfile)
        self.assertIn("reverse_proxy app:8000", caddyfile)

    def test_public_profile_uses_acme_and_publishes_ports_80_and_443(self) -> None:
        compose = yaml.safe_load(
            (ROOT / "docker-compose.yml").read_text(encoding="utf-8")
        )
        services = compose["services"]
        public = services["caddy-public"]

        self.assertEqual(public["profiles"], ["public"])
        self.assertEqual(public["ports"], ["0.0.0.0:80:80", "0.0.0.0:443:443"])
        self.assertEqual(public["cap_add"], ["NET_BIND_SERVICE"])
        self.assertEqual(public["cap_drop"], ["ALL"])
        self.assertEqual(
            public["depends_on"]["app"]["condition"],
            "service_healthy",
        )

    def test_public_caddyfile_uses_environment_domain_and_acme_email(self) -> None:
        caddyfile = (ROOT / "Caddyfile.public").read_text(encoding="utf-8")

        self.assertIn("email {$ACME_EMAIL}", caddyfile)
        self.assertIn("{$PUBLIC_DOMAIN}", caddyfile)
        self.assertIn("reverse_proxy app:8000", caddyfile)


if __name__ == "__main__":
    unittest.main()
