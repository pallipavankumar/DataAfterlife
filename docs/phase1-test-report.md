# Phase 1 test report

Date: 22 December 2026. Scope: DataAfterlife v0.1.0 foundation only. **Acceptance gate passed.**

## Environment

- Windows, Python 3.13.7, Docker CLI 29.6.1, Docker Compose 5.2.0.
- Dependencies imported from the installed Python environment; no new dependency installation was needed.
- Docker Desktop Linux engine was unavailable. The CLI reported a missing
  `dockerDesktopLinuxEngine` named pipe. Attempts to start Docker Desktop did not make the engine reachable.

## Actual verification

| Check | Outcome |
|---|---|
| Workspace and configuration | Pass: generated four separate local credentials; Compose config validation passed |
| Offline unit/API tests | **14 passed**, 4 real-store integration tests skipped (1.55 seconds in final run) |
| Independent Alembic migration histories | Pass: all four heads resolved and generated PostgreSQL DDL offline; expected tables verified |
| Actual API liveness | HTTP 200 |
| Actual API readiness | HTTP 503; zero of four stores reachable |
| Actual catalogue endpoint | HTTP 503 while stores unavailable |
| PostgreSQL containers | Blocked: engine unavailable |
| Real migration execution, seed, constraint and catalogue tests | Not run; do not interpret offline rendering as applied migrations |

Offline tests cover independent credentials and ports, remote host rejection, reset confirmation,
duplicate credential rejection, demo guard, all four migration histories, redacted health failures,
migration-aware readiness, API response and health degradation, and policy weight validation.

## Successful real-container acceptance

The user subsequently ran the setup script from their unrestricted Windows PowerShell and
provided the complete terminal output. The PostgreSQL image was pulled, all four persistent
containers reported healthy, all four migrations applied, and demo seeding succeeded.

| Store | Actual revision | Readiness | Probe latency (ms) |
|---|---|---|---:|
| order | order_0001 | ready | 35.27 |
| inventory | inventory_0001 | ready | 35.07 |
| payment | payment_0001 | ready | 34.37 |
| control | control_0001 | ready | 34.12 |

**18 passed in 1.74 seconds** (user-provided terminal output). No skipped integration tests.
This supersedes the earlier local blocker. Phase 1 is accepted. These are readiness probe
measurements, not checkout throughput/recovery/ML benchmarks.
