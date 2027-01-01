"""
Send one signed message to the generic webhook (for demos).

    NEXUS_WEBHOOK_KEY=<key from GET /api/businesses/{id}/webhook-secret> \
    python scripts/send_test_webhook.py <business_id> "I was charged twice"

Standard library only.
"""
import hashlib
import hmac
import json
import os
import sys
import time
import urllib.request

business_id = sys.argv[1]
text = sys.argv[2] if len(sys.argv) > 2 else "I was charged twice this month. Can you help?"
base_url = os.getenv("NEXUS_URL", "http://localhost:8002")
key = os.environ["NEXUS_WEBHOOK_KEY"]

body = json.dumps({"text": text, "source_ref": "demo-script"}).encode()
timestamp = str(int(time.time()))
signature = hmac.new(
    key.encode(), f"{timestamp}.{business_id}.".encode() + body, hashlib.sha256
).hexdigest()
request = urllib.request.Request(
    f"{base_url}/webhook/generic/{business_id}",
    data=body,
    headers={
        "Content-Type": "application/json",
        "X-Webhook-Timestamp": timestamp,
        "X-Webhook-Signature": signature,
    },
)
with urllib.request.urlopen(request) as response:
    print(response.status, response.read().decode())
