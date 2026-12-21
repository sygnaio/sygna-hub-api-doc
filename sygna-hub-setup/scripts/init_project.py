#!/usr/bin/env python3
"""Create config.yml and docker-compose.yml for a first Sygna Hub deployment.

Usage:
  init_project.py --env {test,prod} --callback-host https://hub.example.com \\
                  --admin-account admin@example.com [--dir ./sygna-hub]
                  [--console-port 8000] [--backend-port 8080] [--frontend-url URL]
                  [--backend-api-url URL] [--image-tag TAG]
                  [--platform {auto,linux/amd64,none}] [--force]

Reads  DIR/upstream/config.example.yml and DIR/upstream/docker-compose.yml
       (download them first with fetch_latest.sh).
Writes DIR/config.yml and DIR/docker-compose.yml (mode 600).

What it does
  * Random DB password and admin password, written to BOTH files where needed and never printed.
  * Image tags: --env test -> latest-beta (Sygna TEST/dev licenses); --env prod -> latest
    stable tag from DIR/upstream/versions.txt (or --image-tag).
  * Adds `platform: linux/amd64` on ARM machines (Sygna images are amd64 only).
  * Removes TRISA/Shyft leftovers, cookie_domain, the obsolete compose `version`, the published DB port.
  * Applies the console/backend ports consistently (allow_origins, frontend.url, BACKEND_API_URL).
    --env prod requires --frontend-url (https); BACKEND_API_URL then defaults to <callback-host>/v1.
  * Validates every value strictly before writing (no newlines, quotes, '#', spaces), so values
    cannot inject extra YAML keys.
  * Writes both files atomically (mode 600 temp files, then rename) and scans the generated
    compose file for risky settings (privileged, host networking, docker.sock, unknown images).
  * Leaves license_key and vasp_code EMPTY: you type them into config.yml yourself.
  * jwt_secret and data_encryption_key are generated afterwards by gen_secrets.sh.

If an expected line is missing from the upstream files (upstream format changed) the script stops
with an error instead of writing a possibly wrong file; edit the files by hand in that case.
Standard library only.
"""
import argparse
import os
import platform as pyplatform
import re
import secrets
import time
import string
import sys

ALNUM = string.ascii_letters + string.digits
EMAIL_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9._%+-]*@[A-Za-z0-9-]+(\.[A-Za-z0-9-]+)*\.[A-Za-z]{2,}")
URL_RE = re.compile(r"https?://[A-Za-z0-9]([A-Za-z0-9.-]*[A-Za-z0-9])?(:[0-9]{1,5})?(/[A-Za-z0-9._~/-]*)?")
TAG_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,127}")
MAX_URL = 300
FLOATING_TAGS = ("latest", "latest-beta")


class InitError(Exception):
    pass


# ----------------------------------------------------------------- line helpers
def _block(lines, start_re, boundary_re, what):
    """Return (start, end) of a block: from the line matching start_re up to the next boundary."""
    start = next((i for i, l in enumerate(lines) if re.match(start_re, l)), None)
    if start is None:
        raise InitError(f"expected '{what}' not found in upstream file")
    end = len(lines)
    for j in range(start + 1, len(lines)):
        if re.match(boundary_re, lines[j]):
            end = j
            break
    return start, end


def yaml_section(lines, name):
    return _block(lines, rf"^{re.escape(name)}:\s*(#.*)?$", r"^[A-Za-z_][\w-]*:", f"{name}:")


def compose_service(lines, name):
    return _block(lines, rf"^  {re.escape(name)}:\s*(#.*)?$", r"^(  [A-Za-z_][\w-]*:|[A-Za-z_])", f"service '{name}'")


def set_key(lines, block, key, value):
    """Replace the first active `key:` line inside block=(start,end)."""
    s, e = block
    for i in range(s + 1, e):
        m = re.match(rf"^(\s+){re.escape(key)}:(\s|$)", lines[i])
        if m:
            lines[i] = f"{m.group(1)}{key}: {value}"
            return
    raise InitError(f"expected key '{key}' not found in its section")


def remove_key(lines, key, required=False):
    """Delete an active `key:` line together with the comment lines directly above it."""
    idx = next((i for i, l in enumerate(lines) if re.match(rf"^\s+{re.escape(key)}:", l)), None)
    if idx is None:
        if required:
            raise InitError(f"expected key '{key}' not found")
        return False
    start = idx
    while start > 0 and re.match(r"^\s*#", lines[start - 1]):
        start -= 1
    del lines[start:idx + 1]
    return True


def url_ok(u):
    return len(u) <= MAX_URL and URL_RE.fullmatch(u) is not None


# --------------------------------------------------------------------- generators
def make_passwords():
    db = "".join(secrets.choice(ALNUM) for _ in range(24))
    # admin password must have a number, an upper-case letter and a special character
    admin = "".join(secrets.choice(ALNUM) for _ in range(12)) + "Aa1!"
    return db, admin


def build_config(text, a, db_password, admin_password):
    lines = text.splitlines()
    # drop commented TRISA/Shyft tail (only if the tail is nothing but comments/blank lines)
    tail = next((i for i, l in enumerate(lines) if re.match(r"^#\s*(trisa_server|shyft_server):", l)), None)
    if tail is not None:
        if any(l.strip() and not l.lstrip().startswith("#") for l in lines[tail:]):
            raise InitError("unexpected active content after the TRISA/Shyft comment blocks")
        del lines[tail:]
    if re.search(r"(?m)^(trisa_server|shyft_server):", "\n".join(lines)):
        raise InitError("upstream config has active trisa_server/shyft_server blocks; edit by hand")

    st = yaml_section(lines, "settings")
    set_key(lines, st, "license_key", '""')
    set_key(lines, st, "vasp_code", '""')
    set_key(lines, st, "admin_account", a.admin_account)
    set_key(lines, st, "admin_password", admin_password)
    set_key(lines, st, "webhook_url", '""')

    db = yaml_section(lines, "db")
    set_key(lines, db, "driver", "postgres")
    set_key(lines, db, "host", "postgres")
    set_key(lines, db, "password", db_password)
    set_key(lines, db, "port", "5432")

    srv = yaml_section(lines, "server")
    set_key(lines, srv, "callback_host", a.callback_host)
    # first list item under allow_origins -> console origin
    s, e = srv
    ao = next((i for i in range(s, e) if re.match(r"^\s+allow_origins:", lines[i])), None)
    if ao is None:
        raise InitError("expected key 'allow_origins' not found in its section")
    item = next((i for i in range(ao + 1, e) if re.match(r"^\s+-\s+\S", lines[i])), None)
    if item is None:
        raise InitError("expected an entry under allow_origins")
    indent = re.match(r"^(\s+)", lines[item]).group(1)
    lines[item] = f"{indent}- {origin_of(a.frontend_url)}"

    fe = yaml_section(lines, "frontend")
    set_key(lines, fe, "url", a.frontend_url)

    # never leave the example SMTP password in a generated file (Email is optional; validate_config warns)
    try:
        set_key(lines, yaml_section(lines, "email_service"), "password", '""')
    except InitError:
        pass

    remove_key(lines, "cookie_domain")
    remove_key(lines, "tls_support")

    # read back db identity for the compose file
    out = "\n".join(lines) + "\n"
    dbu = re.search(r"(?ms)^db:.*?^\s+user:\s*(\S+)", out).group(1)
    dbn = re.search(r"(?ms)^db:.*?^\s+name:\s*(\S+)", out).group(1)
    return out, dbu, dbn


def origin_of(url):
    m = re.match(r"^(https?://[^/]+)", url)
    if not m:
        raise InitError(f"not a valid http(s) URL: {url}")
    return m.group(1)


def build_compose(text, a, db_password, db_user, db_name, tags, platform_line):
    lines = text.splitlines()
    lines = [l for l in lines if not re.match(r'^version:\s*["\']?[\d.]+["\']?\s*$', l)]
    cut = next((i for i, l in enumerate(lines) if "Add this service if you want to use TRISA" in l), None)
    if cut is None:
        raise InitError("TRISA marker comment not found in upstream compose; edit by hand")
    del lines[cut:]
    while lines and not lines[-1].strip():
        lines.pop()

    # postgres: credentials, no published port
    pg = compose_service(lines, "postgres")
    s, e = pg
    for key, val in (("POSTGRES_PASSWORD", db_password), ("POSTGRES_USER", db_user), ("POSTGRES_DB", db_name)):
        for i in range(s, e):
            if re.match(rf"^\s+-\s+{key}=", lines[i]):
                lines[i] = re.sub(rf"({key}=).*", lambda m: m.group(1) + val, lines[i])
                break
        else:
            raise InitError(f"{key} not found in the postgres service")
    pidx = next((i for i in range(s, e) if re.match(r"^    ports:\s*$", lines[i])), None)
    if pidx is not None:
        j = pidx + 1
        while j < len(lines) and re.match(r"^      -\s", lines[j]):
            j += 1
        del lines[pidx:j]

    # frontend
    fe = compose_service(lines, "frontend")
    s, e = fe
    set_port(lines, s, e, r"^      -\s+\d+:80\s*$", f"      - {a.console_port}:80")
    for i in range(s, e):
        if re.match(r"^\s+-\s+BACKEND_API_URL=", lines[i]):
            lines[i] = re.sub(r"(BACKEND_API_URL=).*", lambda m: m.group(1) + a.backend_api_url, lines[i])
            break
    else:
        raise InitError("BACKEND_API_URL not found in the frontend service")
    lines[:] = [l for l in lines if not re.match(r"^\s+-\s+REOWN_PROJECT_ID=", l)]
    set_image(lines, "frontend", "sygna/sygna-hub-console", tags["console"], platform_line)

    # backend
    be = compose_service(lines, "backend")
    s, e = be
    set_port(lines, s, e, r"^      -\s+\d+:8080\s*$", f"      - {a.backend_port}:8080")
    set_image(lines, "backend", "sygna/sygna-hub", tags["backend"], platform_line)
    return "\n".join(lines) + "\n"


def set_port(lines, s, e, pattern, new):
    for i in range(s, e):
        if re.match(pattern, lines[i]):
            lines[i] = new
            return
    raise InitError(f"expected published port line matching {pattern!r} not found")


def set_image(lines, service, repo, tag, platform_line):
    s, e = compose_service(lines, service)
    for i in range(s, e):
        if re.match(rf"^\s+image:\s*{re.escape(repo)}:\S+", lines[i]):
            lines[i] = re.sub(rf"({re.escape(repo)}:)\S+", lambda m: m.group(1) + tag, lines[i])
            if platform_line and not re.match(r"^\s+platform:", lines[i + 1]):
                lines.insert(i + 1, platform_line)
            return
    raise InitError(f"image line for {repo} not found in service {service}")


def read_tags(upstream_dir, env, override):
    if override:
        return {"backend": override, "console": override}, []
    if env == "test":
        return {"backend": "latest-beta", "console": "latest-beta"}, []
    notes, tags = [], {}
    try:
        with open(os.path.join(upstream_dir, "versions.txt"), encoding="utf-8") as f:
            content = f.read()
    except OSError:
        content = ""
    for key in ("backend", "console"):
        m = re.search(rf"^{key}: stable=(\S+)", content, re.M)
        if m and m.group(1) != "unknown" and TAG_RE.fullmatch(m.group(1)) and m.group(1) not in FLOATING_TAGS:
            tags[key] = m.group(1)
        else:
            raise InitError(f"could not determine the latest stable {key} version (see upstream/versions.txt). "
                            "Pass --image-tag X.Y.Z explicitly; production should not use a floating tag.")
    return tags, notes


def risky_compose(text):
    """Warn about settings in the generated compose file that give a container extra power."""
    findings = []
    for pat, why in ((r"(?m)^\s+privileged:\s*true", "privileged container"),
                     (r"(?m)^\s+network_mode:\s*[\"']?host", "host networking"),
                     (r"(?m)^\s+pid:\s*[\"']?host", "host PID namespace"),
                     (r"(?m)^\s+cap_add:", "added Linux capabilities"),
                     (r"(?m)^\s+devices:", "host devices"),
                     (r"docker\.sock", "Docker socket mount"),
                     (r"(?m)^\s+-\s*[\"']?(/|~|\.\./)[^:\s]*:[^\s]*", "bind mount outside the project folder")):
        if re.search(pat, text):
            findings.append(why)
    for m in re.finditer(r"(?m)^\s+image:\s*(\S+)", text):
        img = m.group(1)
        if not re.match(r"^(sygna/sygna-hub(-console)?|postgres|mysql|nginx):", img):
            findings.append(f"unexpected image {img}")
    return findings


def backup_file(path):
    """Copy path to path.bak-<timestamp> with mode 600 (never overwrites an earlier backup)."""
    if os.path.islink(path):
        raise InitError(f"{path} is a symlink; refusing to back it up or replace it")
    stamp = time.strftime("%Y%m%d-%H%M%S")
    for n in range(100):
        dest = f"{path}.bak-{stamp}" + (f"-{n}" if n else "")
        try:
            fd = os.open(dest, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        except FileExistsError:
            continue
        with open(path, "rb") as src, os.fdopen(fd, "wb") as out:
            out.write(src.read())
        return dest
    raise InitError(f"could not create a backup name for {path}")


def write_atomically(files):
    """files: list of (path, content). Write all temp files first (mode 600), then rename."""
    temps = []
    try:
        for path, content in files:
            if os.path.islink(path):
                raise InitError(f"{path} is a symlink; refusing to write through it")
            tmp = f"{path}.tmp{os.getpid()}"
            fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
            temps.append((tmp, path))
            with os.fdopen(fd, "w", encoding="utf-8") as f:
                f.write(content)
        for tmp, path in temps:
            os.replace(tmp, path)
        temps = []
    finally:
        for tmp, _ in temps:
            try:
                os.remove(tmp)
            except OSError:
                pass


# ------------------------------------------------------------------------- main
def parse(argv):
    p = argparse.ArgumentParser(description="Create config.yml and docker-compose.yml for Sygna Hub.")
    p.add_argument("--dir", default="./sygna-hub")
    p.add_argument("--env", required=True, choices=("test", "prod"))
    p.add_argument("--callback-host", required=True)
    p.add_argument("--admin-account", required=True)
    p.add_argument("--console-port", type=int, default=8000)
    p.add_argument("--backend-port", type=int, default=8080)
    p.add_argument("--frontend-url")
    p.add_argument("--backend-api-url", help="URL the browser uses to reach the API, including /v1")
    p.add_argument("--image-tag")
    p.add_argument("--platform", choices=("auto", "linux/amd64", "none"), default="auto")
    p.add_argument("--force", action="store_true",
                   help="replace existing config.yml/docker-compose.yml (they are backed up first)")
    p.add_argument("--allow-existing-db", action="store_true",
                   help="with --force: proceed although ./db exists (new DB passwords will NOT match it)")
    a = p.parse_args(argv)
    a.callback_host = a.callback_host.rstrip("/")
    if not a.callback_host.startswith("https://") or not url_ok(a.callback_host):
        p.error("--callback-host must be a plain https:// URL without spaces, quotes or '#' (Sygna Bridge calls it)")
    if len(a.admin_account) > 254 or not EMAIL_RE.fullmatch(a.admin_account):
        p.error("--admin-account must be a plain email address")
    if a.image_tag is not None and not TAG_RE.fullmatch(a.image_tag):
        p.error("--image-tag may only contain letters, digits, '.', '_' and '-'")
    for name in ("console_port", "backend_port"):
        if not 0 < getattr(a, name) < 65536:
            p.error(f"--{name.replace('_', '-')} must be a valid port")
    if a.console_port == a.backend_port:
        p.error("--console-port and --backend-port must be different")
    if a.env == "prod" and a.image_tag in FLOATING_TAGS:
        p.error("a production deployment should pin an X.Y.Z image tag, not a floating tag")
    if a.env == "prod" and not a.frontend_url:
        p.error("--frontend-url (https public URL of the console) is required with --env prod")
    a.frontend_url = (a.frontend_url or f"http://localhost:{a.console_port}").rstrip("/")
    if not url_ok(a.frontend_url):
        p.error("--frontend-url must be a plain http(s) URL without spaces, quotes or '#'")
    if a.env == "prod" and not a.frontend_url.startswith("https://"):
        p.error("--frontend-url must be https with --env prod")
    default_api = a.callback_host + "/v1" if a.env == "prod" else f"http://localhost:{a.backend_port}/v1"
    a.backend_api_url = (a.backend_api_url or default_api).rstrip("/")
    if not url_ok(a.backend_api_url):
        p.error("--backend-api-url must be a plain http(s) URL without spaces, quotes or '#'")
    if a.env == "prod" and not a.backend_api_url.startswith("https://"):
        p.error("--backend-api-url must be https with --env prod")
    return a


def main(argv):
    a = parse(argv)
    up = os.path.join(a.dir, "upstream")
    cfg_in, cmp_in = os.path.join(up, "config.example.yml"), os.path.join(up, "docker-compose.yml")
    for f in (cfg_in, cmp_in):
        if not os.path.exists(f):
            print(f"ERROR: {f} not found. Run fetch_latest.sh {a.dir} first.")
            return 2
    cfg_out, cmp_out = os.path.join(a.dir, "config.yml"), os.path.join(a.dir, "docker-compose.yml")
    existing = [f for f in (cfg_out, cmp_out) if os.path.exists(f)]
    if existing and not a.force:
        print("ERROR: refusing to overwrite existing file(s): " + ", ".join(existing) + " (use --force to replace them)")
        return 2
    if existing and os.path.isdir(os.path.join(a.dir, "db")) and not a.allow_existing_db:
        print("ERROR: an existing ./db directory was found. Regenerating config.yml creates NEW database passwords and a "
              "NEW data_encryption_key, which would not match the existing database. Edit the existing files instead, "
              "or back up and remove ./db first. To proceed anyway add --allow-existing-db.")
        return 2

    machine = pyplatform.machine().lower()
    arm = machine in ("arm64", "aarch64")
    add_platform = a.platform == "linux/amd64" or (a.platform == "auto" and arm)
    platform_line = "    platform: linux/amd64" if add_platform else None

    try:
        tags, notes = read_tags(up, a.env, a.image_tag)
        db_pw, admin_pw = make_passwords()
        with open(cfg_in, encoding="utf-8") as f:
            config, dbu, dbn = build_config(f.read(), a, db_pw, admin_pw)
        with open(cmp_in, encoding="utf-8") as f:
            compose = build_compose(f.read(), a, db_pw, dbu, dbn, tags, platform_line)
    except InitError as e:
        print(f"ERROR: {e}\nNothing was written. Upstream format may have changed; edit the files by hand following references/docker-compose.md.")
        return 1

    try:
        for f in existing:
            print(f"Backed up {f} -> {backup_file(f)} (mode 600; it contains your old secrets, delete it when no longer needed)")
        write_atomically([(cfg_out, config), (cmp_out, compose)])
    except (InitError, OSError) as e:
        print(f"ERROR: {e}\nNothing was written.")
        return 1

    if existing and os.path.isdir(os.path.join(a.dir, "db")):
        print("WARNING: an existing ./db directory was found. A new database password does NOT change the password "
              "inside an existing Postgres data directory; keep the old password or recreate the database.")
    print(f"Wrote {cfg_out} and {cmp_out} (mode 600). Passwords were generated and are not shown.")
    print(f"  environment : {a.env}   image tags: backend={tags['backend']} console={tags['console']}")
    print(f"  ports       : console {a.console_port}, backend {a.backend_port}   amd64 platform: {'yes' if add_platform else 'no'}")
    print(f"  callback_host {a.callback_host} ; frontend.url {a.frontend_url}")
    print("The admin password is stored only in config.yml (settings.admin_password).")
    for n in notes:
        print("NOTE: " + n)
    risky = risky_compose(compose)
    if risky:
        print("WARNING: the generated docker-compose.yml contains: " + "; ".join(risky) +
              ". Review it with the user before starting; upstream compose files are copied, not audited.")
    print("\nNext: run gen_secrets.sh on config.yml, then YOU edit settings.license_key and settings.vasp_code,")
    print("then run validate_config.py and `docker compose config -q`.")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
