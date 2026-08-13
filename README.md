# Signal Desk

A 3-tier support ticketing app (Jira-lite): requesters raise tickets, support
teams work them from a queue, with SLA tracking and a visible update trail.

## Architecture

```
frontend (Flask, port 8000)  --HTTP-->  backend (Flask REST API, port 5000)  --SQL-->  db (Postgres, port 5432)
```

- **frontend/** — server-rendered UI (Jinja2 templates). Holds the user's
  session cookie and calls the backend over the internal Docker network.
- **backend/** — REST API. Owns all data access via SQLAlchemy. Creates
  tables and seeds demo users on first boot.
- **db** — plain `postgres:16-alpine`, no custom Dockerfile needed; schema is
  created by the backend on startup.

## Data model

- `users` — `role` is `requester` or `agent`; agents belong to a `team`.
- `tickets` — `priority` (P1–P4) drives the SLA due time (4h/8h/24h/72h).
  `status` moves through `open -> wip -> pending -> resolved -> closed`.
- `ticket_updates` — every status change, assignment, and comment, so the
  requester always has a visible trail of what happened and why.

## Requester -> update visibility

Every status change made by an agent requires a note. The requester's
dashboard shows a dot next to any ticket with activity they haven't opened
yet (`requester_last_seen` vs. the latest update), so moving a ticket to
`pending` is what surfaces the "we need something from you" signal.

## Running locally

```bash
docker compose up --build
```

- Frontend: http://localhost:8000
- Backend API: http://localhost:5000/api/health
- Postgres: localhost:5432 (user/pass/db: `signal`/`signal`/`signaldesk`)

## Demo accounts

| Username | Password  | Role      | Team     |
|----------|-----------|-----------|----------|
| priya    | priya123  | requester | —        |
| arjun    | arjun123  | requester | —        |
| rakesh   | rakesh123 | agent     | Platform |
| sneha    | sneha123  | agent     | Network  |

## Notes for containerizing / K8s

- Backend and frontend each get their own `Dockerfile` — build them as
  separate images.
- The frontend talks to the backend by service name (`BACKEND_URL`), and the
  backend talks to the DB by service name (`POSTGRES_HOST`) — both are just
  env vars, so swapping Compose's DNS-based service discovery for a
  Kubernetes `Service` name is a one-line change per deployment's env.
- `db` uses a named volume (`db_data`) — in K8s this maps to a
  `PersistentVolumeClaim`.
- Nothing here is intentionally hostname-hardcoded or coupled to Compose;
  it should port to Deployments + Services + a PVC pretty directly.
