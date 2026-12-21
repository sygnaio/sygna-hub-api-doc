# Optional features: Google login, Email Protocol, Webhooks

## Google login
1. In Google Cloud, create an OAuth client and register the **console's domain** as an authorized origin (see Google's sign-in documentation).
2. Backend `config.yml`:
   ```yaml
   google_login:
     id: "<client id>.apps.googleusercontent.com"
     secret: "<client secret>"      # user fills this locally
   ```
3. Frontend container environment: `GOOGLE_SSO_CLIENT_ID=<same client id>`.
4. Restart both containers. A user links their account via `POST /users/link`.
Both `id` and `secret` must be set, or neither.

## Email Protocol
Lets Hub exchange travel-rule data with a counterparty that is **not** a Hub/API user, by email. Requires:
- A working SMTP service in `email_service` (host:port, account, password, `from_email`, `encryption_mode`).
- The console deployed and reachable over **https** at `frontend.url`; the recipient opens a link there.
- `callback_host` public and https.

Test it by sending yourself a mail first (SMTP login failures and TLS mode mismatches are the usual problems: `NONE` vs `SSL/TLS` (implicit TLS, often port 465) vs `STARTTLS` (often 587)).

API endpoints (see `api-endpoints.md`): `POST /transactions/email-protocol/deposits`, `PATCH .../deposits/permission-request`, `PATCH .../deposits/permission`, `PATCH .../deposits/txid`, `POST .../email-protocol/permission`, `GET .../verify-token/{token}`. Related errors arrive as webhook events named `*_EMAIL_PROTOCOL_*`.

## Webhooks
Set `settings.webhook_url` (https) to receive event notifications. Payload:
```json
{
  "data_id": ["16adba2e-1f03-40d2-95d6-93069c9607be"],
  "event": "RECEIVE_TRANSACTION_HASH",
  "payload": {},
  "request_id": "16adba2e-1f03-40d2-95d6-93069c9607be",
  "time": "2021-11-05T06:09:10.062Z"
}
```
- `data_id`: ids (uuid) of the affected rows; `event`: see below; `payload`: depends on the event; `request_id`: uuid; `time`: `YYYY-MM-DDTHH:MI:SS.SSSZ`.
- Failed deliveries can be retried with `GET /webhook-log/sync`; history with `GET /webhook-log`.
- Respond quickly with a 2xx and process asynchronously.

### Events and what to do
Recipient: **O** = originator VASP, **B** = beneficiary VASP.

| Event | To | Meaning / action |
|---|---|---|
| `RECEIVE_DATA_TRANSFER_TRANSACTION` | B | Incoming data transfer while auto-accept is off. Accept or reject with `PATCH /transactions/permission` (or the console). |
| `RECEIVE_HIGH_RISK_TRANSACTION` | B | Incoming transfer flagged high risk. Accept or reject with `PATCH /transactions/permission`. |
| `RECEIVE_APPROVED_TRANSACTION_LOW_RISK` | O | Beneficiary approved, beneficiary address risk low. Send the on-chain hash with `PATCH /transactions/txid`. |
| `RECEIVE_APPROVED_TRANSACTION_HIGH_RISK` | O | Approved, address risk high. Same next step: `PATCH /transactions/txid`. |
| `RECEIVE_REJECTED_TRANSACTION` | O | Beneficiary rejected; read the reject message or contact them. |
| `RECEIVE_TRANSACTION_HASH` | B | Originator sent the tx hash. |
| `SEND_DATA_TRANSFER_EXPIRED` | both | The transfer passed its `expire_date`. |
| `SEND_COUNTERPARTY_SERVER_NOT_HEALTHY_ERROR` | both | Counterparty server is unhealthy. |
| `SEND_PERMISSION_REQUEST_ERROR` | O | Could not send the permission request to the beneficiary (codes 06000-06008). |
| `SEND_CDD_REQUEST_ERROR` | B | Could not send a CDD request to the originator. |
| `SEND_TRANSACTION_CDD_ERROR` | O | Could not send enhanced CDD info (03055, 99999). |
| `SEND_PERMISSION_ERROR` | B | Could not send permission to the originator. |
| `SEND_TRANSACTION_ID_ERROR` | O | Could not send the tx hash to the beneficiary. |
| `HANDLE_COMING_ADDRESS_VALIDATION_ERROR` | B | Originator failed to validate that the beneficiary address is yours (originator gets `SEND_PERMISSION_REQUEST_ERROR`). |
| `HANDLE_COMING_PERMISSION_REQUEST_ERROR` | B | Error handling an incoming permission request. |
| `HANDLE_COMING_PERMISSION_ERROR` | O | Error handling an incoming permission. |
| `HANDLE_COMING_TXID_ERROR` | B | Error handling an incoming tx hash. |
| `HANDLE_EMAIL_PROTOCOL_PERMISSION_REQUEST_ERROR` | O | Email Protocol: sending permission request failed (02000, 02001). |
| `HANDLE_EMAIL_PROTOCOL_PERMISSION_ERROR` | O | Email Protocol: receiving permission failed. |
| `HANDLE_EMAIL_PROTOCOL_TXID_ERROR` | O | Email Protocol: sending tx hash failed (01002). |
| `SEND_EMAIL_PROTOCOL_DEPOSIT_ERROR` | B | Email Protocol: requesting customer info from the originator failed. |
| `SEND_EMAIL_PROTOCOL_PERMISSION_ERROR` | B | Email Protocol: sending permission to the originator failed. |

Error code `99999` is a generic unexpected error; read the error message in the payload. The authoritative list lives in the upstream README ("Webhook events"); fetch it if an event is missing here.
