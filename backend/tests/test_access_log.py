"""A share token must appear in no log of the running server."""
import os
import socket
import subprocess
import sys
import time
from pathlib import Path

import httpx


def test_share_token_is_not_logged(client):  # client: the database is migrated
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    server = subprocess.Popen(
        [sys.executable, "-m", "uvicorn", "src.main:app", "--port", str(port)],
        cwd=Path(__file__).resolve().parents[1], env=os.environ.copy(),
        stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
    )
    base = f"http://127.0.0.1:{port}"
    try:
        for _ in range(100):
            try:
                httpx.get(f"{base}/health", trust_env=False)
                break
            except httpx.TransportError:
                time.sleep(0.1)
        token = "SECRET-share-token-0123456789"
        httpx.get(f"{base}/api/share/view/{token}", trust_env=False)
        httpx.get(f"{base}/api/share/view/{token}?x=1", trust_env=False)
        httpx.delete(f"{base}/api/share/revoke/{token}", trust_env=False)
    finally:
        server.terminate()
        output = server.communicate(timeout=20)[0]

    assert "/api/share/view/[token]" in output and "/api/share/revoke/[token]" in output
    assert token not in output
