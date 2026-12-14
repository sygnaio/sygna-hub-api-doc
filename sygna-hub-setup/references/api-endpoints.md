# Sygna Hub API overview

A navigation guide: what exists, what it is for, and in which order you call things. Source of truth is `swagger.yaml` (latest on GitHub master). Get full request/response schemas with:

```
python3 -I $SKILL_DIR/scripts/swagger_lookup.py list
python3 -I $SKILL_DIR/scripts/swagger_lookup.py search txid
python3 -I $SKILL_DIR/scripts/swagger_lookup.py /transactions/txid patch      # needs: pip install pyyaml
```
This page was written from swagger 1.43.0. The swagger file can lag behind the released Hub image (`fetch_latest.sh` and `swagger_lookup.py` print both versions), so newer endpoints may be missing from both.

## Basics
- Base URL: `https://<your backend>/v1` (health check: `GET /v1/`).
- **Auth**: `POST /oauth2` with `{"account": "...", "credential": "...", "login_type": "password"}` returns an access token. Send it as `Authorization: Bearer <accessToken>` on every other call. Token lifetime = `access_token_expire_sec`. (Cookie-based tokens are being deprecated; use the header.) `DELETE /oauth2` revokes the token.
- Many list endpoints take `limit`, `offset`, `orderby` and filters.
- Errors return `code`, `message`, `type`, `help`, `extra_data`.

## 1. Health, auth and users
| Method | Path | Purpose |
|---|---|---|
| GET | `/` | Current release/version; use as the health check. |
| POST / DELETE | `/oauth2` | Get / delete an access token. |
| GET / POST / PATCH / DELETE | `/users` | List, create, activate-deactivate, delete members (admin). |
| GET | `/users/{id}` | One user, or yourself. |
| PATCH | `/users/change-password` | Change your password. |
| POST | `/users/forget-password`, `/users/reset-password` | Password reset by email (needs `email_service`). |
| POST / DELETE | `/users/link`, `/users/link/{login_type}` | Link / unlink third-party login (e.g. Google). |
| GET | `/users/history` | User audit history. |

## 2. Settings, services and reference data
| Method | Path | Purpose |
|---|---|---|
| GET / POST / PUT | `/settings` | Read, create, update Hub settings (e.g. auto-accept behaviour). |
| GET | `/settings/default`, `/settings/supported` | Default values and what can be set. |
| GET / POST / PUT | `/services` | Third-party service credentials (blockchain analytics, etc.), stored encrypted with `data_encryption_key`. |
| GET | `/services/supported` | Supported vendors and the config each needs. |
| POST | `/vendors/test` | Test that a third-party service credential works (admin). |
| GET | `/currencies` | Supported currencies (ids used in transactions). |
| GET | `/vendors/bridge/sync` | Synchronize Sygna Bridge transactions. |
| GET | `/vendors/gtr/random-key-pair` | Generate a random key pair (GTR). |
| GET | `/vendors/shyft/attestations/sync` | Shyft sync: **not covered by this skill**. |

## 3. Counterparty VASPs and rules
| Method | Path | Purpose |
|---|---|---|
| GET | `/global-vasp` | Directory of counterparty VASPs. |
| GET | `/global-vasp-export`, `/status`, `/download` | Export the directory (async: start, poll status, download). |
| POST | `/vasp-server-status` | Revise your VASP server status. |
| GET | `/vasp/beneficiary-checking-rule` | Your bVASP data-checking rule. |
| GET | `/beneficiary-checking-rule/{vaspCode}/rule-comparison-result` | Compare originator data with a bVASP's checking rule. |

## 4. Transactions (the Travel Rule core)
| Method | Path | Purpose |
|---|---|---|
| POST | `/transactions` | **Originator**: create a data transfer (customer, currency, value, originator and beneficiary info, `protocol`). |
| GET | `/transactions`, `/transactions/{id}` | List / get transactions and their status. |
| PATCH | `/transactions/permission` | **Beneficiary**: accept or reject (`permission_status`, `reject_code`, `reject_message`). |
| PATCH | `/transactions/txid` | **Originator**: send the on-chain transaction hash to the beneficiary. |
| PATCH | `/transactions/status` | Unblock or cancel a transaction (`action`). |
| POST | `/transactions/cdd-request` | **Beneficiary**: ask the originator for further CDD information. |
| PATCH | `/transactions/cdd` | **Originator**: send enhanced CDD information. |
| POST | `/transactions/address-validation` | **Originator**: check the beneficiary VASP owns an address before sending personal data. |
| POST | `/transactions/wallet-address-filter` | Is an address a VASP's or an unhosted wallet; risk score via your KYT vendor. |
| POST | `/transactions/sanction-match` | Run sanction screening; `GET /transactions/sanction-report/{searchId}` fetches the report. |
| PATCH | `/transactions/note` | Add notes to a transaction. |
| GET | `/data-transfer-export`, `/status`, `/download` | Export transactions (async). |

### Typical flow (API protocol)
1. Originator: (optional) `POST /transactions/address-validation` or `POST /transactions/wallet-address-filter`.
2. Originator: `POST /transactions` -> Hub sends the permission request via Sygna Bridge to the beneficiary.
3. Beneficiary Hub receives it. With auto-accept on, it answers itself; otherwise webhook `RECEIVE_DATA_TRANSFER_TRANSACTION` (or `RECEIVE_HIGH_RISK_TRANSACTION`) -> call `PATCH /transactions/permission`. It may first `POST /transactions/cdd-request`; the originator answers with `PATCH /transactions/cdd`.
4. Originator receives `RECEIVE_APPROVED_TRANSACTION_LOW_RISK` / `_HIGH_RISK` (or `RECEIVE_REJECTED_TRANSACTION`).
5. Originator broadcasts the on-chain transfer, then `PATCH /transactions/txid`.
6. Beneficiary receives `RECEIVE_TRANSACTION_HASH`.
Webhook details: `references/optional-features.md`. Error events name what failed (`SEND_*_ERROR`, `HANDLE_*_ERROR`).

## 5. Email Protocol (counterparty without Hub/API)
Needs SMTP, https console and callback (see `optional-features.md`).
| Method | Path | Purpose |
|---|---|---|
| POST | `/transactions/email-protocol/deposits` | **Beneficiary**: email the originator VASP to fill in customer information. |
| PATCH | `/transactions/email-protocol/deposits/permission-request` | **Originator** (email recipient): send own customer information, or reject. |
| PATCH | `/transactions/email-protocol/deposits/permission` | **Beneficiary**: accept or reject after receiving the information. |
| PATCH | `/transactions/email-protocol/deposits/txid` | **Originator**: send the transaction hash after acceptance. |
| POST | `/transactions/email-protocol/permission` | Send permission to the originator from an email-protocol VASP. |
| GET | `/transactions/email-protocol/verify-token/{token}` | Validate a link token and get its transaction id. |

## 6. Customers, assets and wallet ownership
| Method | Path | Purpose |
|---|---|---|
| GET / POST / PUT / PATCH | `/customers`, `GET /customers/{id}` | Manage your customers. |
| POST / GET / PATCH / DELETE | `/customers-assets` | Manage customers' wallet assets. |
| GET | `/customers-export`, `/status`, `/download` | Export customers (async). |
| GET / POST | `/ownerships`, `GET /ownerships/{id}` | List validations; start a **private-wallet ownership validation** (email to the wallet owner). |
| PATCH | `/ownerships/validate`, `/confirm`, `/cancel`, `/resend`, `/unblock` | Steps of that validation (owner validates via link, you confirm, cancel, resend the email, unblock risky addresses). |
| GET | `/ownerships/verify-token/{token}` | Validate the link token. |
The WalletConnect QR step in the console needs `REOWN_PROJECT_ID` on the frontend.

## 7. Operations and analytics
| Method | Path | Purpose |
|---|---|---|
| GET | `/webhook-log` | Webhook delivery history. |
| GET | `/webhook-log/sync` | Resend failed webhook events. |
| GET | `/analysis/bridge/usage` | Usage amount of transactions. |
| GET | `/analysis/interop-info/{provider}` | Usage amount for a provider. |

## 8. Dangerous: `/rollback`
> **DESTRUCTIVE / admin only.** `GET /rollback` returns database migration versions (`version`, `gorm_version`, `sql_version`). `PUT /rollback` takes `{"version": "<target>"}` and, judging from the schema (upstream gives no description), **rolls the database schema back to that version, which can drop tables or columns and lose data**.
> - Use only when Sygna support instructs you to, after a verified database backup, with Hub stopped or in maintenance.
> - Never call it from automation, from an example, or "to see what happens". There is no undo other than restoring the backup.
> - Agents must get the user's explicit confirmation naming the target version before calling it.
