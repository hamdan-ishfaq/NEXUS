# NEXUS and n8n

![The workflow in n8n](../../docs/images/n8n-canvas.png)

`nexus-inbox.workflow.json` takes one message from a mailbox or form, gives it to NEXUS, waits
for the result and tells a person.

1. A webhook receives the message. It stands in for your mailbox or form.
2. The message goes to `POST /webhook/generic/{business_id}`, signed.
3. n8n asks `POST /webhook/generic/{business_id}/status`, signed, until NEXUS has decided.
4. A notification goes to your address: answered, needs a person, an action waits for
   approval, already closed, or a problem.

n8n cannot approve anything. It only has the webhook key, which can submit a message and read
where it stands. Approving needs a login in NEXUS.

## Import

Tested with n8n 2.49.9 (`npx n8n@2.49.9`).

1. Create two credentials in n8n:
   - **Crypto**, named `NEXUS webhook key`. HMAC secret: the value from
     `GET /api/businesses/{business_id}/webhook-secret`.
   - **Header Auth**, named `NEXUS inbox trigger`. Header `X-Inbox-Token`, value: a long random
     string of your own.
2. Import the JSON file. In the two HMAC nodes and the trigger, select those credentials.
3. Open **Settings** and set the values below.
4. Publish the workflow.

Send a message:

```bash
curl -X POST http://localhost:5678/webhook/nexus-inbox \
  -H "X-Inbox-Token: $INBOX_TOKEN" -H "Content-Type: application/json" \
  -d '{"message_id": "<abc@mail>", "subject": "Charged twice",
       "sender": "customer@example.com", "text": "I was charged twice."}'
```

`message_id` and `text` are required.

## Settings

| Name | Meaning | Default |
|---|---|---|
| `nexusUrl` | NEXUS API address | `http://localhost:8002` |
| `businessId` | Your business ID (returned at login) | placeholder |
| `notifyUrl` | Any webhook that accepts JSON. Slack reads the `text` field | placeholder |
| `maxAttempts` | Tries when NEXUS does not answer | 8 (about 3 minutes) |
| `maxPolls` | Status checks before giving up | 60 |
| `pollSeconds` | Time between status checks | 5 |

A Slack webhook address is itself a secret. Do not commit an export that contains one.

## Never twice

The `message_id` is the idempotency key. NEXUS keeps one item per ID and business, so it runs
once and proposes an action once. A repeated trigger ends at **Repeat: stop here** and sends no
second notification. The notification also carries an `Idempotency-Key` header
(`message_id:event`) for the receiver.

## Errors

- No answer, HTTP 408, 429 or 5xx: tried again after 2, 4, 8, 16, 32, 60 and 60 seconds, with
  a new signature each time.
- Still failing, or refused: a `problem` notification. Send the message again later; the same
  `message_id` is safe.
- The notification itself fails after 5 tries: the execution ends as failed in n8n.

## Limits

- `answered` only happens when NEXUS sends replies itself (`OUTBOUND_SENDING_ENABLED` and
  `AUTO_SEND_ENABLED`, both off by default). With the defaults every message needs a person.
- The trigger answers at once, before NEXUS has the message. Waits shorter than 65 seconds are
  held in memory by n8n: if n8n restarts then, the run is lost. Send the message again.
- If a run is lost after NEXUS saved the message, sending it again is treated as a repeat and
  sends no notification. The item is still in the NEXUS queue.
- One message per trigger call. Notifications carry the subject, but no message text or draft.
- Use HTTPS outside your own machine. The signature proves the sender but hides nothing.

## Test results

Run on one machine on 2027-01-01 with n8n 2.49.9, the real NEXUS API and Celery worker,
PostgreSQL and Redis. The language model was the scripted stand-in (`backend/tests/demo_stub.py`)
and e-mail sending was replaced by a local stand-in, so this tests the workflow, not the model.

| Case | Result |
|---|---|
| Answered | `answered` notification, one item `auto_handled`, reply marked sent |
| Needs a person | `needs_person` notification, item `pending_human` |
| Waiting for approval | `approval` notification naming `refund_order`; action `proposed`, decided by nobody |
| NEXUS down, then back (16 s) | nothing while down; one item and an `answered` notification 22 s after the restart |
| Same trigger twice at once, and again later | one item, one run, one proposed action, one notification |
| Same trigger twice while NEXUS was down | one item, one notification |
| Trigger without text | `problem` notification, nothing sent to NEXUS |
| NEXUS stays down | `problem` notification after 184 s; sending again later made one item |
| Trigger without the inbox token | HTTP 403 |

CI checks the exported file (`backend/tests/test_n8n_workflow.py`): it parses, holds no
secrets and calls routes that exist. CI does not run n8n.
