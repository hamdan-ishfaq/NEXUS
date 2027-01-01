# Tools over the Model Context Protocol (MCP)

NEXUS is on both sides of MCP: its agents use a business's own systems through tool servers,
and NEXUS is itself a tool server that an assistant can use.

## 1. The agents use your systems

```mermaid
sequenceDiagram
    participant A as Research agent
    participant S as Your tool server
    participant P as Person
    participant W as Worker
    A->>S: lookup_order(4521)   (a "read" tool, called directly)
    S-->>A: two charges of $49.99
    A->>A: refund_order(4521, 49.99)   (an "act" tool, only recorded)
    A->>P: draft reply + proposed refund
    P->>W: approves the reply and ticks the refund
    W->>S: refund_order(4521, 49.99)
    S-->>W: done
```

Set `MCP_SERVERS` to a JSON list. Each entry belongs to one business:

```json
[{"business_id": "…", "name": "Shop", "url": "https://shop.example/mcp", "token": "…",
  "read": ["lookup_order"], "act": ["refund_order"]}]
```

- `read`: the agents call these by themselves.
- `act`: these change something. The agent's call is stored as a proposal and runs only after a
  person ticked it while approving the reply. Nothing is ticked beforehand.
- Tools the server offers but the list does not name are ignored.

What the code guarantees, whatever the model says:

- A business only sees its own servers.
- No proposal is accepted before a lookup succeeded in the same run, or with arguments that do
  not fit the tool's schema.
- A message with a proposal is never handled automatically.
- An approved action runs at most once. If the connection breaks after the call, or the worker
  dies, it is marked "unclear" and a person decides. Nothing repeats it. The action's ID is sent
  as `_meta.reference`, so a server can recognise a repeat that a person asked for.
- A server that is down does not stop the message; the reply then says what is not known.
- A server with a token needs `https`, and redirects are not followed.

### A document search

A `read` tool whose name ends in `_search` is a document search. It takes `query` (and
optionally `limit`) and answers with JSON:

```json
{"status": "ok", "results": [{"text": "…", "source": "handbook.pdf", "location": "page 4", "score": 0.82}]}
{"status": "insufficient_evidence", "results": []}
```

What the code does with it, whatever the model says:

- `ok` with at least one passage that has a `text` and a `source`: the passages go to the writer,
  and the review screen shows each with its source and location under **Looked up**.
- `insufficient_evidence`, a server that is down, an error, or any other answer: the message goes
  to a person, also when automatic replies are on.
- If no search returned a passage for that message, the model writes no reply. The draft is a
  fixed English text ("... A colleague will check it and reply to you.") for the reviewer to edit.
  This also happens when other look-ups worked, so their facts are not in the draft; they are
  still shown beside it.
- If one search found passages and another did not, the model writes the draft from what was
  found, and the message still goes to a person. Check that draft: the code cannot tell whether
  free text went beyond the passages.
- A search result does not count as the look-up that allows an action to be proposed.
- With a document search configured, the research step runs for every message except documents,
  which costs at least one more model call.

The guarantee starts when the search is called or found to be down. Which questions to search for
is the model's choice; if it does not search, the usual checks apply.

#### Connecting HERMES

[HERMES](https://github.com/hamdan-ishfaq/HERMES) offers `hermes_search` over streamable HTTP
(this needs a HERMES version with `--http`). Start it with a token and the one user whose
documents may be searched:

```bash
HERMES_MCP_TOKEN=<16+ random characters> HERMES_MCP_USER_ID=1 uv run python -m src.mcp.server --http
```

Then give NEXUS (API and worker) in `backend/.env`:

```bash
MCP_SERVERS='[{"business_id": "<your business id>", "name": "HERMES", "url": "http://127.0.0.1:8765/mcp", "token": "<the same token>", "read": ["hermes_search"]}]'
```

A token over plain `http` is accepted only with `ENVIRONMENT=development` or `test`; otherwise
put HERMES behind `https`. `MCP_SERVERS` replaces the demo's sample shop for that business.

NEXUS is tested against a stand-in that follows the contract (`backend/evals/fake_search.py`,
also runnable on its own: `python -m evals.fake_search insufficient`), not against a running
HERMES.

Limits: streamable HTTP servers only, set by the operator (not in the dashboard), and a tool's
answer is cut after 2,000 characters. What a tool returns is shown to the model, so connect only
servers you trust.

With `DEMO_MODE=true`, a business without a server gets the sample shop
(`src/services/sample_orders.py`): invented orders, and refunds that move no money. To run it as
a separate server: `python -m src.services.sample_orders` (http://127.0.0.1:8000/mcp).

## 2. An assistant uses NEXUS

Under **Connections** create a key and paste the settings shown there into the assistant. The
endpoint is `/mcp/` (streamable HTTP, `Authorization: Bearer nxk_…`).

| Tool | What it does |
|---|---|
| `search_documents` | searches the business's documents |
| `submit_message` | hands in a customer message; agents draft a reply |
| `list_messages` | latest messages and their status |
| `get_message` | draft, sources, look-ups, proposed actions |

There is deliberately no tool to approve a reply or an action: otherwise one agent could approve
another's work. Keys open one business, are stored as hashes, can be deleted at any time, and
are limited to 300 calls in 5 minutes.
