# DataAfterlife v1.0 - Faculty demonstration playbook

**Title:** DataAfterlife: An Adaptive, Risk-Aware Framework for Business-Aware Database
Recovery and Cross-System Compensation.

**One-line explanation:** A checkout may leave stock and payment committed in different
databases even when the order fails. DataAfterlife inspects the real committed facts,
ranks safe recovery choices based on business impact, and verifies the final outcome.

## Before the review

1. Start Docker Desktop and confirm that local PostgreSQL is running.
2. Stop any existing API/worker/monitor with Ctrl+C in their startup terminal; do not reset
   the demo databases. Run `powershell -ExecutionPolicy Bypass -File .\scripts\setup.ps1 -SkipInstall`
   if using already-installed Python dependencies (otherwise omit -SkipInstall).
3. Start `powershell -ExecutionPolicy Bypass -File .\start.ps1 -UseSystemPython`.
4. In a second PowerShell window, from D:\IDB, run
   `powershell -ExecutionPolicy Bypass -File .\scripts\check-release.ps1 -UseSystemPython -Live`.
   It checks the saved artifacts and current loopback API, read-only; it neither sets faults
   nor proves the real integration suite passed. Open http://127.0.0.1:8000/dashboard/#faculty/live.
5. Open Readiness and confirm four stores ready. Check Saved results and catalogue stock. Connect the
   demo admin using the local token from .env without showing the token on the projector.
6. The chosen scenario creates new synthetic business records. Do not reset during a demo;
   use an item with at least two available units if showing a normal checkout then F6.

## Show the dependency graph

The Walkthrough opens a what-if preview based on the workflow definition. Change the failure
point to show which downstream steps would be affected. This does not create a checkout.
For live evidence open Overview > Action queue, select an incident and inspect Impact.
Use At assessment to see the stored incident snapshot or Current checkout for current
forward-step evidence. Select a node to inspect dependencies and choose Records to see
shared record identities. A planned identity alone does not prove a database write.
Risk & history explains priority. Recovery contains the simulator, approval and run evidence.
Use Dependencies to find an existing checkout by order ID, checkout ID or SKU.

## Eight-minute live demonstration

| Time | Show | What to say / what to verify |
|---|---|---|
| 0:00-0:45 | Faculty demo, Overview | Four PostgreSQL instances: order, inventory, mock payment and control. Each has an independent transaction boundary. |
| 0:45-2:00 | Create normal checkout | Select a synthetic product and quantity. Verify the five persisted actions and COMPLETED/PASS. Same idempotency key must not create a second logical checkout. |
| 2:00-3:00 | Fault lab, F6 | Connect admin, select F6 and submit a single new scoped synthetic checkout. This is a bounded simulated confirmation rejection, not a real bank or database outage. |
| 3:00-4:15 | Incidents | Open the linked incident. Explain downstream graph impact, uncertainty, amount, SLA and weighted risk/aging. Show the actual events rather than rehearsed numbers. |
| 4:15-5:30 | Recovery tab and approval | Compare RESUME_FORWARD, RECONCILE_ONLY, COMPENSATE, WAIT_AND_RECHECK and MANUAL_REVIEW. In F6, select eligible compensation, inspect snapshot freshness, and explicitly approve. If the incident already resolves, inspect history instead of forcing another execution. |
| 5:30-6:15 | Recovery run, verifier | Inspect executed actions and independent invariants. Expected compensation: cancelled order, released/reversed stock and zero net mock payment. Say PASS only if the actual verifier reports it. |
| 6:15-7:00 | Predictions | Show model vs deterministic/unscored mode. Explain 60-second windows, 30-second horizon, grouped temporal split, held-out precision/recall and why warnings don't authorize writes. |
| 7:00-8:00 | Research and faculty demo | Display real saved paired pilot results and case evidence. Discuss small sample, unresolved fixed retry cases, lower disruption proxy vs fixed saga, and no model-scored windows. Download JSON/CSV/HTML evidence. |

Use the guided checklist in Faculty Demo and mark items reviewed only after observing them.
The checklist remains in the tab until reload. A normal checkout/trigger must be explicit;
the readiness page itself has no write action except the deliberate create-checkout button.

## Optional deterministic rehearsal / F8

If a normal worker races ahead in a live demonstration, use the already-provided
one-shot worker scripts for a controlled rehearsal. **Stop** the ordinary startup first,
then start `powershell -ExecutionPolicy Bypass -File .\start.ps1 -UseSystemPython -ApiOnly`.
In another PowerShell:

```powershell
powershell -ExecutionPolicy Bypass -File .\scripts\demo-recovery.ps1 -UseSystemPython -Scenario F6
# Optional separate trial, using stock that exists:
powershell -ExecutionPolicy Bypass -File .\scripts\demo-recovery.ps1 -UseSystemPython -Scenario F8
```

Each script creates one new synthetic checkout and uses the same real APIs, fresh approval
and durable worker. F8 deliberately interrupts after a mock refund commit and resumes after
lease expiry. It is not a payment-provider call. Return to ordinary startup afterwards.
Do not run these one-shot demonstrations while a general worker is running.

## Viva prompts

- **Why not just ROLLBACK?** A local rollback cannot undo a commit in another database.
  Business compensation uses new, recorded, idempotent actions to satisfy invariants.
- **Why receipt reconciliation first?** A lost response does not prove an action failed;
  lookup by stable command key distinguishes committed effects from unknown outcomes.
- **What makes selection risk-aware?** A versioned weighted assessment combines amount,
  SLA exposure, business impact, dependency reachability and uncertainty. Queue aging
  prevents starvation. The planner compares time, cost, disruption and failure estimates
  only after hard safety conditions.
- **What does the graph do?** Nodes represent checkout operations, edges their dependency.
  Reachability identifies downstream impact; reverse completed-step analysis supports safe
  compensation ordering. Hard eligibility still uses persisted facts.
- **Does Random Forest decide the plan?** No. It is advisory and falls back without reliable
  evidence. The benchmark changes polling cadence only. Higher recall alone does not
  prove superiority; discuss false alerts and lack of real production data.
- **How do you prevent duplicate refunds?** Stable command/receipt keys, DB constraints,
  durable intents, lease/fence checking and reconciliation before re-dispatch.
- **How do you know recovery succeeded?** Terminal states require semantic verification:
  no negative/conservation violation in stock, order consistency and ledger balance
  according to the selected business outcome. Unknown or inconsistent cases don't pass.
- **What is new in your project?** The integrated prototype compares safety-gated business-aware
  recovery against shared-safety fixed retry and fixed saga, with explicit graph/priority,
  prediction and ranking ablations. This is an engineering contribution, not a verified
  claim that no prior research has done similar work.
- **Can the pilot prove superiority?** No: one repeat, four faults per strategy, same local
  implementation/safety gates and synthetic controlled faults. Same success as fixed saga,
  lower observed cost proxy but not uniformly faster; repeat a fuller study.

## Final evidence capture checklist

Capture screenshots only after live verification on your machine:
- Overview with four ready stores and actual healthy checkout.
- F6 incident graph and risk-factor contribution.
- Fresh candidate plan list and rationale.
- Actual recovery actions and PASS verification.
- Research comparison, raw case rows and manifest.
- Faculty Demo page with the live checks and the saved study separately shown.

Do not include admin tokens, .env, real customer data or unverified screenshots.
The included report describes the actual saved benchmark, not a screenshot of an untested view.
