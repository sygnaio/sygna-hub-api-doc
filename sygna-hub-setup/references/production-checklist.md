# Production checklist

Walk through this with the user before going live. Tick items only when verified, and say what you could not verify.

## Secrets and access
- [ ] No example values remain (`p@ssWord0`, all-zero license key, `<placeholders>`): `python3 -I $SKILL_DIR/scripts/validate_config.py config.yml` passes.
- [ ] `config.yml` is not in git and has restrictive permissions (`chmod 600`); on AWS, secrets live in Secrets Manager, not in plain-text task definitions.
- [ ] `data_encryption_key` is backed up in a password manager or secrets vault, separately from the database backup.
- [ ] Admin password is strong and unique; create named console users instead of sharing the admin account; deactivate unused ones (`PATCH /users`).
- [ ] `license_key`, SMTP password and any Google secret were never pasted into chat, tickets or CI logs. Rotate any that were.

## Network and TLS
- [ ] `callback_host`, `frontend.url`, `webhook_url` and every `allow_origins` entry are **https** with a valid certificate.
- [ ] Sygna Bridge can reach `callback_host` from the internet: `bash $SKILL_DIR/scripts/healthcheck.sh --callback https://<callback_host> ...`. If you use IP allow-listing or a WAF, allow Sygna's callbacks (ask Sygna for source addresses).
- [ ] TLS is 1.2 or higher only (not the upstream sample's `TLSv1 TLSv1.1`).
- [ ] The database port is not exposed to the internet (bind to localhost / private subnet only).
- [ ] Only 443 (and 80 for redirect) are public on the load balancer / proxy.

## Data and reliability
- [ ] Automated database backups and a **tested** restore.
- [ ] Database is a managed or properly maintained service (AWS RDS recommended), PostgreSQL 12+.
- [ ] Log rotation configured (`log_file.max_size/max_backups/max_age`) and logs shipped somewhere searchable.
- [ ] Image tags are pinned to a version (not a moving tag) for production; upgrade procedure and rollback tag are written down.
- [ ] Restart policy set (`restart: unless-stopped` / ECS service desired count).
- [ ] If running more than one backend container: exactly one runs cron jobs (`work_type: cronjob`), the others `api`.
- [ ] Monitoring on `GET /v1/` (health), container restarts, disk usage and DB connections.

## Functional smoke test
- [ ] Console login works for the admin account.
- [ ] `GET /v1/` returns 200 and the expected version.
- [ ] `GET /global-vasp` returns counterparty VASPs (a sign that the license and Bridge connection work; confirm with Sygna if empty).
- [ ] Webhook endpoint receives a test event, answers 2xx, and verifies the payload.
- [ ] (If used) a test email from Email Protocol arrives and its link opens the console over https.
- [ ] (If used) Google login works end to end.

## Environment specifics
- [ ] TEST/dev: `latest-beta` image tags and the TEST license. Production: stable tags and the production license; never mix them.
- [ ] After changing `callback_host`, Hub was restarted so Bridge has the new URL.

## AWS extras
- [ ] RDS in private subnets (the bundled AWS template uses the subnets you give it, public by default; adapt it for this), encrypted, Multi-AZ, and **deletion protection on** (`DbDeletionProtection=true`; the template defaults to `false` for the first deployment, so update the stack after it succeeded).
- [ ] Tasks reach the internet for image pulls and Sygna Bridge (NAT gateway or public subnets with tight security groups).
- [ ] Secrets in AWS Secrets Manager; task roles are least-privilege.
- [ ] CloudWatch log retention set; alarms on ALB 5xx and unhealthy targets.
