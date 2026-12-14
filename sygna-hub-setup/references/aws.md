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
cfn-lint templates/hub-aws.cfn.yaml        # pip install cfn-lint (optional)
aws cloudformation deploy \
  --template-file templates/hub-aws.cfn.yaml \
  --stack-name sygna-hub \
  --capabilities CAPABILITY_IAM \
  --parameter-overrides VpcId=vpc-... SubnetIds=subnet-a,subnet-b \
      CertificateArn=arn:aws:acm:... FrontendDomain=hub.example.com BackendDomain=hub-api.example.com \
      VaspCode=... AdminAccount=admin@example.com BackendImageTag=1.44.1 FrontendImageTag=1.44.1
```
Pass the secret parameters (`LicenseKey`, `AdminPassword`) by typing them in the CloudFormation console, or via `--parameter-overrides` from your own terminal; avoid shell history (`HISTCONTROL=ignorespace` and a leading space, or use the console). The agent should not run this command with secrets; the user runs the deployment.

Deploying creates billable resources (RDS, ALB, Fargate, NAT if you add one). Delete the stack when testing is finished.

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
| Load balancer | HTTP -> HTTPS redirect; host-based routing to backend and console; TLS 1.2+ policy |
| Ingress | `IngressCidr` (default open). Sygna Bridge must reach the backend, so narrow only with Sygna's addresses. |

Backend settings come from environment variables whose names are taken from upstream `platform/docker-compose.aws.override.yml` (`DB_*`, `ADMIN_*`, `JWT_SECRET`, `DATA_ENCRYPTION_KEY`, `LICENSE_KEY`, `VASP_CODE`, `ALLOW_ORIGINS`, `CALLBACK_HOST`, `EMAIL_*`, ...).

## Known limits and things to verify
- **Not deployed or tested end to end.** The template passes `cfn-lint`; it has not been deployed in a real AWS account by the author. Do a trial deployment in a test account first.
- **Settings without a known env var**: the upstream override file does not list environment variables for `frontend.url` (needed by Email Protocol links), email `encryption_mode`, or Google login. Check the latest upstream config documentation or ask Sygna how to provide these on ECS (for example, via a mounted `config.yml`), and extend the task definition accordingly. Until then, use the default email settings and do not rely on Email Protocol over AWS without verifying it.
- **Several backend tasks**: Hub runs cron jobs in the default `work_type`. If you raise `DesiredCount` above 1, create separate services (one `cronjob`, the rest `api`) first. Same-name env var for `work_type` should be confirmed with Sygna.
- **RDS password rotation** and Multi-AZ/HA, WAF, private subnets, and Route 53 records are left to you.
- To change image versions later, update the stack parameters; ECS does a rolling replacement.
- MySQL is not supported by this template (use the local compose path for MySQL).
