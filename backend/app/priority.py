"""Risk-aware due-job priority with bounded aging protection."""
AGING_SECONDS = 30

# Only constant SQL, never derived from end-user input.
# Aged due jobs use FIFO by due time; otherwise use latest persisted
# incident score, then oldest incident and oldest due job.
PRIORITY_ORDER_SQL = f"""
 CASE WHEN j.due_at <= clock_timestamp()-interval '{AGING_SECONDS} seconds' THEN 0 ELSE 1 END ASC,
 CASE WHEN j.due_at <= clock_timestamp()-interval '{AGING_SECONDS} seconds' THEN j.due_at END ASC NULLS LAST,
 COALESCE(i.risk_score,0) DESC, i.detected_at ASC NULLS LAST, j.due_at, j.created_at, j.job_id
"""
