#!/usr/bin/env python3
"""Tests for validate_config.py, swagger_lookup.py and gen_secrets.sh (stdlib unittest).

Run:  python3 -I -m unittest discover -s sygna-hub-setup/scripts -p 'test_*.py'
"""
import os
import re
import subprocess
import sys
import tempfile
import textwrap
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import validate_config as vc  # noqa: E402

GOOD = textwrap.dedent("""\
    settings:
      webhook_url: https://hooks.example.com/hub
      jwt_secret: abcdefghijklmnopqrstuvwxyz0123456789ABCD
      data_encryption_key: 0123456789abcdef0123456789abcdef
      license_key: 1111111111111111111111111111111111111111111111111111111111111111
      vasp_code: VASPUSNY
      admin_account: admin@example.com
      admin_password: Str0ng!pass
    db:
      driver: postgres
      user: hub
      password: Db-Secret-9x
      host: postgres
      port: 5432
      name: db
    server:
      enable_cors: true
      allow_origins:
        - https://hub.example.com
      callback_host: https://api.example.com
    frontend:
      url: https://hub.example.com
""")


def run(text, replace=None):
    for old, new in (replace or {}).items():
        assert old in text, old
        text = text.replace(old, new)
    return vc.validate(vc.mini_yaml(text))


def errors(findings):
    return [m for lvl, m in findings if lvl == "ERROR"]


class ValidateConfig(unittest.TestCase):
    def test_good_config_has_no_errors(self):
        self.assertEqual(errors(run(GOOD)), [])

    def test_example_values_rejected(self):
        e = errors(run(GOOD, {"Str0ng!pass": "p@ssWord0", "Db-Secret-9x": "p@ssWord0"}))
        self.assertEqual(len(e), 2)

    def test_all_zero_license_rejected(self):
        e = errors(run(GOOD, {"1" * 64: "0" * 64}))
        self.assertTrue(any("license_key" in m for m in e))

    def test_non_hex_encryption_key_rejected(self):
        e = errors(run(GOOD, {"0123456789abcdef0123456789abcdef": "ghijk123456789abcdef0123456789ab"}))
        self.assertTrue(any("HEX" in m for m in e))

    def test_wrong_length_encryption_key_rejected(self):
        e = errors(run(GOOD, {"0123456789abcdef0123456789abcdef": "abcdef"}))
        self.assertTrue(any("32 or 64" in m for m in e))

    def test_http_callback_rejected(self):
        e = errors(run(GOOD, {"https://api.example.com": "http://api.example.com"}))
        self.assertTrue(any("callback_host" in m for m in e))

    def test_weak_admin_password_rejected(self):
        e = errors(run(GOOD, {"Str0ng!pass": "weakpass"}))
        self.assertTrue(any("admin_password" in m for m in e))

    def test_frontend_url_not_in_allow_origins_warns(self):
        f = run(GOOD, {"url: https://hub.example.com": "url: https://other.example.com"})
        self.assertTrue(any(lvl == "WARN" and "allow_origins" in m for lvl, m in f))

    def test_matching_frontend_url_no_cors_warning(self):
        f = run(GOOD)
        self.assertFalse(any("not listed in server.allow_origins" in m for lvl, m in f))

    def test_trisa_block_warns(self):
        f = run(GOOD + "trisa_server:\n  url: http://trisa:80\n")
        self.assertTrue(any(lvl == "WARN" and "trisa_server" in m for lvl, m in f))

    def test_deprecated_tls_support_warns(self):
        f = run(GOOD + "email_service:\n  host: smtp.example.com:587\n  tls_support: true\n")
        self.assertTrue(any("tls_support" in m for lvl, m in f))

    def test_secret_values_never_printed(self):
        for lvl, m in run(GOOD, {"Str0ng!pass": "weak"}):
            for secret in ("1" * 64, "Db-Secret-9x", "0123456789abcdef0123456789abcdef"):
                self.assertNotIn(secret, m)

    def test_mini_parser_matches_pyyaml(self):
        try:
            import yaml
        except ImportError:
            self.skipTest("PyYAML not installed")
        self.assertEqual(vc.mini_yaml(GOOD), yaml.safe_load(GOOD))


class SwaggerLookup(unittest.TestCase):
    SPEC = textwrap.dedent("""\
        openapi: 3.0.0
        info: {version: 1.0.0, title: t}
        paths:
          /thing:
            post:
              summary: make a thing
              requestBody:
                content:
                  '*/*':
                    schema: {$ref: '#/components/schemas/Thing'}
              responses: {'200': {description: OK}}
        components:
          schemas:
            Thing: {type: object, properties: {id: {type: string}}}
    """)

    def setUp(self):
        try:
            import yaml  # noqa: F401
        except ImportError:
            self.skipTest("PyYAML not installed")
        self.dir = tempfile.TemporaryDirectory()
        self.path = os.path.join(self.dir.name, "swagger.yaml")
        with open(self.path, "w") as f:
            f.write(self.SPEC)

    def tearDown(self):
        self.dir.cleanup()

    def call(self, *args):
        return subprocess.run([sys.executable, "-I", os.path.join(HERE, "swagger_lookup.py"), *args, "--file", self.path],
                              capture_output=True, text=True)

    def test_known_path_resolves_refs(self):
        r = self.call("/thing", "post")
        self.assertEqual(r.returncode, 0)
        self.assertIn('"properties"', r.stdout)
        self.assertNotIn("$ref", r.stdout)

    def test_unknown_path_fails(self):
        r = self.call("/nope")
        self.assertEqual(r.returncode, 1)
        self.assertIn("not found", r.stdout)


class GenSecrets(unittest.TestCase):
    def test_writes_values_and_never_prints_them(self):
        with tempfile.TemporaryDirectory() as d:
            cfg = os.path.join(d, "config.yml")
            with open(cfg, "w") as f:
                f.write("settings:\n  jwt_secret: p@ssWord0\n  data_encryption_key: 000000000000000000000000000abcde\n  other: keep\n")
            r = subprocess.run(["bash", os.path.join(HERE, "gen_secrets.sh"), cfg], capture_output=True, text=True)
            self.assertEqual(r.returncode, 0, r.stderr)
            text = open(cfg).read()
            key = re.search(r"data_encryption_key: (\S+)", text).group(1)
            jwt = re.search(r"jwt_secret: (\S+)", text).group(1)
            self.assertRegex(key, r"^[0-9a-f]{64}$")
            self.assertGreaterEqual(len(jwt), 32)
            self.assertIn("other: keep", text)
            self.assertNotIn(key, r.stdout + r.stderr)
            self.assertNotIn(jwt, r.stdout + r.stderr)
            # second run keeps existing real values
            r2 = subprocess.run(["bash", os.path.join(HERE, "gen_secrets.sh"), cfg], capture_output=True, text=True)
            self.assertIn("Nothing changed", r2.stdout)
            self.assertEqual(open(cfg).read(), text)


if __name__ == "__main__":
    unittest.main()
