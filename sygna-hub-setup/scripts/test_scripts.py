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

    def test_localhost_database_and_callback_are_errors(self):
        self.assertTrue(any("db.host" in m for m in errors(run(GOOD, {"host: postgres": "host: localhost"}))))
        e = errors(run(GOOD, {"callback_host: https://api.example.com": "callback_host: https://localhost:8080"}))
        self.assertTrue(any("callback_host" in m and "localhost" in m for m in e), e)

    def test_callback_host_with_path_warns(self):
        f = run(GOOD, {"callback_host: https://api.example.com": "callback_host: https://api.example.com/v1"})
        self.assertTrue(any(lvl == "WARN" and "callback_host" in m for lvl, m in f), f)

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

    def test_path_level_parameters_are_printed(self):
        with open(self.path, "w") as f:
            f.write("openapi: 3.0.0\ninfo: {version: 1.0.0}\npaths:\n  /x/{id}:\n    parameters:\n      - {name: id, in: path, required: true, schema: {type: string}}\n    get: {summary: s, responses: {'200': {description: OK}}}\n")
        r = self.call("/x/{id}")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("path-level parameters", r.stdout)

    def test_unresolved_ref_is_flagged_not_empty(self):
        with open(self.path, "w") as f:
            f.write("openapi: 3.0.0\ninfo: {version: 1.0.0}\npaths:\n  /x:\n    get: {summary: s, responses: {'200': {description: OK, content: {a/b: {schema: {$ref: '#/components/schemas/Missing'}}}}}}\n")
        r = self.call("/x", "get")
        self.assertIn("reference target not found", r.stdout)

    def test_empty_file_and_null_path_item_do_not_crash(self):
        for text in ("", "paths:\n  /x:\n", "paths:\n  /x:\n  /y:\n    get: {summary: ok}\n"):
            with open(self.path, "w") as f:
                f.write(text)
            for args in (("list",), ("/x",), ("search", "ok")):
                r = self.call(*args)
                self.assertNotIn("Traceback", r.stdout + r.stderr, (text, args))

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

    def test_example_smtp_password_is_not_left_in_generated_config(self):
        self.assertEqual(self.init().returncode, 0)
        email_block = self.read("config.yml").split("\nemail_service:", 1)[1].split("\nfrontend:", 1)[0]
        self.assertNotIn("p@ssWord0", email_block)

    def test_force_backs_up_old_files_with_mode_600(self):
        self.assertEqual(self.init().returncode, 0)
        old_cfg = self.read("config.yml")
        r = self.init("--force")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        baks = [f for f in os.listdir(self.d.name) if f.startswith("config.yml.bak-")]
        self.assertEqual(len(baks), 1)
        path = os.path.join(self.d.name, baks[0])
        with open(path) as f:
            self.assertEqual(f.read(), old_cfg)
        self.assertEqual(oct(os.stat(path).st_mode & 0o777), "0o600")
        self.assertNotIn(old_cfg.split("password:")[1].split()[0], r.stdout + r.stderr)

    def test_force_refused_when_db_directory_exists(self):
        self.assertEqual(self.init().returncode, 0)
        os.makedirs(os.path.join(self.d.name, "db"))
        before = self.read("config.yml")
        r = self.init("--force")
        self.assertEqual(r.returncode, 2)
        self.assertIn("--allow-existing-db", r.stdout)
        self.assertEqual(self.read("config.yml"), before)
        self.assertFalse([f for f in os.listdir(self.d.name) if ".bak-" in f])
        r = self.init("--force", "--allow-existing-db")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertTrue([f for f in os.listdir(self.d.name) if f.startswith("config.yml.bak-")])

    def test_email_must_start_with_alphanumeric(self):
        r = subprocess.run([sys.executable, "-I", os.path.join(HERE, "init_project.py"), "--dir", self.d.name, "--env", "test",
                            "--callback-host", "https://hub.example.com", "--admin-account", "%a@example.com"],
                           capture_output=True, text=True)
        self.assertNotEqual(r.returncode, 0)
        self.assertFalse(os.path.exists(os.path.join(self.d.name, "config.yml")))

    def test_bad_version_tag_in_versions_txt_is_rejected_for_prod(self):
        with open(os.path.join(self.d.name, "upstream", "versions.txt"), "w") as f:
            f.write("backend: stable=latest beta=x\nconsole: stable=1.2.3 beta=x\n")
        r = self.init("--frontend-url", "https://hub-console.example.com", env="prod")
        self.assertEqual(r.returncode, 1)
        self.assertIn("stable backend", r.stdout)

    def test_prod_requires_https_api_url_and_distinct_ports(self):
        r = self.init("--frontend-url", "https://c.example.com", "--backend-api-url", "http://hub.example.com/v1", "--image-tag", "1.2.3", env="prod")
        self.assertNotEqual(r.returncode, 0)
        r = self.init("--console-port", "9000", "--backend-port", "9000")
        self.assertNotEqual(r.returncode, 0)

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
        self.assertEqual(self.init("--platform", "none", "--frontend-url", "https://hub.example.com", env="prod").returncode, 0)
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


class ValidateSyntaxErrors(unittest.TestCase):
    def check(self, text):
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "c.yml")
            with open(path, "w") as f:
                f.write(text)
            return subprocess.run([sys.executable, "-I", os.path.join(HERE, "validate_config.py"), path],
                                  capture_output=True, text=True)

    def test_invalid_values_report_line_not_content(self):
        for text, reason in (("settings:\n  admin_password: @Secret1!xyz\n", "line 2"),
                             ('settings:\n  jwt_secret: "unterminated-secret\n', "at line"),
                             ("settings:\n  a: 1\n  a: 2\n", "duplicate key")):
            r = self.check(text)
            self.assertEqual(r.returncode, 1, r.stdout)
            self.assertIn("not valid YAML", r.stdout)
            self.assertIn(reason, r.stdout)
            self.assertNotIn("Secret1", r.stdout + r.stderr)
            self.assertNotIn("unterminated-secret", r.stdout + r.stderr)
            self.assertNotIn("Traceback", r.stdout + r.stderr)


class GenSecretsHardening(unittest.TestCase):
    def run_gs(self, path, *extra):
        return subprocess.run(["bash", os.path.join(HERE, "gen_secrets.sh"), path, *extra], capture_output=True, text=True)

    def test_missing_keys_fail_and_leave_file_unchanged(self):
        with tempfile.TemporaryDirectory() as d:
            cfg = os.path.join(d, "c.yml")
            with open(cfg, "w") as f:
                f.write("settings:\n  other: x\n")
            r = self.run_gs(cfg)
            self.assertEqual(r.returncode, 1)
            self.assertNotIn("Generated", r.stdout)
            self.assertEqual(open(cfg).read(), "settings:\n  other: x\n")
            self.assertEqual([n for n in os.listdir(d) if n.startswith(".gen_secrets")], [])

    def test_only_settings_section_is_modified(self):
        with tempfile.TemporaryDirectory() as d:
            cfg = os.path.join(d, "c.yml")
            body = ("decoy:\n  jwt_secret: p@ssWord0\nsettings:\n  jwt_secret: \"p@ssWord0\"\n"
                    "  data_encryption_key: 000000000000000000000000000abcde  # example\n  keep: 1\n")
            with open(cfg, "w") as f:
                f.write(body)
            r = self.run_gs(cfg)
            self.assertEqual(r.returncode, 0, r.stderr)
            lines = open(cfg).read().splitlines()
            self.assertEqual(lines[1], "  jwt_secret: p@ssWord0")
            self.assertNotIn("p@ssWord0", lines[3])
            self.assertRegex(lines[4], r"^  data_encryption_key: [0-9a-f]{64}$")
            self.assertEqual(lines[5], "  keep: 1")
            self.assertEqual(oct(os.stat(cfg).st_mode & 0o777), "0o600")
            self.assertEqual([n for n in os.listdir(d) if n.startswith(".gen_secrets")], [])

    def test_symlink_is_refused(self):
        with tempfile.TemporaryDirectory() as d:
            real, link = os.path.join(d, "real.yml"), os.path.join(d, "link.yml")
            with open(real, "w") as f:
                f.write("settings:\n  jwt_secret: p@ssWord0\n  data_encryption_key: x\n")
            os.symlink(real, link)
            r = self.run_gs(link)
            self.assertEqual(r.returncode, 1)
            self.assertIn("symlink", r.stderr)
            self.assertIn("p@ssWord0", open(real).read())


class HealthcheckArgs(unittest.TestCase):
    def test_rejects_non_numeric_wait_and_bad_urls(self):
        hc = os.path.join(HERE, "healthcheck.sh")
        r = subprocess.run(["bash", hc, "--wait", "1;touch x"], capture_output=True, text=True)
        self.assertEqual(r.returncode, 2)
        r = subprocess.run(["bash", hc, "--backend", "-Kfile", "--wait", "1"], capture_output=True, text=True)
        self.assertEqual(r.returncode, 2)


@unittest.skipUnless(os.path.exists(UP_CFG) and os.path.exists(UP_CMP), "upstream example files not found (run inside the repo)")
class InitProjectHardening(InitProject):
    """Re-uses the fixture of InitProject (its own tests run again; they are cheap)."""

    def raw(self, *args):
        return subprocess.run([sys.executable, "-I", os.path.join(HERE, "init_project.py"), "--dir", self.d.name, *args],
                              capture_output=True, text=True)

    def base(self, **over):
        a = {"--env": "test", "--callback-host": "https://hub.example.com", "--admin-account": "admin@example.com"}
        a.update(over)
        return [x for kv in a.items() for x in kv]

    def test_rejects_injection_attempts(self):
        for over in ({"--admin-account": "a@b.com\n  license_key: stolen"}, {"--admin-account": "a: b@c.com"},
                     {"--callback-host": "https://h.example.com/x # y: z"}, {"--callback-host": 'https://h.example.com/"x'},
                     {"--image-tag": "1.0\n    privileged: true"}, {"--frontend-url": "http://localhost:8000 # x"},
                     {"--backend-api-url": "http://h/v1\nfoo: bar"}):
            r = self.raw(*self.base(**over))
            self.assertNotEqual(r.returncode, 0, over)
            self.assertFalse(os.path.exists(os.path.join(self.d.name, "config.yml")), over)

    def test_prod_requires_https_frontend_and_uses_public_api_url(self):
        r = self.raw(*self.base(**{"--env": "prod"}))
        self.assertNotEqual(r.returncode, 0)
        r = self.raw(*self.base(**{"--env": "prod", "--frontend-url": "http://hub.example.com"}))
        self.assertNotEqual(r.returncode, 0)
        r = self.raw(*self.base(**{"--env": "prod", "--frontend-url": "https://hub.example.com"}), "--platform", "none")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("BACKEND_API_URL=https://hub.example.com/v1", self.read("docker-compose.yml"))
        cfg = self.read("config.yml")
        self.assertIn("- https://hub.example.com", cfg)
        self.assertNotIn("localhost", cfg.replace("# ", ""))

    def test_prod_fails_when_stable_version_unknown(self):
        with open(os.path.join(self.d.name, "upstream", "versions.txt"), "w") as f:
            f.write("backend: stable=unknown beta=unknown\nconsole: stable=unknown beta=unknown\n")
        r = self.raw(*self.base(**{"--env": "prod", "--frontend-url": "https://hub.example.com"}))
        self.assertEqual(r.returncode, 1)
        self.assertIn("--image-tag", r.stdout)
        self.assertFalse(os.path.exists(os.path.join(self.d.name, "docker-compose.yml")))

    def test_warns_about_risky_compose_settings(self):
        path = os.path.join(self.d.name, "upstream", "docker-compose.yml")
        text = open(path).read().replace("  backend:\n", "  backend:\n    privileged: true\n", 1)
        open(path, "w").write(text)
        r = self.raw(*self.base(), "--platform", "none")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("WARNING", r.stdout)
        self.assertIn("privileged", r.stdout)

    def test_no_temp_files_left_and_symlink_refused(self):
        self.assertEqual(self.raw(*self.base(), "--platform", "none").returncode, 0)
        self.assertEqual([n for n in os.listdir(self.d.name) if ".tmp" in n], [])
        os.remove(os.path.join(self.d.name, "config.yml"))
        os.symlink(os.path.join(self.d.name, "docker-compose.yml"), os.path.join(self.d.name, "config.yml"))
        r = self.raw(*self.base(), "--platform", "none", "--force")
        self.assertEqual(r.returncode, 1)
        self.assertIn("symlink", r.stdout)


class ReviewRound2(unittest.TestCase):
    def run_validate(self, data: bytes):
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "c.yml")
            with open(path, "wb") as f:
                f.write(data)
            return subprocess.run([sys.executable, "-I", os.path.join(HERE, "validate_config.py"), path], capture_output=True, text=True)

    def test_specially_leading_values_and_trailing_garbage_are_invalid(self):
        for text in ("settings:\n  admin_password: !Secret1abc\n", "settings:\n  admin_password: *Secret1abc\n",
                     "settings:\n  admin_password: {Secret1abc\n", "settings:\n  admin_password: a: Secret1abc\n",
                     "settings:\n  a: 1\n   zzz: 1\n", "settings:\n  a: 1\nSECRETX: [\n"):
            r = self.run_validate(text.encode())
            self.assertEqual(r.returncode, 1, text + r.stdout)
            self.assertIn("not valid YAML", r.stdout, text)
            self.assertNotIn("Secret1", r.stdout + r.stderr)
            self.assertNotIn("SECRETX", r.stdout + r.stderr)

    def test_bom_is_accepted(self):
        r = self.run_validate(b"\xef\xbb\xbf" + GOOD.encode())
        self.assertEqual(r.returncode, 0, r.stdout)

    def test_binary_input_gives_generic_message(self):
        r = self.run_validate(b"\xff\xfe\x00\x80binary\x81\x82")
        self.assertEqual(r.returncode, 1)
        self.assertNotIn("Traceback", r.stdout + r.stderr)
        self.assertIn("not valid", r.stdout)

    def test_duplicate_key_message_does_not_echo_the_key(self):
        r = self.run_validate(b"settings:\n  SECRETNAME: 1\n  SECRETNAME: 2\n")
        self.assertIn("duplicate key", r.stdout)
        self.assertNotIn("SECRETNAME", r.stdout)

    def test_gen_secrets_handles_crlf_and_comment_only_values(self):
        with tempfile.TemporaryDirectory() as d:
            cfg = os.path.join(d, "c.yml")
            with open(cfg, "wb") as f:
                f.write(b"settings:\r\n  jwt_secret: # note\r\n  data_encryption_key: 000000000000000000000000000abcde\r\n  keep: 1\r\n")
            r = subprocess.run(["bash", os.path.join(HERE, "gen_secrets.sh"), cfg], capture_output=True, text=True)
            self.assertEqual(r.returncode, 0, r.stderr)
            data = open(cfg, "rb").read()
            lines = data.split(b"\r\n")
            self.assertRegex(lines[1].decode(), r"^  jwt_secret: [A-Za-z0-9]{40,}$")
            self.assertRegex(lines[2].decode(), r"^  data_encryption_key: [0-9a-f]{64}$")
            self.assertEqual(lines[3], b"  keep: 1")
            self.assertNotIn(b"\n", data.replace(b"\r\n", b""))   # no mixed line endings


@unittest.skipUnless(os.path.exists(UP_CFG) and os.path.exists(UP_CMP), "upstream example files not found (run inside the repo)")
class InitProjectRound2(InitProject):
    def raw(self, *args):
        return subprocess.run([sys.executable, "-I", os.path.join(HERE, "init_project.py"), "--dir", self.d.name, *args],
                              capture_output=True, text=True)

    def test_trailing_newline_and_overlong_values_rejected(self):
        base = ["--env", "test", "--callback-host", "https://hub.example.com", "--admin-account", "admin@example.com"]
        for flag, bad in (("--admin-account", "a@b.com\n"), ("--callback-host", "https://h.example.com\n"),
                          ("--image-tag", "x\n"), ("--callback-host", "https://" + "a" * 400 + ".com")):
            args = list(base)
            if flag == "--image-tag":
                args += [flag, bad]
            else:
                args[args.index(flag) + 1] = bad
            r = self.raw(*args)
            self.assertNotEqual(r.returncode, 0, (flag, bad[:20]))
            self.assertFalse(os.path.exists(os.path.join(self.d.name, "config.yml")))

    def test_prod_rejects_floating_tag(self):
        r = self.raw("--env", "prod", "--callback-host", "https://hub.example.com", "--admin-account", "a@b.co",
                     "--frontend-url", "https://hub.example.com", "--image-tag", "latest")
        self.assertNotEqual(r.returncode, 0)

    def test_force_with_existing_db_directory_warns(self):
        args = ["--env", "test", "--callback-host", "https://hub.example.com", "--admin-account", "a@b.co", "--platform", "none"]
        self.assertEqual(self.raw(*args).returncode, 0)
        os.mkdir(os.path.join(self.d.name, "db"))
        r = self.raw(*args, "--force", "--allow-existing-db")
        self.assertEqual(r.returncode, 0, r.stdout)
        self.assertIn("existing ./db", r.stdout)


if __name__ == "__main__":
    unittest.main()
