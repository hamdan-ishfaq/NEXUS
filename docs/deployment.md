# Putting NEXUS online

This sets up a free demo: the API on Render, PostgreSQL on Neon, Redis on Upstash and the
dashboard on Vercel. Work through the steps in order. Plan limits and prices below were read
from the providers' pages in January 2027; check them again before relying on them.

## What the free setup can and cannot do

| Limit | What it means | Source |
|---|---|---|
| Render free: 0.1 CPU, 512 MB, sleeps after 15 minutes without traffic, about 1 minute to wake, 750 instance hours a month | The first visit after a pause is slow. Indexing a large document is slow. | [Render free](https://render.com/docs/free) |
| Render free: ports 25, 465 and 587 are closed | **No e-mail can be sent.** Keep `OUTBOUND_SENDING_ENABLED=false`; approved replies are stored as "held". | same |
| Render free: no persistent disk | Knowledge base files are lost on each restart. NEXUS keeps a copy in the database and rebuilds the index on the next search. | same |
| Render free: no free background worker is listed | The API runs the jobs and the schedule itself (`RUN_JOBS_IN_API=true`). | same |
| Neon free: 100 CU-hours a month (400 hours at 0.25 CU), 1 GB, sleeps after 5 idle minutes | `SWEEP_SECONDS=900` lets it sleep. Do not use an "uptime pinger" that calls `/health/ready`. | [Neon plans](https://neon.com/docs/introduction/plans) |
| Upstash free: 500,000 commands a month | Enough for demo mode. **Not enough for a separate Celery worker** (see "Paying"). | [Upstash pricing](https://upstash.com/docs/redis/overall/pricing) |
| Groq free: 100 requests a day per model on the key we tested (January 2027) | A message takes 3 to 6 requests, so about 25 messages a day, a few more with the backup model. Another project on the same Groq account shares this limit. | [Groq limits](https://console.groq.com/docs/rate-limits) |
| Vercel Hobby: personal, non-commercial use only | For client work you need Pro ($20 per user and month). | [Vercel terms](https://vercel.com/legal/terms), [Hobby plan](https://vercel.com/docs/plans/hobby) |

Cost of this setup: **0 USD a month**.

`DEMO_MODE=true` in `render.yaml` adds an "Open the demo" button: each visitor gets a private
workspace with a sample message, no account needed, and it is deleted after a day. While it is
on, every workspace may send 10 messages in 24 hours and all of them together 25
(`DEMO_MESSAGES_PER_WORKSPACE`, `DEMO_MESSAGES_TOTAL`), so strangers cannot use up your Groq
quota. Set it to `false` for real use; then there are no limits, and anyone who finds the
address can still register.

## Steps

1. **Get the code on GitHub.** Merge this change into `main` and wait until the `CI`
   workflow is green. The `Deploy` workflow runs after it and reports "Deployment skipped",
   which is expected until step 6.

2. **Neon (database).** Sign up at https://console.neon.tech, create a project in a
   European region (Frankfurt matches `render.yaml`). Press *Connect*, switch
   **Connection pooling off**, and copy the connection string
   (`postgresql://...neon.tech/...?sslmode=require...`). Use this direct form: the pooled
   one breaks the locks used by migrations and checkpoints
   ([why](https://neon.com/docs/connect/connection-pooling)).

3. **Upstash (Redis).** Sign up at https://console.upstash.com, create a Redis database in
   the same region, and copy the address that starts with `rediss://` (two s).

4. **Groq (language model).** Create a key at https://console.groq.com/keys.

5. **Render (API).** Sign up at https://dashboard.render.com with GitHub. Choose
   *New → Blueprint*, pick this repository, and enter the values it asks for:

   | Variable | Value |
   |---|---|
   | `DATABASE_URL` | the string from step 2 |
   | `REDIS_URL` | the address from step 3 |
   | `GROQ_API_KEY` | the key from step 4 |
   | `ALLOWED_ORIGINS` | `https://example.invalid` for now, changed in step 8 |

   Render generates `SECRET_KEY`, `WEBHOOK_SECRET` and `HEALTH_TOKEN`, and the rest is in
   `render.yaml`. Render builds once by itself. The database is still empty at this point.
   Note the service address (for example `https://nexus-api.onrender.com`).

6. **Connect GitHub to Render.** In the repository: *Settings → Secrets and variables →
   Actions → New repository secret*.

   | Secret | Where to get it |
   |---|---|
   | `PRODUCTION_DATABASE_URL` | the string from step 2 |
   | `RENDER_DEPLOY_HOOK_URL` | Render → service → *Settings → Deploy Hook* |
   | `PRODUCTION_URL` | the service address from step 5 |
   | `HEALTH_TOKEN` | Render → service → *Environment* → `HEALTH_TOKEN` |

7. **First real deployment.** *Actions → Deploy → the latest run → Re-run all jobs*. It
   creates the database tables, deploys that commit and waits until
   `/health/ready` reports it. Green means the API is up.

8. **Vercel (dashboard).** In `frontend/vercel.json` replace
   `nexus-api.onrender.com` with your Render host (four places), commit it through a pull
   request. Then at https://vercel.com choose *Add New → Project*, import the repository
   and set **Root Directory** to `frontend`. No variables are needed: the dashboard calls
   its own address and Vercel forwards to Render. Put the Vercel address into
   `ALLOWED_ORIGINS` on Render.

   Vercel publishes the dashboard on every push to `main` without waiting for CI. In
   GitHub, protect `main` and require the CI checks so that only green changes get there.

9. **Try it.** Open the Vercel address, register, add a knowledge base document, send a
   message and approve the draft. If the API was asleep, wait a minute and reload.

## Optional variables

| Variable | Meaning | Where |
|---|---|---|
| `GROQ_MODEL`, `GROQ_FAST_MODEL` | models for drafting and for the quality check | [Groq deprecations](https://console.groq.com/docs/deprecations) lists retired ones |
| `COHERE_API_KEY` | reranks search results | https://dashboard.cohere.com |
| `SENTRY_DSN` | error reports; off when empty. Only error type and code location are sent, no customer text | https://sentry.io → project → *Client Keys* |
| `WEBHOOK_DEFAULT_BUSINESS_ID`, `GMAIL_USER`, `GMAIL_APP_PASSWORD` | Gmail intake (`business_id` from the login answer; app password from your Google account) | Google Account → Security |
| `SLACK_WEBHOOK_URL` | notice when a message waits for review (contains a preview of it) | Slack → Incoming Webhooks |
| `LANGCHAIN_TRACING_V2`, `LANGCHAIN_API_KEY` | LangSmith tracing; **sends prompts with customer text** | https://smith.langchain.com |
| `LOG_LEVEL`, `LOG_FORMAT` | `INFO`, `json` by default | |

All others are listed in `backend/.env.example`.

## Health and logs

- `/health/live`: the process answers. Render checks this one.
- `/health/ready`: database, Redis and worker. 503 when one fails. With the header
  `X-Health-Token` it also says which, and the running commit:
  `curl -H "X-Health-Token: $HEALTH_TOKEN" https://nexus-api.onrender.com/health/ready`
- "worker" means the scheduled sweep completed recently. With `SWEEP_SECONDS=900` a stuck
  worker shows after at most about 46 minutes.
- Logs: Render → service → *Logs*, one JSON object per line.

## Rolling back

1. Render → service → *Deploys* → *Rollback* next to the last good deploy
   ([docs](https://render.com/docs/rollbacks)). Free services keep old builds for 7 days.
   For an older version, build it again:
   `curl -X POST "$RENDER_DEPLOY_HOOK_URL&ref=<commit>"`.
2. Then revert the bad commit on `main`, or the next deployment brings it back.
3. The database is not rolled back. Migrations must therefore keep the previous version
   working. If you really must undo one, take a Neon branch as a backup first, then run
   `alembic downgrade -1` with `DATABASE_URL` set. It deletes what that migration added.
4. Dashboard: Vercel → *Deployments* → promote the earlier one.

## Paying

| Want | Change | About, per month |
|---|---|---|
| No sleeping, 0.5 CPU, SMTP allowed | Render 512 MB paid instance, still one process | $7 ([pricing](https://render.com/pricing)) |
| Separate worker and scheduler | three Render instances (API, worker, scheduler); remove `RUN_JOBS_IN_API` | $21 |
| Redis for that separate worker | Upstash fixed plan, or pay as you go. An idle Celery worker and scheduler used about 90 commands a minute here, about 4 million a month | $10 fixed, or about $8 at $0.20 per 100,000 |
| Quick retries (`SWEEP_SECONDS=30`) with an always-on API | the database never sleeps: about 180 CU-hours | about $19 at $0.106 per CU-hour ([Neon](https://neon.com/docs/introduction/plans)) |

With separate services each has its own disk; they all restore the knowledge base from the
database.

## Running the same thing on your own machine

```bash
cp backend/.env.example backend/.env      # add GROQ_API_KEY
docker compose up -d --build              # API on http://localhost:8002
# or as on the free host, one process in 512 MB:
docker compose -f docker-compose.yml -f docker-compose.demo.yml up -d --build
```
