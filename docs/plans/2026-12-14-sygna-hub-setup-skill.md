---
status: in-progress
owner: sygna-hub-setup maintainers
created: 2026-12-14
---

# Plan: sygna-hub-setup skill

> 🟢 In progress

## 1. Goal

Add a self-contained, English-language Claude Code skill folder `sygna-hub-setup/` to `sygnaio/sygna-hub-api-doc` that guides a VASP engineer who has never deployed Sygna Hub from zero to a running, verified Hub (local docker-compose, nginx/SSL, or AWS via CloudFormation), plus an API endpoint overview.

**Success criterion:** a first-time engineer, using only this skill, can (1) produce a `config.yml` that passes validation, (2) start Hub and pass `GET /v1/` plus console login, (3) walk the production checklist, (4) look up any endpoint's purpose and full schema. Verified by one real local end-to-end run with the dev-environment test license key.

## 2. Context

The repo's docs are README fragments. The AWS guide depends on Docker's Compose ECS integration, retired Nov 2023 and confirmed unavailable locally (Docker 29.8.2, `docker context create` has no `ecs` type). Example files ship default passwords (`p@ssWord0`) and an all-zero `license_key`, and several deprecated options remain. First-time deployers hit these repeatedly.

## 3. Scope

### In scope

- [ ] `sygna-hub-setup/SKILL.md` — interview and flow (env, DB, nginx/SSL, email, optional features, target)
- [ ] `references/config-fields.md`, `docker-compose.md`, `aws.md`, `optional-features.md` (Google login, Email Protocol, Webhook), `production-checklist.md`, `troubleshooting.md`, `api-endpoints.md`
- [ ] `scripts/fetch_latest.sh`, `gen_secrets.sh`, `healthcheck.sh` (bash + curl + openssl)
- [x] `scripts/validate_config.py` (Python 3, stdlib only), `scripts/swagger_lookup.py` (Python 3 + PyYAML, reads `swagger.yaml`)
- [ ] `templates/hub-aws.cfn.yaml` — CloudFormation: ECS Fargate (backend, frontend), RDS PostgreSQL, ALB, Secrets Manager
- [ ] README section explaining how to install and use the skill
- [ ] One real local end-to-end run (dev test key) and `cfn-lint` on the template

### Out of scope (explicit)

- TRISA, Shyft/Veriscope (config blocks, compose services, relay setup, related events and endpoints)
- Terraform / CDK; actually deploying to AWS; verifying Sygna Bridge reaching `callback_host`
- Maintenance process, versioning policy, plugin manifest
- MySQL on AWS (local compose only)
- Writing, storing or echoing any secret (`license_key`, private key, SMTP password)

### Deferred

- Plugin packaging for one-command install
- Terraform/CDK variants; Kubernetes
- Fixing upstream doc issues (list in Risks), to be reported separately

## 4. Approach

**Layout** (independent folder at repo root, copyable as a whole into `~/.claude/skills/`):

```
sygna-hub-setup/
├── SKILL.md
├── references/  config-fields · docker-compose · aws · optional-features
│                production-checklist · troubleshooting · api-endpoints
├── scripts/     fetch_latest.sh · gen_secrets.sh · healthcheck.sh
│                validate_config.py · swagger_lookup.py
└── templates/   hub-aws.cfn.yaml
```

**Read-latest principle.** `fetch_latest.sh` downloads only fixed filenames (`config.example.yml`, `docker-compose.yml`, `nginx.conf`, `swagger.yaml`) from `raw.githubusercontent.com/.../master` into a work directory, and queries Docker Hub for the latest `sygna/sygna-hub` tag. Fetched content is treated as data: never executed or sourced (the repo once had a malicious payload injected into `vite.config.js`, PR #193).

**Secrets.** `gen_secrets.sh` generates `jwt_secret` and a 64-char hex `data_encryption_key` via `openssl rand -hex`, writing only into the user's local `config.yml`. `license_key`, private key, SMTP password are left as placeholders for the user to edit locally; the skill instructs the agent never to ask for or print them, and `validate_config.py` reports only "set / not set", never the value.

**Validation (`validate_config.py`).** Uses PyYAML if available, else a minimal subset parser. Rules: placeholder or default values rejected (`p@ssWord0`, all-zero key, `<...>`); `data_encryption_key` is 32 or 64 hex; admin password complexity; https required for `callback_host`, `frontend.url`, `webhook_url`, `allow_origins`; DB block consistency; warn on `cookie_domain` (not needed since 1.17.0) and `tls_support` (use `encryption_mode`); reject/warn on leftover `trisa_server` and `shyft_server` blocks.

**Environment tag.** Dev/TEST environment licenses use `latest-beta` images (per upstream compose comments); production uses the latest stable tag. A license error on start is mapped in `troubleshooting.md` to a tag mismatch.

**nginx.** Reference config enforces TLS 1.2+ (upstream sample enables TLSv1/1.1).

**AWS.** `hub-aws.cfn.yaml` parameters: VPC/subnets (or create new), domain, ACM cert ARN, image tags, DB size. Secrets (license key, JWT secret, data key, DB password, SMTP) as Secrets Manager entries injected into the task; RDS not public; ALB routes `/v1/*` to backend and `/` to frontend. Validated with `cfn-lint` only.

**API overview.** `api-endpoints.md` groups ~60 paths by purpose (auth/users, settings/services, counterparty VASPs, transactions, Email Protocol, customers/ownerships, exports, operations), with the originator/beneficiary flow and a webhook-event → API mapping (TRISA/Shyft events excluded). `/rollback` carries a destructive-operation warning. `swagger_lookup.py <path> [method]` prints the full schema from `swagger.json` (stdlib `json`) and prints the swagger version versus the latest image tag, since swagger (1.43.0) currently lags the image (1.44.1).

## 5. Alternatives considered

### Alternative A: put the skill under `.claude/skills/` in the repo
- **What**: customers clone the whole repo and use it in place.
- **Why not**: the repo carries swagger, `dist`, configurator; the user asked for an independent folder.

### Alternative B: Terraform or CDK for AWS
- **What**: IaC in a more featureful tool.
- **Why not**: extra tooling and state for first-time users; CloudFormation imports directly in the console.

### Alternative C: bash + `yq`/`jq` for all scripts, or Python requiring PyYAML
- **What**: simpler parsing via external tools.
- **Why not**: forces installs on the customer. Chosen mix is bash/curl/openssl (preinstalled) and stdlib Python, except `swagger_lookup.py`, which needs PyYAML because `swagger.json` on master is stale (1.23.0 vs yaml 1.43.0).

### Alternative D: hard-code the docs into the skill
- **What**: copy config fields and endpoints into references.
- **Why not**: no maintainer is assigned; static copies go stale. References hold explanations and pitfalls only, with live data fetched.

## 6. Diagrams

```mermaid
flowchart TD
    A[User: set up Sygna Hub] --> B[Preflight: docker, compose, python3, ports]
    B --> C[Interview: env, DB, nginx/SSL, email, Google login, target]
    C --> D[fetch_latest.sh: config template, compose, swagger, image tags]
    D --> E[Fill config; gen_secrets.sh writes jwt + data key]
    E --> F[User edits license_key, private key, SMTP locally]
    F --> G{validate_config.py}
    G -- fail --> F
    G -- pass --> H{Target}
    H -- local --> I[docker compose up -d]
    H -- AWS --> J[hub-aws.cfn.yaml, user deploys]
    I --> K[healthcheck.sh: GET /v1/, console, login]
    J --> K
    K --> L[production-checklist.md]
    L --> M[api-endpoints.md and swagger_lookup.py]
```

```mermaid
sequenceDiagram
    participant O as Originator Hub
    participant B as Sygna Bridge
    participant X as Beneficiary Hub
    O->>B: POST /transactions (permission request)
    B->>X: callback permission request
    X-->>O: webhook RECEIVE_APPROVED_TRANSACTION_*
    O->>X: PATCH /transactions/txid
    X-->>X: webhook RECEIVE_TRANSACTION_HASH
```
(Exact endpoints confirmed against `swagger.yaml` while writing `api-endpoints.md`.)

## 7. PR Breakdown

### PR 1: Add sygna-hub-setup skill — large (est. 1,500+ lines; exceeds the 200-line guideline by user decision)
- **Category**: Feature
- **Branch**: `feat/sygna-hub-setup-skill` (no task ID given)
- **Goal**: Ship the complete, self-contained skill folder with its README entry.
- **Depends on**: none
- **Merge order**: 1st
- **Commits** (checked = committed; kept commit-sized so the PR is reviewable commit by commit):
  - [x] `feat(skill): add sygna-hub-setup SKILL.md and folder skeleton`
  - [x] `feat(skill): add fetch_latest, gen_secrets and healthcheck scripts`
  - [x] `feat(skill): add validate_config.py with default/placeholder and https checks`
  - [x] `docs(skill): add config-fields, docker-compose and optional-features references`
  - [x] `docs(skill): add production-checklist and troubleshooting references`
  - [x] `feat(skill): add CloudFormation template and aws reference`
  - [x] `feat(skill): add api-endpoints reference and swagger_lookup.py`
  - [x] `docs: document sygna-hub-setup skill usage in README`

## 8. Testing strategy

- **Unit tests**: small test file for `validate_config.py` (good config, default password, bad hex, http URL, leftover trisa block) and `swagger_lookup.py` (known path, unknown path). Run with stdlib `unittest`.
- **Integration / E2E**: one real local run — fetch latest, generate secrets, user fills `license_key` locally, validate, `docker compose up -d` with `latest-beta`, `healthcheck.sh` passes, console login works, `swagger_lookup.py` returns a schema. The agent never reads the license key value.
- **Static checks**: `cfn-lint` on the template; `shellcheck` on scripts; `python3 -I -m py_compile`.
- **Not tested**: real AWS deployment (cost, needs the customer's domain and cert); Bridge callback reachability (needs public https); MySQL path; Google login (needs OAuth client).

## 9. Risks & open questions

- **Assumption**: "dev environment" key = Sygna TEST environment, so `latest-beta` images — if wrong, the start fails with a license error and the tag guidance in `troubleshooting.md` applies; the E2E run will confirm.
- **Assumption**: CloudFormation creates a fresh network-attached stack with Postgres only — if customers need existing VPC or MySQL, add parameters or defer.
- **Risk**: `swagger.json` on master is 1.23.0 while `swagger.yaml` is 1.43.0 — lookup uses the yaml; report upstream.
- **Risk**: swagger lags image (1.43.0 vs 1.44.1) — mitigation: lookup prints both versions and warns.
- **Risk**: fetched upstream content could be tampered with — mitigation: fixed filenames only, treated as data, never executed.
- **Risk**: a single large PR is hard to review — mitigation: commit-sized steps; reviewers can go commit by commit.
- **Upstream issues found (report separately, not fixed here)**: AWS guide depends on retired Docker ECS integration; AWS override still lists `TRISA_SERVER_URL` and ports 80 twice (frontend/backend); `docker-compose.aws.override.yml` stores secrets in plain text; nginx sample enables TLSv1/1.1; `shyft-realy` typo in config.example.yml; `docker-compose` v2.1 header.
- **Open**: confirm exact CloudFormation resource sizing (Fargate CPU/memory, RDS class) during implementation; defaults chosen small, noted in `aws.md`.

## 10. Done criteria

- [ ] PR merged to master of `sygnaio/sygna-hub-api-doc`
- [x] `validate_config.py` and `swagger_lookup.py` unit tests pass
- [x] `shellcheck` and `cfn-lint` clean
- [ ] Local E2E run succeeded with the dev test key: Hub healthy, console login works
- [ ] `validate_config.py` rejects the untouched `config.example.yml`
- [ ] No secret value appears in any committed file, script output, or log
- [x] Skill folder is self-contained and copyable into `~/.claude/skills/`
- [x] README documents installation and usage
- [x] `api-endpoints.md` covers Email Protocol and flags `/rollback` as destructive
- [ ] No references to TRISA or Shyft remain in skill content
- [ ] No new TODOs without a tracking issue

---

## Appendix: decisions log

- 2026-12-14 — Independent top-level folder `sygna-hub-setup/` (not `.claude/skills/`) — user requires an independent folder; copyable.
- 2026-12-14 — Scripts: bash/curl/openssl plus stdlib Python — no installs for customers.
- 2026-12-14 — Option A chosen: `swagger_lookup.py` reads `swagger.yaml` and requires PyYAML, because master's `swagger.json` is stale (1.23.0). Supersedes the earlier `swagger.json` decision.
- 2026-12-14 — AWS via CloudFormation, validated with `cfn-lint` only — lowest tooling barrier.
- 2026-12-14 — Acceptance scope: local only; AWS and callback verified by the user in a real environment.
- 2026-12-14 — Single PR requested by user, overriding the ≤200-line guideline.
- 2026-12-14 — License keys are only ever typed by the user into their own `config.yml`; the skill and its scripts never read, print or store them.
- 2026-12-14 — CloudFormation backend env vars limited to names present in upstream `docker-compose.aws.override.yml`; `frontend.url`, email `encryption_mode`, Google login and `work_type` have no known env var, documented as limits in `aws.md` rather than guessed.
- 2026-12-14 — `/rollback` marked destructive: swagger shows it returns DB migration versions and `PUT` takes `{version}`; the upstream description ("encrypted credentials") appears copy-pasted, so the doc states the behaviour is inferred.
- 2026-12-14 — A local run on an Apple Silicon machine found first-run traps now documented in `troubleshooting.md`: images are amd64-only, published-port conflicts, corporate TLS inspection breaking license validation, and a WAF block page from the license endpoint. A full start-up (health check, console login) was not verified in that environment.
- 2026-12-14 — Fixed `healthcheck.sh` printing `000000` on connection failure.
- 2026-12-14 — Fixed SKILL.md script paths: `scripts/` etc. are relative to the skill directory, so commands now use `$SKILL_DIR`; added preflight checks for ARM, port conflicts and license endpoint reachability.
- 2026-12-14 — Dry run of the installed skill (headless Claude Code, `.claude/skills/`, containers forbidden): skill loaded, stopped at validation, no secret printed, no container started; generated compose passed `docker compose config -q`. Fixes from its feedback: use relative paths instead of `cd`; keep unused config sections; no published DB port; remove the `version` line; update `allow_origins`/`frontend.url` when ports change; compose syntax check step; Cloudflare block detection by body, not status code; validator warns when `frontend.url` is not in `allow_origins`. Not done (proposed, not in plan scope): a script that generates config.yml and docker-compose.yml, and a flag to accept empty registration fields.
- 2026-12-14 — Added `scripts/init_project.py` (user-approved scope addition after the dry run): generates config.yml and docker-compose.yml together so the DB password cannot drift, applies ARM/port/tag rules, stops without writing if upstream format changed. 8 unit tests added (24 total). Optional features (nginx/SSL, MySQL, Email Protocol, Google login) stay manual.
- 2026-12-14 — Code review (structured + independent adversarial pass) findings addressed: bytecode removed from the branch and ignored; `gen_secrets.sh` rewritten (settings-section only, fails when keys are missing, atomic mode-600 write, symlinks refused, no secrets on argv); `init_project.py` validates all inputs strictly, requires `--frontend-url` for `--env prod`, refuses to guess a production tag, writes atomically and warns about risky compose settings; `validate_config.py` reports invalid YAML by line number only and rejects duplicate keys/unterminated quotes in both parsers; `fetch_latest.sh` pins one upstream commit, fails when required files are missing and pages through Docker Hub tags; CloudFormation gained deployment circuit breakers, an admin-password pattern, a rule requiring `EmailPassword` with `EmailHost`, `ConsoleAllowedCidr`, retained DB secret and log group, and `aws.md` now uses a locally filled parameters file instead of putting secrets on the command line. 58 unit tests after a second independent check (CRLF-safe secret generation, strict full-match input validation, matching stdlib/PyYAML syntax checks, a first-deployment-safe `DbDeletionProtection=false` default with a post-deployment step, pinned-commit provenance in `versions.txt`).
- 2026-12-14 — Third independent check of the final fixes found no critical or high issues. Known low-severity limits kept: the no-PyYAML parser is best-effort (stricter on flow-style YAML, more lenient on some invalid inputs; documented in SKILL.md); CIDR/hostname patterns in the template are loose rather than strict; `--image-tag` blocks only exact lowercase floating tags.
