# How a message is processed

```mermaid
flowchart TD
    IN[API, webhook, Gmail, stream, PDF upload] --> SAVE[(PostgreSQL: item saved)]
    SAVE --> ID[answer with the item ID]
    SAVE --> Q[[Redis queue]]
    Q --> W[Celery worker takes a lease]
    W --> G[LangGraph, see below]
    G -. checkpoint after each step .-> CP[(PostgreSQL checkpoints)]
    G -. events .-> UI[dashboard: live progress]
    G -- temporary error --> Q
    G -- gave up --> F[failed: Retry button]
    G -- may send without a person --> OUT[(outbox)]
    G -- otherwise --> I{{interrupt: waits for a person}}
    I --> P[PATCH: approve, edit or reject]
    P -- one transaction --> OUT
    P --> R[worker resumes the same thread]
    OUT --> S[worker sends by SMTP]
    S --> SENT[sent / failed]
    S -- no clear answer --> ASK[unclear: a person decides]
    SWEEP[scheduler: sweep every 30 s] -. requeues lost work .-> Q
```

## The graph

```mermaid
flowchart LR
    T[triage] --> C[context:<br/>document search]
    C -- documents are enough --> D[draft]
    C -- a fact or an action is needed --> R[research:<br/>tool calls]
    R --> D
    D --> Q{quality}
    Q -- rewrite --> D
    Q -- a fact is missing --> R
    Q -- ready, or only a person can answer --> RO[router]
    RO --> SG[send gate]
    SG -- may be sent --> E((end))
    SG -- otherwise --> H{{wait for a person}}
    H --> E
```

- The model chooses the category, which tools to call and the quality verdict. Code decides what
  those choices may lead to: at most 2 rewrites and 2 research rounds, and the routing rules are
  plain code (`agents/routing.py`).
- Every agent ends by calling a `submit_answer` tool with typed fields. Asking for JSON as text
  failed with the current models, which then tried to call a tool named "json".
- An honest "we do not know" goes straight to a person instead of being rewritten.
- Writer and quality check see the same evidence: passages, look-ups and proposed actions.
- Each model has its own limit at the provider. At the limit the backup model takes over; if that
  one is at its limit too, the step is saved and tried again when the provider says so.

- With a document search server connected ([mcp.md](mcp.md)), research is not skipped, and a
  search without usable evidence sends the message to a person.

## Traces

Every processing step writes one row to `agent_traces`: its duration, the number of model calls,
input and output tokens as the provider reports them, the models, and each tool call with its
duration and whether it failed. Failed and repeated attempts have their own rows. No message
text, tool arguments or results are stored there. Read them with
`GET /api/items/{id}/trace` (members of the business only); the dashboard does not show them.
Tokens of a call the provider refused are not counted, and the time of the local document search
is part of the `context` step, not listed as a tool.

How agents reach other systems, and who approves what: [mcp.md](mcp.md). How well it works with
the real models: [evaluation.md](evaluation.md).

## Choices and their limits

**Save first.** No AI call happens before the item is committed. A provider's message ID
(or the webhook token when there is none) is unique per business, so a redelivery makes no
second item. A webhook is remembered as received only after the save, so a failed save can
be retried. Limit: two messages with no message ID and different signatures cannot be
recognised as the same one. The API de-duplicates only when `source_ref` is given.

**The database is the truth, the queue is a hint.** Jobs carry only an ID and are
acknowledged after the work. If Redis loses a job or is down, the sweep queues it again.
A worker holds a lease on the item and renews it; only the lease holder writes the result.
After a worker dies, another continues once the lease runs out (2 minutes by default).
Attempts are limited (5), with growing waits, then the item shows as failed.

**Customer history** given to the draft writer is limited to earlier messages from the same
sender address to the same business, and an automatic or approved reply goes to that address.

**One checkpoint thread per item.** A later run continues at the step that did not finish.
The step that was interrupted runs again, so its model calls can be paid twice; finished
steps are not repeated. Agents re-raise temporary errors (rate limit, timeout, 5xx). Other
model errors keep the old behaviour: the step degrades and a person reviews the result.

**Approval is a LangGraph interrupt.** The thread stops after the quality check and routing.
Who decided is settled by one `UPDATE ... WHERE status = 'pending_human'` in the items
table, not by the graph. The worker then resumes the thread with that stored decision.

**Transactional outbox.** The decision and the outgoing message are committed together.
There is one message per item. **SMTP cannot guarantee exactly once.** If the connection
breaks after the message was handed to the server, or a worker dies while sending, nobody
knows whether it arrived. It is marked "unclear" and is not sent again unless a person
chooses to. The remaining gap: that person can be wrong, and the customer gets it twice.

**Sending is off by default.** `OUTBOUND_SENDING_ENABLED=false` means nothing is e-mailed.
Replies approved meanwhile are held; after switching sending on, each needs "Send now".
Sending without a person also needs `AUTO_SEND_ENABLED=true`.

**Live progress** is a list of stored events. The stream reads it from the database, so a
reload or reconnect continues correctly. It polls every 0.3 s per open stream, which is
fine for a team's dashboard and not for thousands of viewers.

**Not covered.** Checkpoints and events contain customer text and are not deleted with old
items automatically (events are removed with their item, checkpoints are not). There are
no provider-wide rate limits shared between workers; a rate-limited step waits and is
retried. Anyone who can write to the database can change checkpoints, so protect it.

## Upgrade note

The checkpointer needs `interrupt()`, which the former `langgraph` 0.2.28 does not have.
`langgraph` 0.6 was chosen over 1.x because 1.x needs the LangChain 1.x family. It required
newer 0.3 releases of `langchain`, `langchain-core` and the related packages.

## Deployment choices and their limits

Steps and prices are in [deployment.md](deployment.md).

**One image, CPU only.** API, worker, scheduler and migration use the same non-root image.
`requirements.lock` fixes every version, so each build installs the same packages.

**Embeddings run on ONNX Runtime.** Same `all-MiniLM-L6-v2` weights as before. On 305 test
texts the largest difference from the sentence-transformers vectors was 2.3e-7, and an
index built with the old code returned the same top 5 for 100 of 100 queries, so existing
indexes are not rebuilt. A test compares against stored reference vectors, also inside the
image in CI (`scripts/check_embedding_parity.py` repeats the full comparison).

**512 MB.** Measured outside a container on Linux x86_64, Python 3.11, with a stand-in for
the language model: one-process demo mode uses 170 MB idle and 360 MB at its peak. Two
processes with the model loaded in each used about 690 MB, so a free host needs the
one-process mode. Separate services used about 350 MB (API), 330 MB (worker) and 130 MB
(scheduler). CI runs the demo mode with a 512 MB limit.

**One-process demo mode** (`RUN_JOBS_IN_API=true`) runs one job at a time in threads of the
API, without the Redis queue. Saved items survive a restart; a job that was waiting in
memory is picked up by the sweep after `REQUEUE_AFTER_SECONDS` (5 minutes) or later. Run one
instance only.

**Knowledge base.** `kb_docs.content` holds each document. A machine whose files differ
(wiped disk, second service) rebuilds its index on the next search. This adds one query per
search and reads all of that business's documents, which suits small knowledge bases.
Documents saved before this change are copied on the first search, if their files still
exist. Answers added by `AUTO_LEARN_ENABLED` are on disk only and do not survive a wipe.

**Migrations run before the new version takes traffic**, while the old one still serves, so
each migration must work with both.

**Behind a proxy** every visitor appears with the proxy's address, so the per-address login
limit is shared by all of them. Forwarded headers are not trusted, because they can be
forged.
