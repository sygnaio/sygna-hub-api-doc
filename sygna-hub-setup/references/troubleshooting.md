# Troubleshooting

Start with: `docker compose ps`, `docker compose logs --tail=200 backend`, then `bash $SKILL_DIR/scripts/healthcheck.sh`. Do not paste logs that contain secrets into chats or tickets; redact first.

| Symptom | Likely cause | Fix |
|---|---|---|
| Backend exits right after start / "license" error | Image tag does not match the license environment, or `license_key` / `vasp_code` wrong | TEST/dev license -> `latest-beta` or `X.Y.Z-beta.N` images; production license -> stable tags. Re-check `license_key` and `vasp_code` against the registration email. Recreate: `docker compose up -d --force-recreate backend`. |
| Backend panics: `license key validation failed`, log shows `x509: certificate signed by unknown authority` | Your network does a TLS inspection (corporate proxy such as Zscaler): the host trusts its root CA, the container does not | Export the proxy's root CA (macOS: `security find-certificate -a -c "<proxy name>" -p`), append it to a copy of the public CA bundle (`cat /etc/ssl/cert.pem proxy.pem > certs/ca-bundle.pem`), mount it read-only into the backend and set `SSL_CERT_FILE` to it. Or run Hub on a network without inspection. |
| Backend panics: `license key validation failed`, log `response` is an HTML page "Sorry, you have been blocked" (Cloudflare) | The Sygna license endpoint blocks your egress IP (WAF), common behind corporate proxies/VPNs | This is not a key problem. Ask Sygna to allow-list your public egress IP, or run from a different network. Do not retry in a loop. Hub validates the license before anything else, so nothing else will work until this passes. |
| `no matching manifest for linux/arm64/v8` when pulling | Sygna images were published for `linux/amd64` only; you are on Apple Silicon / ARM | Add `platform: linux/amd64` to the `backend` and `frontend` services (Docker Desktop runs them emulated). On ARM servers use an amd64 host. |
| `Bind for ...:8080 failed: port is already allocated` | Another container/process already uses the port | `docker ps`, `lsof -nP -iTCP:8080 -sTCP:LISTEN`; publish Hub on another port (e.g. `18080:8080`) and update `BACKEND_API_URL` and any health check URL. |
| Backend exits with config / key error | `data_encryption_key` is not 32/64 hex chars, or file not mounted | Run `validate_config.py`. Mount `./config.yml:/app/config.yml:ro`. |
| Backend cannot connect to DB | `db.host` is `localhost` (inside a container that is the container itself); wrong password; DB not ready | Use the compose service name (`postgres`); make `db.password` equal the DB container password; wait and check `docker compose logs postgres`. A password changed after the DB volume was first created is **not** applied: either reset it inside the DB or recreate the volume (loses data). |
| Console loads but login fails with a network/CORS error | `BACKEND_API_URL` wrong, or `server.allow_origins` / `enable_cors` missing the console origin | `BACKEND_API_URL` must include `/v1` and be reachable **from the browser**. Add the exact console origin (scheme, host, port) to `allow_origins`; restart backend. |
| Login rejected for the admin account | Wrong password, or `admin_*` was edited after the first start (not verified whether Hub re-applies these values; check the release notes or ask Sygna) | Try the password used at first start; use the console password reset (needs email); on a throwaway install, recreate the DB. |
| Admin password rejected | Complexity rules | At least 6 characters with a number, an upper-case letter and a special character. |
| Mixed-content or cookie problems behind a proxy | Console is https but `BACKEND_API_URL` is http | Make both https. |
| Port already in use | Another process on 8000/8080 | Change the published ports (and `BACKEND_API_URL`, `allow_origins`) or stop the other process. |
| Bridge cannot call back / no incoming transfers | `callback_host` is localhost, http, not public, or blocked by firewall/WAF | Public https URL without `/v1`; test with `healthcheck.sh --callback`. After changing it, restart Hub. |
| Hub started but counterparty list empty or nothing syncs from Bridge | Start-up sync not finished, or license/environment mismatch | Wait and read the backend logs; confirm environment and license with Sygna. `GET /vendors/bridge/sync` synchronizes Bridge transactions (see `api-endpoints.md`). |
| Emails not sent | SMTP host/port/auth/TLS mode mismatch | Match `encryption_mode` to the port (`SSL/TLS` implicit, `STARTTLS` explicit, `NONE` plain); verify credentials with another SMTP client. For SES use the SMTP IAM credentials. |
| Webhook not received | `webhook_url` not https, unreachable from Hub, or returns non-2xx | Check the endpoint and certificate; inspect `GET /webhook-log`; retry failed ones with `GET /webhook-log/sync`. |
| Slow DB / many connections | Default Postgres settings | Raise `max_connections` (e.g. 300) and `shared_buffers` (e.g. 512MB), restart DB. |
| Unexpected warnings about `cookie_domain` / `tls_support` | Deprecated options in an older config | Remove `cookie_domain`; use `encryption_mode` instead of `tls_support`. |
| `docker context create ecs` / `docker compose up` to ECS fails | Docker's Compose-to-ECS integration was retired in Nov 2023 | Use the CloudFormation template (`references/aws.md`). |
| Disk filling up | Logs without rotation | Set `log_file.*` limits and `enable_rotate_log: true`. |

## Collecting information for Sygna support
Hub version (`GET /v1/`), image tags, environment (TEST or production), a redacted `config.yml` (secrets removed), the relevant 50-200 backend log lines, the time of the failure, and the transaction/data-transfer id if applicable.
