# Investigating a checkout

## Present the two examples

Open `artifacts/DataAfterlife_Rehearsal.html` or choose **Faculty demo > Rehearsal**.
The standalone copy contains its own assets and the two precomputed examples. It needs
no credentials, network or database. No real customer or payment data is included.

1. Select **F6 · Rejected order**. A customer paid INR 2,499 for one headset.
   Inspect the red confirmation node and the affected stock commitment. The five
   operations use three shared records. Arrows give command order. Dashed links
   to records show shared identity. A record ID alone cannot prove a commit.
2. Click **Compare plans**. Inspect the blocked resume option, then compensation.
   Point out the projected refund, cancellation and release of one held unit.
   Set the payment store offline. The planner defers a decision. Disable compensation
   instead and the permanent rejection needs manual review.
3. Click **Replay outcome** and play or step through the illustrative baseline.
   Watch the held count return to zero. Captured and refunded amounts remain visible
   separately so the audience can see why the net is zero.
4. Switch to **F2 · Lost acknowledgement**. The control step is uncertain even
   though a service receipt exists. Resume reconciles it, confirms the order and
   commits inventory. Only one capture appears. The example uses an open deadline.
   Replay always illustrates the baseline case, independent of the what-if selector.

## Use the local stores

Start Docker Desktop. For an already initialized installation with global Python run
`docker compose up -d` and `.\start.ps1 -UseSystemPython` in the project directory.
If an older API is running, stop it in its own terminal with Ctrl+C before restarting.
Open http://127.0.0.1:8000/dashboard/ and hard-refresh. Fresh installations should
follow the setup section of the README first.

- **Overview > Business impact** polls GET /api/v1/watch every 15 seconds while
  Overview is mounted. Each page examines up to 100 checkouts, prioritizing open
  incidents and recent updates. Two read-only passes must agree. Changing rows are
  excluded, and a store outage makes the scan unavailable. Totals refer to the
  displayed page. They can change between pages. This is a dashboard scan, without
  persistent alert delivery or an unattended background sweep.
- Exposure sums positive captures minus refunds for flagged checkouts. Count each
  checkout once and each affected customer once per page. The display reports
  outstanding mock funds and held inventory. It cannot establish realized loss.
- **Checkouts or Incidents > Replay** uses GET /api/v1/sagas/{saga_id}/replay.
  It reconstructs checkout effects from timestamped command receipts matched to
  their outbox evidence, alongside control markers. Timestamps across stores may
  differ. The result is a history of recorded effects. It cannot restore a database
  or reconstruct unrelated stock changes. Refresh to read later events.
- **Incidents > Sandbox** calls GET /api/v1/incidents/{incident_id}/sandbox with
  scenario baseline, payment_offline, no_compensation or deadline. The planner works
  on a fresh in-memory copy, and each new scenario can see a different source state.
  An expired checkout may already require manual review. Estimates can use defaults.
  No candidate has an approval ID. Use the separate admin Recovery view for fresh
  approval and execution. Existing admin checks remain in place.

## Rebuild and verify

From backend run `python -m app.rehearsal` after a planner change, then
`python -m pytest -q`. From frontend run `npm.cmd test`, `npm.cmd run build` and
`node offline.mjs`. For integration checks use the existing setup test procedure
on initialized isolated demo stores with the general worker stopped. The new
PostgreSQL test checks an interrupted checkout, matched receipts, scan totals,
scenario recommendations and unchanged snapshots.

The previous saved benchmark and project report describe the earlier release.
The new rehearsal is illustrative and adds no measured research cases.

