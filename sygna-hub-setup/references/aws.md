# Deploying Sygna Hub on AWS (CloudFormation)

Template: `templates/hub-aws.cfn.yaml`. It creates ECS Fargate services for the backend and console, an RDS PostgreSQL instance, an HTTPS Application Load Balancer, and Secrets Manager secrets. TRISA and Shyft are not included.

> **Do not use** `docker context create ecs` / `docker compose up` to ECS from the old `platform/README.md`: Docker retired the Compose-to-ECS integration in November 2023 and current Docker versions do not support it. This template replaces that flow.

## Before you deploy (user does these)
1. **Region and VPC**: pick a region; have a VPC with **at least two public subnets in different AZs**. (Tasks get public IPs so they can pull images and call Sygna Bridge; security groups only allow the load balancer in. For stricter setups use private subnets with a NAT gateway; adapt the template.)
2. **Two hostnames** on a domain you control, e.g. `hub.example.com` (console) and `hub-api.example.com` (API / `callback_host`).
3. **ACM certificate** in the same region covering both hostnames, status *Issued*.
4. Registration details ready: `vasp_code`, `license_key`. Enter `LicenseKey`, `AdminPassword`, `EmailPassword` **only in the AWS console / CLI parameter prompt**, never in chat or a committed parameter file.
5. Image tags: Sygna TEST/dev license -> `latest-beta` (or `X.Y.Z-beta.N`) for both images; production -> a pinned `X.Y.Z`.

## Validate and deploy
```
cfn-lint "$SKILL_DIR/templates/hub-aws.cfn.yaml"     # pip install cfn-lint (optional)
aws cloudformation validate-template --template-body file://"$SKILL_DIR/templates/hub-aws.cfn.yaml"
```
**Create the stack with a parameters file that the user fills in locally** (the agent must not see or write the secret values):
1. Create `params.json` **outside any git repository** and `chmod 600 params.json`:
   ```json
   [
     {"ParameterKey": "VpcId",            "ParameterValue": "vpc-..."},
     {"ParameterKey": "SubnetIds",        "ParameterValue": "subnet-aaa,subnet-bbb"},
     {"ParameterKey": "CertificateArn",   "ParameterValue": "arn:aws:acm:..."},
     {"ParameterKey": "FrontendDomain",   "ParameterValue": "hub.example.com"},
     {"ParameterKey": "BackendDomain",    "ParameterValue": "hub-api.example.com"},
     {"ParameterKey": "ConsoleAllowedCidr", "ParameterValue": "203.0.113.0/24"},
     {"ParameterKey": "VaspCode",         "ParameterValue": "<from your registration email>"},
     {"ParameterKey": "AdminAccount",     "ParameterValue": "admin@example.com"},
     {"ParameterKey": "BackendImageTag",  "ParameterValue": "<latest stable X.Y.Z from upstream/versions.txt>"},
     {"ParameterKey": "FrontendImageTag", "ParameterValue": "<same X.Y.Z, console image>"},
     {"ParameterKey": "LicenseKey",       "ParameterValue": "<user types this in the file>"},
     {"ParameterKey": "AdminPassword",    "ParameterValue": "<user types this in the file>"}
   ]
   ```
   (Add `EmailHost`, `EmailAccount`, `EmailPassword`, `EmailFromEmail` only if you use email; `EmailPassword` is then required.) This file is JSON: a password containing `"` or `\` must be escaped (`\"`, `\\`), or use the console instead.
2. Create the stack (the secrets never appear on the command line):
   ```
   aws cloudformation create-stack --stack-name sygna-hub \
     --template-body file://"$SKILL_DIR/templates/hub-aws.cfn.yaml" \
     --parameters file://params.json --capabilities CAPABILITY_IAM
   aws cloudformation wait stack-create-complete --stack-name sygna-hub
   ```
3. **Delete `params.json` afterwards.**
Alternatively use the CloudFormation console: *Create stack -> Upload a template file* and type the parameters in the form (secret parameters are masked).

The deployment creates billable resources (RDS, ALB, Fargate). The ECS services use a deployment circuit breaker, so a wrong image tag, license or password rolls back instead of looping for hours.

**Database deletion protection** (`DbDeletionProtection`) defaults to `false` for the first deployment: if the first create fails, CloudFormation has to delete the database while rolling back, and a protected database would leave the stack stuck in `ROLLBACK_FAILED` with billable resources behind. **After the first successful deployment, update the stack with `DbDeletionProtection=true`** (production checklist). If a create did fail with protection on: `aws rds modify-db-instance --db-instance-identifier <id> --no-deletion-protection --apply-immediately`, then delete the stack again.

## After deploy
1. Read the stack **Outputs**: `LoadBalancerDnsName`, `ConsoleUrl`, `CallbackHost`, `DataEncryptionKeySecretArn`.
2. Create DNS records (CNAME or Route 53 alias) from both hostnames to `LoadBalancerDnsName`.
3. **Back up `data_encryption_key`**: read the secret named in `DataEncryptionKeySecretArn` and store it in your vault. It is retained when the stack is deleted, but it cannot be regenerated.
4. Verify: `bash $SKILL_DIR/scripts/healthcheck.sh --backend https://<BackendDomain>/v1 --frontend https://<FrontendDomain> --callback https://<BackendDomain>`
5. Log in to the console with `AdminAccount` / `AdminPassword`. Then run `references/production-checklist.md` (AWS extras).

## What the template configures
| Item | Value |
|---|---|
| Backend | `sygna/sygna-hub:<BackendImageTag>`, 0.5 vCPU / 1 GB, port 80, health check `GET /v1/` |
| Console | `sygna/sygna-hub-console:<FrontendImageTag>`, 0.25 vCPU / 0.5 GB, `BACKEND_API_URL=https://<BackendDomain>/v1` |
| Database | RDS PostgreSQL (`db.t4g.small`, 20 GB gp3, encrypted, not public, 7-day backups, deletion protection, snapshot on delete) |
| Secrets | DB credentials, JWT secret and `data_encryption_key` are **generated** in Secrets Manager; license key, admin password, SMTP password come from your parameters. Injected as ECS secrets, not plain text. |
| Load balancer | HTTP -> HTTPS redirect; host-based routing to backend and console; TLS 1.2+ policy; invalid HTTP header fields dropped. No WAF and no access logs (add them for production). |
| Ingress | `IngressCidr` (default open) applies to the load balancer; Sygna Bridge must reach the backend, so narrow it only with Sygna's addresses. `ConsoleAllowedCidr` restricts who can open the **console** (other sources get 404); it has no default, so you must enter your office/VPN range (`0.0.0.0/0` opens the admin console to the internet). |

Backend settings come from environment variables whose names are taken from upstream `platform/docker-compose.aws.override.yml` (`DB_*`, `ADMIN_*`, `JWT_SECRET`, `DATA_ENCRYPTION_KEY`, `LICENSE_KEY`, `VASP_CODE`, `ALLOW_ORIGINS`, `CALLBACK_HOST`, `EMAIL_*`, ...).

## Known limits and things to verify
- **Not deployed or tested end to end.** The template passes `cfn-lint`; it has not been deployed in a real AWS account by the author. Do a trial deployment in a test account first.
- **Settings without a known env var**: the upstream override file does not list environment variables for `frontend.url` (needed by Email Protocol links), email `encryption_mode`, or Google login. Check the latest upstream config documentation or ask Sygna how to provide these on ECS (for example, via a mounted `config.yml`), and extend the task definition accordingly. Until then, use the default email settings and do not rely on Email Protocol over AWS without verifying it.
- **Deleting the stack**: if `DbDeletionProtection` is `true`, disable it first (`aws rds modify-db-instance --no-deletion-protection ...`) or `delete-stack` fails at the RDS step. On delete, a final DB snapshot is taken and the DB secret, the data-encryption-key secret and the log group are **retained** (delete them yourself when no longer needed).
- **Subnets**: `SubnetIds` must belong to `VpcId` and span two Availability Zones; the template does not check this. For private subnets with a NAT gateway, adapt the template (the database already is not publicly accessible). Note: the template places the RDS subnet group in the same subnets you pass in (public subnets by default); the instance has no public access and its security group only admits the tasks, but a stricter setup should use private subnets for the database.
- **Health check**: the target groups check `GET /v1/` (the endpoint swagger documents as the health check). Upstream's older override used `/v1/vasp-server-status`; if targets stay unhealthy, check the backend logs and adjust `HealthCheckPath`.
- **Email transport security**: the template does not set a TLS mode. Upstream's override lists a deprecated `EMAIL_TLS_SUPPORT` variable but no variable for `encryption_mode` (`SSL/TLS` / `STARTTLS`), so SMTP servers that require TLS may fail and credentials could travel unencrypted. Verify before relying on email.
- **Several `settings:` blocks**: `gen_secrets.sh` edits only the first one.
- **Several backend tasks**: Hub runs cron jobs in the default `work_type`. If you raise `DesiredCount` above 1, create separate services (one `cronjob`, the rest `api`) first. Same-name env var for `work_type` should be confirmed with Sygna.
- **RDS password rotation** and Multi-AZ/HA, WAF, private subnets, and Route 53 records are left to you.
- To change image versions later, update the stack parameters; ECS does a rolling replacement.
- MySQL is not supported by this template (use the local compose path for MySQL).
