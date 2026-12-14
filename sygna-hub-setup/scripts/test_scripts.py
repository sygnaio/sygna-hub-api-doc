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


REPO_ROOT = os.path.abspath(os.path.join(HERE, "..", ".."))
UP_CFG = os.path.join(REPO_ROOT, "config.example.yml")
UP_CMP = os.path.join(REPO_ROOT, "docker-compose.yml")


@unittest.skipUnless(os.path.exists(UP_CFG) and os.path.exists(UP_CMP), "upstream example files not found (run inside the repo)")
class InitProject(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.TemporaryDirectory()
        up = os.path.join(self.d.name, "upstream")
        os.makedirs(up)
        for src in (UP_CFG, UP_CMP):
            with open(src) as f, open(os.path.join(up, os.path.basename(src)), "w") as g:
                g.write(f.read())
        with open(os.path.join(up, "versions.txt"), "w") as f:
            f.write("backend: stable=1.44.1 beta=1.44.1-beta.1\nconsole: stable=1.44.1 beta=1.44.1-beta.1\n")

    def tearDown(self):
        self.d.cleanup()

    def init(self, *extra, env="test"):
        return subprocess.run([sys.executable, "-I", os.path.join(HERE, "init_project.py"), "--dir", self.d.name, "--env", env,
                               "--callback-host", "https://hub.example.com", "--admin-account", "admin@example.com", *extra],
                              capture_output=True, text=True)

    def read(self, name):
        with open(os.path.join(self.d.name, name)) as f:
            return f.read()

    def test_writes_consistent_files_without_printing_secrets(self):
        r = self.init("--platform", "none")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        cfg, cmp_ = self.read("config.yml"), self.read("docker-compose.yml")
        dbpw = re.search(r"(?ms)^db:.*?^\s+password:\s*(\S+)", cfg).group(1)
        adminpw = re.search(r"admin_password:\s*(\S+)", cfg).group(1)
        self.assertIn("POSTGRES_PASSWORD=" + dbpw, cmp_)
        self.assertNotIn(dbpw, r.stdout + r.stderr)
        self.assertNotIn(adminpw, r.stdout + r.stderr)
        self.assertEqual(oct(os.stat(os.path.join(self.d.name, "config.yml")).st_mode & 0o777), "0o600")

    def test_generated_config_only_needs_registration_fields(self):
        self.assertEqual(self.init().returncode, 0)
        cfg = os.path.join(self.d.name, "config.yml")
        subprocess.run(["bash", os.path.join(HERE, "gen_secrets.sh"), cfg], capture_output=True, text=True, check=True)
        errs = errors(vc.validate(vc.load(cfg)))
        self.assertEqual(len(errs), 2, errs)
        self.assertTrue(any("license_key" in m for m in errs))
        self.assertTrue(any("vasp_code" in m for m in errs))

    def test_removes_out_of_scope_and_obsolete_items(self):
        self.assertEqual(self.init().returncode, 0)
        cfg, cmp_ = self.read("config.yml"), self.read("docker-compose.yml")
        for text in (cfg, cmp_):
            self.assertNotRegex(text.lower(), r"trisa|shyft")
        self.assertNotIn("cookie_domain", cfg)
        self.assertNotRegex(cmp_, r"(?m)^version:")
        self.assertNotIn("5432:5432", cmp_)
        self.assertNotIn("REOWN_PROJECT_ID=", cmp_)

    def test_ports_and_origins_are_consistent(self):
        self.assertEqual(self.init("--console-port", "18000", "--backend-port", "18080").returncode, 0)
        cfg, cmp_ = self.read("config.yml"), self.read("docker-compose.yml")
        self.assertIn("- 18000:80", cmp_)
        self.assertIn("- 18080:8080", cmp_)
        self.assertIn("BACKEND_API_URL=http://localhost:18080/v1", cmp_)
        self.assertIn("- http://localhost:18000", cfg)
        self.assertIn("url: http://localhost:18000", cfg)
        self.assertFalse(any("not listed in server.allow_origins" in m for lvl, m in vc.validate(vc.load(os.path.join(self.d.name, "config.yml")))))

    def test_image_tags_and_platform(self):
        self.assertEqual(self.init("--platform", "linux/amd64").returncode, 0)
        cmp_ = self.read("docker-compose.yml")
        self.assertIn("image: sygna/sygna-hub:latest-beta", cmp_)
        self.assertIn("image: sygna/sygna-hub-console:latest-beta", cmp_)
        self.assertEqual(cmp_.count("platform: linux/amd64"), 2)
        os.remove(os.path.join(self.d.name, "config.yml"))
        os.remove(os.path.join(self.d.name, "docker-compose.yml"))
        self.assertEqual(self.init("--platform", "none", env="prod").returncode, 0)
        cmp_ = self.read("docker-compose.yml")
        self.assertIn("image: sygna/sygna-hub:1.44.1", cmp_)
        self.assertNotIn("platform:", cmp_)

    def test_refuses_overwrite_without_force(self):
        self.assertEqual(self.init().returncode, 0)
        first = self.read("config.yml")
        r = self.init()
        self.assertEqual(r.returncode, 2)
        self.assertEqual(self.read("config.yml"), first)
        self.assertEqual(self.init("--force").returncode, 0)

    def test_stops_when_upstream_format_changed(self):
        path = os.path.join(self.d.name, "upstream", "docker-compose.yml")
        text = open(path).read().replace("Add this service if you want to use TRISA", "renamed marker")
        open(path, "w").write(text)
        r = self.init()
        self.assertEqual(r.returncode, 1)
        self.assertIn("Nothing was written", r.stdout)
        self.assertFalse(os.path.exists(os.path.join(self.d.name, "config.yml")))

    def test_rejects_http_callback_host(self):
        r = subprocess.run([sys.executable, "-I", os.path.join(HERE, "init_project.py"), "--dir", self.d.name, "--env", "test",
                            "--callback-host", "http://hub.example.com", "--admin-account", "a@b.co"], capture_output=True, text=True)
        self.assertNotEqual(r.returncode, 0)


if __name__ == "__main__":
    unittest.main()
