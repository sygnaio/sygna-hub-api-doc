#!/usr/bin/env python3
"""Validate a Sygna Hub config.yml before first start.

Usage: validate_config.py CONFIG_FILE [--strict]

Exit code 0 = no errors, 1 = errors found (warnings alone do not fail unless --strict).
Secret values are never printed: license_key, jwt_secret, data_encryption_key and
passwords are reported only as "set" / "placeholder" / "invalid format".

Uses PyYAML when installed, otherwise a small built-in parser that understands the
subset of YAML used by config.example.yml (nested maps, scalar lists, comments).
Standard library only.
"""
import re
import sys

DEFAULT_PASSWORDS = {"p@ssWord0"}
HEX = re.compile(r"^[0-9a-fA-F]+$")
LOCAL_HOST = re.compile(r"^https?://(localhost|127\.0\.0\.1)(:\d+)?(/|$)")


class ConfigSyntaxError(Exception):
    """Invalid YAML. Carries only a line number and a generic reason, never the line content
    (the line may hold a secret)."""

    def __init__(self, line, reason):
        super().__init__(reason)
        self.line = line
        self.reason = reason


# --------------------------------------------------------------------------- parsing
def _strip_comment(s):
    quote = None
    for i, ch in enumerate(s):
        if quote:
            if ch == quote:
                quote = None
        elif ch in "\"'":
            quote = ch
        elif ch == "#" and (i == 0 or s[i - 1] in " \t"):
            return s[:i]
    return s


def _scalar(s):
    s = s.strip()
    if s and s[0] in "\"'":
        if len(s) < 2 or s[-1] != s[0]:
            raise ValueError("unterminated quoted string")
        inner = s[1:-1]
        return inner.replace("''", "'") if s[0] == "'" else inner
    if s and s[0] in "@`!*&{[%|>":
        raise ValueError("a value cannot start with a character that YAML treats specially; put it in quotes")
    if re.search(r":(\s|$)", s):
        raise ValueError("a plain value cannot contain ': '; put it in quotes")
    low = s.lower()
    if low in ("true", "false"):
        return low == "true"
    if low in ("null", "~", ""):
        return "" if s == "" else None
    if re.fullmatch(r"-?\d+", s):
        return int(s)
    return s


def mini_yaml(text):
    rows = []
    for n, raw in enumerate(text.splitlines(), 1):
        body = _strip_comment(raw).rstrip()
        if not body.strip():
            continue
        if body.startswith("\t") or re.match(r" *\t", body):
            raise ConfigSyntaxError(n, "tab characters are not allowed for indentation")
        rows.append((len(body) - len(body.lstrip(" ")), body.strip(), n))

    def scalar(s, n):
        try:
            return _scalar(s)
        except ValueError as e:
            raise ConfigSyntaxError(n, str(e))

    def block(i, indent):
        if i >= len(rows):
            return None, i
        if rows[i][1].startswith("- ") or rows[i][1] == "-":
            out = []
            while i < len(rows) and rows[i][0] == indent and rows[i][1].startswith("-"):
                out.append(scalar(rows[i][1][1:], rows[i][2]))
                i += 1
            return out, i
        out = {}
        while i < len(rows) and rows[i][0] == indent and not rows[i][1].startswith("-"):
            n = rows[i][2]
            if ":" not in rows[i][1]:
                raise ConfigSyntaxError(n, "expected 'key: value'")
            key, _, rest = rows[i][1].partition(":")
            key, rest = key.strip(), rest.strip()
            if key in out:
                raise ConfigSyntaxError(n, "duplicate key")
            i += 1
            if rest:
                out[key] = scalar(rest, n)
            elif i < len(rows) and (rows[i][0] > indent or (rows[i][0] == indent and rows[i][1].startswith("-"))):
                out[key], i = block(i, rows[i][0])
            else:
                out[key] = ""
        return out, i

    data, used = block(0, rows[0][0] if rows else 0)
    if used < len(rows):
        raise ConfigSyntaxError(rows[used][2], "unexpected indentation")
    return data if isinstance(data, dict) else {}


def load(path):
    try:
        with open(path, encoding="utf-8-sig") as f:
            text = f.read()
    except UnicodeDecodeError:
        raise ConfigSyntaxError(0, "file is not valid UTF-8 text")
    try:
        import yaml  # type: ignore
    except ImportError:
        try:
            return mini_yaml(text)
        except RecursionError:
            raise ConfigSyntaxError(0, "nesting is too deep")

    class StrictLoader(yaml.SafeLoader):
        pass

    def construct_mapping(loader, node, deep=False):
        seen = set()
        for k, _ in node.value:
            key = loader.construct_object(k, deep=True)
            if key in seen:
                raise ConfigSyntaxError(k.start_mark.line + 1, "duplicate key")
            seen.add(key)
        return yaml.SafeLoader.construct_mapping(loader, node, deep)

    StrictLoader.add_constructor(yaml.resolver.BaseResolver.DEFAULT_MAPPING_TAG, construct_mapping)
    try:
        data = yaml.load(text, Loader=StrictLoader)  # noqa: S506 - SafeLoader subclass
    except yaml.YAMLError as e:
        mark = getattr(e, "problem_mark", None)
        raise ConfigSyntaxError((mark.line + 1) if mark else 0, "invalid YAML syntax")
    except RecursionError:
        raise ConfigSyntaxError(0, "nesting is too deep")
    return data if isinstance(data, dict) else {}


# ------------------------------------------------------------------------ validation
def validate(cfg):
    """Return a list of (level, message). level is 'ERROR' or 'WARN'."""
    out = []
    err = lambda m: out.append(("ERROR", m))
    warn = lambda m: out.append(("WARN", m))

    def get(section, key):
        sec = cfg.get(section)
        return sec.get(key) if isinstance(sec, dict) else None

    def s(section, key):
        v = get(section, key)
        return "" if v is None else str(v)

    def placeholder(v):
        return v == "" or "<" in v or ">" in v

    def check_https(label, v, required=True, allow_local=True):
        if placeholder(v):
            (err if required else warn)(f"{label} is empty or still a <placeholder>")
        elif v.startswith("https://"):
            pass
        elif allow_local and LOCAL_HOST.match(v):
            warn(f"{label} uses http on localhost - fine for local testing, not for production")
        else:
            err(f"{label} must be https (got a non-https URL)")

    # settings -----------------------------------------------------------------
    lic = s("settings", "license_key")
    if placeholder(lic) or set(lic) <= {"0"}:
        err("settings.license_key is empty/all zeros: put your Sygna Hub API key here (edit the file yourself)")
    elif not (len(lic) == 64 and HEX.match(lic)):
        warn("settings.license_key is not a 64-character hex string - double-check you copied the full key")

    vasp = s("settings", "vasp_code")
    if placeholder(vasp) or vasp in ("VASPUSNY1", "XXXXXXXX"):
        err("settings.vasp_code is empty or the example value: use the code from your registration email")
    elif len(vasp) != 8:
        warn("settings.vasp_code is usually 8 characters - verify against your registration email")

    jwt = s("settings", "jwt_secret")
    if placeholder(jwt) or jwt in DEFAULT_PASSWORDS:
        err("settings.jwt_secret is empty or the example value: run scripts/gen_secrets.sh")
    elif len(jwt) < 32:
        warn("settings.jwt_secret is shorter than 32 characters")

    key = s("settings", "data_encryption_key")
    if placeholder(key) or set(key) <= {"0"} or key == "000000000000000000000000000abcde":
        err("settings.data_encryption_key is empty or the example value: run scripts/gen_secrets.sh")
    elif not HEX.match(key):
        err("settings.data_encryption_key must be a HEX string (0-9, a-f only)")
    elif len(key) not in (32, 64):
        err("settings.data_encryption_key must be exactly 32 or 64 hex characters")
    if lic and key and lic == key:
        err("settings.data_encryption_key must not equal the license key / private key")

    admin = s("settings", "admin_account")
    if placeholder(admin) or "@" not in admin:
        err("settings.admin_account must be a real email address (it is your first console login)")
    pw = s("settings", "admin_password")
    if placeholder(pw) or pw in DEFAULT_PASSWORDS:
        err("settings.admin_password is empty or the example password: choose your own")
    else:
        specials = "~!@#$%^&*()_+`-={}|[]\\:\"<>?,./"
        problems = []
        if len(pw) < 6:
            problems.append("at least 6 letters")
        if not re.search(r"\d", pw):
            problems.append("a number")
        if not re.search(r"[A-Z]", pw):
            problems.append("an upper-case letter")
        if not any(c in specials for c in pw):
            problems.append("a special character")
        if problems:
            err("settings.admin_password must contain " + ", ".join(problems))

    hook = s("settings", "webhook_url")
    if hook and "google.com/sample-url" in hook:
        warn("settings.webhook_url is still the example URL - set your own https endpoint or remove it")
    elif hook:
        check_https("settings.webhook_url", hook, required=False, allow_local=False)

    # db -----------------------------------------------------------------------
    driver = s("db", "driver")
    if driver not in ("postgres", "mysql"):
        err("db.driver must be 'postgres' or 'mysql'")
    for k in ("user", "host", "name"):
        if placeholder(s("db", k)):
            err(f"db.{k} is empty")
    if str(s("db", "host")).strip().lower() in ("localhost", "127.0.0.1", "::1", "0.0.0.0"):
        err("db.host cannot be localhost: the backend runs in its own container. Use the database service name from "
            "docker-compose.yml (postgres) or your RDS endpoint")
    dbpw = s("db", "password")
    if placeholder(dbpw) or dbpw in DEFAULT_PASSWORDS:
        err("db.password is empty or the example password: choose your own (and use the same value for the database container)")
    port = get("db", "port")
    if not isinstance(port, int) or not (0 < port < 65536):
        err("db.port must be a number (postgres 5432, mysql 3306)")
    elif driver == "postgres" and port == 3306 or driver == "mysql" and port == 5432:
        warn("db.port does not match the usual default for db.driver")

    # server ---------------------------------------------------------------------
    check_https("server.callback_host", s("server", "callback_host"), allow_local=False)
    cb = s("server", "callback_host")
    if re.match(r"^https://(localhost|127\.0\.0\.1|\[::1\]|0\.0\.0\.0)(:\d+)?(/|$)", cb):
        err("server.callback_host points at localhost: Sygna Bridge must reach it from the internet")
    elif re.match(r"^https://[^/]+/.+", cb):
        warn("server.callback_host has a path: it should be the bare public origin (https://host[:port]), without /v1")
    if get("server", "enable_cors") is True:
        origins = get("server", "allow_origins")
        if not origins or not isinstance(origins, list):
            warn("server.enable_cors is true but server.allow_origins is empty: the console will be blocked by CORS")
        else:
            for o in origins:
                check_https("server.allow_origins entry", str(o))
    if get("server", "cookie_domain") not in (None, "") and not placeholder(s("server", "cookie_domain")):
        warn("server.cookie_domain is not required since Hub 1.17.0 and is being deprecated - you can remove it")

    # frontend / email ---------------------------------------------------------------
    furl = s("frontend", "url")
    check_https("frontend.url", furl, required=False)
    origins = get("server", "allow_origins")
    if get("server", "enable_cors") is True and isinstance(origins, list) and furl and not placeholder(furl):
        norm = lambda u: str(u).rstrip("/")
        if norm(furl) not in [norm(o) for o in origins]:
            warn("frontend.url is not listed in server.allow_origins: the console will be blocked by CORS if it is served from that origin")

    email = cfg.get("email_service")
    if isinstance(email, dict):
        if placeholder(str(email.get("host") or "")):
            warn("email_service.host is a placeholder: Email Protocol and password-reset mails will not work until set")
        if str(email.get("password") or "") in DEFAULT_PASSWORDS:
            warn("email_service.password is still the example password")
        if "tls_support" in email:
            warn("email_service.tls_support is deprecated: use encryption_mode (NONE | SSL/TLS | STARTTLS)")
        mode = email.get("encryption_mode")
        if mode is not None and str(mode) not in ("NONE", "SSL/TLS", "STARTTLS"):
            err("email_service.encryption_mode must be NONE, SSL/TLS or STARTTLS")
        if str(email.get("auth_type") or "login") == "xoauth2" and str(email.get("provider") or "") != "google":
            err("email_service.auth_type xoauth2 requires provider: google")

    g = cfg.get("google_login")
    if isinstance(g, dict) and (g.get("id") or g.get("secret")) and not (g.get("id") and g.get("secret")):
        err("google_login needs both id and secret (or leave both empty)")

    # out of scope blocks ----------------------------------------------------------
    for blk in ("trisa_server", "shyft_server"):
        if blk in cfg:
            warn(f"'{blk}' is present: TRISA/Shyft are not covered by this skill - remove the block unless you set it up on purpose")

    return out


def main(argv):
    args = [a for a in argv[1:] if not a.startswith("--")]
    strict = "--strict" in argv
    if len(args) != 1:
        print(__doc__)
        return 2
    try:
        cfg = load(args[0])
    except OSError as e:
        print(f"ERROR: cannot read {args[0]}: {e}")
        return 2
    except ConfigSyntaxError as e:
        where = f" at line {e.line}" if e.line else ""
        print(f"ERROR: {args[0]} is not valid YAML{where}: {e.reason}. (The line itself is not shown because it may contain a secret.)")
        return 1
    if not cfg:
        print("ERROR: file is empty or not a YAML mapping")
        return 1
    findings = validate(cfg)
    errors = [m for lvl, m in findings if lvl == "ERROR"]
    warns = [m for lvl, m in findings if lvl == "WARN"]
    for m in errors:
        print(f"ERROR  {m}")
    for m in warns:
        print(f"WARN   {m}")
    print(f"\n{len(errors)} error(s), {len(warns)} warning(s)")
    if errors or (strict and warns):
        return 1
    print("config looks good - safe to start Hub")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
