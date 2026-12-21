# Local / single-host deployment with docker-compose

Start from the latest `upstream/docker-compose.yml` (see `scripts/fetch_latest.sh`). Upstream ships `version: "2.1"` and commented-out optional services; modern Docker Compose ignores the `version` key and warns that it is obsolete, so delete that line.

## Services you keep

| Service | Image | Notes |
|---|---|---|
| `postgres` | `postgres:16.4-alpine` | Optional. Skip if you use your own PostgreSQL 12+ or MySQL 8.0 (then point `db.*` at it). Data in `./db`. |
| `backend` | `sygna/sygna-hub:<tag>` | Port 8080. Mounts `./config.yml:/app/config.yml:ro` and `./log:/var/log`. |
| `frontend` | `sygna/sygna-hub-console:<tag>` | Port 8000 -> 80. Needed for the console and Email Protocol. |
| `nginx` | `nginx:1.30.7-alpine` | Optional reverse proxy / SSL termination. |

**Delete** the commented `trisa` and `shyft-relay` blocks (out of scope).

## Edits to make
(`scripts/init_project.py` does these for the default path and warns about risky settings in the result; this list is for manual edits and for reviewing its output.)
1. **Image tags**: Sygna TEST/dev licenses -> `latest-beta` or `X.Y.Z-beta.N`; production -> pinned `X.Y.Z` (or `latest`). Use the same version for backend and frontend. Tags are listed on Docker Hub (`sygna/sygna-hub`, `sygna/sygna-hub-console`); `fetch_latest.sh` prints the latest.
2. **Apple Silicon / ARM hosts**: the Sygna images are `linux/amd64` only. Add `platform: linux/amd64` under `backend` and `frontend` (runs emulated in Docker Desktop).
3. **Database password**: replace the example `POSTGRES_PASSWORD=p@ssWord0` and make `db.password` in `config.yml` identical. `POSTGRES_USER` / `POSTGRES_DB` must match `db.user` / `db.name`. In `config.yml`, `db.host` is the service name `postgres`.
4. **Port exposure**: the backend reaches Postgres over the compose network by service name, so **remove the `ports` entry of `postgres`**. Upstream publishes `127.0.0.1:5432`, which collides with any Postgres already on the machine. Keep a localhost-only mapping only if you need to connect from the host. If 8000/8080 are taken, publish Hub on other ports (e.g. `18000:80`, `18080:8080`) and update `BACKEND_API_URL`, `server.allow_origins` (the console's new origin, e.g. `http://localhost:18000`) and `frontend.url`.
5. **Frontend environment**:
   - `BACKEND_API_URL` = the backend URL **including `/v1`**, as the *browser* will reach it (e.g. `http://localhost:8080/v1` locally; `https://hub-api.example.com/v1` in production).
   - `REOWN_PROJECT_ID` (optional): needed only for the WalletConnect QR code used by private-wallet ownership validation.
   - `GOOGLE_SSO_CLIENT_ID` (optional): only for Google login.
6. **CORS**: `config.yml` `server.allow_origins` must contain the console's origin, e.g. `http://localhost:8000` for local testing, and `frontend.url` should be the same origin.

## Check, then start
Syntax-check first: `docker compose config -q`.

> **Side effect:** on start-up Hub registers `callback_host` as the callback URLs of your VASP on the Sygna server (and again after a restart if it changed). Do not start a trial copy with a placeholder `callback_host` against a VASP you care about; use the real value, or a VASP code made for testing.

```
docker compose up -d
docker compose ps
bash $SKILL_DIR/scripts/healthcheck.sh --backend http://localhost:8080/v1 --frontend http://localhost:8000
docker compose logs -f backend      # first start applies DB migrations; wait for it
```
Then open the console, log in with `admin_account` / `admin_password`.

Stop without losing data: `docker compose down` (do **not** add `-v` or delete `./db` unless you mean to wipe the database).

## Behind nginx (single domain, optional SSL)

When nginx fronts both services:
- Remove the `ports` mappings of `frontend` and `backend`.
- Set frontend `BACKEND_API_URL` to `<scheme>://<your host>/v1`.
- nginx routes `/` to `frontend:80` and `/v1/` to `backend:8080/v1/`.
- For HTTPS, mount your cert, key and (if the key is encrypted) password file, and use the `listen 8000 ssl` server block.

Upstream `nginx.conf` ships examples that are commented out. When enabling the HTTPS block:
- **Use `ssl_protocols TLSv1.2 TLSv1.3;`**. The upstream sample lists `TLSv1 TLSv1.1`, which are obsolete and insecure.
- Replace the sample `server_name` with your own.
- Terminate TLS on a port clients can reach and set `callback_host`, `frontend.url` and `allow_origins` to the **https** public URLs.

## Database tuning (if you hit performance problems)
In `postgresql.conf` (usually `/var/lib/postgresql/data/postgresql.conf`): `max_connections = 300`, `shared_buffers = 512MB`, then restart the DB. Higher values need more memory.

## Upgrading
Change the image tags, `docker compose pull && docker compose up -d`. Read the release notes first; take a database backup before upgrading production.
