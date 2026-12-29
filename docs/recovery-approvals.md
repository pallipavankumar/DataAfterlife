# Demonstrate a recovery decision

A checkout accepted a mock payment, but order confirmation failed. The customer needs a refund and the shop needs its reserved stock back. The operator proposes compensation. Administrators decide whether it should run. The auditor checks the result against the recorded facts.

## Activate the upgrade

Stop any old server and worker before updating. With Docker Desktop running, use PowerShell from the project root. This example uses the existing system Python installation.

```powershell
Set-Location D:\IDB
powershell -ExecutionPolicy Bypass -File .\start.ps1 -Setup -UseSystemPython
```

Setup generates any missing local role tokens, migrates the control database to control_0007, seeds missing records and runs the database tests. It retains existing checkout history and stock. The bundled dashboard is already built.

## Prepare tabs before starting the countdown

Open [the dashboard](http://127.0.0.1:8000/dashboard/) in separate tabs. Choose **Sign in** and paste the corresponding value from the local .env file. Keep the file off the projector. Tokens live in tab memory and a full refresh signs you out.

| Tab | Environment variable | Purpose |
| --- | --- | --- |
| Operator | DEMO_OPERATOR_TOKEN | Inspect incidents, simulate plans and submit a request |
| Administrator 1 | DEMO_ADMIN_TOKEN | Inject the test fault and review the request |
| Administrator 2 | DEMO_REVIEWER_TOKEN | Provide a second decision using a different identity |
| Auditor | DEMO_AUDITOR_TOKEN | Inspect the audit register and download evidence |

## Live demonstration

1. Open Incidents in the operator tab and Approvals in the second administrator tab. In the first administrator tab open Fault lab, select F6 and choose the stocked smartphone PHONE-01. Start the checkout. The existing checkout deadline is 60 seconds.
2. Open the new incident as operator. Point out the failed confirmation and the payment and inventory dependencies. Choose **Review recovery options**, then **Simulate plans**. Select **Compensate** only if eligible. Choose **Request approval**, enter a reason such as “Payment captured but order confirmation failed” and send.
3. In Approvals, the first administrator checks the amount, incident ID and proposed actions. Approve with a reason. The request stays pending at one of two votes. That identity cannot vote again.
4. In the second administrator tab, confirm the same incident and evidence. Give a separate reason and approve. The last decision queues work. Only the worker can execute the plan and report verification.
5. As auditor, open Approvals and select **Incident report**. In the JSON, check the decisions and audit entries. Look for a VERIFIED run, zero net mock payment and a compensated checkout. A queued, stale or failed run is insufficient evidence of success.

For a single approval, use HEADSET-01. To demonstrate rejection, reject a new request and show that no run was queued. A new simulation closes any pending request and needs fresh votes. If the deadline has expired, use a fresh F6 checkout for the live compensation demonstration. Never bypass eligibility checks.

## Offline fallback

Open `artifacts/DataAfterlife_Approvals.html` directly in a browser. Switch between Admin 1, Admin 2 and Auditor. Try both cases, export the sample decisions or reset. This simulation stops at queueing and uses no live credentials or databases.

## Scope and controls

- The server uses the captured amount in paise. A fixed threshold of INR 15,000 inclusive requires two distinct administrator identities, independent of scoring changes. Lower values need one. The legacy direct admin API remains available only for lower-value incidents with no review history. Retries for an already queued identical plan return that run.
- The API checks the actor on each guarded call. Request and vote payloads cannot specify an actor, threshold or checkout amount. The last vote, audit entry and queue insertion share the control transaction. A change in snapshot, policy or plan prevents approval.
- The local demo retains public synthetic checkout creation and operational views. Anyone with access to the local .env file could use multiple identities. Production use would need individual accounts, separate credential custody, revocation and protected audit storage.
- The incident report reads a consistent control-store snapshot including recorded verification. It does not independently query all four stores again. Reasons and report contents may contain sensitive information. Never put credentials in a reason.
- Isolated research trials record simulated benchmark reviewers. Their execution times exclude human decision delays. Existing benchmark exports predate this workflow.

| API | Access |
| --- | --- |
| GET /api/v1/admin/session | All signed-in identities |
| POST /api/v1/incidents/{id}/requests | Operator |
| GET /api/v1/approvals | All signed-in identities |
| POST /api/v1/approvals/{id}/decision | Administrators |
| GET /api/v1/incidents/{id}/report | All signed-in identities |
| GET /api/v1/admin/audit | Administrators and auditor |

